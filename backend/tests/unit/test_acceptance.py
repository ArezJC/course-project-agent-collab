"""教师整改清单的传递约束。"""
import pytest
from fastapi import HTTPException

from app.modules.acceptance.service import Decision, validate


def test_hard_and_soft_rework():
    base = {"tasks": [{"task_id": f"T{i}"} for i in range(1, 5)],
            "dependencies": [{"kind": "HARD" if i < 3 else "SOFT", "task_id": f"T{i+1}", "predecessor": f"T{i}"}
                             for i in range(1, 4)],
            "items": [{"item_id": "A1"}], "integration": None}
    body = Decision.model_validate({"stage_version": 4, "decision": "RETURN_FOR_REWORK", "reason": "检查预约",
                                    "evaluations": [{"item_id": "A1", "comment": "缺少接口", "confirmed": False}]})
    for invalid in ([], ["T1"], ["T1", "T2"], ["T3", "T3"], ["T5"]):
        body.rework = invalid
        with pytest.raises(HTTPException) as exc:
            validate(body, base)
        assert exc.value.detail == "REWORK_SCOPE"
    body.rework = ["T1", "T2", "T3"]
    validate(body, base)
    body.rework.append("T4")
    validate(body, base)
