"""Growth engine: who to win back, who is due for their usual order, which enquiries are going cold, the weekly
"what worked" numbers and today's top actions. Read-only analysis, plain code, tenant-scoped by business_id.
Sending lives in app/bot/growth.py; every customer message there still goes through consent + plan limits."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dates import ist_today, to_ist
from app.engines import credit, leads
from app.models import Bill, Business, Contact, Lead, LedgerEntry, PaymentPromise, Promotion
from app.money import format_inr

COLD_AFTER = timedelta(days=3)  # an open enquiry with no follow-up set after this is "going cold"
MIN_VISITS = 3  # purchases needed before we guess someone's buying rhythm
GAP_RANGE = (5, 60)  # only regular customers who buy every 5-60 days
CALL_DUE_PAISE = 100_000  # ₹1,000: a 60+ day due this big is worth a phone call


def purchase_days(session: Session, b: Business) -> dict[int, list[date]]:
    """Distinct IST days each customer bought something (credit entries and bills, paid or not)."""
    days: dict[int, set[date]] = defaultdict(set)
    rows = session.execute(select(LedgerEntry.contact_id, LedgerEntry.created_at, LedgerEntry.id,
                                  LedgerEntry.reverses_id, LedgerEntry.kind)
                           .where(LedgerEntry.business_id == b.id)).all()
    reversed_ids = {r.reverses_id for r in rows if r.reverses_id}
    for cid, at, eid, _, kind in rows:
        if kind == "credit" and eid not in reversed_ids:
            days[cid].add(to_ist(at).date())
    for cid, at in session.execute(select(Bill.contact_id, Bill.created_at).where(Bill.business_id == b.id)):
        days[cid].add(to_ist(at).date())
    return {cid: sorted(d) for cid, d in days.items()}


def _messageable(session: Session, b: Business) -> dict[int, Contact]:
    return {c.id: c for c in session.scalars(select(Contact).where(
        Contact.business_id == b.id, Contact.wa_id.is_not(None), Contact.opted_in_at.is_not(None),
        Contact.opted_out_at.is_(None)))}


def lapsed(session: Session, b: Business, now: datetime, days: int = 30) -> list[Contact]:
    """Customers who agreed to messages and bought before, but not in the last `days` days (under a year)."""
    today = ist_today(now)
    ok = _messageable(session, b)
    out = []
    for cid, bought in purchase_days(session, b).items():
        gap = (today - bought[-1]).days
        if cid in ok and days <= gap <= 365:
            out.append((gap, ok[cid]))
    return [c for _, c in sorted(out, key=lambda x: (x[0], x[1].id))]


@dataclass
class Reorder:
    contact: Contact
    every: int  # usual days between purchases
    due: date


def reorder_due(session: Session, b: Business, now: datetime) -> list[Reorder]:
    """Regular customers whose next purchase is due within 2 days (or a little overdue), not nudged this cycle."""
    today = ist_today(now)
    ok = _messageable(session, b)
    out = []
    for cid, bought in purchase_days(session, b).items():
        if cid not in ok or len(bought) < MIN_VISITS:
            continue
        every = round((bought[-1] - bought[0]).days / (len(bought) - 1))
        if not GAP_RANGE[0] <= every <= GAP_RANGE[1]:
            continue
        due = bought[-1] + timedelta(days=every)
        c = ok[cid]
        nudged = c.last_reorder_at and to_ist(c.last_reorder_at).date() > bought[-1]
        if not nudged and due - timedelta(days=2) <= today <= due + timedelta(days=max(every // 2, 2)):
            out.append(Reorder(c, every, due))
    return sorted(out, key=lambda r: (r.due, r.contact.id))


def is_cold(lead: Lead, now: datetime) -> bool:
    """Open, older than 3 days and nothing planned (no follow-up date, or the date has passed)."""
    return (lead.status == "open" and now - lead.created_at >= COLD_AFTER
            and (lead.next_follow_up is None or lead.next_follow_up < now))


@dataclass
class Week:
    enquiries: int = 0
    won: int = 0
    collected: int = 0
    new_customers: int = 0
    referrals: int = 0
    best: tuple[str, int, int] | None = None  # (offer title, enquiries, customers won)
    lapsed: int = 0
    offers: int = 0  # promotions made this week


def week(session: Session, b: Business, now: datetime) -> Week:
    start = now - timedelta(days=7)
    w = Week()
    new_leads = session.scalars(select(Lead).where(Lead.business_id == b.id, Lead.created_at >= start)).all()
    w.enquiries = len(new_leads)
    w.referrals = sum(1 for lead in new_leads if lead.referred_by)
    w.won = session.scalar(select(func.count(Lead.id)).where(
        Lead.business_id == b.id, Lead.status == "won", Lead.closed_at >= start)) or 0
    eff = [e for e in _effective(session, b) if e.created_at >= start]
    w.collected = -sum(e.amount_paise for e in eff if e.amount_paise < 0)
    w.new_customers = session.scalar(select(func.count(Contact.id)).where(
        Contact.business_id == b.id, Contact.created_at >= start)) or 0
    promo_leads: dict[int, list[Lead]] = defaultdict(list)
    for lead in session.scalars(select(Lead).where(Lead.business_id == b.id, Lead.promotion_id.is_not(None),
                                                   Lead.created_at >= now - timedelta(days=30))):
        promo_leads[lead.promotion_id].append(lead)
    if promo_leads:
        pid, rows = max(promo_leads.items(), key=lambda kv: (sum(r.status == "won" for r in kv[1]), len(kv[1])))
        p = session.get(Promotion, pid)
        w.best = (p.title, len(rows), sum(1 for r in rows if r.status == "won"))
    w.offers = session.scalar(select(func.count(Promotion.id)).where(
        Promotion.business_id == b.id, Promotion.created_at >= start)) or 0
    w.lapsed = len(lapsed(session, b, now))
    return w


def _effective(session: Session, b: Business) -> list[LedgerEntry]:
    rows = session.scalars(select(LedgerEntry).where(LedgerEntry.business_id == b.id)).all()
    reversed_ids = {r.reverses_id for r in rows if r.reverses_id}
    return [r for r in rows if r.kind != "reversal" and r.id not in reversed_ids]


@dataclass
class Action:
    key: str  # web string key for the line
    kw: dict = field(default_factory=dict)
    href: str = ""
    post: str = ""  # a one-tap POST action (owner only), e.g. send the reorder message


def today_actions(session: Session, b: Business, now: datetime, owner: bool, limit: int = 3) -> list[Action]:
    """The few things most likely to bring money in today, most valuable first. Staff see no money."""
    today = ist_today(now)
    end_today = now + timedelta(hours=24 - to_ist(now).hour)
    out: list[Action] = []
    if owner:
        for p in session.scalars(select(PaymentPromise).where(
                PaymentPromise.business_id == b.id, PaymentPromise.status == "open")):
            if to_ist(p.due_at).date() <= today:
                c = session.get(Contact, p.contact_id)
                out.append(Action("act_promise", {"name": c.name}, f"/app/customers/{c.id}"))
    open_leads = leads.open_leads(session, b)
    fresh = [lead for lead in open_leads if lead.source != "manual" and now - lead.created_at < timedelta(days=1)]
    for lead in fresh[:2]:
        out.append(Action("act_new_lead", {"name": lead.name}, f"https://wa.me/{lead.wa_id}"))
    for lead in [x for x in open_leads if x.next_follow_up and x.next_follow_up <= end_today][:2]:
        if lead not in fresh:
            out.append(Action("act_follow", {"name": lead.name}, f"https://wa.me/{lead.wa_id}"))
    if owner:
        big = [d for d in credit.dues(session, b, now)
               if d.oldest_unpaid and (today - d.oldest_unpaid).days > 60 and d.balance >= CALL_DUE_PAISE]
        if big:
            d = max(big, key=lambda d: d.balance)
            out.append(Action("act_call", {"name": d.contact.name, "amount": format_inr(d.balance)},
                              f"/app/customers/{d.contact.id}"))
        for r in reorder_due(session, b, now)[:1]:
            out.append(Action("act_reorder", {"name": r.contact.name, "every": r.every}, "",
                              f"/app/customers/{r.contact.id}/reorder"))
        draft = session.scalar(select(Promotion).where(
            Promotion.business_id == b.id, Promotion.festival.is_not(None), Promotion.poster_id.is_(None),
            Promotion.created_at >= now - timedelta(days=10)).order_by(Promotion.id.desc()))
        if draft:
            out.append(Action("act_festival", {"title": draft.title}, f"/app/promote/{draft.id}/edit"))
        n = len(lapsed(session, b, now))
        if n:
            out.append(Action("act_winback", {"n": n}, "/app/promote?winback=1"))
    cold = [lead for lead in open_leads if is_cold(lead, now)]
    if cold:
        out.append(Action("act_cold", {"n": len(cold)}, "/app/leads"))
    return out[:limit]
