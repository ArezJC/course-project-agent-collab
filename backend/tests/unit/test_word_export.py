"""冻结正文和 Word 输出的一致性。"""
import io
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring

from app.modules.documents.word import render


def test_reproducible_literal_content():
    text = "# 报告 v2\n\n## A2\n- <外部> & 请求\n[链接](https://example.org)"
    data = render(text)
    assert data == render(text)
    with ZipFile(io.BytesIO(data)) as package:
        assert set(package.namelist()) == {"word/document.xml", "[Content_Types].xml", "_rels/.rels"}
        for name in package.namelist():
            fromstring(package.read(name))
        body = "".join(fromstring(package.read("word/document.xml")).itertext())
        assert body == "报告 v2A2• <外部> & 请求[链接](https://example.org)"
