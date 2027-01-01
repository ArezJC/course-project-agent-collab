"""在有资源上限的独立进程中检查报告，默认只返回定位信息，授权复核可提取章节短句。"""
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TYPES = {"docx": DOCX, "pdf": "application/pdf", "zip": "application/zip"}
MAX_TEXT = 500_000
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class InvalidReport(Exception):
    """格式或安全边界不符合要求，禁止创建交付记录。"""


def sections(delivery: str) -> list[str]:
    return [s.strip() for s in re.split(r"[、,，;；\n]", delivery) if s.strip()]


def docx(raw: bytes) -> tuple[list[str], bool]:
    """核对 OOXML 包、主文档内容类型、外部关系及普通段落。"""
    if not raw.startswith(b"PK\x03\x04"):
        raise InvalidReport
    with zipfile.ZipFile(io.BytesIO(raw)) as fs:
        entries = fs.infolist()
        if (len(entries) > 512 or len(set(fs.namelist())) != len(entries)
                or sum(f.file_size for f in entries) > 24 * 1024 * 1024):
            raise InvalidReport
        uncertain = False
        for f in entries:
            path = f.filename.casefold()
            if (f.flag_bits & 1 or path.startswith("/") or ".." in path.split("/") or "\\" in path
                    or f.external_attr >> 28 == 10 or path.endswith((".bin", ".exe", ".js"))
                    or path.startswith(("word/embeddings/", "word/activex/"))
                    or f.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                raise InvalidReport
            if path.startswith("word/media/"):
                uncertain = True
            if path.endswith(".rels"):
                root = ElementTree.fromstring(fs.read(f), forbid_dtd=True)
                if any(x.get("TargetMode", "").lower() == "external" for x in root):
                    raise InvalidReport
        types = ElementTree.fromstring(fs.read("[Content_Types].xml"), forbid_dtd=True)
        if not any(x.get("PartName") == "/word/document.xml" and
                   x.get("ContentType") == DOCX + ".main+xml" for x in types):
            raise InvalidReport
        rels = ElementTree.fromstring(fs.read("_rels/.rels"), forbid_dtd=True)
        if not any(x.get("Target", "").lstrip("/") == "word/document.xml"
                   and x.get("Type", "").endswith("/officeDocument") for x in rels):
            raise InvalidReport
        root = ElementTree.fromstring(fs.read("word/document.xml"), forbid_dtd=True)
        if root.tag != WORD + "document" or root.find(WORD + "body") is None:
            raise InvalidReport
        if any(x.tag in (WORD+"altChunk", WORD+"object", WORD+"instrText") for x in root.iter()):
            raise InvalidReport
        paragraphs = ["".join(t.text or "" for t in p.iter(WORD + "t"))
                      for p in root.iter(WORD + "p")]
        return paragraphs, uncertain or not any(t.strip() for t in paragraphs)


def poppler(args: list[str], raw: bytes) -> tuple[bytes, bool]:
    with tempfile.TemporaryFile() as output:
        proc = subprocess.run(args, input=raw, stdout=output, stderr=subprocess.PIPE,
                              timeout=4, check=False)
        output.seek(0)
        return output.read(2_000_001), bool(proc.returncode or proc.stderr)


def pdf(raw: bytes) -> tuple[list[str], bool]:
    if (not re.match(rb"%PDF-\d\.\d", raw) or not raw.rstrip().endswith(b"%%EOF")
            or re.search(rb"/(?:JavaScript|JS|Launch|EmbeddedFile|OpenAction|Encrypt)\b", raw)):
        raise InvalidReport
    info, warning = poppler(["pdfinfo", "-"], raw)
    match = re.search(rb"^Pages:\s+(\d+)", info, re.M)
    if not match or not 1 <= int(match[1]) <= 120:
        raise InvalidReport
    data, failed = poppler(["pdftotext", "-enc", "UTF-8", "-", "-"], raw)
    pages = data.decode(errors="replace").removesuffix("\f").split("\f")
    uncertain = (warning or failed or len(pages) != int(match[1]) or b"/Image" in raw
                 or any(not p.strip() or "\ufffd" in p for p in pages))
    return pages, uncertain


def inspect_report(fmt: str, raw: bytes, delivery: str, excerpts: bool = False) -> dict:
    """限制页数、文本和内存。完整性存疑时不得以缺章判定失败。"""
    parts, uncertain = docx(raw) if fmt == "docx" else pdf(raw)
    required = sections(delivery)
    if sum(map(len, parts)) > MAX_TEXT or not required:
        uncertain = True
    locations = {}
    snippets = []
    for i, part in enumerate(parts, 1):
        for line in part.splitlines():
            title = re.sub(r"^\s*(?:第[一二三四五六七八九十百\d]+章|[\d.]+[、. ]?)?\s*", "", line)
            title = re.split(r"[:：]", title, maxsplit=1)[0].strip()
            if title in required:
                if title not in locations and excerpts:
                    # 仅取章节标题同一行的说明，不拼入其余段落或整页。
                    snippets.append({"section": title, "position": i, "text": line.strip()[:240],
                                     "truncated": len(line.strip()) > 240})
                locations.setdefault(title, i)
    missing = [s for s in required if s not in locations]
    # 没有可靠章节结构时保留原件交人工，不把提取失败当作缺章。
    if not locations or any(s in part for s in missing for part in parts):
        uncertain = True
    return {**({"snippets": snippets} if excerpts and not uncertain and not missing else {}),
            "unit": "paragraph" if fmt == "docx" else "page", "locations": locations,
            "missing": [] if uncertain else missing, "uncertain": uncertain}


def inspect_isolated(fmt: str, raw: bytes, delivery: str, *, excerpts: bool = False) -> dict:
    """不继承数据库、模型或外部集成凭据。解析程序通过标准输入读取原件。"""
    if fmt not in ("pdf", "docx") or not 0 < len(raw) <= 10 * 1024 * 1024:
        raise InvalidReport
    args = ["prlimit", "--as=402653184", "--cpu=6", "--fsize=2097152", "--",
            sys.executable, "-I", str(Path(__file__).resolve()), fmt, str(int(excerpts))]
    try:
        result = subprocess.run(args, input=json.dumps(delivery).encode()+b"\n"+raw,
                                capture_output=True, timeout=10, env={"PATH": os.defpath, "LANG": "C"})
    except (subprocess.TimeoutExpired, OSError):
        raise InvalidReport from None
    if result.returncode:
        raise InvalidReport
    return json.loads(result.stdout)


if __name__ == "__main__":
    try:
        spec = json.loads(sys.stdin.buffer.readline())
        content = sys.stdin.buffer.read()
        print(json.dumps(inspect_report(sys.argv[1], content, spec, sys.argv[2] == "1")))
    except (DefusedXmlException, ParseError, KeyError, ValueError, zipfile.BadZipFile, InvalidReport):
        sys.exit(2)
