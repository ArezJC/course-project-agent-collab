"""用真实 API 构造虚构课程、样例追问及待决数据。"""
from uuid import uuid4

from fastapi.testclient import TestClient

BODY = {"course_id": 1, "title": " 课程实验 ", "initial_requirement": "测试同一时段的预约"}
RUN = {"action": "GENERATE_SRS"}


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


def run_command(c, pid, key, **kwargs):
    return c.post(f"/api/projects/{pid}/agent-runs", json={**RUN, **kwargs},
                  headers={"Idempotency-Key": key})


def sample_project(c, initial="学生预约设备"):
    res = submit(c, uuid4().hex, {**BODY, "title": "预约样例", "initial_requirement": initial})
    assert res.status_code == 201
    return res.json()["id"]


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
