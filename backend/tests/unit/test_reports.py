import pytest

from app.modules.delivery.reports import InvalidReport, inspect_isolated
from tests.delivery_files import docx, pdf


def test_section_positions_and_uncertainty():
    result = inspect_isolated("docx", docx("环境", "虚构设备", "步骤"), "环境、步骤、结果")
    assert result["locations"] == {"环境": 1, "步骤": 3} and result["missing"] == ["结果"]
    page = inspect_isolated("pdf", pdf(), "Results")
    assert page["locations"] == {"Results": 1} and not page["uncertain"]
    blank = inspect_isolated("pdf", pdf(""), "环境、步骤")
    assert blank["uncertain"] and not blank["missing"]


@pytest.mark.parametrize("fmt,raw", [
    ("pdf", b"%PDF-1.4\nfake\n%%EOF"), ("docx", pdf()), ("docx", docx("结果", extra="../x")),
    ("docx", docx("结果", extra="word/vbaProject.bin")), ("pdf", docx("结果")),
    ("docx", b"PK\x03\x04junk"),
])
def test_no_disguised_or_active_report(fmt, raw):
    with pytest.raises(InvalidReport):
        inspect_isolated(fmt, raw, "环境、步骤")
