"""Partner program: local agents, CA/accountant offices and dealers who bring shops to BizSaathi.

A partner's link /p/<code> opens the landing page as src=partner&tag=<code> (engines/referrals.py keeps it until the
shop is made). They earn Partner.commission_paise ONCE per shop, when that shop first pays for a plan
(Business.first_paid_at). Each month the founder sees what each partner earned, pays them OUTSIDE the app (UPI /
bank: BizSaathi never moves money, invariant 5) and marks it paid (PartnerPayout). The partner's own page
/partner/<token> (secret link, no login) shows their link, QR, shops (name, town, stage) and earnings.
"""

import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.billing import plans
from app.dates import to_ist
from app.models import Business, Partner, PartnerPayout

CODE_RX = re.compile(r"^[a-z0-9][a-z0-9-]{1,29}$")


def clean_code(raw: str) -> str | None:
    code = re.sub(r"[^a-z0-9-]+", "-", (raw or "").strip().lower()).strip("-")[:30]
    return code if CODE_RX.match(code) else None


def create(session: Session, name: str, code: str, commission_paise: int, phone: str | None = None,
           area: str | None = None, note: str | None = None, now: datetime | None = None) -> Partner:
    p = Partner(name=name.strip()[:80], code=code, token=secrets.token_urlsafe(24), commission_paise=commission_paise,
                phone=phone, area=(area or "").strip()[:80] or None, note=(note or "").strip()[:300] or None)
    if now is not None:
        p.created_at = now
    session.add(p)
    session.flush()
    return p


def shops(session: Session, p: Partner) -> list[Business]:
    return list(session.scalars(select(Business).where(
        Business.signup_source == "partner", Business.signup_tag == p.code, Business.onboarding_step == "done")
        .order_by(Business.created_at.desc())))


def stage_of(b: Business, now: datetime) -> str:
    if b.plan in plans.PAID and b.paid_until and b.paid_until > now:
        return "paying"
    if b.plan == "trial" and b.trial_ends_at and b.trial_ends_at > now:
        return "trial"
    return "stopped"


def _month(dt: datetime) -> str:
    return to_ist(dt).strftime("%Y-%m")


@dataclass
class PartnerStats:
    partner: Partner
    joined: int = 0
    trial: int = 0
    paying: int = 0
    paid_shops: int = 0  # shops that have ever paid = commission earned
    earned_paise: int = 0
    paid_out_paise: int = 0
    by_month: dict[str, int] = field(default_factory=dict)  # month -> shops first paid that month

    @property
    def owed_paise(self) -> int:
        return max(0, self.earned_paise - self.paid_out_paise)


def stats(session: Session, p: Partner, now: datetime) -> PartnerStats:
    st = PartnerStats(partner=p)
    for b in shops(session, p):
        st.joined += 1
        stage = stage_of(b, now)
        st.trial += stage == "trial"
        st.paying += stage == "paying"
        if b.first_paid_at:
            st.paid_shops += 1
            m = _month(b.first_paid_at)
            st.by_month[m] = st.by_month.get(m, 0) + 1
    st.earned_paise = st.paid_shops * p.commission_paise
    st.paid_out_paise = sum(session.scalars(select(PartnerPayout.amount_paise).where(
        PartnerPayout.partner_id == p.id)))
    return st


def payout_for(session: Session, p: Partner, month: str) -> tuple[int, int, PartnerPayout | None]:
    """(shops first paid in month, amount, the payout row if already marked paid)."""
    n = sum(1 for b in shops(session, p) if b.first_paid_at and _month(b.first_paid_at) == month)
    done = session.scalar(select(PartnerPayout).where(PartnerPayout.partner_id == p.id, PartnerPayout.month == month))
    return n, n * p.commission_paise, done


def mark_paid(session: Session, p: Partner, month: str, now: datetime, note: str | None = None) -> PartnerPayout | None:
    """Record that the founder paid this partner for month. None if nothing is due or it was already recorded."""
    n, amount, done = payout_for(session, p, month)
    if done is not None or n == 0:
        return None
    row = PartnerPayout(partner_id=p.id, month=month, shops=n, amount_paise=amount,
                        note=(note or "").strip()[:200] or None, paid_at=now)
    session.add(row)
    session.flush()
    return row
