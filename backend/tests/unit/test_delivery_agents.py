"""交付子图和证据裁剪仅使用内存虚构资料，不发网络请求。"""
import pytest
from langsmith import get_tracing_context
from pydantic import ValidationError

from app.agents import delivery
from app.integrations.llm.metering import ModelStop
from app.modules.delivery.reports import inspect_isolated
from tests.delivery_files import docx, pdf


def test_only_approved_section_lines():
    raw = docx("环境：本地", "未选择的内容", "响应：" + "一" * 300, "响应：不重复")
    assert "snippets" not in inspect_isolated("docx", raw, "环境、响应")
    material = inspect_isolated("docx", raw, "环境、响应", excerpts=True)
    first, second = material["snippets"]
    assert first == {"section": "环境", "position": 1, "text": "环境：本地", "truncated": False}
    assert second["position"] == 3 and len(second["text"]) == 240 and second["truncated"]
    assert "snippets" not in inspect_isolated("docx", raw, "环境、结果", excerpts=True)
    assert inspect_isolated("pdf", pdf("Results: missing"), "Results", excerpts=True)["snippets"] == [
        {"section": "Results", "position": 1, "text": "Results: missing", "truncated": False}]


def test_graph_checks_exact_references():
    ids = ["T4-C1", "T4-C2"]
    data = {"checks": [{"check_id": key} for key in ids], "snippets": [{"section": "环境"}]}
    findings = [{"check_id": key, "section": "环境", "observation": "UNKNOWN",
                 "reason": "未定位", "suggestion": "补齐"} for key in ids]

    def send(step, prompt, material, schema, check):
        assert get_tracing_context()["enabled"] is False and step.role == "quality_reviewer"
        result = schema(findings=findings)
        check(result)
        return result

    assert delivery.execute(send, "REVIEW_REPORT", data)["findings"] == findings
    first, second = findings
    for bad in ([first], [first, first], [second, first], [first, {**second, "section": "未知"}]):
        with pytest.raises(ModelStop, match="INVALID_REVIEW"):
            delivery.validate(delivery.Findings(findings=bad), data)
    with pytest.raises(ValidationError):
        delivery.Findings(findings=findings, verdict="PASS")
    with pytest.raises(ModelStop, match="INVALID_REVIEW"):
        delivery.validate(delivery.Reference(check_id="T4-C2", reference="示例", explanation="说明",
                                             verification="测试"), {"check": data["checks"][0]})


def test_unapproved_action_never_calls_provider():
    with pytest.raises(ModelStop, match="MODEL_SCOPE"):
        delivery.execute(lambda *args: pytest.fail("禁止外发"), "GENERATE_PLAN", {})
