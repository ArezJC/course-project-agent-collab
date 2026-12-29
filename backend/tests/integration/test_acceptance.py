"""TC-14，以公开 API 完成派发、教师复核、整改和归档。"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.local_storage import temporary_storage
from app.integrations.rustfs import StorageError
from app.main import create_app
from app.modules.delivery.reports import TYPES
from app.modules.snapshots.bindings import Access
from local import docker
from tests.delivery_files import docx
from tests.git_fixture import tree
from tests.helpers import client, decision, pending_srs, run_command


class Offline:
    repository = "sample/course"
    name = "sample.sql"
    default = "main"

    def __init__(self, path):
        self.path = path

    def refs(self):
        return self.default, {"main": tree(self.path, name=self.name)}

    def fetch(self, cwd, branch, sha, deadline):
        assert tree(cwd, name=self.name) == sha


def post(c, url, body, key=None):
    return c.post(url, json=body, headers={"Idempotency-Key": key or uuid4().hex})


@pytest.fixture(scope="module")
def store():
    with temporary_storage(docker) as storage:
        yield storage


def prepare(api, store, remote=None):
    c = client(api, "leader")
    pid, p, gate = pending_srs(c)
    assert decision(c, p, gate).status_code == 200
    assert run_command(c, pid, "plan", action="GENERATE_PLAN").status_code == 202
    plan, = c.get(p+"/gates").json()
    draft = plan["draft"]
    draft["tasks"] = draft["tasks"][:2]
    for t in draft["tasks"]:
        t.update(assignee_id=1, type="REPORT", delivery="环境", hours=2, dependencies=[])
    if remote:
        draft["tasks"][0].update(type="SOURCE", delivery="sample.sql")
    assert run_command(c, pid, "edit", action="GENERATE_PLAN", context_run_id=plan["run_id"],
                       draft=draft).status_code == 202
    plan, = c.get(p+"/gates").json()
    assert decision(c, p, plan, "dispatch").status_code == 200
    app = create_app(access=Access(pid, 1, remote, store) if remote else None, storage=store)
    a, teacher, peer = [client(app, role) for role in ("leader", "teacher", "peer")]
    if remote:
        target = {"platform": "GITHUB", "repository": remote.repository}
        grant = a.post(p+"/repository/authorizations", json=target).json()
        assert a.put(p+"/repository", json={**grant, **target}, headers={"If-None-Match": "*"}).status_code == 204
    return a, teacher, peer, p


def deliver(a, teacher, p, tid, remote=None, version=2):
    t = p+"/tasks/"+tid
    if version == 2:
        assert post(a, t+"/start", {"task_version": 1}).status_code == 200
    if remote:
        job = post(a, t+"/submissions", {"task_version": version, "expected_sha": remote.refs()[1]["main"],
                                        "branch": "main", "repo_binding_version": 1}).json()
        sid = a.get(p+f"/capture-jobs/{job['job_id']}").json()["submission_id"]
    else:
        r = a.post(t+"/submissions", data={"task_version": str(version)},
                   files={"file": ("test.docx", docx("环境", "集成版本"), TYPES["docx"])},
                   headers={"Idempotency-Key": uuid4().hex})
        assert r.status_code == 201
        sid = r.json()["submission_id"]
    body = {"review_round": 1, "decision": "PASS", "reason": "复核通过", "evidence_ids": [f"E{sid}"]}
    assert post(teacher, f"{t}/submissions/{sid}/review-decisions", body).status_code == 200


def assessment(row):
    return {"stage_version": row["stage_version"], "decision": "ARCHIVE", "reason": "现场核验",
            "evaluations": [{"item_id": i["item_id"], "confirmed": True, "comment": "记录一致"}
                            for i in row["items"]]}


def test_report_rework(api, store):
    a, teacher, peer, p = prepare(api, store)
    url = p+"/acceptance-rounds"
    body = {"stage_version": a.get(p).json()["stage_version"]}
    deliver(a, teacher, p, "T1")
    assert post(a, url, body).status_code == 409
    deliver(a, teacher, p, "T2")
    assert post(teacher, url, body).status_code == 403
    assert post(a, url, {"stage_version": 1}).status_code == 409
    start = post(a, url, body, "first")
    assert start.status_code == 201
    assert post(a, url, body, "first").json() == start.json()
    first = url+"/"+str(start.json()["acceptance_round_id"])
    assert peer.get(first).status_code == 404
    row = teacher.get(first).json()
    assert row["integration"] is None and row["coverage"]["confirmed"] == 0
    verdict = assessment(row)
    verdict["evaluations"][0]["confirmed"] = False
    assert post(a, first+"/decision", verdict).status_code == 403
    assert post(teacher, first+"/decision", verdict).status_code == 409
    verdict.update(decision="RETURN_FOR_REWORK", rework=["T2"])
    rejected = post(teacher, first+"/decision", verdict).json()
    assert rejected["stage"] == "DEVELOPMENT"
    assert a.get(p+"/tasks/T1").json()["status"] == "DONE"
    assert a.get(p+"/tasks/T2").json()["status"] == "REJECTED"
    assert a.get(p+"/statistics").json()["on_time"] == 1
    deliver(a, teacher, p, "T2", version=5)
    result = post(a, url, {"stage_version": rejected["stage_version"]}).json()
    second = url+"/"+str(result["acceptance_round_id"])
    assert second != first and len(a.get(url).json()) == 2
    assert a.get(first).json()["tasks"] == row["tasks"]
    archive = assessment(teacher.get(second).json())
    saved = post(teacher, second+"/decision", archive, "final").json()
    assert saved["stage"] == "ARCHIVED"
    assert post(teacher, second+"/decision", archive, "final").json() == saved
    assert post(teacher, second+"/decision", archive).status_code == 409
    assert a.get(second).json()["coverage"]["gaps"] == []
    docs = [d for d in a.get(p+"/documents").json() if d["kind"] == "ACCEPTANCE"]
    assert [d["version"] for d in docs] == [2, 1]
    assert "ARCHIVE" in a.get(p+f"/documents/{saved['document_id']}/download").text


@pytest.mark.parametrize("missing", [True, False])
def test_integration(api, store, tmp_path, monkeypatch, missing):
    remote = Offline(tmp_path)
    a, teacher, peer, p = prepare(api, store, remote)
    deliver(a, teacher, p, "T1", remote)
    deliver(a, teacher, p, "T2")
    url = p+"/acceptance-rounds"
    version = a.get(p).json()["stage_version"]
    assert post(a, url, {"stage_version": version}).status_code == 409

    def capture():
        body = {"stage_version": version, "integration": {
            "binding_version": 1, "branch": "main", "sha": remote.refs()[1]["main"]}}
        r = post(a, url, body)
        assert r.status_code == 202
        return a.get(p+f"/capture-jobs/{r.json()['job_id']}").json()

    remote.default = "other"
    assert capture()["status"] == "STALE"
    remote.default = "main"

    def fail(*args):
        raise StorageError

    write = store.write

    def move_after_write(*args):
        result = write(*args)
        remote.default = "changed"
        return result

    with monkeypatch.context() as m:
        m.setattr(store, "write", move_after_write)
        assert capture()["status"] == "STALE"
    remote.default = "main"
    with monkeypatch.context() as m:
        m.setattr(store, "write", fail)
        assert capture()["status"] == "FAILED"
    assert a.get(url).json() == [] and a.get(p).json()["stage"] == "DEVELOPMENT"
    if missing:
        remote.name = "other.sql"
    job = capture()
    assert job["status"] == "SUCCEEDED"
    path = url+"/"+str(job["acceptance_round_id"])
    assert a.get(p+f"/snapshots/{job['job_id']}/download").status_code == 404
    assert peer.get(path+"/download").status_code == 404
    assert teacher.get(path+"/download").content.startswith(b"PK")
    assert all(item["job_id"] != job["job_id"] for item in a.get(p+"/repository").json()["jobs"])
    row = teacher.get(path).json()
    assert "object_key" not in str(row)
    verdict = assessment(row)
    assert post(teacher, path+"/decision", verdict).status_code == 409
    for item in verdict["evaluations"]:
        item["test"] = {"target": "预约", "version": job["sha"], "steps": "提交", "result": "成功"}
    if not missing:
        verdict["evaluations"][0]["test"]["version"] = "a"*40
        assert post(teacher, path+"/decision", verdict).json()["code"] == "TEST_EVIDENCE_REQUIRED"
        verdict["evaluations"][0]["test"]["version"] = job["sha"]
    with monkeypatch.context() as m:
        m.setattr(store, "read", fail)
        assert post(teacher, path+"/decision", verdict).status_code == (409 if missing else 503)
    assert post(teacher, path+"/decision", verdict).status_code == (409 if missing else 200)


def test_missing_snapshot(api, store, tmp_path, engine):
    remote = Offline(tmp_path)
    a, teacher, _, p = prepare(api, store, remote)
    deliver(a, teacher, p, "T1", remote)
    deliver(a, teacher, p, "T2")
    url = p+"/acceptance-rounds"
    data = {"stage_version": a.get(p).json()["stage_version"], "integration": {
        "binding_version": 1, "branch": "main", "sha": remote.refs()[1]["main"]}}
    job = post(a, url, data, "capture").json()
    assert post(a, url, data, "capture").json() == job
    rid = a.get(url).json()[0]["acceptance_round_id"]
    path = url+"/"+str(rid)
    row = teacher.get(path).json()
    verdict = assessment(row)
    for item in verdict["evaluations"]:
        item["test"] = {"target": "预约", "version": remote.refs()[1]["main"], "steps": "提交", "result": "成功"}
    with engine.connect() as conn:
        key = conn.scalar(text("SELECT object_key FROM acceptance_rounds WHERE id=:r"), {"r": rid})
    store.sdk.delete_object(Bucket=store.bucket, Key=key)
    assert teacher.get(path+"/download").status_code == 409
    assert post(teacher, path+"/decision", verdict).json()["code"] == "EVIDENCE_MISMATCH"
    assert teacher.get(path).json() == row
    assert a.get(p).json()["stage"] == "QA_ACCEPTANCE"


def test_sse(api):
    a = client(api, "leader")
    _, p, gate = pending_srs(a)
    path = p+f"/agent-runs/{gate['run_id']}/events"
    r = a.get(path)
    assert r.headers["content-type"].startswith("text/event-stream")
    assert "event: end" in r.text and "SUCCEEDED" in r.text and "result" not in r.text
    assert not a.get(path, headers={"Last-Event-ID": f"{gate['run_id']}-SUCCEEDED"}).content
    assert client(api, "peer").get(path).status_code == 404
