"""Starting plan subscriptions / top-ups and applying provider webhook events. Prices come from plans.PLANS
(our code); the provider only reports what was paid and until when."""

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.billing import plans
from app.billing.provider import BillingProvider
from app.bot.outbox import Outbox
from app.dates import fmt_date
from app.engines import referrals
from app.founder import growth
from app.i18n import tr
from app.models import BillingEvent, Business, Subscription
from app.money import format_inr

log = logging.getLogger(__name__)
PERIODS = ("monthly", "yearly")


def start_plan(session: Session, business: Business, plan: str, period: str, provider: BillingProvider) -> Subscription:
    if plan not in plans.PAID or period not in PERIODS:
        raise ValueError(f"bad plan {plan}/{period}")
    co = provider.create_subscription(business.id, plan, period)
    sub = Subscription(business_id=business.id, provider=provider.name, provider_ref=co.ref, kind="plan", plan=plan,
                       period=period, amount_paise=plans.price(plan, period), url=co.url)
    session.add(sub)
    session.commit()
    return sub


def start_topup(session: Session, business: Business, provider: BillingProvider, counter: str = "reminder"
                ) -> Subscription:
    units, paise = plans.TOPUPS[counter]
    co = provider.create_topup(business.id, paise, units)
    sub = Subscription(business_id=business.id, provider=provider.name, provider_ref=co.ref, kind="topup",
                       counter=counter, units=units, amount_paise=paise, url=co.url)
    session.add(sub)
    session.commit()
    return sub


def pending_checkout(session: Session, business: Business) -> Subscription | None:
    return session.scalar(select(Subscription).where(
        Subscription.business_id == business.id, Subscription.kind == "plan", Subscription.status == "created")
        .order_by(Subscription.id.desc()))


def record_event(session: Session, provider: str, event_id: str) -> bool:
    """False if this event was handled before."""
    session.add(BillingEvent(provider=provider, event_id=event_id))
    try:
        session.commit()
        return True
    except IntegrityError:
        session.rollback()
        return False


def apply_event(session: Session, ob: Outbox, provider: str, event: dict, now: datetime) -> str:
    """Razorpay-shaped event -> our state. Returns what happened (for logs/tests)."""
    name = event.get("event", "")
    payload = event.get("payload", {})
    if name.startswith("subscription."):
        ent = payload.get("subscription", {}).get("entity", {})
        sub = _find(session, provider, ent.get("id"), "plan")
        if sub is None:
            return "unknown_subscription"
        b = session.get(Business, sub.business_id)
        if name in ("subscription.activated", "subscription.charged"):
            end = datetime.fromtimestamp(int(ent["current_end"]), UTC) if ent.get("current_end") else None
            sub.status, sub.current_end = "active", end
            changed = end is not None and (b.plan != sub.plan or b.paid_until is None or end > b.paid_until)
            if end is not None:
                keep = b.plan == sub.plan and b.paid_until is not None
                b.plan, b.paid_until = sub.plan, max(end, b.paid_until) if keep else end
                b.first_paid_at = b.first_paid_at or now
                referrals.apply_bonus(b)  # free days earned from invites, waiting for a paid plan
                growth.mark_paying(session, b)
                referrals.on_first_payment(session, ob, b, now)  # this shop was invited: both get free days once
            b.last_nudge_on = None
            session.commit()
            if changed:
                ob.notify_owner(b, tr("plan_active", b.language, plan=sub.plan.title(),
                                      date=_fmt(b.paid_until)))
            return "active"
        if name in ("subscription.halted", "subscription.pending"):
            sub.status = "halted"
            session.commit()
            ob.notify_owner(b, tr("plan_payment_failed", b.language))
            return "halted"
        if name in ("subscription.cancelled", "subscription.completed"):
            sub.status = "cancelled"
            session.commit()
            return "cancelled"
        return "ignored"
    if name == "payment_link.paid":
        ent = payload.get("payment_link", {}).get("entity", {})
        sub = _find(session, provider, ent.get("id"), "topup")
        if sub is None:
            return "unknown_topup"
        if sub.status == "paid":
            return "duplicate"
        if int(ent.get("amount_paid") or 0) < sub.amount_paise:
            log.warning("topup %s underpaid", sub.id)
            return "underpaid"
        b = session.get(Business, sub.business_id)
        sub.status = "paid"
        plans.add_extra(session, b, sub.counter, sub.units, now)
        session.commit()
        ob.notify_owner(b, tr("topup_done_offers" if sub.counter == "broadcast" else "topup_done", b.language,
                              units=sub.units))
        return "topup"
    return "ignored"


def _find(session: Session, provider: str, ref: str | None, kind: str) -> Subscription | None:
    if not ref:
        return None
    return session.scalar(select(Subscription).where(
        Subscription.provider == provider, Subscription.provider_ref == ref, Subscription.kind == kind))


def _fmt(dt: datetime | None) -> str:
    return fmt_date(dt) if dt else ""


def price_label(plan: str, period: str) -> str:
    return format_inr(plans.price(plan, period)).removesuffix(".00")
