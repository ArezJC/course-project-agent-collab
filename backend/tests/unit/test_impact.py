"""开发期变更对依赖、产能和课程标准的影响。"""
from datetime import date

import pytest
from fastapi import HTTPException

from app.modules.planning.schemas import Check, Edge, Plan, Task
from app.modules.requirements.impact import Entry, Specification, delta, forecast, validate_entries

TODAY = date(2027, 1, 1)


def sample() -> Plan:
    tasks = []
    for n in range(1, 4):
        tasks.append(Task(id=f"T{n}", title="核验", type="REPORT", delivery="报告", hours=4,
                          skills=["QA"], assignee_id=n, due_at="2027-01-01",
                          dependencies=[Edge(task_id=f"T{n-1}", kind="HARD")] if n > 1 else [],
                          checks=[Check(id=f"T{n}-C1", item_id="A1", text="验证", contribution="测试")]))
    return Plan(architecture="分层", interface="查询", contract_ref="v1", tasks=tasks)


def test_forecast_capacity_and_dependency():
    people = [{"id": n, "capacity": 28} for n in (1, 2, 3)]
    plan = sample()
    assert forecast(plan, set(), people, TODAY)["late_days"] == {"T2": 1, "T3": 2}
    plan.tasks[1].dependencies[0] = Edge(task_id="T1", kind="SOFT", contract_ref="v1")
    assert forecast(plan, set(), people, TODAY)["finish"] == "2027-01-02"
    plan.tasks[1].assignee_id = 1
    assert forecast(plan, set(), people, TODAY)["finish"] == "2027-01-03"
    assert forecast(plan, {"T1"}, people, TODAY)["hours"] == 8
    plan.tasks[1].assignee_id = None
    unknown = forecast(plan, set(), people, TODAY)
    assert unknown["unknown"] == ["T2", "T3"] and unknown["finish"] is None


def test_course_snapshot_and_downstream():
    spec = Specification(title="核验", scope="查询", missing_questions=[], items=[
        Entry(id="F1", kind="FUNCTIONAL", text="查询", related_ids=[]),
        Entry(id="C1", kind="ACCEPTANCE", text="课程标准", related_ids=["F1"])])
    changed = spec.model_copy(deep=True)
    changed.items[1].text = "绕过标准"
    with pytest.raises(HTTPException):
        validate_entries(changed, spec, 2)
    plan = sample()
    edited = plan.model_copy(deep=True)
    edited.tasks[0].delivery = "新报告"
    diff, impact = delta(spec, spec, plan, edited)
    assert diff["modified"] == ["T1"] and impact == {"T1", "T2", "T3"}
