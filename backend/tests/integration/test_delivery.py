"""正式交付端到端，使用临时 MySQL、RustFS 与离线 Git 对象。"""
import hashlib
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.local_storage import temporary_storage
from app.integrations.rustfs import EvidenceMismatch, StorageError
from app.main import create_app
from app.modules.delivery import assistance, reports, review
from app.modules.snapshots.bindings import Access
from local import docker
from tests.delivery_files import docx, pdf
from tests.git_fixture import tree
from tests.helpers import client, decision, pending_srs, run_command

NEW = {"If-None-Match": "*"}
POLICY = "/api/courses/1/policy"


class Fixture:
    repository = "sample/course"
    data = b"SELECT 1;\n"

    def __init__(self, path):
        self.head = tree(path, self.data)

    def refs(self):
        return "main", {"main": self.head}

    def fetch(self, cwd, branch, sha, deadline):
        assert tree(cwd, self.data) == sha

    def fetch_base(self, cwd, sha, deadline):
        assert tree(cwd) == sha


def post(c, url, body, key=None):
    return c.post(url, json=body, headers={"Idempotency-Key": key or uuid4().hex})


def upload(c, t, data, version=2, fmt="docx", key=None):
    return c.post(t+"/submissions", data={"task_version": str(version)},
                  files={"file": ("report."+fmt, data, reports.TYPES[fmt])},
                  headers={"Idempotency-Key": key or uuid4().hex})


def match(c, url):
    return {"If-Match": c.get(url).headers["etag"]}


@pytest.fixture(scope="module")
def storage():
    with temporary_storage(docker) as store:
        yield store


@pytest.fixture
def team(api, storage, tmp_path, engine, request):
    c = client(api, "leader")
    pid, p, gate = pending_srs(c)
    assert c.put(p+"/members/2", headers=NEW).status_code == 204

    def release_membership():
        # 测试库跨模块共享，避免新增项目干扰基础会话撤权测试。
        with engine.begin() as conn:
            conn.execute(text("""
                UPDATE project_members SET active=0 WHERE project_id=:p AND user_id=2
            """), {"p": pid})

    request.addfinalizer(release_membership)
    assert decision(c, p, gate).status_code == 200
    assert run_command(c, pid, "plan", action="GENERATE_PLAN").status_code == 202
    plan, = c.get(p+"/gates").json()
    draft = plan["draft"]
    draft["tasks"][0]["delivery"] = "sample.sql"
    for task in draft["tasks"][1:3]:
        task["assignee_id"] = None
    draft["tasks"][3].update(dependencies=[], assignee_id=2)
    assert run_command(c, pid, "edit", action="GENERATE_PLAN", context_run_id=plan["run_id"],
                       draft=draft).status_code == 202
    plan, = c.get(p+"/gates").json()
    assert decision(c, p, plan, "dispatch").status_code == 200
    remote = Fixture(tmp_path)
    app = create_app(access=Access(pid, 1, remote, storage))
    a, b, teacher, peer = [client(app, role) for role in ("leader", "member", "teacher", "peer")]
    target = {"platform": "GITHUB", "repository": remote.repository}
    grant = a.post(p+"/repository/authorizations", json=target).json()
    assert a.put(p+"/repository", json={**grant, **target}, headers=NEW).status_code == 204
    for who, tid in ((a, "T1"), (b, "T4")):
        assert post(who, p+f"/tasks/{tid}/start", {"task_version": 1}).status_code == 200
    return a, b, teacher, peer, p, remote


def test_assist_policy(team, engine, monkeypatch):
    a, b, teacher, _, p, _ = team
    pid = int(p.split("/")[-1])
    url = p+"/agent-runs"
    body = {"action": "ASSIST", "level": "FULL", "task_version": 2, "task_id": "T4"}

    def set_mode(mode):
        assert teacher.put(POLICY, json={"mode": mode}, headers=match(teacher, POLICY)).status_code == 204

    set_mode("OFF")
    assert post(b, url, body).status_code == 403
    set_mode("SCAFFOLD_ONLY")
    assert post(b, url, body).status_code == 403
    r = post(b, url, {**body, "level": "SCAFFOLD_ONLY"})
    run = url+"/"+str(r.json()["run_id"])
    assert "证据/" in b.get(run).json()["result"]["reference"]
    assert a.get(run).status_code == 404
    set_mode("FULL")
    assert post(a, url, body).status_code == 403
    r = post(b, url, body, "full").json()
    assert r == post(b, url, body, "full").json()
    run = url+"/"+str(r["run_id"])
    assert b.get(run).json()["level"] == "FULL"
    assert b.get(run).status_code == 200
    render = assistance.render
    monkeypatch.setattr(assistance, "render", lambda ctx: (set_mode("OFF"), render(ctx))[1])
    assert post(b, url, body).status_code == 403
    assert b.get(run).status_code == 403
    with engine.connect() as conn:
        assert conn.scalar(text("""
            SELECT COUNT(*) FROM team_events WHERE project_id=:p AND action='ASSIST_DELIVERED'
        """), {"p": pid}) == 2
        assert conn.scalar(text("""
            SELECT COUNT(*) FROM agent_runs WHERE project_id=:p AND action='ASSIST'
        """), {"p": pid}) == 2


def test_report(team, storage, monkeypatch):
    a, b, teacher, peer, p, _ = team
    t = p+"/tasks/T4"
    raw = docx("环境", "集成版本")
    assert upload(a, t, raw).status_code == 403
    assert upload(b, t, raw, fmt="pdf").status_code == 422
    assert upload(b, t, b"x"*(10*1024*1024+1)).status_code == 422
    with monkeypatch.context() as m:
        def fail(*args):
            raise StorageError
        m.setattr(storage, "write", fail)
        assert upload(b, t, raw).status_code == 503
    assert b.get(t+"/submissions").json()["rounds"] == []
    r = upload(b, t, raw, key="first")
    assert r.status_code == 201
    assert upload(b, t, raw, key="first").json() == r.json()
    assert upload(b, t, docx("环境"), key="first").status_code == 409
    sid = r.json()["submission_id"]
    path = f"{t}/submissions/{sid}"
    artifact = f"{p}/artifacts/{sid}"
    info = b.get(path).json()
    assert info["review_status"] == "FAIL" and "请求与响应" in info["reason"]
    assert info["sha256"] == hashlib.sha256(raw).hexdigest()
    assert teacher.get(artifact).content == raw and peer.get(artifact).status_code == 404
    assert "object_key" not in info and peer.get(path).status_code == 404
    assert b.get(t).json()["status"] == "REJECTED"
    body = {"review_round": 1, "decision": "PASS", "reason": "核查原件", "evidence_ids": [f"E{sid}"]}
    assert post(teacher, path+"/review-decisions", body).status_code == 409
    scan = pdf("")
    sid2 = upload(b, t, scan, 4, "pdf").json()["submission_id"]
    assert b.get(f"{p}/artifacts/{sid2}").content == scan
    new = f"{t}/submissions/{sid2}"
    assert b.get(new).json()["review_status"] == "INCONCLUSIVE"
    url = new+"/review-decisions"
    assert post(teacher, url, body).status_code == 422
    body.update(evidence_ids=[f"E{sid2}"])
    assert post(a, url, body).status_code == 403
    assert post(teacher, url, {**body, "decision": "RETRY"}).json()["review_round"] == 2
    assert post(teacher, url, body).status_code == 409
    body.update(review_round=2)
    with monkeypatch.context() as m:
        def corrupt(*args):
            raise EvidenceMismatch
        m.setattr(storage, "read", corrupt)
        assert post(teacher, url, body).status_code == 409
        assert b.get(artifact).status_code == 409
    for _ in range(2):
        assert post(teacher, url, body, "pass").json()["review_status"] == "PASS"
    assert b.get(t).json()["status"] == "DONE"
    assert len(b.get(t+"/submissions").json()["rounds"]) == 3
    reports = [d for d in b.get(p+"/documents").json() if d["kind"] == "REVIEW"]
    assert [d["version"] for d in reports] == [4, 3, 2, 1]
    assert [d["is_current"] for d in reports] == [True, False, False, False]
    assert reports[0]["issuer_id"] == 4 and reports[1]["issuer_id"] is None
    for d, verdict in zip(reports, ("PASS", "INCONCLUSIVE", "INCONCLUSIVE", "FAIL"), strict=True):
        link = p+"/documents/"+str(d["id"])
        assert verdict in b.get(link).json()["markdown"]
        assert teacher.get(link+"/download").text == b.get(link).json()["markdown"]
    stats = b.get(p+"/statistics").json()
    assert stats["on_time"] == stats["members"][1]["on_time"] == 1
    assert stats["members"][1]["active_events"] == 3
    assert a.get(p+"/statistics", params={"at": reports[0]["created_at"]}).json()["on_time"] == 1
    at = reports[1]["created_at"]
    assert a.get(p+"/statistics", params={"at": at}).json()["on_time"] == 0
    assert teacher.get(artifact).content == raw


def test_capture(team, tmp_path):
    a, b, teacher, _, p, remote = team
    t = p+"/tasks/T1"
    assert b.get(t+"/refs").status_code == 403
    refs = a.get(t+"/refs").json()
    body = {"task_version": 2, "expected_sha": refs["heads"]["main"], "branch": "main",
            "repo_binding_version": refs["repo_binding_version"]}

    def submit(key):
        r = post(a, t+"/submissions", body, key)
        assert r.status_code == 202
        return a.get(p+"/capture-jobs/"+str(r.json()["job_id"])).json()

    remote.data = b""
    remote.head = tree(tmp_path, remote.data)
    assert submit("moved")["status"] == "STALE"
    assert a.get(t).json()["status"] == "IN_PROGRESS"
    body.update(expected_sha=remote.head)
    first = submit("v1")
    assert first == submit("v1")
    assert first["status"] == "SUCCEEDED"
    sid = first["submission_id"]
    assert a.get(t).json()["status"] == "REJECTED"
    remote.data = b"SELECT 2;"
    remote.head = tree(tmp_path, remote.data)
    body.update(task_version=4, expected_sha=remote.head)
    sid2 = submit("v2")["submission_id"]
    assert a.get(p+"/repository").json()["jobs"] == []
    history = a.get(t+"/submissions").json()["rounds"]
    assert [r["submission_id"] for r in history] == [sid2, sid]
    assert all(r["comparison"]["modified"] == ["sample.sql"] for r in history)
    assert history[0]["comparison"]["base_sha"] == history[1]["sha"]
    assert history[0]["review_status"] == "INCONCLUSIVE"
    assert a.delete(p+"/repository", headers=match(a, p+"/repository")).status_code == 204
    assert teacher.get(f"{p}/artifacts/{sid}").status_code == 200
    retry = {"review_round": 1, "decision": "RETRY", "reason": "重新核查", "evidence_ids": [f"E{sid2}"]}
    assert post(teacher, f"{t}/submissions/{sid2}/review-decisions", retry).status_code == 200


def test_withdraw(team, engine, storage, monkeypatch):
    a, b, _, _, p, _ = team
    t = p+"/tasks/T4"
    evaluate = review.evaluate
    monkeypatch.setattr(review, "evaluate", lambda *args: None)
    sid = upload(b, t, docx("环境")).json()["submission_id"]
    body = {"assignee_id": 1, "reason": "负责人交接"}
    assert a.put(t+"/assignee", json=body, headers=match(a, t)).status_code == 409
    assert a.put(t+"/assignee", json={**body, "withdraw": True}, headers=match(a, t)).status_code == 204
    evaluate(engine, storage, int(p.split("/")[-1]), "T4", sid, 1)
    assert a.get(t).json()["status"] == "TODO"
    assert a.get(f"{t}/submissions/{sid}").json()["withdrawn"]
    member = next(m for m in a.get(p+"/members").json() if m["id"] == 2)
    assert a.delete(p+"/members/2", headers={"If-Match": member["resource_etag"]}).status_code == 204
    assert b.get(f"{p}/artifacts/{sid}").status_code == 404


def test_inflight_reassignment(team, monkeypatch):
    a, b, _, _, p, remote = team
    t = p+"/tasks/T1"
    body = {"task_version": 2, "expected_sha": remote.head, "repo_binding_version": 1, "branch": "main"}
    fetch = remote.fetch

    def reassign(*args):
        fetch(*args)
        assert post(a, t+"/submissions", body).json()["code"] == "CAPTURE_IN_PROGRESS"
        assert a.put(t+"/assignee", json={"assignee_id": 2, "reason": "调整职责"},
                     headers=match(a, t)).status_code == 204

    monkeypatch.setattr(remote, "fetch", reassign)
    jid = post(a, t+"/submissions", body).json()["job_id"]
    assert a.get(f"{p}/capture-jobs/{jid}").json()["status"] == "FAILED"
    assert b.get(t).json()["status"] == "TODO"
    assert b.get(t+"/submissions").json()["rounds"] == []


def test_soft_dependency_submission(team):
    a, _, _, _, p, _ = team
    t = p+"/tasks/T3"
    assert post(a, t+"/start", {"task_version": 1}).status_code == 200
    body = {"task_version": 2, "expected_sha": "a"*40, "repo_binding_version": 1, "branch": "main"}
    assert post(a, t+"/submissions", body).json()["code"] == "TASK_BLOCKED"
    assert a.get(t+"/submissions").json() == {"rounds": [], "job": None}


def test_recover_interrupted_round(team, engine, storage, monkeypatch):
    _, b, teacher, _, p, _ = team
    t = p+"/tasks/T4"
    with monkeypatch.context() as m:
        m.setattr(review, "evaluate", lambda *args: None)
        sid = upload(b, t, docx("环境", "集成版本", "请求与响应", "数据核验")).json()["submission_id"]
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE review_rounds SET created_at=UTC_TIMESTAMP()-INTERVAL 3 MINUTE WHERE submission_id=:s
        """), {"s": sid})
    review.recover(engine, storage)
    path = f"{t}/submissions/{sid}"
    row = teacher.get(path).json()
    assert row["review_status"] == "INCONCLUSIVE"
    checks = row["evidence"][0]["checks"]
    assert checks and all(c["observation"] == "UNKNOWN" for c in checks)
    assert {c["check_id"] for c in checks} == {c["check_id"] for c in b.get(t).json()["checks"]}
    body = {"review_round": 1, "decision": "FAIL", "reason": "缺少操作记录", "evidence_ids": [f"E{sid}"]}
    assert post(teacher, path+"/review-decisions", body).status_code == 200
    assert b.get(t).json()["status"] == "REJECTED"
    assert b.get(path).json()["reason"] == body["reason"]


def test_export_rebuild_and_revocation(team, storage, monkeypatch, engine):
    a, b, _, peer, p, _ = team
    pid = int(p.split("/")[-1])
    doc = a.get(p+"/documents").json()[0]
    url = p+"/documents/"+str(doc["id"])
    data = b.get(url).json()["markdown"].encode()
    assert peer.get(url+"/download").status_code == 404
    assert b.get(url+"/download").content == data
    key = f"projects/{pid}/exports/{doc['id']}/v{doc['version']}/template-1.md"
    assert storage.sdk.head_object(Bucket=storage.bucket, Key=key)["ContentLength"] == len(data)
    storage.sdk.delete_object(Bucket=storage.bucket, Key=key)
    assert b.get(url+"/download").content == data
    assert storage.sdk.head_object(Bucket=storage.bucket, Key=key)["ContentLength"] == len(data)
    with monkeypatch.context() as m:
        def fail(*args):
            raise StorageError
        m.setattr(storage, "markdown", fail)
        response = b.get(url+"/download")
        assert response.status_code == 503 and key not in response.text
        assert b.get(url).json()["markdown"].encode() == data
    export = storage.markdown

    def revoke(*args):
        raw = export(*args)
        with engine.begin() as db:
            db.execute(text("UPDATE project_members SET active=0 WHERE project_id=:p AND user_id=2"),
                       {"p": pid})
        return raw

    monkeypatch.setattr(storage, "markdown", revoke)
    assert b.get(url+"/download").status_code == 404
    assert b.get(url).status_code == 404


def test_transfer_statistics(team):
    a, b, teacher, _, p, _ = team
    task = p+"/tasks/T4"
    if teacher.get(POLICY).json()["mode"] != "FULL":
        assert teacher.put(POLICY, json={"mode": "FULL"}, headers=match(teacher, POLICY)).status_code == 204
    run = post(b, p+"/agent-runs", {"action": "ASSIST", "level": "FULL",
                                     "task_id": "T4", "task_version": 2})
    assert run.status_code == 202
    for _ in range(2):
        assert b.get(p+"/agent-runs/"+str(run.json()["run_id"])).status_code == 200
    before = a.get(p+"/statistics").json()
    for uid in (1, 2, 1):
        assert a.put(task+"/assignee", json={"assignee_id": uid, "reason": "交接测试"},
                     headers=match(a, task)).status_code == 204
    after = b.get(p+"/statistics").json()
    assert before == b.get(p+"/statistics", params={"at": before["at"]}).json()
    assert after["hours"] == before["hours"] and after["task_count"] == 4
    leader, member = after["members"]
    assert leader["accepted"] == before["members"][0]["accepted"] + 1
    assert leader["assisted"] == 0
    assert member["assisted"] == member["accepted"] == member["assist_rate"] == 1
    assert member["active_events"] == 1
