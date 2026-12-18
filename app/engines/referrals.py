"""Shop-invites-shop and where new shops come from.

A visitor reaches the landing page (/) with ?src=<source>&tag=<tag> (a QR standee at a wholesaler, a WhatsApp post,
a reel) or through a shop's invite link /join/<Business.code>. The pick is kept in a cookie (SOURCE_COOKIE) until the
shop is made at /setup, then stored on the Business (signup_source, signup_tag, referred_by_id).

Reward (settings referral_reward_days / referral_reward_both): when an invited shop makes its FIRST plan payment, the
inviting shop (and, if set, the invited one) gets free days: added to the running paid plan or trial, else kept in
Business.bonus_days and added when a plan is next paid for. Days only, never money (invariant 5). Once per invited shop.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.billing import plans
from app.bot.pricelist import ensure_code
from app.config import get_settings
from app.i18n import tr
from app.models import Business

SOURCE_COOKIE = "bs_src"
SOURCE_DAYS = 30
SOURCES = ("invite", "partner", "standee", "whatsapp", "visit", "wholesaler", "video", "facebook", "instagram",
           "youtube", "google", "poster", "other")
_TAG = re.compile(r"^[a-z0-9-]{0,30}$")
_CODE = re.compile(r"^\d{6}$")


@dataclass
class Came:
    source: str | None = None
    tag: str | None = None
    ref: str | None = None  # inviting shop's Business.code


def clean(src: str | None, tag: str | None = None, ref: str | None = None) -> Came:
    """Only values we know: anything else is dropped (the cookie and query string come from the visitor)."""
    src = (src or "").strip().lower()
    tag = (tag or "").strip().lower()[:30]
    ref = (ref or "").strip()
    return Came(source=src if src in SOURCES else None, tag=tag or None if _TAG.match(tag) else None,
                ref=ref if _CODE.match(ref) else None)


def to_cookie(c: Came) -> str:
    return f"{c.source or ''}.{c.tag or ''}.{c.ref or ''}"


def from_cookie(raw: str | None) -> Came:
    parts = (raw or "").split(".")
    if len(parts) != 3:
        return Came()
    return clean(*parts)


def invite_url(session: Session, b: Business) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/join/{ensure_code(session, b)}"


def inviter(session: Session, code: str | None) -> Business | None:
    if not code or not _CODE.match(code):
        return None
    return session.scalar(select(Business).where(Business.code == code, Business.onboarding_step == "done"))


def attach(session: Session, b: Business, came: Came) -> None:
    """Record where a newly made shop came from. Only once; a shop can't invite itself (same owner number)."""
    from app.founder.growth import link_prospect

    if b.signup_source is None:
        by = inviter(session, came.ref)
        if by is not None and by.id != b.id and by.owner_wa_id != b.owner_wa_id:
            b.referred_by_id = by.id
        b.signup_source = came.source or ("invite" if b.referred_by_id else "direct")
        b.signup_tag = came.tag
    link_prospect(session, b)
    session.flush()


def _give(b: Business, days: int, now: datetime) -> None:
    span = timedelta(days=days)
    if b.plan in plans.PAID and b.paid_until and b.paid_until > now:
        b.paid_until += span
    elif b.plan == "trial" and b.trial_ends_at and b.trial_ends_at > now:
        b.trial_ends_at += span
    else:  # plan over: keep the days for the next payment (apply_bonus)
        b.bonus_days = (b.bonus_days or 0) + days


def apply_bonus(b: Business) -> int:
    """Called when a paid plan starts or renews: earned days waiting are added to it. Returns the days added."""
    days = b.bonus_days or 0
    if days and b.paid_until:
        b.paid_until += timedelta(days=days)
        b.bonus_days = 0
        return days
    return 0


def on_first_payment(session: Session, ob, b: Business, now: datetime) -> bool:
    """The invited shop b has just paid for a plan. Reward its inviter (and itself) once. True if rewarded."""
    if b.referred_by_id is None or b.referral_rewarded_at is not None:
        return False
    b.referral_rewarded_at = now
    s = get_settings()
    days = max(0, int(s.referral_reward_days))
    if days == 0:
        return False
    by = session.get(Business, b.referred_by_id)
    if by is not None:
        _give(by, days, now)
        ob.notify_owner(by, tr("ref_reward_inviter", by.language, shop=b.name or "", days=days))
    if s.referral_reward_both:
        _give(b, days, now)
        ob.notify_owner(b, tr("ref_reward_joined", b.language, days=days))
    return True


@dataclass
class InviteStats:
    joined: int
    paid: int
    days: int  # free days earned so far


def stats(session: Session, b: Business) -> InviteStats:
    joined = session.scalar(select(func.count()).where(Business.referred_by_id == b.id)) or 0
    paid = session.scalar(select(func.count()).where(
        Business.referred_by_id == b.id, Business.referral_rewarded_at.is_not(None))) or 0
    return InviteStats(joined, paid, paid * max(0, int(get_settings().referral_reward_days)))
