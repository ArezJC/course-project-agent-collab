"""只支持本地演示用的模型选项，不执行 shell、插值或向上搜索文件。"""
import getpass
import os
import re
import stat
import tempfile
import warnings
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
KEY = "DEEPSEEK_API_KEY"
OPTIONS = {KEY, "CPAC_MODEL_MODE", "CPAC_MODEL_SCOPE",
           "CPAC_MODEL_GLOBAL_TOKENS", "CPAC_MODEL_PROJECT_TOKENS"}


def read_file(path: Path) -> str | None:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)):
                raise ValueError("backend/.env 必须是本用户的独立普通文件，权限应为 600 或 400")
            data = stream.read(16385)
            if len(data) > 16384:
                raise ValueError("backend/.env 过大")
            return data.decode("utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError):
        raise ValueError("无法安全读取 backend/.env，请检查文件类型、权限和 UTF-8 编码") from None


def parse(content: str) -> dict[str, str]:
    values = {}
    for number, line in enumerate(content.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, sep, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if len(value) >= 2 and value[0] in ("'", '"') and value[-1] == value[0]:
            value = value[1:-1]
        if (not sep or name not in OPTIONS or name in values
                or any(not 33 <= ord(c) <= 126 for c in value)):
            raise ValueError(f"backend/.env 第 {number} 行格式无效、字段不支持或重复")
        values[name] = value
    return values


def load(path: Path, *, deepseek: bool = False) -> dict[str, str]:
    values = parse(read_file(path) or "")
    # 显式启动参数优先于当前进程，其次才是本工作树的文件。
    values.update({key: os.environ[key] for key in OPTIONS if key in os.environ})
    if deepseek:
        values["CPAC_MODEL_MODE"] = "REAL"
        values.setdefault("CPAC_MODEL_SCOPE", "FICTIONAL_SRS")
    if values.get("CPAC_MODEL_MODE") == "REAL" and not values.get(KEY, "").strip():
        raise ValueError("缺少 DeepSeek 密钥，请先运行 local.py set-key")
    return values


def set_key(path: Path) -> None:
    original = read_file(path)
    if parse(original or "").get(KEY):
        raise ValueError("backend/.env 已保存密钥，未覆盖")
    # 禁止 getpass 在没有可用终端时回退到明文输入。
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass("请输入 DeepSeek API Key（不回显）> ").strip()
        except (getpass.GetPassWarning, EOFError):
            raise ValueError("请在本机交互终端运行 set-key") from None
    if not re.fullmatch(r"[A-Za-z0-9_.=-]{8,512}", key):
        raise ValueError("密钥为空或格式无效，未保存")
    lines = [line for line in (original or "").splitlines() if line.partition("=")[0].strip() != KEY]
    content = "\n".join([*lines, f"{KEY}={key}", ""])
    if original is not None:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".env.bak.", delete=False) as backup:
            backup.write(original)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".env.tmp.", delete=False) as out:
        tmp = Path(out.name)
        try:
            os.fchmod(out.fileno(), 0o600)
            out.write(content)
            out.flush()
            os.fsync(out.fileno())
            if read_file(path) != original:
                raise ValueError("backend/.env 已发生变化，请重新检查")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    if parse(read_file(path) or "").get(KEY) != key:
        raise ValueError("保存后校验失败")
