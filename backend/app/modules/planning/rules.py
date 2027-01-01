"""本地规则规划与反向复核。角色只返回候选与证据，不直接创建任务。"""
import hashlib
import json
from datetime import UTC, date, datetime, time, timedelta
from graphlib import CycleError, TopologicalSorter

from app.modules.planning.schemas import Check, Edge, Plan, Task


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def week(day: date) -> str:
    return (day - timedelta(days=day.weekday())).isoformat()


def recommend(people, skills, hours, remaining) -> int | None:
    eligible = [m for m in people if remaining[m["id"]] >= hours]
    if not eligible:
        return None
    selected = min(eligible, key=lambda m: (-len(set(skills) & set(m["skills"])),
                                           -remaining[m["id"]], m["id"]))
    remaining[selected["id"]] -= hours
    return selected["id"]


PROOFS = {"SQL": "验证持久化结果与约束", "Python": "核对响应码、编号与事务结果",
          "Vue": "核对界面反馈，失败清空旧编号", "QA": "对照集成响应和数据库记录"}


def local_check(task_id, index, title, skill, item_id, body) -> Check:
    proof = PROOFS[skill]
    return Check(id=f"{task_id}-C{index}", item_id=item_id, text=f"{proof} · {body[:300]}",
                 contribution=f"{title}对 {item_id} 的贡献：{proof}")


def last_day(source: dict) -> date:
    """当前任务按 UTC 日末到期，不把课程截止时间向后取整。"""
    if "deadline" not in source:
        return date.max
    end = datetime.fromisoformat(source["deadline"]).astimezone(UTC)
    return end.date() - timedelta(days=int(end.time() < time(23, 59, 59)))


def generate(source: dict, people: list[dict], today: date) -> Plan:
    due = date.fromisoformat(week(today)) + timedelta(days=11)
    due = min(due, last_day(source))
    remaining = {m["id"]: m["capacity"] for m in people}
    booking = "预约" in source["title"] + source["scope"]
    contract = "reservation-v1" if booking else "record-v1"
    data = "预约记录（设备、时段、编号），有效预约按设备与时段唯一" if booking else "业务记录（编号、内容、版本），按编号和版本条件写入"
    api = "POST /reservations，201 返回预约编号，409 冲突时不返回编号" if booking else "POST /records，201 返回记录编号，409 返回冲突原因"
    specs = [
        ("数据约束", "SQL", 3, "db/schema.sql", []),
        ("提交接口", "Python", 6, "api/submit.py", [("T1", "HARD")]),
        ("提交表单", "Vue", 4, "src/Submit.vue", [("T2", "SOFT")]),
        ("集成验证报告", "QA", 3, "环境、集成版本、请求与响应、数据核验",
         [("T2", "HARD"), ("T3", "HARD")])]
    tasks = []
    for n, (name, skill, hours, delivery, deps) in enumerate(specs, 1):
        key = f"T{n}"
        # 首稿从主验收场景起步，其他场景由需求角色依据完整清单反查。
        primary = next(iter(source["criteria"]))
        checks = [local_check(key, 1, name, skill, primary, source["criteria"][primary])]
        tasks.append(Task(id=key, title=name, skills=[skill], hours=hours, delivery=delivery,
                          type="REPORT" if n == 4 else "SOURCE", due_at=due.isoformat(),
                          assignee_id=recommend(people, [skill], hours, remaining), checks=checks,
                          dependencies=[Edge(task_id=t, kind=kind,
                                             contract_ref=contract if kind == "SOFT" else None)
                                        for t, kind in deps]))
    return Plan(architecture=f"{source['title']}：表单 → 服务 → {data}。约束：{source['constraint'][:180]}",
                interface=api, contract_ref=contract, tasks=tasks)


def issues(plan: Plan, source: dict, people: list[dict], today: date) -> list[str]:
    errors = []
    ids = {t.id for t in plan.tasks}
    if len(ids) != len(plan.tasks):
        errors.append("DUPLICATE_TASK")
    members = {m["id"]: m["capacity"] for m in people}
    graph, used = {}, {}
    for t in plan.tasks:
        def fail(code) -> None:
            errors.append(f"{t.id} {code}")
        try:
            day = date.fromisoformat(t.due_at)
            if day < today or day.year < 1000 or day > last_day(source):
                fail("DEADLINE")
            if t.assignee_id is not None:
                key = (t.assignee_id, week(day))
                used[key] = used.get(key, 0) + t.hours
                if t.assignee_id not in members:
                    fail("MEMBER")
                elif used[key] > members[t.assignee_id]:
                    fail("CAPACITY")
        except ValueError:
            fail("DEADLINE")
        if t.type == "SOURCE" and (t.delivery.startswith("/") or "\\" in t.delivery or
                                   any(p in ("", ".", "..") for p in t.delivery.split("/"))):
            fail("PATH")
        graph[t.id] = set()
        for dep in t.dependencies:
            if dep.task_id not in ids or dep.task_id in graph[t.id] or dep.task_id == t.id:
                fail("DEPENDENCY")
            graph[t.id].add(dep.task_id)
            if dep.contract_ref != (plan.contract_ref if dep.kind == "SOFT" else None):
                fail("CONTRACT")
        seen = set()
        for check in t.checks:
            if (not check.id.startswith(t.id + "-") or check.id in seen or
                    check.item_id not in source["criteria"]
                    or (check.item_id.startswith("C") and source["criteria"][check.item_id] not in check.text)):
                fail("CHECK " + check.id)
            seen.add(check.id)
    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError:
        errors.append("CYCLE")
    return errors


def review(plan: Plan, source: dict, version: int, number: int) -> dict:
    covered = {c.item_id for t in plan.tasks for c in t.checks}
    ids = list(source["criteria"])
    batches = []
    for i in range(0, len(ids), 8):
        assigned = ids[i:i+8]
        missing = [k for k in assigned if k not in covered]
        batches.append({"batch": len(batches)+1, "checked_ids": assigned, "missing": missing,
                        "verdict": "REVISE" if missing else "AGREE"})
    return {"role": "req_analyst", "candidate_version": version, "round": number,
            "source_hash": fingerprint(source), "draft_hash": fingerprint(plan.model_dump()),
            "batches": batches, "verdict": "AGREE" if ids and all(not b["missing"] for b in batches) else "REVISE"}


def propose(
    source: dict, people: list[dict], today: date, version: int, edit: Plan | None,
) -> tuple[Plan, dict, list[str]]:
    """保留初稿与批次证据，人工编辑后的草案只复查，不自动补写。"""
    draft = edit or generate(source, people, today)
    before = draft.model_copy(deep=True)
    rounds = [review(before, source, version, 1)]
    if edit is None and rounds[0]["verdict"] == "REVISE":
        for batch in rounds[0]["batches"]:
            for item_id in batch["missing"]:
                for task in draft.tasks:
                    task.checks.append(local_check(task.id, len(task.checks)+1, task.title,
                                                   task.skills[0], item_id, source["criteria"][item_id]))
        rounds.append(review(draft, source, version, 2))
    errors = issues(draft, source, people, today)
    errors.extend("MISSING " + k for b in rounds[-1]["batches"] for k in b["missing"])
    return draft, {"author": "arch_planner", "mode": "SAMPLE", "before": before.model_dump(),
                   "rounds": rounds}, errors
