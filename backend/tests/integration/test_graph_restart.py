"""跨进程恢复真实 MySQL 中的已验证步骤。子进程没有外部服务入口。"""
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.agents import runtime
from app.db.engine import database
from app.integrations.llm import provider
from app.main import create_app
from tests.helpers import BODY, client, run_command, legacy_project


def child(mode: str, pid: int, rid: int) -> None:
    assert os.environ["APP_ENV"] == "test" and os.environ["DB_NAME"].endswith("_test")
    result = subprocess.run([sys.executable, "-m", "tests.integration.test_graph_restart", mode,
                             str(pid), str(rid)], timeout=25, capture_output=True, cwd=Path(__file__).resolve().parents[2])
    assert result.returncode == (0 if mode == "recover" else 75)


def config(pid: int) -> provider.Provider:
    return provider.Provider("https://example.invalid", "deepseek-flash", "CN", (pid,),
                             (100000, 100000), uuid4().hex)


@pytest.mark.parametrize("mode", ["saved", "sent", "revoked", "changed"])
def test_resume_verified_step(engine, monkeypatch, mode):
    c = client(create_app(), "leader")
    pid = legacy_project(c, {**BODY, "title": "实验室设备预约系统",
                                  "initial_requirement": "学生选择设备和时段提交预约。多人同时预约时，只允许一人成功。"})
    cfg = config(pid)
    monkeypatch.setattr(provider.Provider, "load", lambda: cfg)
    monkeypatch.setattr(provider, "send", lambda *_: provider.Reply('{"questions":["如何冲突处理？"]}', (1, 2)))
    c = client(create_app(), "leader")
    first = run_command(c, pid, "ask", model=cfg.model).json()["run_id"]
    monkeypatch.setattr(runtime, "run", lambda *args: None)
    rid = run_command(c, pid, "start", model=cfg.model, context_run_id=first,
                      user_input="先到先得").json()["run_id"]
    child(mode, pid, rid)
    url = f"/api/projects/{pid}/agent-runs/{rid}"
    live = c.get(url).json()
    assert live["status"] == "RUNNING"
    assert len(live["progress"]["completed"]) == 1
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE model_jobs SET context=JSON_SET(context,'$.flow.lease','2000-01-01') WHERE run_id=:r
        """), {"r": rid})
        if mode == "changed":
            conn.execute(text("""
                UPDATE model_jobs SET context=JSON_SET(context,'$.version',9) WHERE run_id=:r
            """), {"r": rid})
        if mode == "revoked":
            conn.execute(text("UPDATE project_members SET version=version+1 WHERE project_id=:p"), {"p": pid})
    child("recover", pid, rid)
    child("recover", pid, rid)
    after = c.get(url).json()
    states = [a["state"] for a in after["attempts"]]
    if mode == "saved":
        assert after["status"] == "SUCCEEDED" and after["gate"]["status"] == "PENDING_CONFIRM"
        assert states == ["SETTLED", "SETTLED"]
        assert len(c.get(f"/api/projects/{pid}/gates").json()) == 1
    elif mode == "sent":
        assert after["error_code"] == "CONNECTION_UNKNOWN" and not after["gate"]
        assert states == ["SETTLED", "UNKNOWN"]
    else:
        assert after["error_code"] == "CONTEXT_CHANGED" and not after["gate"]
        assert states == ["SETTLED"]


def worker(mode: str, pid: int, rid: int) -> None:
    assert os.environ["APP_ENV"] == "test" and os.environ["DB_NAME"].endswith("_test")
    engine = database()
    cfg = config(pid)
    original = runtime.Worker.call

    def stop_after_save(self, *args):
        value = original(self, *args)
        if mode in {"saved", "revoked", "changed"}:
            os._exit(75)
        return value

    def inject(config, body, timeout):
        data = json.loads(json.loads(body)["messages"][1]["content"])
        if "draft" not in data:
            if mode == "recover":
                os._exit(76)
            return provider.Reply('{"F1":"预约","N1":"唯一","A1":"成功","A2":"冲突"}', (5, 6))
        if mode == "sent":
            os._exit(75)
        return provider.Reply(json.dumps({"checked_ids": ["F1", "N1", "A1", "A2"],
                                         "summary": "完整", "findings": [], "verdict": "AGREE"}), (3, 4))

    runtime.Worker.call = stop_after_save
    provider.send = inject
    if mode == "recover":
        runtime.recover(engine, cfg)
    else:
        runtime.run(engine, rid, cfg)


if __name__ == "__main__":
    worker(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
