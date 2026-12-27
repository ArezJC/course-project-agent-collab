from datetime import date
import pytest
from pydantic import ValidationError
from app.modules.planning.rules import issues, propose, recommend, review
from app.modules.planning.schemas import Edge, Plan

DAY = date(2026, 12, 28)
SOURCE = {"title": "实验室预约", "scope": "测试", "constraint": "唯一",
          "criteria": {f"A{i}": f"验收 {i}" for i in range(1, 22)}}
PEOPLE = [{"id": 1, "skills": ["SQL"], "capacity": 8}]


def test_capacity_skills_graph():
    team = PEOPLE + [{"id": 2, "skills": ["QA"], "capacity": 12}]
    remaining = {1: 8, 2: 12}
    assert recommend(team, ["SQL"], 3, remaining) == 1
    assert recommend(team, ["Vue"], 6, remaining) == 2
    assert recommend(team, ["Vue"], 8, remaining) is None
    plan, _, errors = propose(SOURCE, PEOPLE, DAY, 1, None)
    assert not errors and plan.tasks[1].assignee_id is None
    plan.tasks[1].assignee_id = 1
    plan.tasks[0].dependencies.append(Edge(task_id="T3", kind="HARD"))
    plan.tasks[2].dependencies[0].contract_ref = "wrong"
    plan.tasks[3].due_at = "2026-02-30"
    plan.tasks[3].dependencies.append(Edge(task_id="T8", kind="HARD"))
    assert {"T2 CAPACITY", "CYCLE", "T3 CONTRACT", "T4 DEADLINE", "T4 DEPENDENCY"} <= set(
        issues(plan, SOURCE, PEOPLE, DAY))
    for h in (1, 9, True):
        data = plan.model_dump()
        data["tasks"][0]["hours"] = h
        with pytest.raises(ValidationError):
            Plan.model_validate(data)


def test_reverse_batches():
    plan, proof, errors = propose(SOURCE, PEOPLE, DAY, 1, None)
    first, final = proof["rounds"]
    assert not errors
    assert [k for b in first["batches"] for k in b["missing"]] == [f"A{i}" for i in range(2, 22)]
    assert all(not b["missing"] for b in final["batches"])
    assert [len(b["checked_ids"]) for b in final["batches"]] == [8, 8, 5]
    assert review(plan, SOURCE, 1, 2) == final
    for t in plan.tasks:
        t.checks[1].item_id = "A1"
    _, proof, errors = propose(SOURCE, PEOPLE, DAY, 2, plan)
    assert errors == ["MISSING A2"] and proof["rounds"][0]["verdict"] == "REVISE"
