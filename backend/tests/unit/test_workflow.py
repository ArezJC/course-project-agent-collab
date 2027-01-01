"""使用注入节点验证 LangGraph 的分支、并发边界和校验，不启动网络客户端。"""
import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest
from langsmith import get_tracing_context

from app.agents import requirements, workflow
from app.integrations.llm.metering import ModelStop

PROJECT = SimpleNamespace(title="设备预约", initial_requirement="预约同一设备")
DRAFT = requirements.Content(F1="选择设备", N1="先到先得", A1="预约成功", A2="冲突提示")
IDS = ["F1", "N1", "A1", "A2"]


def opinion(ids, verdict="AGREE"):
    return requirements.Review(checked_ids=ids, verdict=verdict, summary="逐项复核",
                               findings=[] if verdict != "REVISE" else [
                                   {"item_id": ids[0], "issue": "缺项", "suggestion": "补全"}])


def invoke(verdicts, *, ask=False, edit=False, size=4, parallelism=1, barrier=None):
    calls = []

    def call(step, prompt, data, schema, check):
        assert get_tracing_context()["enabled"] is False
        calls.append(step)
        if step.name == "ask":
            return schema(questions=["如何处理冲突？"])
        if step.name == "check":
            if barrier:
                barrier.wait(timeout=3)
            result = opinion(data.get("assigned_ids", IDS), verdicts[step.round-1])
            check(result)
            return result
        assert (step.name == "revise") == ("review" in data)
        return DRAFT

    context = {"version": 2, "ask": ask}
    if edit:
        context["draft"] = DRAFT.draft(PROJECT).model_dump()
    return workflow.execute(call, PROJECT, [], context, size=size, parallelism=parallelism), calls


def test_questions_and_manual_revision(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    result, calls = invoke([], ask=True)
    assert result["status"] == "NEEDS_HUMAN" and result["questions"] and len(calls) == 1
    edited, calls = invoke(["AGREE"], edit=True)
    assert edited["status"] == "SUCCEEDED" and [c.role for c in calls] == ["arch_planner"]


@pytest.mark.parametrize(("verdicts", "status"), [
    (["AGREE"], "SUCCEEDED"), (["ESCALATE"], "NEEDS_HUMAN"),
    (["REVISE", "AGREE"], "SUCCEEDED"), (["REVISE", "REVISE"], "NEEDS_HUMAN")])
def test_bounded_revision(verdicts, status):
    result, calls = invoke(verdicts)
    assert [c.role for c in calls] == ["req_analyst", "arch_planner"]*len(verdicts)
    assert result["status"] == status
    assert [r["verdict"] for r in result["rounds"]] == verdicts


def test_parallel_and_serial_have_same_coverage():
    serial, serial_calls = invoke(["AGREE"], size=2)
    parallel, parallel_calls = invoke(["AGREE"], size=2, parallelism=2, barrier=threading.Barrier(2))
    assert len(serial_calls) == len(parallel_calls) == 3
    assert parallel["rounds"] == serial["rounds"]
    assert parallel["rounds"][0]["checked_ids"] == IDS


@pytest.mark.parametrize("fault", ["missing", "duplicate", "revision", "round", "draft_hash", "coverage"])
def test_reject_invalid_batches(fault):
    draft = DRAFT.draft(PROJECT)
    batches = [IDS[:2], IDS[2:]]
    rows = [workflow.Opinion(i, 1, 2, workflow.fingerprint(draft.model_dump()), opinion(ids))
            for i, ids in enumerate(batches, 1)]
    if fault == "missing":
        rows.pop()
    elif fault == "duplicate":
        rows[1] = rows[0]
    elif fault == "coverage":
        rows[1] = replace(rows[1], result=opinion(["A1"]))
    else:
        rows[1] = replace(rows[1], **{fault: "wrong" if fault == "draft_hash" else 3})
    with pytest.raises(ModelStop, match="INVALID_REVIEW"):
        workflow.combine(rows, batches, draft, 2, 1)


def test_revision_checks_both_batches_again():
    result, calls = invoke(["REVISE", "AGREE"], size=2, parallelism=2)
    assert result["status"] == "SUCCEEDED" and len(calls) == 6
    assert [r["checked_ids"] for r in result["rounds"]] == [IDS, IDS]
    assert len({step.key for step in calls}) == len(calls)


def test_course_constraints_are_checked_in_separate_batch():
    course = {"criteria": [{"id": "C1", "text": "一次预约只分配一个编号"}],
              "deadline": "2099-01-01T00:00:00Z"}
    batches = []

    def call(step, prompt, data, schema, check):
        assert data["course"] == course
        if step.name == "draft":
            return DRAFT
        batches.append(data["assigned_ids"])
        value = opinion(data["assigned_ids"])
        check(value)
        return value

    result = workflow.execute(call, PROJECT, [], {"version": 1, "ask": False, "course": course})
    assert result["status"] == "SUCCEEDED" and batches == [IDS, ["C1"]]
    assert result["draft"].items[-1].text == course["criteria"][0]["text"]
    assert result["rounds"][0]["checked_ids"] == [*IDS, "C1"]
