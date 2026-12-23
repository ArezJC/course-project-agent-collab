import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import auth, projects
from app.config import Settings, database
from app.main import create_app

BODY = {"course_id": 1, "title": " 课程实验 ", "initial_requirement": "测试同一时段的预约"}


@pytest.fixture(scope="module")
def engine():
    assert os.environ.get("APP_ENV") == "test" and os.environ["DB_NAME"].endswith("_test")
    assert Settings.load().demo and os.environ["DB_HOST"] == "127.0.0.1"
    db = database()
    yield db
    db.dispose()


@pytest.fixture(scope="module")
def api(engine):
    return create_app()


def client(api, name=None):
    origin = api.state.settings.origin
    c = TestClient(api, base_url=origin, headers={"Origin": origin, "X-Requested-With": "cpac"})
    if name:
        result = c.post("/api/auth/demo/" + name)
        assert result.status_code == 200
        c.headers["X-CSRF-Token"] = result.json()["csrf_token"]
    return c


def submit(c, key, body=BODY):
    return c.post("/api/projects", json=body, headers={"Idempotency-Key": key})


def test_password_and_session(api, engine):
    c = client(api)
    assert c.get("/api/auth/me").status_code == 401
    data = {"username": "leader", "password": os.environ["DEMO_PASSWORD"]}
    for key in ("username", "password"):
        bad = c.post("/api/auth/login", json={**data, key: "wrong"})
        assert bad.status_code == 401 and bad.json()["code"] == "INVALID_LOGIN"
        assert data["password"] not in bad.text
    result = c.post("/api/auth/login", json=data)
    assert result.status_code == 200
    assert "HttpOnly" in result.headers["set-cookie"] and "SameSite=strict" in result.headers["set-cookie"]
    assert c.get("/api/auth/me").json() == result.json()
    assert c.post("/api/auth/logout").status_code == 403
    c.headers["X-CSRF-Token"] = result.json()["csrf_token"]
    assert c.post("/api/auth/logout", headers={"Origin": "https://elsewhere.invalid"}).status_code == 403
    assert c.post("/api/auth/logout").status_code == 204
    assert c.get("/api/projects").status_code == 401
    c = client(api, "member")
    token = c.cookies[auth.COOKIE]
    with engine.begin() as db:
        db.execute(text("UPDATE browser_sessions SET expires_at=:t WHERE token_hash=:h"),
                   {"t": auth.now()-timedelta(minutes=1), "h": auth.fingerprint(token)})
    assert c.get("/api/courses").status_code == 401


def test_standard_mode_excludes_demo(engine, monkeypatch):
    demo = client(create_app(), "leader")
    monkeypatch.setenv("APP_MODE", "standard")
    with pytest.raises(ValueError):
        create_app()
    monkeypatch.setenv("APP_ORIGIN", "https://example.invalid")
    c = client(create_app())
    assert c.get("/api/auth/config").json() == {"demo": False}
    assert c.post("/api/auth/demo/leader").status_code == 404
    assert c.post("/api/auth/login", json={"username": "leader",
                  "password": os.environ["DEMO_PASSWORD"]}).status_code == 401
    c.cookies.set(auth.COOKIE, demo.cookies[auth.COOKIE])
    assert c.get("/api/auth/me").status_code == 401
    with engine.begin() as db:
        db.execute(text("UPDATE users SET demo=0 WHERE id=5"))
    try:
        res = c.post("/api/auth/login", json={"username": "admin", "password": os.environ["DEMO_PASSWORD"]})
        assert res.status_code == 200 and "Secure" in res.headers["set-cookie"]
    finally:
        with engine.begin() as db:
            db.execute(text("UPDATE users SET demo=1 WHERE id=5"))


@pytest.mark.parametrize("name,visible", [
    ("leader", {1: "LEADER", 2: "MEMBER"}), ("member", {1: "MEMBER"}),
    ("teacher", {1: "TEACHER", 2: "TEACHER", 3: "TEACHER"}),
    ("other", {4: "TEACHER"}), ("admin", {}), ("former", {}),
])
def test_scopes(api, name, visible):
    c = client(api, name)
    rows = c.get("/api/projects").json()
    assert {r["id"]: r["project_role"] for r in rows if r["id"] <= 4} == visible
    for pid in [1, 2, 3, 4, 999999]:
        for suffix in ("", "/members"):
            r = c.get(f"/api/projects/{pid}{suffix}")
            assert r.status_code == (200 if pid in visible else 404)
            assert "password" not in r.text
            if pid == 1 and pid in visible:
                members = r.json() if suffix else r.json()["members"]
                assert {m["id"] for m in members} == {1, 2}
            if pid not in visible:
                assert r.json()["code"] == "NOT_FOUND" and r.json()["request_id"] == r.headers["X-Request-ID"]


def test_project_permission_and_validation(api):
    for name, status in [("admin", 404), ("former", 404), ("member", 403), ("teacher", 403)]:
        assert submit(client(api, name), "blocked").status_code == status
    c = client(api, "leader")
    assert submit(c, "second-course", {**BODY, "course_id": 2}).status_code == 403
    assert c.post("/api/projects", json=BODY).status_code == 400
    for invalid in ({"title": " "}, {"title": "题"*161}, {"leader_id": 2}, {"course_id": True},
                    {"initial_requirement": "字"*12001}):
        assert submit(c, "invalid", {**BODY, **invalid}).status_code == 422
    assert submit(c, "limits", {**BODY, "title": "题"*160, "initial_requirement": "字"*12000}).status_code == 201


@pytest.mark.parametrize("path", ["/api/auth/login", "/api/projects"])
def test_json_errors(api, path):
    c = client(api, "leader")
    for content_type, body, status, code in (
        ("text/plain", "{}", 415, "UNSUPPORTED_MEDIA_TYPE"),
        ("application/json; charset=utf-8", "{", 400, "INVALID_JSON"),
        ("application/json", "{}", 422, "INVALID_INPUT"),
    ):
        response = c.post(path, content=body, headers={"Content-Type": content_type})
        assert response.status_code == status
        assert response.json()["code"] == code
        assert response.json()["request_id"] == response.headers["X-Request-ID"]


def test_two_sessions_same_command(api, engine):
    clients = [client(api, "leader"), client(api, "leader")]
    barrier = Barrier(2)
    key = uuid4().hex

    def send(c):
        barrier.wait(timeout=10)
        return submit(c, key)

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(send, clients)
    assert a.status_code == b.status_code == 201 and a.json() == b.json()
    pid = a.json()["id"]
    c = clients[0]
    detail = c.get(f"/api/projects/{pid}").json()
    assert detail["stage"] == "REQUIREMENT" and detail["title"] == "课程实验"
    assert detail["members"][0]["role"] == "LEADER" and detail["members"][0]["id"] == 1
    assert len(detail["activity"]) == 1
    assert submit(c, key, {**BODY, "title": "课程实验"}).json() == a.json()
    assert submit(c, key, {**BODY, "title": "其他"}).status_code == 409
    with engine.begin() as db:
        assert db.scalar(text("SELECT COUNT(*) FROM projects WHERE title='课程实验'")) == 1
        assert db.scalar(text("SELECT COUNT(*) FROM command_receipts WHERE project_id=:p"), {"p": pid}) == 1
        db.execute(text("UPDATE project_members SET active=0 WHERE project_id=:p"), {"p": pid})
    assert submit(c, key).status_code == 404
    assert c.get(f"/api/projects/{pid}").status_code == 404
    assert submit(client(api, "peer"), key).json()["id"] != pid


def test_revoked_permission(api, engine):
    c = client(api, "leader")
    result = submit(c, "permission")
    assert result.status_code == 201
    with engine.begin() as db:
        db.execute(text("UPDATE course_enrollments SET can_create=0 WHERE user_id=1 AND course_id=1"))
    try:
        assert submit(c, "permission").status_code == 403
    finally:
        with engine.begin() as db:
            db.execute(text("UPDATE course_enrollments SET can_create=1 WHERE user_id=1 AND course_id=1"))


def test_unique_leader(engine):
    with pytest.raises(IntegrityError), engine.begin() as db:
        db.execute(text("UPDATE project_members SET role='LEADER' WHERE project_id=1 AND user_id=2"))


def test_rollback(api, engine, monkeypatch):
    c = client(api, "leader")
    insert = projects.insert_project

    def fail(*args):
        insert(*args)
        raise RuntimeError("injected failure before receipt")

    body = {**BODY, "title": "验证事务回滚"}
    with monkeypatch.context() as patch:
        patch.setattr(projects, "insert_project", fail)
        assert submit(c, "rollback", body).status_code == 500
    with engine.connect() as db:
        assert db.scalar(text("SELECT COUNT(*) FROM projects WHERE title='验证事务回滚'")) == 0
        assert db.scalar(text("SELECT COUNT(*) FROM command_receipts WHERE request_key='rollback'")) == 0
    assert submit(c, "rollback", body).status_code == 201


@pytest.mark.parametrize("table,scope", [
    ("course_enrollments", "course_id=1"), ("project_members", "project_id=1")
])
def test_isolation_after_switch_and_revocation(api, engine, table, scope):
    c = client(api, "leader")
    old = c.cookies[auth.COOKIE]
    assert c.get("/api/projects/2").status_code == 200
    assert c.post("/api/auth/demo/member").status_code == 200
    assert c.get("/api/projects/2").status_code == 404
    another = client(api)
    another.cookies.set(auth.COOKIE, old)
    assert another.get("/api/auth/me").status_code == 401
    query = text(f"UPDATE {table} SET active=:active WHERE {scope} AND user_id=2")
    with engine.begin() as db:
        db.execute(query, {"active": False})
    try:
        assert bool(c.get("/api/courses").json()) == (table == "project_members")
        assert c.get("/api/projects").json() == []
        assert c.get("/api/projects/1/members").status_code == 404
        visible = client(api, "teacher").get("/api/projects/1/members").json()
        assert [m["id"] for m in visible] == [1]
    finally:
        with engine.begin() as db:
            db.execute(query, {"active": True})
