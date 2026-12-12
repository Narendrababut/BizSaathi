"""Web security helpers: login codes, session tokens, CSRF, PIN check, token encryption.
Nothing secret is stored in clear: codes and session tokens are stored as keyed hashes."""

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import LoginCode, WebSession

CODE_TTL = timedelta(minutes=5)
CODE_MAX_TRIES = 5
RATE_WINDOW = timedelta(minutes=15)
CODES_PER_PHONE = 3  # per 15 minutes
CODES_PER_IP = 10
SESSION_TTL = timedelta(days=30)
COOKIE = "bs_session"
PRE_COOKIE = "bs_pre"  # CSRF token before login (double-submit cookie)


def _key() -> bytes:
    return get_settings().web_secret.encode()


def keyed_hash(value: str) -> str:
    return hmac.new(_key(), value.encode(), hashlib.sha256).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def same(a: str | None, b: str | None) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a, b)


# ---- login codes ----

def rate_limited(session: Session, wa_id: str, ip: str | None, now: datetime) -> bool:
    since = now - RATE_WINDOW
    per_phone = session.scalar(select(func.count(LoginCode.id)).where(
        LoginCode.wa_id == wa_id, LoginCode.created_at > since)) or 0
    per_ip = session.scalar(select(func.count(LoginCode.id)).where(
        LoginCode.ip == ip, LoginCode.created_at > since)) or 0 if ip else 0
    return per_phone >= CODES_PER_PHONE or per_ip >= CODES_PER_IP


def issue_code(session: Session, wa_id: str, ip: str | None, now: datetime) -> str:
    code = f"{secrets.randbelow(1_000_000):06d}"
    session.add(LoginCode(wa_id=wa_id, code_hash=keyed_hash(f"{wa_id}:{code}"), ip=ip, expires_at=now + CODE_TTL,
                          created_at=now))
    session.flush()
    return code


def check_code(session: Session, wa_id: str, code: str, now: datetime) -> bool:
    row = session.scalar(select(LoginCode).where(LoginCode.wa_id == wa_id, LoginCode.used.is_(False))
                         .order_by(LoginCode.id.desc()).limit(1))
    if row is None or row.expires_at <= now or row.attempts >= CODE_MAX_TRIES:
        return False
    row.attempts += 1
    if same(row.code_hash, keyed_hash(f"{wa_id}:{code.strip()}")):
        row.used = True
        return True
    return False


# ---- sessions ----

def start_session(session: Session, role: str, wa_id: str, business_id: int | None, staff_id: int | None,
                  now: datetime, user_id: int | None = None) -> str:
    token = new_token()
    session.add(WebSession(token_hash=keyed_hash(token), csrf=new_token(), role=role, wa_id=wa_id or "",
                           business_id=business_id, staff_id=staff_id, user_id=user_id,
                           expires_at=now + SESSION_TTL, created_at=now))
    session.flush()
    return token


def find_session(session: Session, token: str | None, now: datetime) -> WebSession | None:
    if not token:
        return None
    row = session.scalar(select(WebSession).where(WebSession.token_hash == keyed_hash(token)))
    if row is None or row.revoked or row.expires_at <= now:
        return None
    return row


# ---- founder PIN ----

def pin_hash(pin: str, iterations: int = 300_000) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, iterations)
    return f"pbkdf2${iterations}${salt.hex()}${h.hex()}"


def check_pin(pin: str, stored: str) -> bool:
    try:
        algo, iterations, salt, h = stored.split("$")
    except ValueError:
        return False
    if algo != "pbkdf2":
        return False
    got = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(got.hex(), h)


# ---- encryption for stored third-party tokens ----

def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"bizsaathi-tokens:" + _key()).digest()))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str | None:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        return None
