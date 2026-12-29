"""真实 MySQL 和应用路由。全部模型响应由测试提供。"""
import json
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.agents import runtime as model_runs
from app.integrations.llm import metering, provider
from app.main import create_app
from tests.helpers import BODY, client, decision, run_command, submit

MODEL = "deepseek-flash"
SOURCE = "学生选择设备和时段提交预约。多人同时预约时，只允许一人成功。"
ASK = {"questions": ["谁预约成功？"]}
DRAFT = {"F1": "选择设备提交", "N1": "先到先得", "A1": "成功显示记录", "A2": "失败提示冲突"}
OK = {"checked_ids": list(DRAFT), "summary": "验收条件齐全", "findings": [], "verdict": "AGREE"}
REVISE = {**OK, "verdict": "REVISE", "findings": [
    {"item_id": "A2", "issue": "缺少数量", "suggestion": "核对记录数"}]}


def test_config_and_wire(monkeypatch):
    assert provider.Provider.load() is None
    monkeypatch.setenv("CPAC_MODEL_MODE", "REAL")
    with pytest.raises(ValueError):
        provider.Provider.load()
    monkeypatch.setenv("CPAC_MODEL_SCOPE", "FICTIONAL_SRS")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-only")
    cfg = provider.Provider.load()
    assert "fixture-only" not in repr(cfg)
    body = provider.payload(cfg, "JSON", {"requirement": SOURCE})
    response = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(ASK)}}],
                "usage": {"prompt_tokens": 52, "completion_tokens": 13}}

    class HTTPS:
        status = 200

        def __init__(self, host, port, timeout):
            assert (host, port, timeout) == ("api.deepseek.com", None, 10)

        def connect(self):
            pass

        def request(self, method, path, body, headers):
            assert (method, path) == ("POST", "/chat/completions")
            assert headers["Authorization"] == "Bearer fixture-only"
            data = json.loads(body)
            assert data["model"] == MODEL and data["thinking"]["type"] == "disabled"
            assert data["response_format"]["type"] == "json_object" and data["max_tokens"] == 2048

        def getresponse(self):
            return self

        def read(self, limit):
            return json.dumps(response).encode()

        def close(self):
            pass

    monkeypatch.setattr(provider.http.client, "HTTPSConnection", HTTPS)
    reply = provider.send(cfg, body, 10)
    assert json.loads(reply.content) == ASK and reply.usage == (52, 13)
    def disconnected(self):
        raise ConnectionRefusedError

    monkeypatch.setattr(HTTPS, "connect", disconnected)
    assert provider.send(cfg, body, 10).error == "NOT_SENT"
    assert provider.decode(403, b"private").error == "PROVIDER_DENIED"
    response["choices"][0]["finish_reason"] = "length"
    assert provider.decode(200, json.dumps(response)).error == "INCOMPLETE_OUTPUT"
    monkeypatch.setenv("CPAC_MODEL_GLOBAL_TOKENS", "100001")
    with pytest.raises(ValueError):
        provider.Provider.load()


@pytest.fixture
def case(engine, monkeypatch):
    c = client(create_app(), "leader")
    pid = submit(c, uuid4().hex, {**BODY, "title": "实验室设备预约系统",
                                  "initial_requirement": SOURCE}).json()["id"]
    assert run_command(c, pid, "no-scope", model=MODEL).status_code == 409
    cfg = provider.Provider("https://api.deepseek.com/chat/completions", MODEL, "CN",
                            (pid,), (100000, 100000), "fixture-only")
    calls, replies = [], []

    def send(config, body, timeout):
        calls.append(json.loads(body))
        reply = replies.pop(0)
        if callable(reply):
            reply = reply()
        if isinstance(reply, provider.Reply):
            return reply
        return provider.Reply(json.dumps(reply), (20, 10))

    monkeypatch.setattr(provider, "send", send)
    monkeypatch.setattr(provider.Provider, "load", lambda: cfg)
    c = client(create_app(), "leader")
    path = f"/api/projects/{pid}"
    assert c.get(path).json()["requirement_model"] == MODEL

    def run(key, parent=None, answer="先到先得，其他人显示冲突"):
        params = {"context_run_id": parent["run_id"], "user_input": answer} if parent else {}
        r = run_command(c, pid, key, model=MODEL, **params)
        assert r.status_code == 202
        return c.get(path + "/agent-runs/" + str(r.json()["run_id"])).json()

    return c, pid, path, run, calls, replies, cfg


def test_full_review(case, engine):
    c, pid, path, run, calls, replies, cfg = case
    replies.extend([ASK, DRAFT, REVISE, {**DRAFT, "A2": "冲突，仍只有一条预约"}, OK, OK])
    first = run("start")
    assert first["status"] == "NEEDS_HUMAN" and first["result"]["missing_questions"] == ASK["questions"]
    assert run("start") == first and len(calls) == 1
    assert run_command(c, pid, "switch", context_run_id=first["run_id"], user_input="x").status_code == 409
    assert json.loads(calls[0]["messages"][1]["content"]) == {"requirement": SOURCE}
    r = run("answer", first)
    assert r["status"] == "SUCCEEDED"
    assert [a["role_code"] for a in r["attempts"]] == ["req_analyst", "arch_planner"] * 2
    assert all(a["state"] == "SETTLED" for a in r["attempts"])
    assert all(a["estimated_cny"] == "0.000120" for a in r["attempts"])
    assert r["price_version"] == cfg.price_version and r["config_version"] == cfg.version
    gate = r["gate"]
    assert gate["review"]["mode"] == "REAL" and len(gate["review"]["rounds"]) == 2
    assert decision(c, path, gate, "reject", decision="REJECT", feedback="描述不够具体").status_code == 200
    edit = c.post(path + f"/gates/{gate['gate_id']}/revisions", headers={"Idempotency-Key": "edit"},
                  json={"draft_version": 1, "changes": {"F1": "选择设备和时段提交预约"}, "model": MODEL})
    assert edit.status_code == 202
    new, = c.get(path + "/gates").json()
    assert new["draft_version"] == 2 and new["draft"]["items"][0]["text"] == "选择设备和时段提交预约"
    assert decision(c, path, new).status_code == 200
    doc, = c.get(path + "/documents").json()
    assert "DeepSeek" in c.get(path + f"/documents/{doc['id']}").json()["markdown"]
    assert not replies and len(calls) == 6
    with engine.connect() as db:
        assert db.execute(text("SELECT used,reserved FROM model_budgets WHERE scope_id=:p"),
                          {"p": pid}).one() == (180, 0)


@pytest.mark.parametrize("reply,code,state", [
    (provider.Reply(error="NOT_SENT"), "NOT_SENT", "RELEASED"),
    (provider.Reply(error="PROVIDER_DENIED"), "PROVIDER_DENIED", "UNKNOWN"),
    (provider.Reply(error="PROVIDER_TIMEOUT"), "PROVIDER_TIMEOUT", "UNKNOWN"),
    (provider.Reply("{}"), "USAGE_UNKNOWN", "UNKNOWN"),
    (provider.Reply("bad", (10, 10)), "INVALID_OUTPUT", "SETTLED"),
    ({**ASK, "decision": "ACCEPT"}, "INVALID_OUTPUT", "SETTLED"),
])
def test_failure_no_retry(case, engine, reply, code, state):
    c, pid, path, run, calls, replies, cfg = case
    replies.append(reply)
    r = run("first")
    assert r["status"] == "FAILED" and r["error_code"] == code
    assert r["attempts"][0]["state"] == state and not r["gate"]
    assert run("first") == r and len(calls) == 1
    if state == "UNKNOWN":
        role, = c.get(path + "/usage").json()["roles"]
        assert role["unknown"] == 1 and role["input_tokens"] is None
        assert role["reserved"] > 0 and role["estimated_cny"] is None
        with engine.begin() as db:
            for _ in range(2):
                metering.settle(db, r["run_id"], 1, (4, 3), 10, "LATE")
            assert db.execute(text("SELECT used,reserved FROM model_budgets WHERE scope_id=:p"),
                              {"p": pid}).one() == (7, 0)
    replies.append(ASK)
    assert run("retry", r, "重新尝试")["status"] == "NEEDS_HUMAN"


def test_quota_rollback(case, engine, monkeypatch):
    _, pid, path, run, calls, replies, cfg = case
    monkeypatch.setattr(provider.Provider, "load", lambda: replace(cfg, limits=(100000, 0)))
    c = client(create_app(), "leader")
    receipt = run_command(c, pid, "limit", model=MODEL).json()
    result = c.get(path + "/agent-runs/" + str(receipt["run_id"])).json()
    assert result["error_code"] == "BUDGET_EXCEEDED" and not calls and not result["attempts"]
    with engine.connect() as db:
        assert not db.scalar(text("SELECT reserved FROM model_budgets WHERE scope_id=0"))


def test_changed_context(case, engine):
    c, pid, path, run, calls, replies, cfg = case

    def change():
        with engine.begin() as db:
            db.execute(text("UPDATE projects SET stage_version=stage_version+1 WHERE id=:p"), {"p": pid})
        return DRAFT

    replies.extend([ASK, change])
    r = run("answer", run("ask"))
    assert r["error_code"] == "CONTEXT_CHANGED" and len(calls) == 2
    assert r["attempts"][0]["state"] == "SETTLED" and c.get(path + "/gates").json() == []


def test_review_coverage(case):
    c, pid, path, run, calls, replies, cfg = case
    replies.extend([ASK, DRAFT, {**OK, "checked_ids": ["F1"]}])
    r = run("answer", run("ask"))
    assert r["error_code"] == "INVALID_REVIEW" and not r["gate"]
    replies.extend([DRAFT, REVISE, DRAFT, REVISE])
    stopped = run("retry", r, "重新尝试")
    assert stopped["status"] == "NEEDS_HUMAN" and len(stopped["attempts"]) == 4
    assert not stopped["gate"]
    dispute = stopped["result"]["dispute"]
    assert [r["verdict"] for r in dispute["rounds"]] == ["REVISE", "REVISE"]
    assert dispute["rounds"][1]["findings"] == REVISE["findings"]


@pytest.mark.parametrize("escalate", [True, False])
def test_dispute_resume(case, engine, escalate):
    c, pid, path, run, calls, replies, cfg = case
    revised = {**DRAFT, "A2": "检查唯一编号和记录数"}
    replies.extend([ASK, DRAFT])
    replies.extend([{**OK, "verdict": "ESCALATE"}] if escalate else [REVISE, revised, REVISE])
    r = run("answer", run("ask"))
    assert r["status"] == "NEEDS_HUMAN" and not r["gate"] and not replies
    url = path + "/agent-runs/" + str(r["run_id"])
    assert client(create_app(), "leader").get(url).json() == r
    assert client(create_app(), "member").get(url).status_code == 404
    with engine.begin() as db:
        db.execute(text("INSERT INTO project_members(project_id,user_id,role) VALUES (:p,2,'MEMBER')"),
                   {"p": pid})
    try:
        assert client(create_app(), "member").get(url).status_code == 403
    finally:
        with engine.begin() as db:
            db.execute(text("UPDATE project_members SET active=0 WHERE project_id=:p AND user_id=2"),
                       {"p": pid})
    assert c.get(path + "/gates").json() == []
    dispute = r["result"]["dispute"]
    assert dispute["before"]["items"][-1]["text"] == DRAFT["A2"]
    assert dispute["draft"]["items"][-1]["text"] == (DRAFT if escalate else revised)["A2"]
    params = {"context_run_id": r["run_id"], "model": MODEL}
    assert run_command(c, pid, "bypass", **params, user_input="重新尝试").status_code == 422
    replies.extend([revised, OK])
    reason = "只接受一条有效预约，以成功编号核对"
    accepted = run("clarify", r, reason)
    assert accepted["gate"]["draft_version"] == 2 and "dispute" not in accepted["result"]
    data = json.loads(calls[-2]["messages"][1]["content"])
    assert data["draft"] == dispute["draft"] and data["review"] == dispute["rounds"][-1]
    assert data["answers"][-1]["answer"] == reason
    assert run("clarify", r, reason) == accepted and not replies
    assert run_command(c, pid, "stale", **params, user_input=reason).status_code == 409
    assert decision(c, path, accepted["gate"]).status_code == 200


def test_expired_job(case, engine, monkeypatch):
    c, pid, path, run, calls, replies, cfg = case
    monkeypatch.setattr(model_runs, "run", lambda *args: None)
    r = run("lost")
    assert r["status"] == "QUEUED"
    with engine.begin() as db:
        db.execute(text("UPDATE model_jobs SET expires_at='2020-01-01' WHERE run_id=:r"), {"r": r["run_id"]})
    model_runs.expire(engine)
    assert run("lost")["error_code"] == "DEADLINE_EXCEEDED" and not calls


def test_revoked_leader(case, engine):
    c, pid, path, run, calls, replies, cfg = case

    def revoke():
        with engine.begin() as db:
            db.execute(text("UPDATE project_members SET active=0 WHERE project_id=:p"), {"p": pid})
        return DRAFT

    replies.extend([ASK, revoke])
    parent = run("ask")
    r = run_command(c, pid, "answer", context_run_id=parent["run_id"], user_input="先到先得", model=MODEL)
    assert r.status_code == 202 and len(calls) == 2
    assert c.get(path).status_code == 404
    with engine.connect() as db:
        assert db.scalar(text("SELECT error_code FROM model_jobs WHERE run_id=:r"),
                         {"r": r.json()["run_id"]}) == "CONTEXT_CHANGED"


def test_disconnect(case):
    c, pid, path, run, calls, replies, cfg = case
    replies.append(provider.Reply(error="CONNECTION_UNKNOWN"))
    r = run("disconnected")
    assert r["error_code"] == "CONNECTION_UNKNOWN" and len(calls) == 1
    assert r["attempts"][0]["state"] == "UNKNOWN" and not r["gate"]


def test_material_guard(case):
    c, pid, path, run, calls, replies, cfg = case
    replies.append(ASK)
    first = run("ask")
    for value, code in [("密码=fixture", "SENSITIVE_INPUT"), ("字" * 601, "INPUT_LIMIT")]:
        r = run_command(c, pid, code, model=MODEL, context_run_id=first["run_id"], user_input=value)
        assert r.status_code == 422 and r.json()["code"] == code
        assert value not in r.text
    assert c.get(path).json()["requirement_run_id"] == first["run_id"] and len(calls) == 1


def test_guard_before_transport():
    cfg = provider.Provider("https://api.deepseek.com/chat/completions", MODEL, "CN",
                            (1,), (100000, 100000), "fixture-only")
    for value in ("密码=fixture", "fixture-only", "Bearer example"):
        with pytest.raises(metering.ModelStop, match="SENSITIVE_INPUT"):
            provider.payload(cfg, "JSON", {"answer": value})
    with pytest.raises(metering.ModelStop, match="INPUT_LIMIT"):
        provider.payload(cfg, "JSON", {"answer": "长" * 20000})


def test_zero_usage(case, engine):
    c, pid, path, run, calls, replies, cfg = case
    replies.append(provider.Reply(json.dumps(ASK), (0, 0)))
    attempt, = run("free")["attempts"]
    assert attempt["state"] == "SETTLED" and attempt["estimated_cny"] == "0.000000"
    role, = c.get(path + "/usage").json()["roles"]
    assert role["input_tokens"] == role["output_tokens"] == role["unknown"] == 0
    assert role["estimated_cny"] == "0.000000"
    with engine.connect() as db:
        assert db.execute(text("SELECT used,reserved FROM model_budgets WHERE scope_id=:p"),
                          {"p": pid}).one() == (0, 0)


@pytest.mark.parametrize("global_limit", [False, True])
def test_concurrent_reservation(case, engine, monkeypatch, global_limit):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    _, pid, _, run, _, _, cfg = case
    monkeypatch.setattr(model_runs, "run", lambda *args: None)
    rid = run("parallel")["run_id"]
    with engine.connect() as db:
        used = db.scalar(text("SELECT used+reserved FROM model_budgets WHERE scope_id=0")) or 0
    limits = (used + 100, 100000) if global_limit else (100000, 100)
    barrier = Barrier(2)

    def reserve(number):
        barrier.wait(timeout=5)
        try:
            with engine.begin() as db:
                metering.reserve(db, rid, pid, number, "req_analyst", 100, limits)
            return number
        except metering.ModelStop as exc:
            assert str(exc) == "BUDGET_EXCEEDED"
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reserve, (1, 2)))
    assert results.count(None) == 1
    with engine.begin() as db:
        winner = next(n for n in results if n)
        assert db.scalar(text("SELECT reserved FROM model_budgets WHERE scope_id=:p"), {"p": pid}) == 100
        metering.settle(db, rid, winner, None, 0, "NOT_SENT", unsent=True)
        assert db.scalar(text("SELECT used+reserved FROM model_budgets WHERE scope_id=0")) == used


def test_retry_is_not_an_answer(case, engine):
    """首次失败后只重发，协作次数必须为零。旧事件按失败的前序运行识别。"""
    c, pid, path, run, calls, replies, _ = case
    replies.extend([provider.Reply(error="PROVIDER_TIMEOUT"), ASK])
    failed = run("initial")
    assert failed["status"] == "FAILED"
    retry = run("retry", failed, "重新尝试")
    assert retry["status"] == "NEEDS_HUMAN"
    assert run("retry", failed, "重新尝试") == retry and len(calls) == 2

    def check():
        assert c.get(path + "/statistics").json()["members"][0]["active_events"] == 0
        actions = [e["action"] for e in c.get(path + "/timeline").json()]
        assert actions.count("REQUIREMENT_RETRIED") == 1 and "REQUIREMENT_ANSWERED" not in actions
        assert c.get(path).json()["activity"][0]["action"] == "REQUIREMENT_RETRIED"

    check()
    with engine.begin() as db:
        db.execute(text("""
            UPDATE collaboration_logs SET action='REQUIREMENT_ANSWERED'
            WHERE project_id=:p AND action='REQUIREMENT_RETRIED'
        """), {"p": pid})
    check()
