"""用真实 API 构造虚构课程、样例追问及待决数据。"""
import os
from uuid import uuid4

from fastapi.testclient import TestClient

from app.db.engine import database
from app.modules.projects.repository import insert_project
from app.modules.projects.schemas import ProjectInput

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


TOPIC = {"title": "课程实验", "requirements": "测试同一时段的预约",
         "criteria": ["只产生一条预约记录", "冲突时提示失败"], "deadline": "2099-12-31T23:59:59Z"}


def write(c, url, data, ref=None, key=None):
    headers = {"Idempotency-Key": key or uuid4().hex}
    if ref:
        headers["If-Match"] = ref["resource_etag"]
    return c.post(url, json=data, headers=headers)


def claim(c, ref, key=None, cid=1):
    return write(c, f"/api/courses/{cid}/topics/{ref['id']}/claim",
                 {"version": ref["version"]}, ref, key)


def legacy_project(c, body=BODY):
    """构造升级前无来源项目，仅限启动器的临时测试库。"""
    assert os.environ["APP_ENV"] == "test" and os.environ["DB_NAME"].endswith("_test")
    uid = c.get("/api/auth/me").json()["user"]["id"]
    engine = database()
    try:
        with engine.begin() as conn:
            return insert_project(conn, ProjectInput(**body), uid)
    finally:
        engine.dispose()


def run_command(c, pid, key, **kwargs):
    return c.post(f"/api/projects/{pid}/agent-runs", json={**RUN, **kwargs},
                  headers={"Idempotency-Key": key})


def sample_project(c, initial="学生预约设备"):
    return legacy_project(c, {**BODY, "title": "预约样例", "initial_requirement": initial})


def pending_srs(c, pid=None, extra=()):
    pid = pid or sample_project(c)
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
    assert gate["review"]["rounds"][-1]["checked_ids"] == ["F1", "N1", "A1", "A2", *extra]
    return pid, path, gate


def decision(c, path, gate, key="accept", **extra):
    return c.post(f"{path}/gates/{gate['gate_id']}/decision",
                  json={"draft_version": gate["draft_version"], "decision": "ACCEPT", **extra},
                  headers={"Idempotency-Key": key})


def edit_srs(c, path, gate, changes, key="edit"):
    return c.post(f"{path}/gates/{gate['gate_id']}/revisions",
                  json={"draft_version": gate["draft_version"], "changes": changes},
                  headers={"Idempotency-Key": key})
