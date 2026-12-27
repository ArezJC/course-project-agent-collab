import hashlib
import hmac
import secrets


def password_hash(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt),
                            n=2**15, r=8, p=3, maxmem=64 * 1024**2)
    return f"scrypt:{salt}:{digest.hex()}"


def fingerprint(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def csrf(token: str) -> str:
    return hmac.digest(token.encode(), b"cpac-csrf", "sha256").hex()
