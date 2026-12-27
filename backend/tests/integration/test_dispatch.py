import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import text

from app.modules.planning import service as plan_service
from app.main import create_app
from tests.helpers import client, decision, pending_srs, run_command


@pytest.fixture
def ready(engine):
    c = client(create_app(), "leader")
    pid, path, srs = pending_srs(c)
    assert decision(c, path, srs, "lock").status_code == 200
    assert c.get(path).json()["planning"]["run"] is None
    return c, pid, path


def submit(c, pid, key="plan", parent=None, draft=None):
    props = {"context_run_id": parent["run_id"], "draft": draft} if parent else {}
    return run_command(c, pid, key, action="GENERATE_PLAN", **props)


def generate(c, pid, path, *args):
    response = submit(c, pid, *args)
    assert response.status_code == 202, response.text
    rid = response.json()["run_id"]
    return c.get(f"{path}/agent-runs/{rid}").json()


def pending(c, path):
    gate, = c.get(path + "/gates").json()
    assert gate["gate_kind"] == "PLAN"
    return gate


def test_edit_coverage_and_recovery(ready, engine):
    c, pid, path = ready
    with engine.begin() as db:
        db.execute(text("INSERT INTO requirement_items VALUES (:p,1,:k,'ACCEPTANCE',:k,'[]')"),
                   [{"p": pid, "k": f"A{i}"} for i in range(3, 22)])
    first = generate(*ready)
    assert submit(c, pid).json()["run_id"] == first["run_id"]
    gate = pending(c, path)
    assert [r["verdict"] for r in gate["review"]["rounds"]] == ["REVISE", "AGREE"]
    initial = gate["review"]["rounds"][0]
    assert [i for b in initial["batches"] for i in b["missing"]] == [f"A{n}" for n in range(2, 22)]
    assert pending(client(create_app(), "leader"), path) == gate
    draft = gate["draft"]
    for task in draft["tasks"]:
        task["checks"][1]["item_id"] = "A1"
    bad = generate(*ready, "bad", first, draft)
    assert bad["result"]["errors"] == ["MISSING A2"] and bad["status"] == "NEEDS_HUMAN"
    assert c.get(path + "/gates").json() == []
    assert decision(c, path, gate).status_code == 409
    assert submit(c, pid, "stale", first, draft).status_code == 409
    draft["tasks"][0]["checks"][1]["item_id"] = "A2"
    assert submit(c, pid, "bad", first, draft).status_code == 409
    fixed = generate(*ready, "fix", bad, draft)
    assert fixed["status"] == "SUCCEEDED"
    current = pending(c, path)
    last, = current["review"]["rounds"]
    assert last["candidate_version"] == 3
    assert [len(b["checked_ids"]) for b in last["batches"]] == [8, 8, 5]
    assert decision(c, path, current).status_code == 200
    assert len(c.get(path + "/documents").json()) == 3


@pytest.mark.parametrize("attack", ["missing", "duplicate", "changed"])
def test_invalid_evidence(ready, engine, attack):
    c, pid, path = ready
    run = generate(*ready)
    gate = pending(c, path)
    obj = run["result"]
    batches = obj["review"]["rounds"][-1]["batches"]
    if attack == "missing":
        batches.pop()
    elif attack == "duplicate":
        batches[0]["checked_ids"] = ["A1", "A1"]
    else:
        obj["draft"]["tasks"][0]["title"] = "替换"
    with engine.begin() as db:
        db.execute(text("UPDATE workflow_gates SET review=:r,draft=:d WHERE id=:g"),
                   {"r": json.dumps(obj["review"]), "d": json.dumps(obj["draft"]), "g": gate["gate_id"]})
        db.execute(text("UPDATE agent_runs SET result=:r WHERE id=:id"),
                   {"r": json.dumps(obj), "id": run["run_id"]})
    assert decision(c, path, gate).status_code == 409
    assert c.get(path).json()["stage"] == "DESIGN_PLANNING"


def test_reject_capacity_and_scope(ready, engine):
    c, pid, path = ready
    teacher = client(create_app(), "teacher")
    peer = client(create_app(), "member")
    with engine.begin() as db:
        db.execute(text("INSERT INTO project_members(project_id,user_id,role,weekly_hours) "
                        "VALUES (:p,2,'MEMBER',0)"), {"p": pid})
    r = generate(*ready)
    gate = pending(c, path)
    assert teacher.get(path).json()["planning"] == {"pending_version": 1}
    assert peer.get(path).json()["planning"] is None
    for actor in (teacher, peer):
        assert decision(actor, path, gate).status_code == 403
        assert submit(actor, pid).status_code == 403
        assert actor.get(f"{path}/agent-runs/{r['run_id']}").status_code == 403
    assert decision(c, path, gate, "no", decision="REJECT", feedback="缩小范围").status_code == 200
    assert decision(c, path, gate).status_code == 409
    draft = gate["draft"]
    draft["tasks"][0]["hours"] = 9
    assert submit(c, pid, "invalid", r, draft).status_code == 422
    draft["tasks"][0].update(hours=4, assignee_id=2)
    bad = generate(*ready, "capacity", r, draft)
    assert "T1 CAPACITY" in bad["result"]["errors"] and bad["gate_id"] is None
    draft["tasks"][0]["assignee_id"] = None
    generate(*ready, "edit", bad, draft)
    updated = pending(c, path)
    with engine.begin() as db:
        db.execute(text("UPDATE project_members SET active=0 WHERE project_id=:p AND user_id=2"), {"p": pid})
    assert decision(c, path, updated).json()["code"] == "PLAN_CHANGED"


def test_dispatch_once(ready, engine):
    c, pid, path = ready
    generate(*ready)
    gate = pending(c, path)
    first, last = gate["review"]["rounds"]
    assert first["batches"][0]["missing"] == ["A2"]
    assert last["batches"][0]["checked_ids"] == ["A1", "A2"] and last["verdict"] == "AGREE"
    sessions = [c, client(create_app(), "leader")]
    barrier = Barrier(2)

    def confirm(i):
        barrier.wait(10)
        return decision(sessions[i], path, gate, f"key{i}")

    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(confirm, range(2)))
    codes = [r.status_code for r in outcomes]
    assert sorted(codes) == [200, 409]
    win = codes.index(200)
    key = f"key{win}"
    assert decision(c, path, gate, key).json() == outcomes[win].json()
    assert decision(c, path, gate, key, decision="REJECT", feedback="不同").status_code == 409
    project = c.get(path).json()
    assert project["stage"] == "DEVELOPMENT" and project["stage_version"] == 3
    assert project["planning"]["published"] == gate["draft"]
    assert len(project["planning"]["documents"]) == 2
    for d in c.get(path + "/documents").json():
        url = f"{path}/documents/{d['id']}"
        assert c.get(url).json()["markdown"] == c.get(url + "/download?format=md").text
    with engine.begin() as db:
        for table, n in (("tasks", 4), ("task_dependencies", 4), ("task_requirements", 8),
                         ("plan_versions", 1), ("documents", 3)):
            assert db.scalar(text(f"SELECT COUNT(*) FROM {table} WHERE project_id=:p"), {"p": pid}) == n
        assert db.scalar(text("SELECT COUNT(*) FROM collaboration_logs WHERE project_id=:p "
                              "AND action='PLAN_ACCEPTED'"), {"p": pid}) == 1
        db.execute(text("UPDATE project_members SET active=0 WHERE project_id=:p"), {"p": pid})
    assert decision(c, path, gate, key).status_code == 404
    assert submit(c, pid).status_code == 404


def test_rollback(ready, engine, monkeypatch):
    c, pid, path = ready
    generate(*ready)
    gate = pending(c, path)

    def stop(*args):
        raise RuntimeError("注入文档生成失败")

    with monkeypatch.context() as m:
        m.setattr(plan_service, "documents", stop)
        assert decision(c, path, gate).status_code == 500
    with engine.connect() as db:
        assert not db.scalar(text("SELECT COUNT(*) FROM tasks WHERE project_id=:p"), {"p": pid})
    assert pending(c, path) == gate and decision(c, path, gate).status_code == 200


def test_blank_contract(ready):
    c, pid, path = ready
    run = generate(*ready)
    draft = run["result"]["draft"]
    draft["tasks"][1]["dependencies"][0]["contract_ref"] = " "
    draft["tasks"][2]["dependencies"][0]["contract_ref"] = ""
    edited = generate(*ready, "blank", run, draft)
    assert edited["result"]["errors"] == ["T3 CONTRACT"]
    assert edited["gate_id"] is None
    assert all(t["dependencies"][0]["contract_ref"] is None
               for t in edited["result"]["draft"]["tasks"][1:3])
    assert c.get(path).json()["planning"]["run"]["result"] == edited["result"]
