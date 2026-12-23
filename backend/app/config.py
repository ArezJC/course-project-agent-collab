import os
from dataclasses import dataclass
from urllib.parse import urlsplit

from sqlalchemy import URL, create_engine


def database():
    url = URL.create(
        "mysql+pymysql", username=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"],
        host=os.environ.get("DB_HOST", "127.0.0.1"), port=int(os.environ.get("DB_PORT", "3306")),
        database=os.environ["DB_NAME"], query={"charset": "utf8mb4"},
    )
    return create_engine(url, isolation_level="READ COMMITTED", pool_pre_ping=True,
                         hide_parameters=True, connect_args={"connect_timeout": 5})


@dataclass(frozen=True)
class Settings:
    origin: str
    demo: bool

    @classmethod
    def load(cls):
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
