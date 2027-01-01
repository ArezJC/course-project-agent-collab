"""TC-14，以公开 API 完成派发、教师复核、整改和归档。"""
import json
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.db.local_storage import temporary_storage
from app.integrations.llm import provider
from app.integrations.rustfs import StorageError
from app.main import create_app
from app.modules.delivery import reports
from app.modules.delivery.reports import TYPES
from app.modules.snapshots.bindings import Access
from local import docker
from tests.delivery_files import docx
from tests.git_fixture import tree
from tests.helpers import TOPIC, claim, client, decision, pending_srs, run_command, write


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


def prepare(api, store, remote=None, origin=None, *, blocked=False):
    c = client(api, "leader")
    if origin:
        teacher = client(api, "teacher")
        if origin == "TOPIC":
            pid = claim(c, write(teacher, "/api/courses/1/topics", TOPIC).json()).json()["project_id"]
        else:
            path = "/api/courses/1/proposals"
            ref = write(c, path, TOPIC).json()
            pid = write(teacher, f"{path}/{ref['id']}/decision",
                        {"decision": "APPROVE", "version": 1}, ref).json()["project_id"]
        pid, p, gate = pending_srs(c, pid, ("C1", "C2"))
    else:
        pid, p, gate = pending_srs(c)
    assert decision(c, p, gate).status_code == 200
    assert run_command(c, pid, "plan", action="GENERATE_PLAN").status_code == 202
    plan, = c.get(p+"/gates").json()
    draft = plan["draft"]
    draft["tasks"] = draft["tasks"][:2]
    for t in draft["tasks"]:
        t.update(assignee_id=1, type="REPORT", delivery="环境", hours=2, dependencies=[])
    if blocked:
        draft["tasks"][1]["dependencies"] = [{"task_id": "T1", "kind": "HARD", "contract_ref": None}]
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
    assert run_command(a, int(p.split("/")[-1]), "weekly-word", action="WEEKLY_BRIEF").status_code == 202
    weekly, = [d for d in a.get(p+"/documents").json() if d["kind"] == "WEEKLY"]
    assert weekly["word_available"]
    raw = a.get(p+f"/documents/{weekly['id']}/download?format=docx")
    assert raw.status_code == 200 and "项目周报" in "".join(reports.docx(raw.content)[0])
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
    for d, label in zip(docs, ("ARCHIVE", "RETURN_FOR_REWORK"), strict=True):
        assert d["word_available"]
        raw = a.get(p+f"/documents/{d['id']}/download?format=docx")
        assert raw.status_code == 200 and label in "".join(reports.docx(raw.content)[0])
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


@pytest.mark.parametrize("origin", [None, "TOPIC", "PROPOSAL"])
def test_change_after_completion_requires_redelivery(api, store, origin):
    a, teacher, _, p = prepare(api, store, origin=origin)
    for tid in ("T1", "T2"):
        deliver(a, teacher, p, tid)
    info = a.get(p).json()
    url = p+"/requirement-changes"
    body = {"requirement_version": 1, "plan_version": info["planning"]["version"],
            "kind": "RULE", "item_id": "A1", "replacement": "同一时段仅有一位预约成功", "reason": "并发"}
    if origin:
        cancelled = post(a, url, body).json()["change_id"]
        assert post(a, url+f"/{cancelled}/decision", {"decision": "CANCEL", "impact": []}).status_code == 200
        assert a.get(p).json()["requirement_version"] == 1
    cid = post(a, url, body).json()["change_id"]
    vote = {"decision": "ACCEPT", "impact": ["T1", "T2"]}
    assert post(a, url+f"/{cid}/decision", vote).status_code == 200
    if origin:
        changed = a.get(p).json()
        assert changed["requirement_version"] == 2 and changed["origin"] == info["origin"]
        criteria = {i["id"]: i["text"] for i in changed["origin"]["criteria"]}
        for task in changed["planning"]["published"]["tasks"]:
            checks = {c["item_id"]: c["text"] for c in task["checks"]}
            assert all(value in checks[key] for key, value in criteria.items())
    rounds = p+"/acceptance-rounds"
    start = {"stage_version": a.get(p).json()["stage_version"]}
    assert post(a, rounds, start).status_code == 409
    for tid in vote["impact"]:
        assert a.get(p+"/tasks/"+tid).json()["status"] == "REJECTED"
        deliver(a, teacher, p, tid, version=5)
    rid = post(a, rounds, start).json()["acceptance_round_id"]
    path = rounds+f"/{rid}"
    row = teacher.get(path).json()
    assert row["requirement_version"] == 2 and row["plan_version"] == body["plan_version"]+1
    assert post(teacher, path+"/decision", assessment(row)).json()["stage"] == "ARCHIVED"


@pytest.mark.parametrize("origin", ["TOPIC", "PROPOSAL"])
def test_course_evidence(api, store, origin):
    a, teacher, _, p = prepare(api, store, origin=origin)
    info = a.get(p).json()
    path = p+"/requirement-changes"
    body = {"requirement_version": 1, "plan_version": info["planning"]["version"],
            "kind": "RULE", "item_id": "C1", "replacement": "不限制人数", "reason": "测试"}
    assert post(a, path, body).status_code == 422
    for tid in ("T1", "T2"):
        deliver(a, teacher, p, tid)
    url = p+"/acceptance-rounds"
    result = post(a, url, {"stage_version": info["stage_version"]}).json()
    qa = url+"/"+str(result["acceptance_round_id"])
    row = teacher.get(qa).json()
    assert row["origin"] == info["origin"] and row["origin"]["kind"] == origin
    items = {i["item_id"]: i for i in row["items"]}
    for item in row["origin"]["criteria"]:
        mapped = items[item["id"]]
        assert mapped["text"] == item["text"] and len(mapped["checks"]) == 2
    incomplete = assessment(row)
    incomplete["evaluations"].pop()
    assert post(teacher, qa+"/decision", incomplete).status_code == 409
    assert post(teacher, qa+"/decision", assessment(row)).json()["stage"] == "ARCHIVED"


@pytest.mark.parametrize("scenario", ["blocked", "denied", "stale", "missing", "report", "decided", "unavailable"])
def test_supervision(api, store, tmp_path, monkeypatch, scenario):
    """注入模型响应。真实规则、鉴权、存储、后台运行与计量均经 API。"""
    remote = Offline(tmp_path) if scenario == "missing" else None
    assessing = scenario in ("missing", "report", "decided", "unavailable")
    a, teacher, _, p = prepare(api, store, remote, blocked=not assessing)
    pid = int(p.split("/")[-1])
    action = "ASSESS_ACCEPTANCE" if assessing else "EXPLAIN_RISKS"
    body = {"action": action, "stage_version": a.get(p).json()["stage_version"], "model": "deepseek-flash"}
    if assessing:
        deliver(a, teacher, p, "T1", remote)
        deliver(a, teacher, p, "T2")
        start = {"stage_version": body["stage_version"]}
        if remote:
            remote.name = "other.sql"
            start["integration"] = {"binding_version": 1, "branch": "main", "sha": remote.refs()[1]["main"]}
        assert post(a, p+"/acceptance-rounds", start).is_success
        row, = teacher.get(p+"/acceptance-rounds").json()
        body.update(stage_version=row["stage_version"], acceptance_round_id=row["acceptance_round_id"])
    url = p+"/agent-runs"
    assert post(teacher, url, body).json()["code"] == "MODEL_SCOPE"
    cfg = provider.Provider("https://example.invalid", body["model"], "CN", (pid,),
                            (100000, 100000), "", supervision_enabled=True)
    monkeypatch.setattr(provider.Provider, "load", lambda: cfg)
    monkeypatch.setattr(provider.Provider, "allows", lambda self, project: project.id == pid)
    app = create_app(storage=store)
    user, leader = client(app, "teacher"), client(app, "leader")
    calls = []

    def send(settings, payload, timeout):
        msg = json.loads(payload)["messages"]
        data = json.loads(msg[1]["content"])
        calls.append(data)
        assert not any(k in str(data) for k in ("assignee_id", "object_key", "sample.sql", "SELECT 1"))
        if scenario == "denied":
            return provider.Reply(usage=(52, 12), error="PROVIDER_DENIED")
        if scenario == "stale":
            deliver(a, teacher, p, "T1")
        if scenario == "decided":
            detail = p+"/acceptance-rounds/"+str(row["acceptance_round_id"])
            assert post(teacher, detail+"/decision", assessment(teacher.get(detail).json())).is_success
        if assessing:
            output = {"findings": [{"task_id": c["task_id"], "item_id": c["item_id"],
                                    "difference": c["difference"], "note": "请核验"}
                                   for c in data["comparisons"]]}
        elif "period" in data:
            output = {"summary": "本周进度", "next_steps": "协调"}
        else:
            key = "consultations" if "explanation" in data["risks"][0] else "explanations"
            output = {key: [{"risk_id": r["risk_id"], "advice": "核对前置"} for r in data["risks"]]}
        return provider.Reply(json.dumps(output), (52, 12))

    monkeypatch.setattr(provider, "send", send)
    if assessing:
        assert post(leader, url, body).status_code == 403
    if scenario == "unavailable":
        def fail(*args):
            raise StorageError

        monkeypatch.setattr(store, "read", fail)
        assert post(user, url, body).status_code == 503
        assert not calls
        return
    first = post(user, url, body, "primary")
    assert first.status_code == 202
    rid = first.json()["run_id"]
    assert post(user, url, body, "primary").json() == first.json()
    run = user.get(f"{url}/{rid}").json()
    assert run["mode"] == "REAL" and run["attempts"][0]["state"] == "SETTLED"
    if scenario == "decided":
        assert run["status"] == "FAILED" and run["error_code"] == "CONTEXT_CHANGED"
        detail = p+"/acceptance-rounds/"+str(row["acceptance_round_id"])
        assert user.get(detail).json()["decision"] == "ARCHIVE"
        assert "quality_review" not in user.get(detail).json()
        return
    if scenario in ("denied", "stale"):
        assert run["status"] == "FAILED"
        assert run["error_code"] == ("PROVIDER_DENIED" if scenario == "denied" else "CONTEXT_CHANGED")
        assert len(calls) == 1
        scan = user.get(p+"/risks").json()
        assert scan["risks"] and "supervision" not in scan
        return
    assert run["status"] == "SUCCEEDED", run["error_code"]
    assert post(user, url, body).json()["run_id"] == rid
    if assessing:
        detail = p+"/acceptance-rounds/"+str(row["acceptance_round_id"])
        assert leader.get(f"{url}/{rid}").status_code == 403
        assert "quality_review" not in leader.get(detail).json()
        data = user.get(detail).json()
        assert not data["decision"] and len(calls) == 1
        findings = data["quality_review"]["findings"]
        assert findings[0]["difference"] == ("MISSING" if remote else "REPORT")
        assert all(f["evidence_ids"] for f in findings)
        return
    assert len(calls) == 2 and calls[1]["risks"][0]["explanation"] == "核对前置"
    assert leader.get(p+"/risks").json()["supervision"]["run_id"] == rid
    assert post(user, p+"/inspections", {}).json()["changes"] == 0
    assert post(leader, url, body).json()["run_id"] == rid
    assert len(calls) == 2
    body["action"] = "WEEKLY_BRIEF"
    brief = post(leader, url, body).json()["run_id"]
    assert user.get(f"{url}/{brief}").json()["document_id"]
    assert post(user, url, body).json()["run_id"] == brief
    sample = post(user, url, {"action": "WEEKLY_BRIEF"}).json()
    assert sample["run_id"] == brief and sample["mode"] == "REAL"
    assert len(calls) == 3
    deliver(a, teacher, p, "T1")
    assert "supervision" not in user.get(p+"/risks").json()
    body["action"] = "EXPLAIN_RISKS"
    assert post(leader, url, body).json()["code"] == "NO_RISKS"
    assert user.get(p+"/risks").json()["risks"] == []
    assert len(calls) == 3


def test_change_scope_and_retire_task(api, store):
    """开发期增删、撤销、旧编号隔离及证据复用。"""
    a, teacher, _, p = prepare(api, store)
    path = p + "/requirement-changes"
    assert teacher.get(path + "?editing=true").status_code == 403

    def edit():
        data = a.get(path + "?editing=true").json()
        del data["team"], data["next_ids"]
        return dict(data, kind="STRUCTURE", reason="增加核验")

    def commit(body, expected):
        response = post(a, path, body)
        assert response.status_code == 201, response.text
        preview = a.get(path).json()
        assert preview["impact"] == expected
        vote = {"decision": "ACCEPT", "impact": expected}
        target = path + f"/{preview['change_id']}/decision"
        assert post(a, target, dict(vote, impact=[])).status_code == 409
        key = uuid4().hex
        assert post(a, target, vote, key).status_code == post(a, target, vote, key).status_code == 200
        return preview

    deliver(a, teacher, p, "T1")
    deliver(a, teacher, p, "T2")
    body = edit()
    item = {"id": "A3", "kind": "ACCEPTANCE", "related_ids": ["F1"], "text": "查询预约"}
    body["items"].append(item)
    assert post(a, path, body).status_code == 409
    task = dict(body["plan"]["tasks"][0], id="T3", title="核验查询", checks=[
        {"id": "T3-C1", "item_id": "A3", "text": "查询预约", "contribution": "核对环境"}])
    body["plan"]["tasks"].append(task)
    task["dependencies"] = [{"task_id": "T3", "kind": "HARD", "contract_ref": None}]
    assert post(a, path, body).status_code == 422
    task["dependencies"][0]["task_id"] = "T2"
    cid = post(a, path, body).json()["change_id"]
    assert post(a, path + f"/{cid}/decision", {"decision": "CANCEL", "impact": []}).is_success
    assert len(a.get(p + "/tasks").json()) == 2
    preview = commit(body, ["T3"])
    assert preview["diff"]["added"] == ["T3"] and preview["reuse"] == ["T1", "T2"]
    assert preview["forecast"]["after"]["hours"] == 2
    deliver(a, teacher, p, "T3")
    remove = edit()
    remove["items"].pop()
    remove["plan"]["tasks"].pop()
    assert commit(remove, ["T3"])["diff"]["removed"] == ["T3"]
    assert len(a.get(p + "/tasks").json()) == 2
    assert a.get(p + "/tasks/T3").status_code == 404
    assert a.get(p + "/tasks/T3/submissions").status_code == 200
    assert post(a, p + "/tasks/T3/start", {"task_version": 1}).status_code == 404
    again = edit()
    again["items"].append(item)
    again["plan"]["tasks"].append(task)
    assert post(a, path, again).status_code == 409
    url = p + "/acceptance-rounds"
    result = post(a, url, {"stage_version": a.get(p).json()["stage_version"]})
    assert result.is_success, result.text
    qa = url + "/" + str(result.json()["acceptance_round_id"])
    row = teacher.get(qa).json()
    assert row["requirement_version"] == 3
    assert post(teacher, qa + "/decision", assessment(row)).json()["stage"] == "ARCHIVED"
