"""TC-12.A 以真实事务和不同会话核对版本、审批和课程边界。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from sqlalchemy import text

from app.common import commands
from app.modules.courses import topics
from tests.helpers import TOPIC, claim, client, decision, edit_srs, pending_srs, run_command, write

TOPICS = "/api/courses/1/topics"
PROPOSALS = "/api/courses/1/proposals"


def approve(c, ref, key=None, **values):
    return write(c, f"{PROPOSALS}/{ref['id']}/decision",
                 {"version": ref["version"], "decision": "APPROVE", **values}, ref, key)


def test_revision_and_deadline(api, engine):
    t, a, b = [client(api, name) for name in ("teacher", "leader", "peer")]
    assert a.get("/api/projects/1").json()["origin"] is None
    assert write(a, TOPICS, TOPIC).status_code == 403
    assert write(client(api, "other"), TOPICS, TOPIC).status_code == 404
    key = uuid4().hex
    ref = write(t, TOPICS, TOPIC, key=key).json()
    assert write(t, TOPICS, TOPIC, key=key).json() == ref
    assert write(t, TOPICS, {**TOPIC, "title": "新题"}, key=key).status_code == 409
    path = TOPICS+"/"+ref["id"]+"/claim"
    assert write(a, path, {"version": 1}).status_code == 428
    pid = claim(a, ref).json()["project_id"]
    assert claim(a, ref).status_code == 409
    assert b.get(f"/api/projects/{pid}").status_code == 404
    second = claim(b, ref).json()["project_id"]
    assert pid != second and a.get(f"/api/projects/{second}").status_code == 404
    changed = {**TOPIC, "source_id": ref["id"], "criteria": ["重新核对数量"]}
    new = write(t, TOPICS, changed, ref).json()
    assert new["version"] == 2
    assert write(t, TOPICS, changed, ref).status_code == 412
    assert claim(b, ref).status_code == 412
    assert t.get(f"/api/projects/{pid}").json()["origin"]["criteria"][1]["id"] == "C2"
    expired = write(t, TOPICS, TOPIC).json()
    with engine.begin() as db:
        db.execute(text("UPDATE course_topics SET deadline=UTC_TIMESTAMP() WHERE id=:i"), {"i": expired["id"]})
    assert claim(a, expired).status_code == 409
    assert expired["id"] not in a.get(TOPICS).text


def test_history_and_parallel_decisions(api, engine, monkeypatch):
    t, a, b, other = [client(api, n) for n in ("teacher", "leader", "peer", "other")]
    v1 = write(a, PROPOSALS, TOPIC).json()
    assert v1["id"] not in b.get(PROPOSALS).text
    assert approve(other, v1).status_code == 404
    assert approve(a, v1).status_code == 403
    assert write(a, PROPOSALS, TOPIC).status_code == 409
    assert claim(a, write(t, TOPICS, TOPIC).json()).status_code == 409
    assert approve(t, v1, decision="RETURN", feedback=" ").status_code == 422
    assert approve(t, v1, decision="RETURN", feedback="补充并发场景").json()["project_id"] is None
    change = {**TOPIC, "source_id": v1["id"], "requirements": "并发预约设备"}
    assert write(b, PROPOSALS, change, v1).status_code == 404
    v2 = write(a, PROPOSALS, change, v1).json()
    assert v2["version"] == 2 and approve(t, v1).status_code == 412
    assert approve(t, v2, requirements="覆盖学生原文").status_code == 422
    query = text("UPDATE course_enrollments SET can_create=:v WHERE course_id=1 AND user_id=1")
    with engine.begin() as db:
        db.execute(query, {"v": 0})
    try:
        assert approve(t, v2).status_code == 403
    finally:
        with engine.begin() as db:
            db.execute(query, {"v": 1})
    with monkeypatch.context() as patch:
        def fail(*args):
            raise RuntimeError("回执写入失败")
        patch.setattr(commands.Command, "save", fail)
        assert approve(t, v2).status_code == 500
    with engine.connect() as db:
        assert not db.scalar(text("SELECT 1 FROM project_origins WHERE proposal_id=:i"), {"i": v1["id"]})
    barrier = Barrier(2)
    keys = [uuid4().hex, uuid4().hex]

    def simultaneous(key):
        teacher = client(api, "teacher")
        barrier.wait(timeout=10)
        return approve(teacher, v2, key)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(simultaneous, keys))
    assert sorted(r.status_code for r in results) == [200, 409]
    winner = next(i for i, r in enumerate(results) if r.status_code == 200)
    data = results[winner].json()
    assert approve(t, v2, keys[winner]).json() == data
    history = [p for p in a.get(PROPOSALS).json() if p["id"] == v1["id"]]
    assert [p["status"] for p in history] == ["APPROVED", "RETURNED"]
    assert history[1]["feedback"] == "补充并发场景" and history[1]["project_id"] is None
    assert history[0]["project_id"] == data["project_id"] and data["leader_id"] == 1
    detail = a.get(f"/api/projects/{data['project_id']}").json()
    assert detail["origin"]["version"] == 2 and "feedback" not in detail["origin"]
    assert detail["project_role"] == "LEADER" and len(detail["members"]) == 1


def test_mappings_and_schedule(api):
    teacher, a = client(api, "teacher"), client(api, "leader")
    ref = write(teacher, TOPICS, TOPIC).json()
    pid = claim(a, ref).json()["project_id"]
    _, p, srs = pending_srs(a, pid, ("C1", "C2"))
    assert edit_srs(a, p, srs, {"C1": "降低标准"}).status_code == 422
    assert decision(a, p, srs).status_code == 200
    assert run_command(a, pid, "plan", action="GENERATE_PLAN").status_code == 202
    plan, = a.get(p+"/gates").json()
    draft = plan["draft"]
    for task in draft["tasks"]:
        task["checks"] = [c for c in task["checks"] if c["item_id"] != "C1"]
    draft["tasks"][0]["due_at"] = "2100-01-01"
    r = run_command(a, pid, "edit", action="GENERATE_PLAN", context_run_id=plan["run_id"], draft=draft)
    assert r.json()["status"] == "NEEDS_HUMAN"
    errors = a.get(p).json()["planning"]["run"]["result"]["errors"]
    assert "MISSING C1" in errors and "T1 DEADLINE" in errors
    assert decision(a, p, plan, "dispatch").status_code == 409
    assert not a.get(p+"/gates").json()


def test_simultaneous_claim_and_proposal(api, monkeypatch):
    """两次操作已同时在途，再放行鉴权和事务，覆盖同一申请人的两个会话。"""
    teacher, a, b = [client(api, name) for name in ("teacher", "peer", "peer")]
    ref = write(teacher, TOPICS, TOPIC).json()
    barrier = Barrier(2)
    original = topics.transaction

    def synchronize(*args, **kwargs):
        barrier.wait(timeout=10)
        return original(*args, **kwargs)

    with monkeypatch.context() as patch, ThreadPoolExecutor(2) as pool:
        patch.setattr(topics, "transaction", synchronize)
        claimed = pool.submit(claim, a, ref)
        proposed = pool.submit(write, b, PROPOSALS, TOPIC)
        pair = [claimed.result(), proposed.result()]
    assert sorted(r.status_code for r in pair) == [201, 409]
    if pair[1].status_code == 201:
        assert approve(teacher, pair[1].json(), decision="RETURN", feedback="补充标准").status_code == 200
    else:
        assert all(p["status"] != "PENDING" for p in b.get(PROPOSALS).json())


def test_expired_proposal_can_be_returned(api, engine):
    a, teacher = client(api, "leader"), client(api, "teacher")
    ref = write(a, PROPOSALS, TOPIC).json()
    with engine.begin() as db:
        db.execute(text("UPDATE topic_proposals SET deadline=UTC_TIMESTAMP() WHERE id=:i"), {"i": ref["id"]})
    assert approve(teacher, ref).status_code == 409
    assert approve(teacher, ref, decision="RETURN", feedback="请修改期限").status_code == 200
