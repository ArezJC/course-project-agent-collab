"""多会话课程、交接和任务测试。Git 仅模拟远端基线读取。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.main import create_app
from app.modules.snapshots.bindings import Access
from tests.helpers import TOPIC, claim, client, decision, pending_srs, run_command

NEW = {"If-None-Match": "*"}
PROFILE = "/api/me/profile"


def post(c, url, data=None, key=None):
    return c.post(url, json=data, headers={"Idempotency-Key": key or uuid4().hex})


def match(c, path):
    return {"If-Match": c.get(path).headers["etag"]}


def test_course_policy_and_roster(api):
    teacher, leader, admin, other = [client(api, u) for u in ("teacher", "leader", "admin", "other")]
    body = {"name": "虚构测试", "term": "春"}
    url = "/api/courses"
    assert post(leader, url, body).status_code == 403
    key = uuid4().hex
    cid = post(teacher, url, body, key).json()["id"]
    assert post(teacher, url, body, key).json() == {"id": cid}
    assert post(teacher, url, {**body, "name": "变更"}, key).status_code == 409
    course = f"{url}/{cid}"
    policy = course + "/policy"
    assert teacher.get(policy).json()["mode"] == "OFF"
    tag = match(teacher, policy)
    for c, status in ((leader, 403), (admin, 403), (other, 404)):
        assert c.put(policy, json={"mode": "FULL"}, headers=tag).status_code == status
        assert c.get(course + "/enrollments").status_code == status
    assert teacher.put(policy, json={"mode": "FULL"}).status_code == 428
    for mode in ("SCAFFOLD_ONLY", "FULL", "OFF"):
        assert teacher.put(policy, json={"mode": mode}, headers=match(teacher, policy)).status_code == 204
        assert teacher.get(policy).json()["mode"] == mode
    assert teacher.put(policy, json={"mode": "FULL"}, headers=tag).status_code == 412
    path = course + "/enrollments/1"
    payload = {"active": True, "can_create": True}
    assert teacher.put(path, headers=NEW, json=payload).status_code == 204
    assert teacher.put(path, headers=NEW, json=payload).status_code == 412
    assert any(row["id"] == cid and row["can_create"] for row in leader.get(url).json())
    ref = post(teacher, course + "/topics", TOPIC).json()
    pid = claim(leader, ref, cid=cid).json()["project_id"]
    assert teacher.put(path, headers=match(teacher, path),
                       json={"active": False, "can_create": False}).status_code == 204
    assert leader.get(f"/api/projects/{pid}").status_code == 404
    assert teacher.put(path, headers=match(teacher, path), json=payload).status_code == 204
    assert leader.get(f"/api/projects/{pid}").status_code == 404


def test_profile_and_capacity(api):
    c = client(api, "peer")
    assert client(api, "teacher").get(PROFILE).status_code == 403
    old = match(c, PROFILE)
    data = {"skills": ["SQL", "SQL", "Vue"], "weekly_hours": 5}
    assert c.put(PROFILE, headers=old, json={**data, "weekly_hours": -1}).status_code == 422
    assert c.put(PROFILE, headers=old, json=data).status_code == 204
    assert c.put(PROFILE, headers=old, json=data).status_code == 412
    assert c.get(PROFILE).json()["skills"] == ["SQL", "Vue"]
    pid, path, gate = pending_srs(c)
    assert decision(c, path, gate).status_code == 200
    assert c.get(path).json()["planning"]["team"][0]["capacity"] == 5
    assert run_command(c, pid, "plan", action="GENERATE_PLAN").status_code == 202
    current, = c.get(path + "/gates").json()
    assert c.put(PROFILE, headers=match(c, PROFILE), json={"weekly_hours": 8, "skills": []}).status_code == 204
    assert decision(c, path, current, "dispatch").json()["code"] == "PLAN_CHANGED"


def test_transfer_and_visibility(api):
    a, b, staff, other = [client(api, n) for n in ("leader", "member", "teacher", "other")]
    pid, p, gate = pending_srs(a)
    member = p + "/members/2"
    assert b.get(p).status_code == 404
    assert a.put(member, headers=NEW).status_code == 204
    stale = {"If-Match": b.get(p).json()["members"][1]["resource_etag"]}
    transfer = p + "/transfers"
    assert post(b, transfer, {"target_id": 1}).status_code == 403
    assert post(other, transfer, {"target_id": 2, "reason": "失联"}).status_code == 404
    assert post(staff, transfer, {"target_id": 2}).status_code == 422
    request = post(a, transfer, {"target_id": 2}, "handover").json()
    assert request["status"] == "PENDING"
    assert post(a, transfer, {"target_id": 2}, "handover").json() == request
    url = transfer + "/" + str(request["id"]) + "/accept"
    assert post(a, url).status_code == 404
    assert post(b, url, key="accept").json()["status"] == "ACCEPTED"
    assert post(b, url, key="accept").status_code == 200
    assert decision(a, p, gate).status_code == 403
    assert a.get(p).json()["project_role"] == "MEMBER"
    assert b.get(p + "/gates").json()[0]["gate_id"] == gate["gate_id"]
    assert decision(b, p, gate).status_code == 200
    assert post(staff, transfer, {"target_id": 1, "reason": "模拟失联"}).json()["status"] == "EMERGENCY"
    assert "模拟失联" not in b.get(p + "/timeline").text
    assert "模拟失联" in staff.get(p + "/timeline").text
    assert a.delete(member, headers=stale).status_code == 412
    etag = a.get(p).json()["members"][1]["resource_etag"]
    assert a.delete(member, headers={"If-Match": etag}).status_code == 204
    for suffix in ("", "/tasks", "/timeline", "/documents", "/transfers"):
        assert b.get(p + suffix).status_code == 404
    assert a.put(member, headers=NEW).status_code == 204
    assert a.delete(member, headers={"If-Match": etag}).status_code == 412


class Source:
    repository = "sample/course"

    def refs(self):
        return "main", {"main": "a" * 40}


@pytest.fixture
def team(api):
    a = client(api, "leader")
    pid, p, gate = pending_srs(a)
    assert a.put(p + "/members/2", headers=NEW).status_code == 204
    assert decision(a, p, gate).status_code == 200
    assert run_command(a, pid, "plan", action="GENERATE_PLAN").status_code == 202
    plan, = a.get(p + "/gates").json()
    assert decision(a, p, plan, "dispatch").status_code == 200
    source = Source()
    app = create_app(access=Access(pid, 1, source, None))
    a = client(app, "leader")
    target = {"repository": source.repository, "platform": "GITHUB"}
    repo = p + "/repository"
    data = a.post(repo + "/authorizations", json=target).json()
    assert a.put(repo, json={**data, **target}, headers=NEW).status_code == 204
    return a, client(app, "member"), p, source


def reassign(c, t, uid):
    return c.put(t + "/assignee", json={"assignee_id": uid, "reason": "调整分工"},
                 headers=match(c, t))


def test_start_reassign_and_edges(team):
    a, b, p, _ = team
    tasks = p + "/tasks/"
    first, second, third, fourth = [tasks + f"T{i}" for i in range(1, 5)]
    body = {"task_version": 1}
    assert post(b, second + "/start", body).json()["code"] == "TASK_BLOCKED"
    assert post(a, fourth + "/start", body).json()["code"] == "TASK_BLOCKED"
    assert post(b, first + "/start", body).status_code == 403
    assert reassign(b, first, 2).status_code == 403
    assert a.get(third).json()["submit_blocked"] and not a.get(third).json()["start_blocked"]
    assert post(a, third + "/start", body).json()["start_sha"] == "a" * 40
    start = first + "/start"
    result = post(a, start, body, "start")
    assert result.status_code == 200
    assert post(a, start, body, "start").json() == result.json()
    assert post(a, start, {"task_version": 2}, "start").status_code == 409
    assert reassign(a, first, 2).status_code == 204
    assert post(a, start, body, "start").status_code == 403
    task = a.get(first).json()
    assert task["status"] == "TODO" and task["task_version"] == 3 and task["start_sha"] is None
    assert post(b, start, {"task_version": 3}).status_code == 200
    tag = a.get(p).json()["members"][1]["resource_etag"]
    assert a.delete(p + "/members/2", headers={"If-Match": tag}).json()["code"] == "TASKS_REMAIN"
    events = a.get(p + "/timeline").json()
    assert [e["actor_id"] for e in events if e["action"] == "TASK_STARTED"] == [2, 1, 1]


def test_concurrent_claim(team):
    a, b, p, _ = team
    task = p + "/tasks/T1"
    assert reassign(a, task, None).status_code == 204
    barrier = Barrier(2)

    def claim(c):
        barrier.wait(timeout=5)
        return post(c, task + "/start", {"task_version": 2}).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(claim, (a, b))) == [200, 403]
    assert a.get(task).json()["task_version"] == 3


def test_inflight_and_revoke(team, api, monkeypatch):
    a, b, p, source = team
    staff = client(api, "teacher")
    old = source.refs

    def interrupt():
        assert post(staff, p + "/transfers", {"target_id": 2, "reason": "模拟失联"}).status_code == 201
        return old()

    monkeypatch.setattr(source, "refs", interrupt)
    assert post(a, p + "/tasks/T1/start", {"task_version": 1}).status_code == 409
    assert b.get(p + "/tasks/T1").json()["status"] == "TODO"
    assert b.get(p + "/repository").json()["binding"] is None
    assert a.get(p + "/repository/refs").status_code == 403


def test_released_task_has_no_old_receipt(team):
    a, _, p, _ = team
    task = p + "/tasks/T1"
    body = {"task_version": 1}
    assert post(a, task + "/start", body, "release").status_code == 200
    assert reassign(a, task, None).status_code == 204
    assert post(a, task + "/start", body, "release").status_code == 409
    assert a.get(task).json()["assignee_id"] is None


def test_report_and_contract_checks(team, engine):
    a, b, p, _ = team
    pid = int(p.split("/")[-1])
    with engine.begin() as db:
        db.execute(text("""
            UPDATE task_dependencies SET contract_ref='different'
            WHERE project_id=:p AND task_id='T3'
        """), {"p": pid})
    assert post(a, p + "/tasks/T3/start", {"task_version": 1}).json()["code"] == "TASK_BLOCKED"
    with engine.begin() as db:
        db.execute(text("""
            UPDATE tasks SET status='DONE' WHERE project_id=:p AND task_id IN ('T2','T3')
        """), {"p": pid})
    repo = p + "/repository"
    assert a.delete(repo, headers=match(a, repo)).status_code == 204
    task = a.get(p + "/tasks/T4").json()
    who = b if task["assignee_id"] == 2 else a
    result = post(who, p + "/tasks/T4/start", {"task_version": 1})
    assert result.json() == {"task_version": 2, "start_sha": None}


def test_pending_target_removed(api):
    a, b = client(api, "leader"), client(api, "member")
    pid, p, _ = pending_srs(a)
    assert a.put(p + "/members/2", headers=NEW).status_code == 204
    tid = post(a, p + "/transfers", {"target_id": 2}).json()["id"]
    tag = a.get(p).json()["members"][1]["resource_etag"]
    assert a.delete(p + "/members/2", headers={"If-Match": tag}).status_code == 204
    assert a.get(p + "/transfers").json() is None
    assert a.put(p + "/members/2", headers=NEW).status_code == 204
    assert post(b, f"{p}/transfers/{tid}/accept").status_code == 409
    assert a.get(p).json()["project_role"] == "LEADER"
    assert any(e["action"] == "TRANSFER_CANCELLED" for e in a.get(p + "/timeline").json())


def test_emergency_assignment_reason_is_teacher_only(team, api, engine):
    """当前与旧版应急转派均隐藏理由，普通组长转派仍可追溯。"""
    leader, member, p, _ = team
    teacher = client(api, "teacher")
    task = p + "/tasks/T1"
    pid = int(p.split("/")[-1])
    assert reassign(leader, task, 2).status_code == 204
    with engine.begin() as db:
        db.execute(text("UPDATE project_members SET active=0 WHERE project_id=:p AND user_id=2"),
                   {"p": pid})
    body = {"assignee_id": 1, "reason": "教师应急说明"}
    assert teacher.put(task + "/assignee", json=body, headers=match(teacher, task)).status_code == 204
    assert leader.put(p + "/members/2", headers=NEW).status_code == 204

    def check():
        for viewer in (leader, member, teacher):
            events = viewer.get(p + "/timeline").json()
            emergency, ordinary = [e for e in events if e["action"] == "ASSIGNEE_CHANGED"]
            assert ordinary["detail"]["reason"] == "调整分工"
            assert emergency["detail"]["assignee_id"] == 1
            if viewer is teacher:
                assert emergency["detail"]["reason"] == body["reason"]
            else:
                assert "reason" not in emergency["detail"]
                assert body["reason"] not in viewer.get(p + "/timeline",
                                                        params={"at": emergency["created_at"]}).text

    check()
    with engine.begin() as db:
        db.execute(text("""
            UPDATE team_events SET detail=JSON_REMOVE(detail,'$.emergency')
            WHERE project_id=:p AND action='ASSIGNEE_CHANGED'
        """), {"p": pid})
    check()
