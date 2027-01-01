"""以正式 Markdown 为唯一来源生成无宏、无外链、可按版本重建的 DOCX。"""
import io
import re
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

KINDS = {"SRS", "ARCHITECTURE", "WEEKLY", "ACCEPTANCE"}
MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TYPES = """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml"
 ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
RELS = """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Target="word/document.xml"
 Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>
</Relationships>"""


def paragraph(line: str) -> str:
    """只解释标题、无序列表及空行，正文按文字转义。"""
    title = re.match(r"^(#{1,3}) (.+)", line)
    if title:
        level = len(title[1])
        line = title[2]
        props = (f'<w:keepNext/><w:spacing w:before="240" w:after="140"/>'
                 f'<w:outlineLvl w:val="{level-1}"/>')
        style = f'<w:b/><w:color w:val="17365D"/><w:sz w:val="{40-level*4}"/>'
    else:
        props = '<w:spacing w:after="90" w:line="340" w:lineRule="auto"/>'
        if line.startswith("- "):
            props += '<w:ind w:left="400" w:hanging="300"/>'
            line = "• " + line[2:]
        style = '<w:sz w:val="22"/>'
    content = escape(re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\ufffe\uffff]", "�", line))
    return (f"<w:p><w:pPr>{props}</w:pPr><w:r><w:rPr>{style}</w:rPr>"
            f'<w:t xml:space="preserve">{content}</w:t></w:r></w:p>')


def render(markdown: str) -> bytes:
    """固定 ZIP 条目时间戳，保证同版本重复导出字节一致。"""
    body = "".join(paragraph(line) for line in markdown.splitlines())
    document = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f'<w:body>{body}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '</w:sectPr></w:body></w:document>')
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, value in (("[Content_Types].xml", TYPES), ("_rels/.rels", RELS),
                            ("word/document.xml", document)):
            archive.writestr(ZipInfo(name), value.encode(), compress_type=ZIP_DEFLATED)
    return buffer.getvalue()
