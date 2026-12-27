"""业务库统一使用不带时区的 UTC 时间。"""
from datetime import UTC, datetime


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)
