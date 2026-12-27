import os
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    origin: str
    demo: bool

    @classmethod
    def load(cls) -> "Settings":
        origin = os.environ["APP_ORIGIN"]
        parts = urlsplit(origin)
        mode = os.getenv("APP_MODE", "standard")
        if (mode not in ("standard", "demo") or not parts.hostname or parts.username
                or parts.scheme not in ("https", "http") or origin != f"{parts.scheme}://{parts.netloc}"):
            raise ValueError("检查 APP_MODE 与 APP_ORIGIN")
        if mode == "demo":
            if parts.hostname != "127.0.0.1" or not os.environ["DB_NAME"].startswith("cpac_demo_"):
                raise ValueError("演示模式仅支持本地隔离库")
        elif parts.scheme != "https":
            raise ValueError("标准模式要求 HTTPS")
        return cls(origin, mode == "demo")
