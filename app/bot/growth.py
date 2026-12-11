"""Daily growth run (10 am-8 pm IST, once per business per day) and one-tap growth sends.

- festival offer drafts 7 days before (owner edits, makes the poster and approves the send: nothing goes out alone)
- automatic reminders, only if the owner switched them on: gentle -> firm after 7 days -> "call them" alert;
  a payment resets it, a broken promise jumps to firm
- thank-you + review link after a payment (switch + review link set, once in 30 days per customer)
- owner alert when regular customers are due for their usual order
- Sunday "what worked" summary
Every customer message: consent (can_message), plan limits (plans.consume), pause, quiet hours (we run 10-20 h)."""

import logging
from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.billing import plans
from app.bot import offers
from app.bot.actions import in_quiet_hours, send_payment_reminder
from app.bot.outbox import Outbox, SendFailed
from app.config import get_settings
from app.dates import IST, fmt_date, ist_today, to_ist
from app.engines import credit, festivals, growth
from app.i18n import tr
from app.models import Business, Contact, Lead, LedgerEntry, PaymentPromise, Promotion
from app.money import format_inr

log = logging.getLogger(__name__)
START_HOUR, END_HOUR = 10, 20
REMIND_AFTER = timedelta(days=7)  # first automatic reminder once the oldest unpaid credit is this old
REMIND_GAP = timedelta(days=7)  # between automatic reminders
THANK_GAP = timedelta(days=30)
STOP = ("limit_reached", "plan_expired", "account_paused")


def _app_link(path: str) -> str:
    return f"{get_settings().public_base_url}{path}"


def run_daily(session: Session, ob: Outbox, now: datetime) -> int:
    if not START_HOUR <= to_ist(now).hour < END_HOUR:
        return 0
    today = ist_today(now)
    n = 0
    for b in session.scalars(select(Business).where(
            Business.onboarding_step == "done", Business.paused.is_(False),
            (Business.last_growth_on.is_(None)) | (Business.last_growth_on < today))).all():
        if plans.access(b, now) == "read_only":
            b.last_growth_on = today  # nothing can be sent; the trial/plan nudges tell the owner why
            session.commit()
            continue
        try:
            festival_drafts(session, ob, b, now)
            if b.auto_remind:
                auto_reminders(session, ob, b, now)
            if b.thanks_on and b.review_url:
                thank_payers(session, ob, b, now)
            reorder_alert(session, ob, b, now)
            if to_ist(now).weekday() == 6 and b.last_weekly_on != today:
                weekly_summary(session, ob, b, now)
            b.last_growth_on = today
            session.commit()
            n += 1
        except Exception:  # noqa: BLE001 - one shop's failure must not stop the others
            session.rollback()
            log.exception("growth run for business %s failed", b.id)
    return n


# ---------------- festivals ----------------

def festival_drafts(session: Session, ob: Outbox, b: Business, now: datetime) -> list[Promotion]:
    made = []
    for f in festivals.upcoming(ist_today(now), b.language):
        if session.scalar(select(Promotion.id).where(Promotion.business_id == b.id, Promotion.festival == f.tag)):
            continue
        name = tr(f"fest_{f.key}", b.language)
        shop = b.name or ""
        p = Promotion(business_id=b.id, code=offers.new_code(session), festival=f.tag, language=b.language,
                      title=tr("fest_title", b.language, fest=name)[:80],
                      text=tr("fest_text", b.language, fest=name, shop=shop)[:600], created_at=now)
        session.add(p)
        session.flush()
        ob.notify_owner(b, tr("fest_ready", b.language, fest=name, date=fmt_date(f.day),
                              link=_app_link(f"/app/promote/{p.id}/edit")))
        made.append(p)
    return made


# ---------------- automatic reminders ----------------

def _paid_since(session: Session, c: Contact, since: datetime) -> bool:
    return bool(session.scalar(select(LedgerEntry.id).where(
        LedgerEntry.business_id == c.business_id, LedgerEntry.contact_id == c.id, LedgerEntry.kind == "payment",
        LedgerEntry.created_at > since).limit(1)))


def auto_reminders(session: Session, ob: Outbox, b: Business, now: datetime) -> dict[str, int]:
    out = {"gentle": 0, "firm": 0, "call": 0}
    if not b.upi_vpa:
        return out
    today = ist_today(now)
    for d in credit.dues(session, b, now):
        c = d.contact
        if not c.can_message or not d.oldest_unpaid:
            continue
        promises = session.scalars(select(PaymentPromise).where(
            PaymentPromise.business_id == b.id, PaymentPromise.contact_id == c.id)).all()
        if any(p.status == "open" for p in promises):
            continue  # the promise has its own reminder
        last = c.last_reminded_at
        if last and _paid_since(session, c, last):
            c.remind_level = 0
        broken = any(p.status == "broken" and (last is None or p.due_at > last) for p in promises)
        if broken:
            c.remind_level = max(c.remind_level, 1)
        elif (today - d.oldest_unpaid).days < REMIND_AFTER.days or (last and now - last < REMIND_GAP):
            continue
        if c.remind_level >= 2:
            if c.remind_level == 2:
                ob.notify_owner(b, tr("auto_call", b.language, name=c.name, phone=c.wa_id,
                                      amount=format_inr(d.balance), days=(today - d.oldest_unpaid).days))
                c.remind_level = 3
                out["call"] += 1
            continue
        firm = c.remind_level >= 1
        res = send_payment_reminder(session, ob, b, c, now, firm=firm)
        if res == "sent":
            c.remind_level += 1
            out["firm" if firm else "gentle"] += 1
        elif res in STOP:
            ob.notify_owner(b, tr(res, b.language))
            break
    session.flush()
    return out


# ---------------- thank-you + review ----------------

def thank_payers(session: Session, ob: Outbox, b: Business, now: datetime) -> int:
    since = datetime.combine(ist_today(now) - timedelta(days=1), time(0), IST)
    rows = session.scalars(select(LedgerEntry).where(
        LedgerEntry.business_id == b.id, LedgerEntry.kind == "payment", LedgerEntry.created_at >= since)).all()
    reversed_ids = set(session.scalars(select(LedgerEntry.reverses_id).where(
        LedgerEntry.business_id == b.id, LedgerEntry.reverses_id.is_not(None))))
    n = 0
    for cid in dict.fromkeys(r.contact_id for r in rows if r.id not in reversed_ids):
        c = session.get(Contact, cid)
        if not c.can_message or (c.last_thanked_at and now - c.last_thanked_at < THANK_GAP):
            continue
        allowed, _ = plans.consume(session, b, "broadcast", now)
        if not allowed:
            break
        try:
            ob.template(c.wa_id, "thanks_review", [c.name, b.name or "our shop", b.review_url], b.id, c.language)
        except SendFailed:
            continue
        c.last_thanked_at = now
        n += 1
    return n


# ---------------- usual order ----------------

def reorder_alert(session: Session, ob: Outbox, b: Business, now: datetime) -> int:
    """Tell the owner once, on the day a regular customer's window opens (2 days before they usually buy)."""
    today = ist_today(now)
    new = [r for r in growth.reorder_due(session, b, now) if r.due - timedelta(days=2) == today]
    if new:
        names = ", ".join(r.contact.name for r in new[:5])
        ob.notify_owner(b, tr("reorder_alert", b.language, n=len(new), names=names, link=_app_link("/app")))
    return len(new)


def send_reorder(session: Session, ob: Outbox, b: Business, c: Contact, now: datetime) -> str:
    """Owner tapped Send: one 'your usual order?' message (marketing, 1 broadcast unit). Returns a reason key."""
    if not c.can_message:
        return "no_consent"
    if in_quiet_hours(now):
        return "broadcast_quiet"
    allowed, notice = plans.consume(session, b, "broadcast", now)
    if not allowed:
        return notice or "broadcast_limit"
    ob.template(c.wa_id, "reorder_nudge", [c.name, b.name or "our shop"], b.id, c.language)
    c.last_reorder_at = now
    return "sent"


# ---------------- enquiries ----------------

def run_reply_nudge(session: Session, ob: Outbox, b: Business, payload: dict) -> None:
    lead = session.get(Lead, payload["lead_id"])
    if lead is None or lead.business_id != b.id or lead.status != "open":
        return
    current = lead.next_follow_up.timestamp() if lead.next_follow_up else None
    if current != payload.get("follow"):
        return  # owner already planned a follow-up
    ob.notify_owner(b, tr("lead_reply_nudge", b.language, name=lead.name, phone=lead.wa_id))


# ---------------- weekly ----------------

def weekly_text(session: Session, b: Business, now: datetime) -> str | None:
    w = growth.week(session, b, now)
    if not (w.enquiries or w.collected or w.new_customers or w.lapsed or w.best):
        return None
    lang = b.language
    lines = [tr("wk_head", lang),
             tr("wk_numbers", lang, enquiries=w.enquiries, won=w.won, new=w.new_customers,
                collected=format_inr(w.collected))]
    if w.referrals:
        lines.append(tr("wk_referrals", lang, n=w.referrals))
    if w.best:
        lines.append(tr("wk_best", lang, title=w.best[0], enquiries=w.best[1], won=w.best[2]))
    if w.lapsed >= 3:
        lines.append(tr("wk_tip_winback", lang, n=w.lapsed))
    elif w.best and w.best[1] >= 2:
        lines.append(tr("wk_tip_repeat", lang, title=w.best[0]))
    elif not w.offers:
        lines.append(tr("wk_tip_try", lang))
    return "\n".join(lines)


def weekly_summary(session: Session, ob: Outbox, b: Business, now: datetime) -> bool:
    b.last_weekly_on = ist_today(now)
    body = weekly_text(session, b, now)
    if body:
        ob.notify_owner(b, body)
    return bool(body)
