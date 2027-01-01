"""TC-41～47。只在隔离库内用标准模式的虚构账号和本机演示会话。"""
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.common.clock import now
from app.main import create_app
from app.modules.admin import records
from app.modules.admin.credentials import initialize
from app.modules.documents import router as documents
from app.modules.gates import router as gates
from app.modules.runs import router as runs
from tests.helpers import client, decision, legacy_project, pending_srs, write

ROOT = "/api/admin/"
USERS = ROOT+"users"


def login(api, username, password):
    c = client(api)
    result = c.post("/api/auth/login", json={"username": username, "password": password})
    assert result.status_code == 200
    c.headers["X-CSRF-Token"] = result.json()["csrf_token"]
    return c


@pytest.fixture(scope="module")
def secret(engine):
    key = secrets.token_urlsafe(24)
    initialize(engine, "manager", key, bootstrap="平台管理员")
    with pytest.raises(ValueError):
        initialize(engine, "second", key, bootstrap="另一管理员")
    # 模拟部署方预置第二位管理员，避免并发测试仅靠同一账号行锁串行。
    with engine.begin() as conn:
        conn.execute(text("""
            INSERT INTO users(username,display_name,password_hash,role)
            SELECT 'manager2','另一管理员',password_hash,'ADMIN' FROM users WHERE username='manager'
        """))
    return key


@pytest.fixture
def standard(monkeypatch, secret):
    monkeypatch.setenv("APP_MODE", "standard")
    monkeypatch.setenv("APP_ORIGIN", "https://example.org")
    return create_app()


def create(c, path, **data):
    response = write(c, path, data)
    assert response.status_code == 201
    assert response.headers["etag"] == response.json()["resource_etag"]
    return response.json()


def patch(c, path, ref, **data):
    return c.patch(path, json=data, headers={"If-Match": ref["resource_etag"]})


def put(c, path, ref, **data):
    return c.put(path+"/access", json={"reason": "调整授课职责", **data},
                 headers={"If-Match": ref["resource_etag"]})


def orgs(c):
    args = {"name": "工程", "code": uuid4().hex}
    college = create(c, ROOT+"colleges", **args)
    major = create(c, ROOT+"majors", college_id=college["id"], **args)
    group = create(c, ROOT+"classes", major_id=major["id"], **args)
    return college, major, group


def test_accounts_and_permissions(standard, secret, engine):
    c = login(standard, "manager", secret)
    college, _, group = orgs(c)
    teacher = {"role": "TEACHER", "college_id": college["id"]}
    student = {"role": "STUDENT", "class_id": group["id"]}
    data = {"username": "faculty", "display_name": "虚构教师", **teacher}
    key = uuid4().hex
    first = write(c, USERS, data, key=key)
    assert first.status_code == 201 and write(c, USERS, data, key=key).json() == first.json()
    assert write(c, USERS, {**data, "username": "another"}, key=key).status_code == 409
    assert write(c, USERS, data).json()["code"] == "DUPLICATE"
    ref = first.json()
    uid = ref["id"]
    path = USERS+f"/{uid}"
    assert not ref["active"] and not ref["credential_ready"] and not ref["can_create_course"]
    assert "password" not in first.text and "hash" not in first.text
    assert patch(c, path, ref, active=True).json()["code"] == "CREDENTIAL_REQUIRED"
    initialize(engine, "faculty", secret)
    with pytest.raises(ValueError):
        initialize(engine, "faculty", secret)
    assert patch(c, path, ref, active=True).status_code == 412
    ref = patch(c, path, c.get(path).json(), active=True, display_name="新姓名").json()
    assert c.get(path+"/access").headers["etag"] == ref["resource_etag"]
    course = {"name": "实验", "term": "春"}
    a, b = [login(standard, "faculty", secret) for _ in range(2)]
    assert a.get("/api/auth/me").json()["user"]["can_create_course"] is False
    assert write(a, "/api/courses", course).status_code == 403
    assert put(c, path, ref, role="ADMIN", can_create_course=True).status_code == 422
    assert put(c, path, ref, **student, can_create_course=True).status_code == 422
    assert patch(c, path, ref, leader=True).status_code == 422
    ref = put(c, path, ref, **teacher, can_create_course=True).json()
    assert all(x.get("/api/auth/me").status_code == 401 for x in (a, b))
    a = login(standard, "faculty", secret)
    assert a.get("/api/auth/me").json()["user"]["can_create_course"] is True
    cid = write(a, "/api/courses", course).json()["id"]
    ref = put(c, path, ref, **teacher, can_create_course=False).json()
    a = login(standard, "faculty", secret)
    assert a.get("/api/auth/me").json()["user"]["can_create_course"] is False
    assert write(a, "/api/courses", course).status_code == 403
    assert a.get(f"/api/courses/{cid}/policy").status_code == 200
    b = login(standard, "faculty", secret)
    ref = patch(c, path, ref, active=False).json()
    assert put(c, path, ref, **student, can_create_course=False).json()["code"] == "ROLE_IN_USE"
    assert patch(c, path, ref, active=True).status_code == 200
    for old in (a, b):
        assert old.get("/api/auth/me").status_code == 401
        assert old.get(f"/api/courses/{cid}/policy").status_code == 401
    assert login(standard, "faculty", secret).get(f"/api/courses/{cid}/policy").status_code == 200
    assert c.get(USERS+"?role=TEACHER&username=faculty&active=true").json()["items"][0]["id"] == uid
    assert c.get(USERS+"/5").status_code == 404
    me = c.get("/api/auth/me").json()["user"]["id"]
    assert c.get(USERS+f"/{me}").status_code == 404
    pupil = create(c, USERS, username="pupil", display_name="学生", **student)
    path = USERS+f'/{pupil["id"]}'
    changed = put(c, path, pupil, **teacher, can_create_course=False).json()
    assert changed["class_id"] is None and changed["college_id"] == college["id"]
    assert put(c, path, changed, **student, can_create_course=False).json()["college_id"] is None
    assert patch(c, ROOT+"classes/"+str(group["id"]), group, active=False).json()["code"] == "ORG_IN_USE"
    page = c.get(USERS+"?limit=1").json()
    assert c.get(USERS+"?cursor="+str(page["next_cursor"])).json()["items"][0]["id"] > page["next_cursor"]


def test_org_race(standard, secret):
    c = login(standard, "manager", secret)
    college, major, group = orgs(c)
    colleges, majors, classes = [ROOT+k for k in ("colleges", "majors", "classes")]
    assert write(c, colleges, {"name": "另一学院", "code": college["code"]}).status_code == 409
    assert write(c, majors, {"name": "错误层级", "code": "X", "major_id": major["id"]}).status_code == 422
    path = colleges+"/"+str(college["id"])
    assert patch(c, path, college, active=False).json()["code"] == "ORG_IN_USE"
    assert patch(c, path, college, name="学院改名").json()["name"] == "学院改名"
    path = classes+"/"+str(group["id"])
    assert patch(c, path, group, active=False).status_code == 200
    path = majors+"/"+str(major["id"])
    other = login(standard, "manager2", secret)
    data = {"major_id": major["id"], "code": "NEW", "name": "班级"}
    with ThreadPoolExecutor(2) as pool:
        off = pool.submit(patch, c, path, major, active=False)
        add = pool.submit(write, other, classes, data)
    assert (off.result().status_code, add.result().status_code) in ((200, 409), (409, 201))
    if off.result().status_code == 200:
        assert write(c, classes, data).json()["code"] == "ORG_INACTIVE"


def test_publish_and_restore(standard, secret):
    admin = login(standard, "manager", secret)
    other = login(standard, "manager2", secret)
    path = ROOT+"agents/quality_reviewer"
    assert len(admin.get(ROOT+"agents").json()["items"]) == 5
    initial = admin.get(path).json()
    data = settings(initial)
    url = path+"/versions"
    assert write(admin, url, data).status_code == 428
    for field, value in (("timeout_ms", 40001), ("max_input_tokens", 0), ("tools", []),
                         ("model_id", "other"), ("instruction_version", "custom"), ("secret", "test")):
        assert write(admin, url, {**data, field: value}, initial).status_code == 422
    assert admin.get(path).json() == initial
    publish = {**data, "max_output_tokens": 400}
    keys = [uuid4().hex, uuid4().hex]
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(write, actor, url, publish, initial, key)
                for actor, key in zip((admin, other), keys, strict=True)]
        results = [job.result() for job in jobs]
    assert sorted(r.status_code for r in results) == [201, 412]
    index = next(i for i, r in enumerate(results) if r.status_code == 201)
    admin = (admin, other)[index]
    change = results[index].json()
    assert change["version"] == initial["version"]+1
    restored = write(admin, url, data, change).json()
    assert restored["version"] == initial["version"]+2 and settings(restored) == data
    assert write(admin, url, publish, initial, keys[index]).json() == change
    assert write(admin, url, data, initial, keys[index]).status_code == 409
    assert write(admin, url, publish, change, keys[index]).status_code == 409
    page = admin.get(url+"?limit=2").json()
    assert page["next_cursor"] == change["version"]
    assert admin.get(url+"?cursor="+str(page["next_cursor"])).json()["items"][0]["version"] == initial["version"]
    assert admin.post("/api/auth/logout").status_code == 204
    assert write(admin, url, publish, initial, keys[index]).status_code == 401


def settings(row):
    return {"reason": "核对发布", **{k: row[k] for k in (
        "instruction_version", "model_id", "max_input_tokens", "max_output_tokens", "timeout_ms")}}


def test_audit_fault_and_replay(api, monkeypatch):
    c = client(api, "admin")
    path = ROOT+"colleges"
    key = uuid4().hex
    data = {"code": key, "name": "非日志正文"}
    original = records.audit

    def fail_success(*args):
        if args[6] == "SUCCESS":
            raise RuntimeError("故障原文不可见")
        original(*args)

    monkeypatch.setattr(records, "audit", fail_success)
    res = write(c, path, data, key=key)
    assert res.status_code == 500
    assert c.get(path+"?name="+data["name"]).json()["items"] == []
    for route in ("audit-events", "logs"):
        found = c.get(ROOT+route, params={"request_id": res.headers["x-request-id"]})
        assert len(found.json()["items"]) == 1
        assert "原文" not in found.text and data["name"] not in found.text
        assert c.delete(ROOT+route).status_code == 405
    monkeypatch.setattr(records, "audit", original)
    response = write(c, path, data, key=key)
    assert response.status_code == 201
    ref = response.json()
    result = patch(c, path+"/"+str(ref["id"]), ref, name="已修改")
    event, = c.get(ROOT+"audit-events", params={"request_id": result.headers["x-request-id"],
                    "actor_id": 5, "action": "UPDATE_COLLEGES", "result": "SUCCESS"}).json()["items"]
    assert (event["before_version"], event["after_version"]) == (1, 2)
    assert event["target_id"] == str(ref["id"])
    denied = write(c, path, data)
    event, = c.get(ROOT+"audit-events", params={"request_id": denied.headers["x-request-id"]}).json()["items"]
    assert event["reason_code"] == "DUPLICATE" and event["result"] == "DENIED"


def test_isolation(api):
    unauthorized = [client(api), client(api, "teacher"), client(api, "member")]
    checked = 0
    for route in api.routes:
        if not route.path.startswith(ROOT):
            continue
        url = route.path.replace("{role_code}", "req_analyst").replace("{id}", "1")
        for method in route.methods:
            checked += 1
            for actor, status in zip(unauthorized, (401, 403, 403), strict=True):
                assert actor.request(method, url).status_code == status
    assert checked == 26
    c = client(api, "admin")
    assert c.get("/api/projects/1").status_code == 404
    assert c.get("/api/courses/1/policy").status_code == 403
    assert c.get(USERS+"/1").status_code == 404
    assert c.get(ROOT+"logs?from=2025-01-01").status_code == 422
    assert c.post(ROOT+"majors", content="{}").status_code == 415
    c.headers.pop("X-CSRF-Token")
    assert write(c, ROOT+"colleges", {"name": "学院", "code": "X"}).status_code == 403


def test_monitor(api, monkeypatch):
    c = client(api, "admin")
    path = ROOT+"health"
    assert c.get(path).json()["worker"] == "UNKNOWN"
    monkeypatch.setattr(api.state, "heartbeat", now()-timedelta(seconds=60))
    assert c.get(path).json()["service"] == "STALE"
    monkeypatch.setattr(api.state, "heartbeat", now())
    assert c.get(path).json()["service"] == "HEALTHY"
    assert c.get(ROOT+"usage?model_id=unknown").json()["roles"] == []
    assert c.get(path+"?from=2025-02-02T12:00Z&to=2025-02-01T12:00Z").status_code == 422


def test_disabled_account_loses_documents_and_stream(standard, secret, engine):
    """只在测试应用挂载本地样例路由。正式服务的路由边界另由契约测试固定。"""
    standard.include_router(documents.create_router(engine, None))
    standard.include_router(runs.create_router(engine, None))
    standard.include_router(gates.create_router(engine))
    admin = login(standard, "manager", secret)
    college, _, group = orgs(admin)
    person = create(admin, USERS, username="test_owner", display_name="学生甲",
                    role="STUDENT", class_id=group["id"])
    uid = person["id"]
    account = USERS+f"/{uid}"
    initialize(engine, "test_owner", secret)
    enabled = patch(admin, account, admin.get(account).json(), active=True).json()
    teacher = create(admin, USERS, username="test_teacher", display_name="教师甲",
                     role="TEACHER", college_id=college["id"])
    with engine.begin() as conn:
        cid = conn.execute(text("""
            INSERT INTO courses(name,term,teacher_id) VALUES ('独立测试','春',:t)
        """), {"t": teacher["id"]}).lastrowid
        conn.execute(text("""
            INSERT INTO course_enrollments(course_id,user_id,can_create) VALUES (:c,:u,1)
        """), {"c": cid, "u": uid})
    owner = login(standard, "test_owner", secret)
    pid = legacy_project(owner, {"course_id": cid, "title": "预约", "initial_requirement": "学生预约设备"})
    _, path, gate = pending_srs(owner, pid)
    assert decision(owner, path, gate).status_code == 200
    doc, = owner.get(path+"/documents").json()
    download = path+f"/documents/{doc['id']}/download"
    stream = path+f"/agent-runs/{gate['run_id']}/events"
    assert owner.get(download).status_code == owner.get(stream).status_code == 200
    disabled = patch(admin, account, enabled, active=False).json()
    assert put(admin, account, disabled, role="TEACHER", can_create_course=False,
               college_id=college["id"]).json()["code"] == "ROLE_IN_USE"
    assert owner.get(download).status_code == owner.get(stream).status_code == 401
    assert patch(admin, account, disabled, active=True).status_code == 200
    assert owner.get(download).status_code == owner.get(stream).status_code == 401
    fresh = login(standard, "test_owner", secret)
    assert fresh.get(download).status_code == 200
    assert fresh.get(path+"/documents").json()[0]["issuer_id"] == doc["issuer_id"] == uid
