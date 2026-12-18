"""Credit engine: who owes what and since when. All amounts are integer paise, computed here in plain code."""

import difflib
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.dates import ist_today, to_ist
from app.engines import books
from app.models import Bill, Business, Contact, CreditNote, LedgerEntry, utcnow

UNDO_WINDOW = timedelta(hours=24)


# ---------- contacts ----------

@dataclass
class Resolution:
    status: str  # found | ambiguous | none
    contact: Contact | None = None
    candidates: list[Contact] | None = None


def resolve_contact(session: Session, business: Business, name: str) -> Resolution:
    """Exact (case-insensitive) match wins. Otherwise offer up to 2 close candidates; never guess for money."""
    name = name.strip()
    contacts = session.scalars(select(Contact).where(Contact.business_id == business.id)).all()
    key = name.lower()
    exact = [c for c in contacts if c.name.lower() == key]
    if len(exact) == 1:
        return Resolution("found", exact[0])
    if len(exact) > 1:
        return Resolution("ambiguous", candidates=exact[:2])
    # "ramesh" -> "Ramesh Kumar"; "ramesh aaj" -> "Ramesh" (extra words): ask, don't create a new customer
    close = [c for c in contacts if c.name.lower().startswith(key + " ") or key in c.name.lower().split()
             or key.startswith(c.name.lower() + " ")]
    by_ratio = difflib.get_close_matches(key, [c.name.lower() for c in contacts], n=2, cutoff=0.75)
    for c in contacts:
        if c.name.lower() in by_ratio and c not in close:
            close.append(c)
    if close:
        return Resolution("ambiguous", candidates=close[:2])
    return Resolution("none")


CASH_SALE = "Cash sale"  # walk-in customers paid at the counter share this one contact


def cash_sale_contact(session: Session, business: Business) -> Contact:
    c = session.scalar(select(Contact).where(Contact.business_id == business.id, Contact.name == CASH_SALE))
    return c or create_contact(session, business, CASH_SALE)


def contact_for_typed_name(session: Session, business: Business, name: str) -> tuple[Contact | None, int]:
    """A name typed in the bill / quotation customer box without tapping a suggestion. Exactly one customer with this
    name (case and spaces ignored) -> that customer, so "Ramesh" typed again doesn't make a second Ramesh (walkthrough
    2026-12-18: the list filled with same-named customers nobody could tell apart). Returns (contact, how many)."""
    key = " ".join(name.split()).lower()
    same = [c for c in session.scalars(select(Contact).where(Contact.business_id == business.id)).all()
            if " ".join(c.name.split()).lower() == key and c.name != CASH_SALE]
    return (same[0] if len(same) == 1 else None), len(same)


def create_contact(session: Session, business: Business, name: str, wa_id: str | None = None,
                   opt_in_source: str | None = None, at: datetime | None = None) -> Contact:
    """at = the request time (like ledger rows), so weekly counts of new customers follow the message, not the clock."""
    at = at or utcnow()
    c = Contact(business_id=business.id, name=_clean_name(name), wa_id=wa_id, language=business.language or "en",
                created_at=at)
    if wa_id and opt_in_source:
        c.opted_in_at, c.opt_in_source = at, opt_in_source
    session.add(c)
    session.flush()
    return c


def _clean_name(name: str) -> str:
    name = " ".join(name.split())[:120]
    return name if any(ch.isupper() for ch in name) else name.title()


def normalize_phone(raw: str) -> str | None:
    """Indian numbers -> WhatsApp id '91XXXXXXXXXX'. Returns None if it isn't a valid number."""
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return "91" + digits
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return digits
    return None


# ---------- ledger ----------

def add_entry(session: Session, business: Business, contact: Contact, kind: str, amount_paise: int,
              note: str | None = None, bill_id: int | None = None, at: datetime | None = None,
              via: str = "cash", actor: str = "owner") -> LedgerEntry:
    """via: cash | bank (where a payment went, for the books). With accounting on, the row is mirrored
    as a voucher (engines/books.py)."""
    if kind not in ("credit", "payment", "return") or amount_paise <= 0:
        raise ValueError(f"bad ledger entry: {kind} {amount_paise}")
    entry = LedgerEntry(
        business_id=business.id, contact_id=contact.id, kind=kind,
        amount_paise=amount_paise if kind == "credit" else -amount_paise,
        note=(note or None) and note[:200], bill_id=bill_id,
    )
    if at is not None:
        entry.created_at = at
    session.add(entry)
    session.flush()
    books.on_entry(session, business, contact, entry, via=via, actor=actor)
    return entry


def balance(session: Session, contact: Contact) -> int:
    total = session.scalar(
        select(func.coalesce(func.sum(LedgerEntry.amount_paise), 0)).where(
            LedgerEntry.business_id == contact.business_id, LedgerEntry.contact_id == contact.id)
    )
    return int(total)


def undoable(session: Session, business: Business, now: datetime | None = None,
             contact: Contact | None = None) -> LedgerEntry | None:
    """The entry undo_last would reverse (optionally only this customer's): the latest from the last 24 hours that
    isn't reversed, isn't a credit note row, and isn't a bill that has credit notes."""
    now = now or utcnow()
    reversed_ids = select(LedgerEntry.reverses_id).where(
        LedgerEntry.business_id == business.id, LedgerEntry.reverses_id.is_not(None))
    returned = select(CreditNote.bill_id).where(CreditNote.business_id == business.id)  # goods came back: no undo
    q = (select(LedgerEntry)
         .where(LedgerEntry.business_id == business.id, LedgerEntry.kind.not_in(("reversal", "return")),
                or_(LedgerEntry.bill_id.is_(None), LedgerEntry.bill_id.not_in(returned)),
                LedgerEntry.id.not_in(reversed_ids), LedgerEntry.created_at >= now - UNDO_WINDOW))
    if contact is not None:
        q = q.where(LedgerEntry.contact_id == contact.id)
    return session.scalar(q.order_by(LedgerEntry.id.desc()).limit(1))


def undo_last(session: Session, business: Business, now: datetime | None = None,
              contact: Contact | None = None) -> LedgerEntry | None:
    """Reverse the most recent entry from the last 24 hours that hasn't been reversed yet (only this customer's when
    contact is given)."""
    now = now or utcnow()
    last = undoable(session, business, now, contact)
    if last is None:
        return None
    session.add(LedgerEntry(
        business_id=business.id, contact_id=last.contact_id, kind="reversal",
        amount_paise=-last.amount_paise, note=f"undo #{last.id}", reverses_id=last.id,
    ))
    session.flush()
    books.on_undo(session, business, last, now)
    if last.kind == "credit" and last.bill_id is not None:  # undoing a bill's credit = the bill is cancelled
        bill = session.get(Bill, last.bill_id)
        if bill is not None and bill.cancelled_at is None:
            bill.cancelled_at, bill.cancel_reason = now, "undo"
            from app.engines import stock

            stock.reverse(session, business, now, bill_id=bill.id)
    return last


def effective_entries(session: Session, contact: Contact) -> list[LedgerEntry]:
    """Entries that still count: reversed entries and their reversals cancel out and are dropped."""
    rows = session.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.business_id == contact.business_id, LedgerEntry.contact_id == contact.id)
        .order_by(LedgerEntry.created_at, LedgerEntry.id)
    ).all()
    reversed_ids = {r.reverses_id for r in rows if r.reverses_id}
    return [r for r in rows if r.kind != "reversal" and r.id not in reversed_ids]


@dataclass
class Ageing:
    total: int
    buckets: dict[str, int]  # "0-30", "31-60", "61-90", "90+"
    oldest_unpaid: date | None


def ageing(entries: list[LedgerEntry], today: date) -> Ageing:
    """FIFO: payments clear the oldest credits first; what's left is aged by the credit's date."""
    credits = [[to_ist(e.created_at).date(), e.amount_paise] for e in entries if e.amount_paise > 0]
    paid = -sum(e.amount_paise for e in entries if e.amount_paise < 0)
    for c in credits:
        used = min(paid, c[1])
        c[1] -= used
        paid -= used
    buckets = {"0-30": 0, "31-60": 0, "61-90": 0, "90+": 0}
    oldest = None
    for d, amt in credits:
        if amt <= 0:
            continue
        oldest = oldest or d
        days = (today - d).days
        key = "0-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
        buckets[key] += amt
    total = sum(e.amount_paise for e in entries)
    return Ageing(total=total, buckets=buckets, oldest_unpaid=oldest)


@dataclass
class Due:
    contact: Contact
    balance: int
    oldest_unpaid: date | None


def dues(session: Session, business: Business, now: datetime | None = None) -> list[Due]:
    """Everyone with a balance above zero, largest first."""
    today = ist_today(now or utcnow())
    sums = session.execute(
        select(LedgerEntry.contact_id, func.sum(LedgerEntry.amount_paise))
        .where(LedgerEntry.business_id == business.id)
        .group_by(LedgerEntry.contact_id)
        .having(func.sum(LedgerEntry.amount_paise) > 0)
    ).all()
    out = []
    for contact_id, _ in sums:
        contact = session.get(Contact, contact_id)
        a = ageing(effective_entries(session, contact), today)
        out.append(Due(contact, a.total, a.oldest_unpaid))
    return sorted(out, key=lambda d: -d.balance)


@dataclass
class DaySummary:
    credit_given: int
    collected: int
    total_dues: int
    customers_owing: int


def day_summary(session: Session, business: Business, day: date) -> DaySummary:
    rows = session.scalars(select(LedgerEntry).where(LedgerEntry.business_id == business.id)).all()
    reversed_ids = {r.reverses_id for r in rows if r.reverses_id}
    todays = [r for r in rows if r.kind != "reversal" and r.id not in reversed_ids
              and to_ist(r.created_at).date() == day]
    all_dues = dues(session, business)
    return DaySummary(
        credit_given=sum(r.amount_paise for r in todays if r.amount_paise > 0),
        collected=-sum(r.amount_paise for r in todays if r.kind == "payment"),
        total_dues=sum(d.balance for d in all_dues),
        customers_owing=len(all_dues),
    )
