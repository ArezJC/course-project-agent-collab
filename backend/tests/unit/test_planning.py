from datetime import date

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.agents import planning
from app.modules.planning.rules import issues, propose, recommend, review
from app.modules.planning.schemas import Edge, Plan
from app.modules.requirements.changes import update_prompt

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


def test_edited_plan_requires_all_review_batches():
    draft, _, errors = propose(SOURCE, PEOPLE, DAY, 1, None)
    assert not errors
    context = {"source": SOURCE, "team": PEOPLE, "version": 2, "today": DAY.isoformat(),
               "edit": draft.model_dump()}
    batches = []

    def check_batch(step, prompt, data, schema, check):
        assert step.name == "check" and step.role == "req_analyst"
        assert data["plan"] == context["edit"] and data["candidate_version"] == 2
        batches.append(data["assigned_ids"])
        answer = schema(checked_ids=data["assigned_ids"], verdict="AGREE", summary="核对本批检查")
        check(answer)
        return answer

    result = planning.execute(check_batch, context)
    assert not result["errors"] and result["draft"] == context["edit"]
    assert [len(batch) for batch in batches] == [8, 8, 5]
    assert [key for batch in batches for key in batch] == list(SOURCE["criteria"])
    proof = result["review"]
    planning.validate(draft, SOURCE, 2, proof)
    first, second, third = proof["opinions"][0]
    for invalid in ([first, third], [first, first, third], [second, first, third]):
        with pytest.raises(ValueError):
            planning.validate(draft, SOURCE, 2, {**proof, "opinions": [invalid]})


def test_prompt_limit_preserves_entire_check():
    original = "核对 1 次成功、19 次冲突和数据库唯一记录"
    prompt = "请" * (500 - len(original) - len("\n界面提示："))
    assert update_prompt(original, "冲突", prompt) == original + "\n界面提示：" + prompt
    with pytest.raises(HTTPException) as error:
        update_prompt(original + "。", "冲突", prompt)
    assert (error.value.status_code, error.value.detail) == (422, "INPUT_LIMIT")
