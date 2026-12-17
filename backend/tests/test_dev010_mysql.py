"""True MySQL integration tests; run only on a freshly migrated *_test database."""
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier
from uuid import uuid4

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schema_v1 import enrollments, events, members, projects, receipts
from app.seed_demo import seed

POST = "/api/projects"


@pytest.fixture(scope="module")
def world():
    if os.environ.get("APP_ENV") != "test":
        pytest.skip("set APP_ENV=test and use a fresh, separately migrated MySQL *_test database")
    cfg = Settings.from_env()
    engine = sa.create_engine(cfg.database, hide_parameters=True)
    password = uuid4().hex
    info = seed(engine, password)
    try:
        yield cfg, engine, password, info
    finally:
        engine.dispose()


@contextmanager
def signed_in(world, username):
    cfg, _, password, _ = world
    with TestClient(create_app(cfg), base_url=cfg.origin) as client:
        response = client.post("/api/auth/login", headers={"Origin": cfg.origin},
                               json={"username": username, "password": password})
        assert response.is_success, response.text
        assert response.headers["set-cookie"].startswith(cfg.session_cookie_name + "=")
        assert "HttpOnly" in response.headers["set-cookie"]
        assert "samesite=lax" in response.headers["set-cookie"].lower()
        assert ("Secure" in response.headers["set-cookie"]) == cfg.secure_cookie
        assert "no-store" in response.headers["cache-control"]
        yield client, {"Origin": cfg.origin, "X-CSRF-Token": response.json()["csrf_token"],
                       "Idempotency-Key": uuid4().hex}


def test_account_context_and_csrf(world):
    cfg, _, _, info = world
    with TestClient(create_app(cfg), base_url=cfg.origin) as client:
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/health/ready").status_code == 200
        assert client.post("/api/demo/session").status_code == 404
    with signed_in(world, "demo_leader") as (client, headers):
        session = client.cookies.get(cfg.session_cookie_name)
        assert client.get("/api/auth/me").json()["role"] == "STUDENT"
        assert client.get("/api/auth/me").json()["csrf_token"] == headers["X-CSRF-Token"]
        body = {"course_id": info["courses"]["DEMO-A"], "title": "CSRF 检查"}
        assert client.post(POST, json=body, headers={"Origin": cfg.origin}).status_code == 403
        assert client.post(POST, json=body, headers={**headers, "Origin": "https://different.invalid"}).status_code == 403
        for bad in [{"leader_id": 1}, {"operator_id": 1}, {"role": "TEACHER"}]:
            response = client.post(POST, json={**body, **bad}, headers=headers)
            assert response.status_code == 422
            assert response.json()["code"] == "VALIDATION_ERROR"
        logout_response = client.post("/api/auth/logout", headers=headers)
        assert logout_response.status_code == 204
        assert logout_response.headers["set-cookie"].startswith(cfg.session_cookie_name + "=")
        assert client.cookies.get(cfg.session_cookie_name) is None
    with TestClient(create_app(cfg), base_url=cfg.origin) as client:
        client.cookies.set(cfg.session_cookie_name, session)
        assert client.get("/api/auth/me").status_code == 401


def test_object_visibility(world):
    _, _, _, info = world
    a, b = info["courses"]["DEMO-A"], info["courses"]["DEMO-B"]
    own = info["projects"]["实验室设备预约系统"]
    peer = info["projects"]["教学资料借阅系统"]
    outside = info["projects"]["课堂互动签到系统"]
    with signed_in(world, "demo_leader") as (client, _):
        items = {row["id"]: row["my_role"] for row in client.get(POST).json()}
        assert items[own] == "LEADER" and items[peer] == "MEMBER" and outside not in items
        assert client.get(f"{POST}/{outside}").status_code == 404
    with signed_in(world, "demo_teacher") as (client, headers):
        assert {row["id"] for row in client.get("/api/courses").json()} == {a}
        assert client.get(f"{POST}/{peer}").json()["my_role"] == "TEACHER"
        assert client.get(f"{POST}/{outside}").status_code == 404
        assert client.post(POST, json={"course_id": a, "title": "教师不能立项"}, headers=headers).status_code == 403
    with signed_in(world, "demo_teacher_b") as (client, _):
        assert {row["id"] for row in client.get("/api/courses").json()} == {b}
        assert client.get(f"{POST}/{own}").status_code == 404
    with signed_in(world, "demo_admin") as (client, _):
        assert client.get(POST).json() == []
        assert client.get(f"{POST}/{own}").status_code == 404
    with signed_in(world, "demo_member") as (client, headers):
        assert client.post(POST, json={"course_id": a, "title": "无资格"}, headers=headers).status_code == 403
        assert client.post(POST, json={"course_id": b, "title": "跨课"}, headers=headers).status_code == 404


def test_create_atomic_replay_and_same_course_isolation(world):
    _, engine, _, info = world
    course_id = info["courses"]["DEMO-A"]
    with signed_in(world, "demo_leader") as (client, headers):
        body = {"course_id": course_id, "title": "立项原子性 " + uuid4().hex, "raw_requirement": "演示输入"}
        first = client.post(POST, headers=headers, json=body)
        assert first.status_code == 201, first.text
        project = first.json()
        assert project["my_role"] == "LEADER" and project["current_stage"] == "REQUIREMENT"
        assert client.post(POST, headers=headers, json=body).json() == project
        conflict = client.post(POST, headers=headers, json={**body, "title": "不同请求"})
        assert conflict.status_code == 409 and conflict.json()["code"] == "IDEMPOTENCY_MISMATCH"
        with engine.begin() as conn:
            filters = (enrollments.c.course_id == course_id,
                       enrollments.c.user_id == info["users"]["demo_leader"])
            assert conn.scalar(sa.select(sa.func.count()).select_from(projects).where(
                projects.c.title == body["title"],
            )) == 1
            assert conn.scalar(sa.select(sa.func.count()).select_from(events).where(
                events.c.project_id == project["id"], events.c.action_type == "PROJECT_CREATED",
            )) == 1
            assert conn.scalar(sa.select(members.c.project_role).where(
                members.c.project_id == project["id"], members.c.user_id == info["users"]["demo_leader"],
            )) == "LEADER"
            conn.execute(enrollments.update().where(*filters).values(can_create_project=False))
        try:
            revoked = client.post(POST, headers=headers, json=body)
            assert revoked.status_code == 403 and "raw_requirement" not in revoked.json()
        finally:
            with engine.begin() as conn:
                conn.execute(enrollments.update().where(*filters).values(can_create_project=True))
        # Future role changes must not make a stored leader receipt readable to a member.
        current_member = (members.c.project_id == project["id"],
                          members.c.user_id == info["users"]["demo_leader"])
        with engine.begin() as conn:
            conn.execute(members.update().where(*current_member).values(project_role="MEMBER"))
        try:
            assert client.get(f"{POST}/{project['id']}").json()["my_role"] == "MEMBER"
            assert client.post(POST, headers=headers, json=body).status_code == 403
        finally:
            with engine.begin() as conn:
                conn.execute(members.update().where(*current_member).values(project_role="LEADER"))
    with signed_in(world, "demo_member") as (client, _):
        assert project["id"] not in {row["id"] for row in client.get(POST).json()}
        assert client.get(f"{POST}/{project['id']}").status_code == 404


def test_concurrent_replay(world):
    cfg, engine, _, info = world
    body = {"course_id": info["courses"]["DEMO-A"], "title": "并发回执 " + uuid4().hex}
    with (
        signed_in(world, "demo_leader") as (first_client, first_headers),
        signed_in(world, "demo_leader") as (second_client, second_headers),
    ):
        assert first_client.cookies.get(cfg.session_cookie_name) != second_client.cookies.get(cfg.session_cookie_name)
        second_headers["Idempotency-Key"] = first_headers["Idempotency-Key"]
        barrier = Barrier(2)

        def send(client, headers):
            barrier.wait(timeout=5)
            return client.post(POST, headers=headers, json=body)

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(send, first_client, first_headers)
            second = pool.submit(send, second_client, second_headers)
            results = [first.result(), second.result()]
        assert [r.status_code for r in results] == [201, 201]
        assert results[0].json()["id"] == results[1].json()["id"]
        with engine.connect() as conn:
            assert conn.scalar(sa.select(sa.func.count()).select_from(projects).where(
                projects.c.title == body["title"],
            )) == 1
            assert conn.scalar(sa.select(sa.func.count()).select_from(receipts).where(
                receipts.c.response_json["id"].as_integer() == results[0].json()["id"],
            )) == 1

def test_failed_event_rolls_back_project_leader_and_receipt(world, monkeypatch):
    from app import main

    class FailedEvents:
        def insert(self):
            raise sa.exc.SQLAlchemyError("synthetic audit-write failure")

    _, engine, _, info = world
    actor_id = info["users"]["demo_leader"]
    body = {"course_id": info["courses"]["DEMO-A"], "title": "审计失败回滚 " + uuid4().hex}

    def counts():
        with engine.connect() as conn:
            return tuple(conn.scalar(sa.select(sa.func.count()).select_from(table).where(predicate))
                         for table, predicate in (
                             (projects, projects.c.title == body["title"]),
                             (members, members.c.user_id == actor_id),
                             (events, events.c.actor_user_id == actor_id),
                             (receipts, receipts.c.actor_user_id == actor_id),
                         ))

    with signed_in(world, "demo_leader") as (client, headers):
        before = counts()
        with monkeypatch.context() as patch:
            patch.setattr(main, "events", FailedEvents())
            failure = client.post(POST, headers=headers, json=body)
            assert failure.status_code == 503
        assert counts() == before
        retry = client.post(POST, headers=headers, json=body)
        assert retry.status_code == 201
        assert retry.json()["my_role"] == "LEADER"
        assert counts() == tuple(n + 1 for n in before)
