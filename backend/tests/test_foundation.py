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
    assert c.post("/api/projects/1/agent-runs", json={"action": "GENERATE_SRS"}).status_code == 404
    assert c.get("/api/projects/1/agent-runs/1").status_code == 404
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


# 步骤 1 的样例运行使用与立项相同的真实会话和隔离 MySQL。
RUN = {"action": "GENERATE_SRS"}


def run_command(c, pid, key, **kwargs):
    return c.post(f"/api/projects/{pid}/agent-runs", json={**RUN, **kwargs},
                  headers={"Idempotency-Key": key})


def sample_project(c, initial="学生预约设备"):
    res = submit(c, uuid4().hex, {**BODY, "title": "预约样例", "initial_requirement": initial})
    assert res.status_code == 201
    return res.json()["id"]


def test_sample_rounds_resume_and_finish(api):
    c = client(api, "leader")
    pid = sample_project(c)
    path = f"/api/projects/{pid}"
    assert c.get(path).json()["requirement_run_id"] is None
    started = run_command(c, pid, "start")
    assert started.status_code == 202
    first = started.json()
    assert first["mode"] == "SAMPLE" and first["status"] == "NEEDS_HUMAN"
    rid = first["run_id"]
    before = c.get(f"{path}/agent-runs/{rid}").json()
    assert "预约" in before["result"]["missing_questions"][0]
    answer = {"context_run_id": rid, "user_input": "  先提交者成功，其余提示已被预约  "}
    second = run_command(c, pid, "answer", **answer).json()
    assert second["status"] == "NEEDS_HUMAN"
    assert run_command(c, pid, "answer", context_run_id=rid,
                       user_input=answer["user_input"].strip()).json() == second
    assert run_command(c, pid, "answer", context_run_id=rid,
                       user_input="更改内容").json()["code"] == "IDEMPOTENCY_MISMATCH"
    assert run_command(c, pid, "old", **answer).status_code == 409
    assert run_command(c, pid, "another-start").status_code == 409
    assert c.post("/api/auth/logout").status_code == 204
    fresh = client(create_app(), "leader")
    current = fresh.get(path).json()["requirement_run_id"]
    assert current == second["run_id"]
    data = fresh.get(f"{path}/agent-runs/{current}").json()
    assert data["context_run_id"] == rid and data["input_revision"] == 2
    assert data["result"]["answers"][0]["answer"] == answer["user_input"].strip()
    assert fresh.get(f"{path}/agent-runs/{rid}").json() == before
    final = run_command(fresh, pid, "finish", context_run_id=current,
                        user_input="两人同时提交，只生成一条记录").json()
    assert final["status"] == "SUCCEEDED"
    end = fresh.get(f"{path}/agent-runs/{final['run_id']}").json()
    assert end["result"]["missing_questions"] == [] and len(end["result"]["answers"]) == 2
    assert run_command(fresh, pid, "extra", context_run_id=final["run_id"],
                       user_input="不能继续").status_code == 409
    assert run_command(fresh, pid, "start").json() == first
    detail = fresh.get(path).json()
    assert detail["stage"] == "REQUIREMENT" and detail["stage_version"] == 1
    assert detail["requirement_version"] is None
    assert [e["action"] for e in detail["activity"]] == [
        "REQUIREMENT_ANSWERED", "REQUIREMENT_ANSWERED", "REQUIREMENT_STARTED", "PROJECT_CREATED"]


def test_sample_scope_and_revoke(api, engine):
    c = client(api, "leader")
    pid = sample_project(c, "")
    path = f"/api/projects/{pid}"
    with engine.begin() as db:
        db.execute(text("INSERT INTO project_members(project_id,user_id,role) VALUES (:p,2,'MEMBER')"),
                   {"p": pid})
    rid = run_command(c, pid, "start").json()["run_id"]
    url = f"{path}/agent-runs/{rid}"
    assert "谁会" in c.get(url).json()["result"]["missing_questions"][0]
    for account, status in [("member", 403), ("teacher", 403), ("admin", 404), ("peer", 404)]:
        other = client(api, account)
        assert "requirement_run_id" not in other.get(path).json()
        assert other.get(url).status_code == status
        assert run_command(other, pid, "start").status_code == status
    another = sample_project(c)
    assert c.get(f"/api/projects/{another}/agent-runs/{rid}").status_code == 404
    assert run_command(c, another, "answer", context_run_id=rid, user_input="跨项目").status_code == 404
    assert run_command(c, another, "start").json()["run_id"] != rid
    with engine.begin() as db:
        db.execute(text("UPDATE project_members SET active=0 WHERE project_id=:p AND user_id=1"),
                   {"p": pid})
    assert run_command(c, pid, "start").status_code == 404
    assert c.get(url).status_code == 404


def test_sample_validation_and_stage(api, engine):
    c = client(api, "leader")
    pid = sample_project(c)
    path = f"/api/projects/{pid}/agent-runs"
    assert c.post(path, json=RUN).status_code == 400
    assert c.post(path, content="{}").status_code == 415
    assert c.post(path, json=RUN, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert run_command(c, pid, "early-plan", action="GENERATE_PLAN").status_code == 409
    for extra in ({"action": "UNKNOWN"}, {"user_input": "无上下文"}, {"context_run_id": 1},
                  {"user_input": "  ", "context_run_id": 1}, {"user_input": "a"*4001, "context_run_id": 1},
                  {"mode": "REAL"}, {"operator_id": 1}):
        assert run_command(c, pid, "test", **extra).status_code == 422
    with engine.begin() as db:
        db.execute(text("UPDATE projects SET stage='DESIGN_PLANNING' WHERE id=:p"), {"p": pid})
    assert run_command(c, pid, "test").json()["code"] == "STAGE_CONFLICT"


def test_sample_concurrent_answer(api, engine):
    clients = [client(api, "leader"), client(api, "leader")]
    pid = sample_project(clients[0])
    barrier = Barrier(2)

    def start(c):
        barrier.wait(timeout=10)
        return run_command(c, pid, "start")

    def answer(i):
        barrier.wait(timeout=10)
        return run_command(clients[i], pid, str(i), context_run_id=rid, user_input=f"方案{i}")

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(start, clients)
        assert a.status_code == b.status_code == 202 and a.json() == b.json()
        rid = a.json()["run_id"]
        assert sorted(r.status_code for r in pool.map(answer, [0, 1])) == [202, 409]
    with engine.connect() as db:
        assert db.scalar(text("SELECT COUNT(*) FROM agent_runs WHERE project_id=:p"), {"p": pid}) == 2
        assert db.scalar(text("SELECT COUNT(*) FROM collaboration_logs WHERE project_id=:p"),
                         {"p": pid}) == 3


def test_sample_rollback(api, engine, monkeypatch):
    from app import requirements
    c = client(api, "leader")
    pid = sample_project(c)
    submit_run = requirements.submit

    def fail_after_write(*args):
        submit_run(*args)
        raise RuntimeError("injected")

    with monkeypatch.context() as patch:
        patch.setattr(requirements, "submit", fail_after_write)
        assert run_command(c, pid, "retry").status_code == 500
    with engine.connect() as db:
        assert db.scalar(text("SELECT COUNT(*) FROM agent_runs WHERE project_id=:p"), {"p": pid}) == 0
        assert db.scalar(text("SELECT COUNT(*) FROM collaboration_logs WHERE project_id=:p"),
                         {"p": pid}) == 1
    assert run_command(c, pid, "retry").status_code == 202


def pending_srs(c):
    pid = sample_project(c)
    path = f"/api/projects/{pid}"
    run = run_command(c, pid, "start").json()
    assert c.get(path + "/gates").json() == []
    for i, answer in enumerate(["先提交者成功，其他人得到冲突提示", "仅生成一条预约"]):
        res = run_command(c, pid, f"answer{i}", context_run_id=run["run_id"], user_input=answer)
        assert res.status_code == 202
        run = res.json()
    gate, = c.get(path + "/gates").json()
    assert gate["run_id"] == run["run_id"] and gate["status"] == "PENDING_CONFIRM"
    assert [r["verdict"] for r in gate["review"]["rounds"]] == ["REVISE", "AGREE"]
    assert gate["review"]["rounds"][-1]["checked_ids"] == ["F1", "N1", "A1", "A2"]
    return pid, path, gate


def decision(c, path, gate, key="accept", **extra):
    return c.post(f"{path}/gates/{gate['gate_id']}/decision",
                  json={"draft_version": gate["draft_version"], "decision": "ACCEPT", **extra},
                  headers={"Idempotency-Key": key})


def edit_srs(c, path, gate, changes, key="edit"):
    return c.post(f"{path}/gates/{gate['gate_id']}/revisions",
                  json={"draft_version": gate["draft_version"], "changes": changes},
                  headers={"Idempotency-Key": key})


def test_srs_reject_revise_accept_and_download(api, engine):
    c = client(api, "leader")
    pid, path, gate = pending_srs(c)
    assert decision(c, path, gate, draft_version=9).status_code == 409
    assert decision(c, path, gate, decision="REJECT", feedback="  ").status_code == 422
    assert decision(c, path, gate, draft={"title": "替换正文"}).status_code == 422
    assert edit_srs(c, path, gate, {"X1": "伪造引用"}).status_code == 422
    reason = "需写出冲突方结果"
    reject = decision(c, path, gate, "reject", decision="REJECT", feedback=reason)
    assert reject.status_code == 200 and reject.json()["stage"] == "REQUIREMENT"
    assert c.get(path + "/gates").json() == c.get(path + "/documents").json() == []
    assert decision(c, path, gate).status_code == 409
    fresh = client(create_app(), "leader")
    old = fresh.get(f"{path}/agent-runs/{gate['run_id']}").json()["gate"]
    assert old["feedback"] == reason and old["status"] == "REJECTED"
    fix = "显示预约冲突，不签发新编号。"
    rev = run_command(fresh, pid, "regenerate", context_run_id=gate["run_id"], user_input=fix)
    assert rev.status_code == 202
    second, = fresh.get(path + "/gates").json()
    assert second["draft_version"] == 2 and second["review"]["feedback"] == reason
    assert second["draft"]["items"][-1]["text"] == fix
    change = {"A1": "恰好一人获得预约编号"}
    edit = edit_srs(fresh, path, second, change)
    assert edit.status_code == 202 and edit_srs(fresh, path, second, change).json() == edit.json()
    assert edit_srs(fresh, path, second, {"A1": "换内容"}).status_code == 409
    assert decision(fresh, path, second).status_code == 409
    assert fresh.get(f"{path}/agent-runs/{second['run_id']}").json()["gate"]["status"] == "SUPERSEDED"
    final, = client(create_app(), "leader").get(path + "/gates").json()
    assert final["draft_version"] == 3 and final["review"]["rounds"][0]["verdict"] == "AGREE"
    lock = decision(fresh, path, final)
    assert lock.status_code == 200 and lock.json()["stage_version"] == 2
    assert decision(c, path, final).json() == lock.json()
    assert decision(c, path, final, "second-key").status_code == 409
    assert decision(c, path, gate, "reject", decision="REJECT", feedback=reason).json() == reject.json()
    assert decision(c, path, gate, "accept").json()["code"] == "IDEMPOTENCY_MISMATCH"
    assert fresh.get(path + "/gates").json() == []
    data = fresh.get(path).json()
    assert data["stage"] == "DESIGN_PLANNING" and data["requirement_version"] == 1
    assert "GENERATE_SRS" not in data["actions"]
    doc_url = f"{path}/documents/{data['requirement_document_id']}"
    doc = fresh.get(doc_url).json()
    assert change["A1"] in doc["markdown"] and fix in doc["markdown"] and reason not in doc["markdown"]
    md = fresh.get(doc_url + "/download?format=md")
    assert md.text == doc["markdown"] and md.headers["content-type"].startswith("text/markdown")
    assert fresh.get(doc_url + "/download?format=docx").status_code == 422
    assert run_command(fresh, pid, "more").status_code == 409
    with engine.begin() as db:
        assert db.scalar(text("SELECT COUNT(*) FROM requirement_items WHERE project_id=:p"), {"p": pid}) == 4
        db.execute(text("UPDATE project_members SET active=0 WHERE project_id=:p"), {"p": pid})
    assert decision(fresh, path, final).status_code == 404
    assert fresh.get(doc_url + "/download").status_code == 404


def test_srs_role_and_project_isolation(api, engine):
    c = client(api, "leader")
    pid, path, gate = pending_srs(c)
    another = sample_project(c)
    with engine.begin() as db:
        db.execute(text("INSERT INTO project_members(project_id,user_id,role) VALUES (:p,2,'MEMBER')"),
                   {"p": pid})
    teacher, member = client(api, "teacher"), client(api, "member")
    brief, = teacher.get(path + "/gates").json()
    assert set(brief) == {"gate_id", "run_id", "gate_kind", "draft_version", "status"}
    assert member.get(path + "/gates").status_code == 403
    for actor in [teacher, member]:
        assert decision(actor, path, gate).status_code == 403
        assert edit_srs(actor, path, gate, {"A1": "越权"}).status_code == 403
    assert decision(c, f"/api/projects/{another}", gate).status_code == 404
    assert decision(c, path, gate).status_code == 200
    doc, = c.get(path + "/documents").json()
    url = f"/documents/{doc['id']}"
    assert teacher.get(path + url).status_code == member.get(path + url).status_code == 200
    assert c.get(f"/api/projects/{another}" + url).status_code == 404
    assert client(api, "peer").get(path + url).status_code == 404


def test_srs_two_concurrent_decisions(api, engine):
    clients = [client(api, "leader"), client(api, "leader")]
    pid, path, gate = pending_srs(clients[0])
    barrier = Barrier(2)

    def accept(i):
        barrier.wait(timeout=10)
        return decision(clients[i], path, gate, f"lock{i}").status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(accept, [0, 1])) == [200, 409]
    with engine.connect() as db:
        for table in ("requirement_versions", "documents"):
            assert db.scalar(text(f"SELECT COUNT(*) FROM {table} WHERE project_id=:p"), {"p": pid}) == 1
        assert db.scalar(text("SELECT COUNT(*) FROM collaboration_logs WHERE project_id=:p "
                              "AND action='SRS_ACCEPTED'"), {"p": pid}) == 1


def test_srs_freeze_rollback(api, monkeypatch):
    from app import gates
    c = client(api, "leader")
    _, path, gate = pending_srs(c)
    freeze = gates.freeze

    def fail_after_freeze(*args):
        freeze(*args)
        raise RuntimeError("injected")

    with monkeypatch.context() as patch:
        patch.setattr(gates, "freeze", fail_after_freeze)
        assert decision(c, path, gate).status_code == 500
    assert c.get(path + "/documents").json() == []
    assert c.get(path).json()["stage_version"] == 1
    assert c.get(path + "/gates").json() == [gate]
    assert decision(c, path, gate).status_code == 200


@pytest.mark.parametrize("field", ["draft", "review"])
def test_srs_never_accepts_unreviewed_content(api, engine, field):
    c = client(api, "leader")
    pid, path, gate = pending_srs(c)
    with engine.begin() as db:
        if field == "draft":
            db.execute(text("UPDATE workflow_gates SET draft=JSON_SET(draft,'$.items[0].text','未复核') "
                            "WHERE project_id=:p"), {"p": pid})
        else:
            db.execute(text("UPDATE workflow_gates SET review=JSON_REMOVE(review,'$.rounds[1]') "
                            "WHERE project_id=:p"), {"p": pid})
    r = decision(c, path, gate)
    assert r.status_code == 409 and r.json()["code"] == "INCOMPLETE_DRAFT"
    assert c.get(path + "/documents").json() == []
    assert c.get(path).json()["stage"] == "REQUIREMENT"
