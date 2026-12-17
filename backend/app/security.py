import hashlib
import hmac
import re
import secrets

ITERATIONS = 600_000
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)


def password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    value = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"{ITERATIONS}${salt.hex()}${value.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        count, salt_hex, expected_hex = encoded.split("$")
        salt, expected = bytes.fromhex(salt_hex), bytes.fromhex(expected_hex)
        if int(count) != ITERATIONS or len(salt) != 16 or len(expected) != 32:
            return False
        value = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
        return hmac.compare_digest(value, expected)
    except (TypeError, ValueError):
        return False


def session_token() -> str:
    return secrets.token_urlsafe(32)


def good_token(token: str | None) -> bool:
    return bool(token and TOKEN.fullmatch(token))


def digest(secret: bytes, context: str, token: str) -> str:
    return hmac.new(secret, f"{context}:{token}".encode(), "sha256").hexdigest()


def constant_match(actual: str | None, expected: str) -> bool:
    return actual is not None and hmac.compare_digest(actual.encode(), expected.encode())
