"""用新的 Python 进程重启应用，保留同一隔离 MySQL 中的业务记录。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

from sqlalchemy import text

from app import provider
from app.main import create_app
from test_foundation import BODY, client, decision, engine, pending_srs, run_command, submit


def restart(action, **data):
    assert os.environ["APP_ENV"] == "test" and os.environ["DB_NAME"].endswith("_test")
    result = subprocess.run(
        [sys.executable, "-m", "test_srs_restart", action],
        input=json.dumps(data), text=True, capture_output=True, timeout=30,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(
            [str(Path(__file__).parent), str(Path(__file__).parents[1])])})
    if action == "interrupt":
        assert result.returncode == 75
        return
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_pending_and_locked_restart(engine):
    saved = restart("pending")
    locked = restart("accept", **saved)
    assert restart("replay", **saved) == locked
    with engine.connect() as db:
        params = {"p": saved["pid"]}
        for table in ("requirement_versions", "documents"):
            assert db.scalar(text(f"SELECT COUNT(*) FROM {table} WHERE project_id=:p"), params) == 1
        assert db.scalar(text("SELECT COUNT(*) FROM collaboration_logs WHERE project_id=:p "
                              "AND action='SRS_ACCEPTED'"), params) == 1


def test_sent_restart_no_resend(engine):
    c = client(create_app(), "leader")
    pid = submit(c, uuid4().hex, {**BODY, "title": "实验室设备预约系统",
                                  "initial_requirement": "学生选择设备和时段提交预约。多人同时预约时，只允许一人成功。"}).json()["id"]
    restart("interrupt", pid=pid)
    with engine.begin() as db:
        rid, state, amount = db.execute(text(
            "SELECT run_id,state,reserved FROM model_attempts WHERE project_id=:p"), {"p": pid}).one()
        assert state == "SENT" and amount > 0
        # 仅推进这条作业的过期条件，交由新应用的 watchdog 处理。
        db.execute(text("UPDATE model_jobs SET expires_at='2020-01-01' WHERE run_id=:r"), {"r": rid})
    assert restart("recover", pid=pid, rid=rid) == "UNKNOWN"
    with engine.connect() as db:
        assert db.execute(text("SELECT reserved,used FROM model_budgets WHERE scope_id=:p"),
                          {"p": pid}).one() == (amount, 0)
        assert db.scalar(text("SELECT COUNT(*) FROM model_attempts WHERE project_id=:p"), {"p": pid}) == 1


def worker(action, pid=None, gate=None, rid=None):
    def stop_transport(*args):
        # 模拟已登记 SENT 后进程丢失，所有分支都禁止实际联网。
        os._exit(75 if action == "interrupt" else 76)

    provider.send = stop_transport
    if action in ("interrupt", "recover"):
        provider.Provider.load = lambda: provider.Provider(
            "https://example.invalid", "deepseek-flash", "CN", (pid,), (100000, 100000), "fixture")
    with client(create_app()) as c:
        login = c.post("/api/auth/demo/leader")
        c.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        if action == "pending":
            pid, _, gate = pending_srs(c)
            return {"pid": pid, "gate": gate}
        path = f"/api/projects/{pid}"
        if action in ("interrupt", "recover"):
            receipt = run_command(c, pid, "lost", model="deepseek-flash")
            assert receipt.json()["run_id"] == rid
            for _ in range(80):
                run = c.get(f"{path}/agent-runs/{rid}").json()
                if run["status"] == "FAILED":
                    break
                time.sleep(0.1)
            assert run["error_code"] == "DEADLINE_EXCEEDED" and not run["gate"]
            attempt, = run["attempts"]
            return attempt["state"]
        if action == "accept":
            assert c.get(path + "/gates").json() == [gate]
        lock = decision(c, path, gate)
        assert lock.status_code == 200
        project = c.get(path).json()
        assert project["stage"] == "DESIGN_PLANNING" and project["requirement_version"] == 1
        assert c.get(path + "/gates").json() == []
        url = f"{path}/documents/{project['requirement_document_id']}"
        md = c.get(url).json()["markdown"]
        assert md and md == c.get(url + "/download?format=md").text
        return [lock.json(), md]


if __name__ == "__main__":
    print(json.dumps(worker(sys.argv[1], **json.load(sys.stdin))))
