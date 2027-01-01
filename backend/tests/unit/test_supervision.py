"""离线核对引用完整性和规划咨询上限。"""
import pytest

from app.agents import supervision as graph
from app.integrations.llm.metering import ModelStop


@pytest.mark.parametrize("kind", ["DUE", "BLOCKED", "OVERDUE"])
def test_edges(kind):
    calls = []

    def call(step, prompt, data, schema, check):
        calls.append(step.role)
        key = "consultations" if step.name == "consult" else "explanations"
        good = {"risk_id": 1, "advice": "建议"}
        for rows in ([good, good], [dict(good, risk_id=2)]):
            with pytest.raises(ModelStop):
                check(schema.model_validate({key: rows}))
        result = schema.model_validate({key: [good]})
        check(result)
        return result

    graph.execute(call, "EXPLAIN_RISKS", {"risks": [{"risk_id": 1, "kind": kind}]})
    assert calls == ["progress_supervisor"] + (["arch_planner"] if kind == "BLOCKED" else [])


def test_reject_false_comparison():
    ref = {"item_id": "A1", "task_id": "T1", "difference": "MISSING"}
    for change in ({"difference": "UNCHANGED"}, {"task_id": "T2"}, {"item_id": "A2"}):
        output = graph.Assessment.model_validate({"findings": [{**ref, **change, "note": "核验"}]})
        with pytest.raises(ModelStop):
            graph.validate(output, {"comparisons": [ref]})
