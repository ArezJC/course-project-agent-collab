"""校验命令键，使用固定序列化规则计算回执摘要。"""
import hashlib
import json
import re

from fastapi import HTTPException


def validate_key(key: str | None) -> None:
    if not key or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
        raise HTTPException(400, "INVALID_IDEMPOTENCY_KEY")


def command_hash(key: str | None, *parts: object) -> bytes:
    validate_key(key)
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).digest()
