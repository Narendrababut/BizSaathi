"""Password hashing with scrypt (standard library). Stored as scrypt$n$r$p$salt_hex$hash_hex."""

import hashlib
import hmac
import secrets

N, R, P = 2**14, 8, 1
MIN_LEN = 8
# A few of the most common passwords in India; the length rule catches most of the rest.
COMMON = {"12345678", "123456789", "1234567890", "password", "password1", "qwerty123", "11111111", "00000000",
          "iloveyou", "india123", "abcd1234", "admin123", "87654321", "12341234", "welcome1", "bizsaathi"}


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=64 * 1024 * 1024, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${N}${R}${P}${salt.hex()}${_derive(password, salt, N, R, P).hex()}"


def check_password(password: str, stored: str | None) -> bool:
    try:
        kind, n, r, p, salt, want = (stored or "").split("$")
        if kind != "scrypt":
            return False
        got = _derive(password, bytes.fromhex(salt), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), want)


def acceptable(password: str) -> bool:
    return len(password) >= MIN_LEN and len(password) <= 200 and password.lower() not in COMMON
