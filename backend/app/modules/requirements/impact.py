"""开发期联合修订的结构检查、下游范围和基于成员周容量的排期估算。"""
from datetime import date, timedelta
from graphlib import TopologicalSorter
from math import ceil
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import Field, StringConstraints

from app.common.schemas import StrictModel
from app.modules.collaboration.schemas import Identifier, Reason
from app.modules.planning import rules
from app.modules.planning.schemas import Plan
from app.modules.requirements.schemas import Text

Code = Annotated[str, StringConstraints(pattern=r"^[FNAC][1-9][0-9]{0,5}$")]


class Entry(StrictModel):
    id: Code
    kind: Literal["FUNCTIONAL", "CONSTRAINT", "ACCEPTANCE"]
    text: Text
    related_ids: list[Code] = Field(max_length=128)


class Specification(StrictModel):
    title: str
    scope: Text
    items: list[Entry] = Field(min_length=1, max_length=512)
    missing_questions: list[str] = Field(max_length=0)


class Structure(StrictModel):
    kind: Literal["STRUCTURE"]
    requirement_version: Identifier
    plan_version: Identifier
    reason: Reason
    items: list[Entry] = Field(min_length=1, max_length=512)
    plan: Plan


def validate_entries(spec: Specification, old: Specification, version: int) -> dict:
    """课程快照不可编辑，约束和验收的引用必须指向当前功能或约束。"""
    items = {i.id: i for i in spec.items}
    kinds = {"F": "FUNCTIONAL", "N": "CONSTRAINT", "A": "ACCEPTANCE", "C": "ACCEPTANCE"}
    if (len(items) != len(spec.items) or not any(k.startswith("F") for k in items)
            or not any(i.kind == "ACCEPTANCE" for i in spec.items)
            or [i for i in spec.items if i.id.startswith("C")] !=
               [i for i in old.items if i.id.startswith("C")]):
        raise HTTPException(422, "INVALID_COVERAGE")
    for i in spec.items:
        allowed = {"F": "", "N": "F", "A": "FN", "C": "FN"}[i.id[0]]
        if (i.kind != kinds[i.id[0]] or len(set(i.related_ids)) != len(i.related_ids)
                or any(k not in items or k[0] not in allowed for k in i.related_ids)
                or (allowed and not i.related_ids)):
            raise HTTPException(422, "INVALID_COVERAGE")
    return {"mode": "SAMPLE", "author": "req_analyst", "before": old.model_dump(),
            "rounds": [{"role": "arch_planner", "candidate_version": version, "round": 1,
                        "checked_ids": list(items), "verdict": "AGREE",
                        "draft_hash": rules.fingerprint(spec.model_dump()),
                        "summary": "编号、类型、引用及课程标准一致，语义由组长核对。"}]}


def delta(before: Specification, after: Specification, old: Plan, new: Plan) -> tuple[dict, set[str]]:
    """比较两版映射，沿新旧依赖取并集，契约变动保守重验。"""
    items = {i.id: i for i in before.items}
    updated = {i.id: i for i in after.items}
    tasks = {t.id: t for t in old.tasks}
    proposed = {t.id: t for t in new.tasks}
    changed = {key for key in items.keys() | updated.keys() if items.get(key) != updated.get(key)}
    impacted = {key for key in tasks.keys() | proposed.keys() if tasks.get(key) != proposed.get(key)}
    contract = any(getattr(old, k) != getattr(new, k) for k in ("architecture", "interface", "contract_ref"))
    if contract or any(key[0] in "FN" for key in changed):
        impacted.update(tasks.keys() | proposed.keys())
    all_tasks = [*old.tasks, *new.tasks]
    impacted.update(t.id for t in all_tasks if any(c.item_id in changed for c in t.checks))
    while True:
        downstream = {t.id for t in all_tasks if any(d.task_id in impacted for d in t.dependencies)}
        if downstream <= impacted:
            break
        impacted.update(downstream)
    if not impacted and not changed:
        raise HTTPException(422, "NO_CHANGE")
    return {"items": [{"id": k, "before": items[k].model_dump() if k in items else None,
                       "after": updated[k].model_dump() if k in updated else None} for k in sorted(changed)],
            "added": sorted(proposed.keys() - tasks.keys()), "removed": sorted(tasks.keys() - proposed.keys()),
            "modified": sorted(k for k in tasks.keys() & proposed.keys() if tasks[k] != proposed[k]),
            "contract_changed": contract}, impacted


def forecast(plan: Plan, done: set[str], people: list[dict], today: date) -> dict:
    """均摊每周容量，同一成员串行，软边允许并行开始，提交等待全部前置。"""
    capacity = {m["id"]: m["capacity"] for m in people}
    tasks = {t.id: t for t in plan.tasks}
    graph = {t.id: {d.task_id for d in t.dependencies} for t in plan.tasks}
    free, ends, late, unknown = {}, {}, {}, []
    for tid in TopologicalSorter(graph).static_order():
        task = tasks[tid]
        member = task.assignee_id
        if tid in done:
            ends[tid] = 0
            continue
        if not capacity.get(member) or any(ends[k] is None for k in graph[tid]):
            unknown.append(tid)
            ends[tid] = None
            continue
        start = max([free.get(member, 0), *(ends[d.task_id] for d in task.dependencies if d.kind == "HARD")])
        # 用小时为单位向上取整，避免分数日重复向上取整。
        free[member] = start + ceil(task.hours * 168 / capacity[member])
        ends[tid] = max([free[member], *(ends[k] for k in graph[tid])])
        finish = today + timedelta(days=(ends[tid] - 1) // 24)
        if finish > date.fromisoformat(task.due_at):
            late[tid] = (finish - date.fromisoformat(task.due_at)).days
    duration = max(ends.values()) if not unknown else None
    return {"finish": (today + timedelta(days=max(0, (duration - 1) // 24))).isoformat()
            if duration is not None else None, "late_days": late, "unknown": sorted(unknown),
            "hours": sum(t.hours for t in plan.tasks if t.id not in done)}
