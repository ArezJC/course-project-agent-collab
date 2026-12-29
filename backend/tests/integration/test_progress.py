"""真实会话、巡检去重、周报和只读用量权限。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.agents.versions import VERSIONS
from app.common.clock import now
from app.main import create_app
from app.modules.progress import inspections, weekly
from tests.helpers import client, decision, pending_srs, run_command, sample_project


@pytest.fixture
def project(api):
    a = client(api, "leader")
    pid, p, gate = pending_srs(a)
    assert decision(a, p, gate).status_code == 200
    assert run_command(a, pid, "plan", action="GENERATE_PLAN").status_code == 202
    plan, = a.get(p+"/gates").json()
    assert decision(a, p, plan, "dispatch").status_code == 200
    return a, client(api, "teacher"), pid, p


def inspect(c, p, key=None):
    return c.post(p+"/inspections", json={}, headers={"Idempotency-Key": key or uuid4().hex})


def test_scope_and_empty(api):
    a, teacher, admin, peer = (client(api, role) for role in ("leader", "teacher", "admin", "peer"))
    p = f"/api/projects/{sample_project(a)}"
    for suffix in ("/statistics", "/risks", "/usage", "/timeline"):
        assert peer.get(p+suffix).status_code == admin.get(p+suffix).status_code == 404
    assert teacher.get(p+"/risks").json() == {"checked_at": None, "failed_at": None, "risks": []}
    assert inspect(a, p).status_code == 403
    assert inspect(teacher, p).status_code == 409
    stats = a.get(p+"/statistics").json()
    assert stats["members"][0]["assist_rate"] is None and stats["hours"] == 0
    assert a.get(p+"/statistics?at=2020-01-01").status_code == 422
    assert a.get(p+"/usage").json()["roles"] == []
    assert a.get("/api/admin/usage").status_code == 403
    assert admin.get("/api/admin/usage?from=2026-01-02T00:00Z&to=2026-01-01T00:00Z").status_code == 422
    data = admin.get("/api/admin/usage").json()
    assert set(data) == {"from", "to", "roles"}
    assert all(set(r) == {"role", "attempts", "unknown", "reserved", "input_tokens",
                          "output_tokens", "estimated_cny", "unpriced"} for r in data["roles"])
    assert len(a.get("/api/agents").json()["versions"]) == 5


def test_scan_cycles(project, engine, monkeypatch):
    a, teacher, pid, p = project
    assert inspect(a, p).status_code == 403

    def due(hours):
        with engine.begin() as db:
            db.execute(text("UPDATE tasks SET due_at=:d WHERE project_id=:p AND task_id='T1'"),
                       {"p": pid, "d": now()+timedelta(hours=hours)})

    def risk():
        return next(r for r in a.get(p+"/risks").json()["risks"] if r["task_id"] == "T1")

    due(1)
    before = a.get(p+"/tasks").json()
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda key: inspect(teacher, p, key).json(), ["one", "two"]))
    assert min(r["changes"] for r in results) == 0
    assert inspect(teacher, p, "one").json() == results[0]
    initial = risk()
    assert initial["kind"] == "DUE" and initial["advice"]
    assert a.get(p+"/tasks").json() == before
    due(2)
    assert inspect(teacher, p).json()["changes"] == 1
    assert risk()["id"] == initial["id"]
    due(-1)

    def fail(*args):
        raise RuntimeError

    with monkeypatch.context() as m:
        m.setattr(inspections, "explain", fail)
        assert inspect(teacher, p).json()["changes"] == 2
        assert risk()["advice"] is None and risk()["kind"] == "OVERDUE"
        assert inspect(teacher, p).json()["changes"] == 0
    due(1)
    inspect(teacher, p)
    assert risk()["id"] != initial["id"]
    timeline = a.get(p+"/timeline").json()
    assert {e["track"] for e in timeline} == {"USER", "SYSTEM"}
    assert sum(e["action"] == "RISK_CLOSE" for e in timeline) == 2


def test_schedule_and_brief(project, engine, api, monkeypatch):
    a, teacher, pid, p = project
    inspections.scheduled(engine)
    status = a.get(p+"/risks").json()
    assert status["checked_at"]
    inspections.scheduled(engine)
    assert a.get(p+"/risks").json() == status
    assert a.put(p+"/members/2", headers={"If-None-Match": "*"}).status_code == 204
    b = client(api, "member")

    def request(c, key):
        return run_command(c, pid, key, action="WEEKLY_BRIEF")

    assert request(b, "denied").status_code == 403
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda c: request(c, "weekly").json(), [a, teacher]))
    assert responses[0] == responses[1]
    receipt = responses[0]
    assert request(client(create_app(), "leader"), "weekly").json() == receipt
    link = p+"/agent-runs/"+str(receipt["run_id"])
    old = b.get(link).json()
    assert old["result"]["pending"] == ["T1", "T2", "T3", "T4"]
    monkeypatch.setitem(VERSIONS, "progress_supervisor", "future")
    assert b.get(link).json() == old
    assert b.get("/api/agents").json()["versions"]["progress_supervisor"] == "future"
    monkeypatch.setattr(weekly, "now", lambda: now()+timedelta(days=7))
    assert request(a, "next").json()["document_id"] != receipt["document_id"]
    docs = [d for d in b.get(p+"/documents").json() if d["kind"] == "WEEKLY"]
    assert [d["is_current"] for d in docs] == [True, False]
    assert docs[1]["id"] == receipt["document_id"]
    assert a.delete(p+"/members/2", headers={"If-Match": a.get(p).json()["members"][1]["resource_etag"]}).status_code == 204
    assert b.get(link).status_code == 404


def test_schedule_failure(project, engine, monkeypatch):
    a, _, pid, p = project
    scan = inspections.scan

    def interrupt(conn, target, at):
        result = scan(conn, target, at)
        if target == pid:
            raise RuntimeError
        return result

    with monkeypatch.context() as m:
        m.setattr(inspections, "scan", interrupt)
        inspections.scheduled(engine)
    state = a.get(p+"/risks").json()
    assert state["failed_at"] and state["checked_at"] is None and not state["risks"]
    inspections.scheduled(engine)
    state = a.get(p+"/risks").json()
    assert state["checked_at"] and state["failed_at"] is None and state["risks"]
