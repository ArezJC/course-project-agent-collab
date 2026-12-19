import os
from dataclasses import dataclass
from urllib.parse import SplitResult, urlsplit

from sqlalchemy.engine import URL, make_url


def _effective_port(origin: SplitResult) -> int:
    try:
        port = origin.port
    except ValueError as exc:
        raise ValueError("APP_ORIGIN must have a valid port") from exc
    if port == 0 or origin.netloc.endswith(":"):
        raise ValueError("APP_ORIGIN must have a valid port")
    return port if port is not None else (443 if origin.scheme == "https" else 80)


def app_environment() -> str:
    mode = os.environ.get("APP_ENV", "production")
    if mode not in {"production", "local_demo", "test"}:
        raise ValueError("unsupported APP_ENV")
    return mode


def database_url(mode: str) -> URL:
    # API 和 Alembic 共用同一隔离规则，迁移无需加载会话密钥。
    value = make_url(os.environ["DATABASE_URL"])
    if value.drivername != "mysql+pymysql" or not value.database:
        raise ValueError("DATABASE_URL must be a named mysql+pymysql database")
    if "db" in value.query or "database" in value.query:
        raise ValueError("DATABASE_URL must specify the database only in the path")
    if mode == "production" and value.database.lower().endswith(("_demo", "_test")):
        raise ValueError("production cannot use a demo or test database")
    if mode == "local_demo" and not value.database.endswith("_demo"):
        raise ValueError("local_demo requires a dedicated database ending in _demo")
    if mode == "test" and not value.database.endswith("_test"):
        raise ValueError("test requires a dedicated database ending in _test")
    return value


@dataclass(frozen=True)
class Settings:
    database: URL
    origin: str
    environment: str
    secret: bytes
    ttl: int

    @property
    def secure_cookie(self) -> bool:
        return self.origin.startswith("https://")

    @property
    def session_cookie_name(self) -> str:
        if self.environment == "production":
            return "course_session"
        # Browsers share cookies across ports on a host; each dev instance reads its own name.
        return f"course_session_{_effective_port(urlsplit(self.origin))}"

    @classmethod
    def from_env(cls) -> "Settings":
        mode = app_environment()
        origin = os.environ["APP_ORIGIN"]
        parsed = urlsplit(origin)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username or parsed.password or parsed.path
                or parsed.query or parsed.fragment
                or origin != f"{parsed.scheme}://{parsed.netloc}"):
            raise ValueError("APP_ORIGIN must be an exact http(s) origin with no final slash")
        _effective_port(parsed)
        if parsed.scheme != "https" and (
            mode == "production" or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("HTTP requires a loopback local_demo or test origin")
        secret = os.environ["APP_SESSION_SECRET"].encode()
        if len(secret) < 32:
            raise ValueError("APP_SESSION_SECRET must have at least 32 bytes")
        ttl = int(os.environ.get("APP_SESSION_TTL_SECONDS", "21600"))
        if not 300 <= ttl <= 86400:
            raise ValueError("session lifetime must be 300..86400 seconds")
        return cls(database_url(mode), origin, mode, secret, ttl)
