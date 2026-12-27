"""只读取已确认提交的普通文本文件，建立无历史、无执行权限的可重复快照。"""
import io
import re
import unicodedata
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from app.integrations.github import SHA, run
from app.integrations.rustfs import MAX_BYTES

MAX_FILE = 2 * 1024 * 1024
SECRETS = re.compile(
    r"sk-[\w-]{12,}|gh[pousr]_\w{12,}|github_pat_|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"bearer\s+\S+|(?:api[_-]?key|password|token|secret|密码|密钥|令牌)[\"']?\s*[:：=]\s*\S+|"
    r"[a-z][a-z0-9+.-]{0,20}://[^/\s]+@|AKIA[A-Z0-9]{16}", re.I)


class UnsafeTree(Exception):
    """内容不满足演示快照策略。"""


def safe_path(path: str) -> str:
    """同时防止解压时的大小写、Unicode 和常见平台路径歧义。"""
    key = unicodedata.normalize("NFKC", path).casefold()
    if (len(path.encode()) > 240 or len(path.split("/")) > 16
            or key.count("/") != path.count("/") or re.search(r'[\\:*?"<>|]', key)
            or not key.isprintable() or SECRETS.search(key)):
        raise UnsafeTree
    for part in key.split("/"):
        if (not part or part.endswith((" ", ".")) or part.startswith((".env", ".ssh"))
                or part in {".git", ".gitmodules", ".git-credentials", ".netrc", ".npmrc", ".pypirc", "credentials"}
                or part.endswith((".key", ".pem", ".p12", ".pfx"))
                or re.match(r"^(id_(rsa|dsa|ecdsa|ed25519)|con|prn|aux|nul|com\d|lpt\d)(\.|$)", part)):
            raise UnsafeTree
    return key


def build(cwd: Path, sha: str, deadline: float) -> bytes:
    """先限制清单与声明长度，再逐个按对象标识读取内容。"""
    if not SHA.fullmatch(sha):
        raise UnsafeTree
    tree = run(["git", "ls-tree", "-rlz", sha], cwd, [], deadline)
    entries = tree.removesuffix(b"\0").split(b"\0")
    if not tree or len(entries) > 300:
        raise UnsafeTree
    buf = io.BytesIO()
    seen: set[str] = set()
    directories: set[str] = set()
    with ZipFile(buf, "w") as archive:
        for entry in entries:
            meta, _, name = entry.partition(b"\t")
            mode, kind, oid, length = meta.split()
            if mode not in (b"100644", b"100755") or kind != b"blob" or int(length) > MAX_FILE:
                raise UnsafeTree
            try:
                path = name.decode()
                key = safe_path(path)
                segments = key.split("/")
                parents = {"/".join(segments[:i]) for i in range(1, len(segments))}
                if (key in seen or key in directories or parents & seen
                        or buf.tell() + int(length) > MAX_BYTES):
                    raise UnsafeTree
                directories.update(parents)
                seen.add(key)
                raw = run(["git", "cat-file", "blob", oid.decode()], cwd, [], deadline, limit=MAX_FILE)
                content = raw.decode("utf-8-sig")
            except UnicodeError:
                raise UnsafeTree from None
            if (len(raw) != int(length) or "\0" in content or SECRETS.search(content)
                    or content.lstrip().startswith("version https://git-lfs.github.com/spec/")):
                raise UnsafeTree
            archive.writestr(ZipInfo(path), raw)
    if buf.tell() > MAX_BYTES:
        raise UnsafeTree
    return buf.getvalue()
