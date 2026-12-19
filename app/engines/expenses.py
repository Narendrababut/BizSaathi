"""Quick expenses (like the leading billing apps' "Add expense"): rent, salary, electricity, transport... in a few
taps. Each expense is a payment voucher in the books (Dr the expense ledger, Cr Cash or Bank), so it shows in the
cash/bank book, day book and P&L straight away. No table of its own: the list is read back from the vouchers.
Expense ledgers are made on first use under Indirect Expenses (system keys exp_<cat>), or the owner adds their own.
Delete = books.cancel dated the expense's own day (that month's profit no longer shows it)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import books
from app.engines.books import BooksError
from app.models import Account, Business, Voucher, VoucherLine, utcnow

# key -> ledger name (English on purpose, like the rest of the chart); the web shows each in the shop's language
CATS: dict[str, str] = {
    "rent": "Rent", "salary": "Salary & Wages", "power": "Electricity", "transport": "Transport & Freight",
    "shop": "Shop Expenses", "food": "Tea & Food", "phone": "Phone & Internet", "repair": "Repairs & Maintenance",
    "ads": "Advertising", "bank": "Bank Charges", "other": "Other Expenses",
}
# a picture for each category's tile on the expense page; the owner's own categories get OWN_ICON
ICONS: dict[str, str] = {
    "rent": "🏠", "salary": "👷", "power": "💡", "transport": "🚚", "shop": "🏪", "food": "☕", "phone": "📱",
    "repair": "🔧", "ads": "📣", "bank": "🏦", "other": "🧾",
}
OWN_ICON = "🗂"
GROUPS = ("indirect_expenses", "direct_expenses")
NOT_EXPENSES = ("round_off", "discount")  # system ledgers in the expense groups that aren't owner expenses
VIA = ("cash", "upi", "bank")
MAX_PAISE = 10_000_000_00  # one expense up to ₹1 crore
BACK_DAYS = 400  # how far back an expense can be dated (the year lock still applies)


class ExpenseError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class Expense:
    voucher: Voucher
    account: Account
    amount: int
    via: str  # cash | bank
    note: str
    on: date
    cancelled: bool


def ledger(session: Session, business: Business, cat: str) -> Account:
    """The expense ledger for a category, made on first use."""
    if cat not in CATS:
        raise ExpenseError("bad_cat")
    key = f"exp_{cat}"
    acc = session.scalar(select(Account).where(Account.business_id == business.id, Account.key == key))
    if acc is None:
        books.system(session, business, "cash")  # chart seeded
        acc = Account(business_id=business.id, name=books._unique_name(session, business, CATS[cat]),
                      group="indirect_expenses", key=key)
        session.add(acc)
        session.flush()
    return acc


def own_ledgers(session: Session, business: Business) -> list[Account]:
    """Expense ledgers the owner made (Books > add ledger, or "new category" here), not the system ones."""
    return list(session.scalars(select(Account).where(
        Account.business_id == business.id, Account.group.in_(GROUPS), Account.active.is_(True),
        Account.contact_id.is_(None), Account.key.is_(None)).order_by(Account.name)))


def new_category(session: Session, business: Business, name: str) -> Account:
    try:
        return books.create_account(session, business, name, "indirect_expenses")
    except BooksError as e:
        raise ExpenseError("name_taken" if e.code == "name_taken" else "name_needed") from None


def date_problem(business: Business, day: date, now: datetime) -> str | None:
    today = to_ist(now).date()
    if day > today:
        return "future"
    if day < today - timedelta(days=BACK_DAYS):
        return "too_old"
    if books.year_closed(business, day):
        return "year_closed"
    return None


def add(session: Session, business: Business, account: Account, amount: int, via: str, day: date, note: str = "",
        actor: str = "owner", at: datetime | None = None) -> Voucher:
    at = at or utcnow()
    if not books.is_on(business):
        raise ExpenseError("books_off")
    if account.business_id != business.id or account.group not in GROUPS or account.key in NOT_EXPENSES \
            or account.contact_id is not None:
        raise ExpenseError("bad_cat")
    if not isinstance(amount, int) or amount <= 0 or amount > MAX_PAISE:
        raise ExpenseError("bad_amount")
    if via not in VIA:
        raise ExpenseError("bad_via")
    problem = date_problem(business, day, at)
    if problem:
        raise ExpenseError(problem)
    money = books.system(session, business, "bank" if via in ("upi", "bank") else "cash")
    note = " ".join((note or "").split())[:150]
    text = f"Expense: {account.name}" + (f" - {note}" if note else "") + (" (UPI)" if via == "upi" else "")
    return books.post(session, business, "payment", [(account, amount), (money, -amount)], at, text, actor, on=day)


def rows(session: Session, business: Business, start: date, end: date) -> list[Expense]:
    """Expenses dated start..end (both included), newest first: payment vouchers that debit an expense ledger and
    credit Cash or Bank, reversals left out (a cancelled one is marked)."""
    accs = {a.id: a for a in session.scalars(select(Account).where(Account.business_id == business.id))}
    money = {a.id: a.key for a in accs.values() if a.key in ("cash", "bank")}
    vs = session.scalars(select(Voucher).where(
        Voucher.business_id == business.id, Voucher.vtype == "payment", Voucher.reverses_id.is_(None),
        Voucher.on >= start, Voucher.on <= end).order_by(Voucher.on.desc(), Voucher.id.desc())).all()
    if not vs:
        return []
    ids = [v.id for v in vs]
    lines: dict[int, list[VoucherLine]] = {}
    for ln in session.scalars(select(VoucherLine).where(VoucherLine.voucher_id.in_(ids))):
        lines.setdefault(ln.voucher_id, []).append(ln)
    gone = set(session.scalars(select(Voucher.reverses_id).where(Voucher.reverses_id.in_(ids))))
    out = []
    for v in vs:
        ls = lines.get(v.id, [])
        exp = [ln for ln in ls if ln.amount_paise > 0 and accs[ln.account_id].group in GROUPS
               and accs[ln.account_id].key not in NOT_EXPENSES]
        paid = [ln for ln in ls if ln.amount_paise < 0 and ln.account_id in money]
        if len(exp) != 1 or len(paid) != 1 or len(ls) != 2:
            continue  # a payment to a supplier, or a mixed journal: not a quick expense
        acc = accs[exp[0].account_id]
        narr = (v.narration or "").removesuffix(" (UPI)")
        note = narr.removeprefix(f"Expense: {acc.name}").removeprefix(" - ") if narr.startswith("Expense: ") else narr
        out.append(Expense(voucher=v, account=acc, amount=exp[0].amount_paise, via=money[paid[0].account_id],
                           note=note, on=v.on, cancelled=v.id in gone))
    return out


def by_category(items: list[Expense]) -> list[tuple[Account, int]]:
    totals: dict[int, list] = {}
    for e in items:
        if not e.cancelled:
            totals.setdefault(e.account.id, [e.account, 0])[1] += e.amount
    return sorted(((a, n) for a, n in totals.values()), key=lambda x: -x[1])


def cancel(session: Session, business: Business, voucher: Voucher, actor: str = "owner",
           at: datetime | None = None) -> Voucher:
    if voucher.business_id != business.id or voucher.vtype != "payment":
        raise ExpenseError("not_found")
    if not any(e.voucher.id == voucher.id and not e.cancelled for e in rows(session, business, voucher.on, voucher.on)):
        raise ExpenseError("not_found")
    try:
        return books.cancel(session, business, voucher, actor, at, "expense deleted", on=voucher.on)
    except BooksError as e:
        raise ExpenseError("year_closed" if e.code == "year_closed" else "not_found") from None


def choice_of(account: Account) -> str:
    """The value the expense form uses for a ledger: the category key ("rent") or "a<id>" for the owner's own."""
    if account.key and account.key.startswith("exp_") and account.key[4:] in CATS:
        return account.key[4:]
    return f"a{account.id}"


def most_used(items: list[Expense]) -> dict[str, int]:
    """Form value -> how many times it was used (cancelled ones left out), for putting the usual ones first."""
    out: dict[str, int] = {}
    for e in items:
        if not e.cancelled:
            k = choice_of(e.account)
            out[k] = out.get(k, 0) + 1
    return out
