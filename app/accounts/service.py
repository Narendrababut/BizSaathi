"""Accounts: sign-up, one-time codes, password login with lockout, password reset, linking a verified mobile to
the shop it already owns on WhatsApp (or to staff invites), and creating a business from the web.
No HTTP here: app/web/auth.py calls these."""

import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.accounts.passwords import check_password, hash_password
from app.config import get_settings
from app.engines import books
from app.engines.credit import normalize_phone
from app.models import Business, LoginFailure, OtpCode, StaffUser, User
from app.web.security import keyed_hash

OTP_TTL = timedelta(minutes=10)
OTP_MAX_TRIES = 5
RATE_WINDOW = timedelta(minutes=15)
OTP_PER_TARGET = 3
OTP_PER_IP = 10
MAX_FAILED = 5  # wrong passwords in a row before the account locks
LOCK_FOR = timedelta(minutes=15)
FAIL_PER_IP = 30  # wrong passwords from one IP per 15 minutes, across all accounts
TRIAL = timedelta(days=14)
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")


@dataclass
class Ident:
    kind: str  # mobile | email
    value: str


def parse_identifier(raw: str) -> Ident | None:
    raw = (raw or "").strip()
    if "@" in raw:
        return Ident("email", raw.lower()) if EMAIL_RE.match(raw) else None
    wa_id = normalize_phone(raw)
    return Ident("mobile", wa_id) if wa_id else None


def find_user(db: Session, ident: Ident) -> User | None:
    col = User.mobile if ident.kind == "mobile" else User.email
    return db.scalar(select(User).where(col == ident.value))


def is_verified(user: User, ident: Ident) -> bool:
    return bool(user.mobile_verified_at if ident.kind == "mobile" else user.email_verified_at)


# ---- one-time codes ----

def _hash(purpose: str, target: str, code: str) -> str:
    return keyed_hash(f"otp:{purpose}:{target}:{code}")


def otp_rate_limited(db: Session, target: str, ip: str | None, now: datetime) -> bool:
    since = now - RATE_WINDOW
    per_target = db.scalar(select(func.count(OtpCode.id)).where(OtpCode.target == target,
                                                                OtpCode.created_at > since)) or 0
    per_ip = (db.scalar(select(func.count(OtpCode.id)).where(OtpCode.ip == ip, OtpCode.created_at > since))
              or 0) if ip else 0
    return per_target >= OTP_PER_TARGET or per_ip >= OTP_PER_IP


def issue_otp(db: Session, target: str, purpose: str, ip: str | None, now: datetime) -> str:
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.add(OtpCode(target=target, purpose=purpose, code_hash=_hash(purpose, target, code), ip=ip,
                   expires_at=now + OTP_TTL, created_at=now))
    db.flush()
    return code


def check_otp(db: Session, target: str, purpose: str, code: str, now: datetime) -> bool:
    row = db.scalar(select(OtpCode).where(OtpCode.target == target, OtpCode.purpose == purpose,
                                          OtpCode.used.is_(False)).order_by(OtpCode.id.desc()))
    if row is None or row.expires_at <= now or row.attempts >= OTP_MAX_TRIES:
        return False
    row.attempts += 1
    if not secrets.compare_digest(row.code_hash, _hash(purpose, target, (code or "").strip())):
        return False
    row.used = True
    return True


def send_otp(sms, mailer, ident: Ident, code: str, lang: str) -> None:
    from app.web.strings import t

    if ident.kind == "mobile":
        sms.send_code(ident.value, code)
    else:
        mailer.send(ident.value, t("mail_code_subject", lang), t("mail_code_body", lang, code=code), code=code)


# ---- sign-up / verify ----

def start_signup(db: Session, ident: Ident, name: str, password: str, lang: str, now: datetime) -> User | None:
    """New unverified user, or update an unverified one (someone retrying). None if a verified account exists."""
    user = find_user(db, ident)
    if user is not None and is_verified(user, ident):
        return None
    if user is None:
        user = User(created_at=now)
        setattr(user, ident.kind, ident.value)
        db.add(user)
    user.name, user.language, user.password_hash = name.strip()[:80] or None, lang, hash_password(password)
    db.flush()
    return user


def mark_verified(db: Session, user: User, ident: Ident, now: datetime) -> None:
    if ident.kind == "mobile":
        user.mobile, user.mobile_verified_at = ident.value, now
        link_mobile(db, user)
    else:
        user.email, user.email_verified_at = ident.value, now


def link_mobile(db: Session, user: User) -> None:
    """A verified mobile proves the person behind the WhatsApp number: link the shop they own there and staff
    invites to that number."""
    if not (user.mobile and user.mobile_verified_at):
        return
    b = db.scalar(select(Business).where(Business.owner_wa_id == user.mobile))
    if b is not None and b.owner_user_id is None:
        b.owner_user_id = user.id
    for s in db.scalars(select(StaffUser).where(StaffUser.wa_id == user.mobile, StaffUser.user_id.is_(None))):
        s.user_id = user.id


# ---- password login ----

def ip_blocked(db: Session, ip: str | None, now: datetime) -> bool:
    if not ip:
        return False
    n = db.scalar(select(func.count(LoginFailure.id)).where(LoginFailure.ip == ip,
                                                            LoginFailure.created_at > now - RATE_WINDOW)) or 0
    return n >= FAIL_PER_IP


def check_login(db: Session, ident: Ident, password: str, ip: str | None, now: datetime) -> tuple[str, User | None]:
    """'ok' | 'bad' | 'locked' | 'unverified'. Unknown accounts still pay for a hash, so timing reveals nothing."""
    user = find_user(db, ident)
    if user is not None and user.locked_until and user.locked_until > now:
        return "locked", None
    if user is None or not check_password(password, user.password_hash):
        if user is None:
            check_password(password, "scrypt$16384$8$1$00$00")  # same work as a real check
        db.add(LoginFailure(ip=ip, created_at=now))
        if user is not None:
            user.failed_logins = (user.failed_logins or 0) + 1
            if user.failed_logins >= MAX_FAILED:
                user.locked_until, user.failed_logins = now + LOCK_FOR, 0
        return "bad", None
    if not is_verified(user, ident):
        return "unverified", user
    user.failed_logins, user.locked_until = 0, None
    return "ok", user


def set_password(user: User, password: str) -> None:
    user.password_hash, user.failed_logins, user.locked_until = hash_password(password), 0, None


# ---- where a user lands ----

@dataclass
class Place:
    role: str  # founder | owner | staff | user (no business yet)
    business: Business | None = None
    staff: StaffUser | None = None


def is_founder(user: User) -> bool:
    f = get_settings().founder_wa_id
    return bool(f and user.mobile == f and user.mobile_verified_at)


def place_for(db: Session, user: User) -> Place:
    link_mobile(db, user)
    b = db.scalar(select(Business).where(Business.owner_user_id == user.id, Business.onboarding_step == "done"))
    if b is not None:
        return Place("owner", b)
    s = db.scalar(select(StaffUser).where(StaffUser.user_id == user.id, StaffUser.active.is_(True)))
    if s is not None:
        return Place("staff", db.get(Business, s.business_id), s)
    return Place("user")


def create_business(db: Session, user: User, name: str, city: str, segment: str, now: datetime) -> Business:
    """Web sign-up of a new shop. Needs the user's verified mobile (the shop's WhatsApp identity). If that number
    already started on WhatsApp but didn't finish, finish it here."""
    assert user.mobile and user.mobile_verified_at  # nosec B101 - callers check; programming error otherwise
    b = db.scalar(select(Business).where(Business.owner_wa_id == user.mobile))
    if b is None:
        b = Business(owner_wa_id=user.mobile, language=user.language or "en", created_at=now)
        db.add(b)
    b.owner_user_id, b.name, b.city, b.segment = user.id, name.strip()[:120], city.strip().title()[:80], segment
    if b.onboarding_step != "done":
        b.onboarding_step, b.trial_ends_at = "done", now + TRIAL
        db.flush()
        books.start_for_new_shop(db, b, now)
    db.flush()
    return b
