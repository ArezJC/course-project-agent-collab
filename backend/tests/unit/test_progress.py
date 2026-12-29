"""规则边界与统计周。"""
from datetime import datetime, timedelta

import pytest

from app.modules.progress.inspections import classify
from app.modules.progress.weekly import period

AT = datetime(2026, 12, 27, 16)


@pytest.mark.parametrize("seconds, status, expected", [
    (0, "TODO", "DUE"), (86400, "TODO", "DUE"), (86401, "TODO", None),
    (1, "IN_PROGRESS", None), (-1, "PENDING_REVIEW", "OVERDUE"), (-1, "DONE", None),
])
def test_window(seconds, status, expected):
    result = classify(status, AT+timedelta(seconds=seconds), AT, [])
    assert result == ({expected: []} if expected else {})


def test_parallel():
    soft = {"predecessor": "T1", "blocks_start": False, "blocks_submit": True}
    assert not classify("TODO", None, AT, [soft])
    assert classify("IN_PROGRESS", None, AT, [soft]) == {"BLOCKED": ["T1"]}
    assert classify("TODO", None, AT, [{**soft, "blocks_start": True}]) == {"BLOCKED": ["T1"]}


def test_course_week():
    assert period(AT, "Asia/Shanghai") == ("2026-12-28", AT)
    assert period(AT, "UTC")[0] == "2026-12-21"
