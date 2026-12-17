"""Double-entry books (Business OS phase 1, items 2-3): chart of accounts, vouchers, balances, trial balance.

Rules (CLAUDE.md "Business OS plan"):
- Every voucher balances: sum of signed line amounts == 0 (debit > 0, credit < 0), integer paise, checked here
  before anything is saved. No zero lines, at least two lines, every account belongs to the same business.
- Vouchers are append-only. Cancel = a reversal voucher of the same type pointing at the original.
- Number series per voucher type per financial year (Apr-Mar): SAL/26-27/0001.
- Accounting is switched on per business (Business.books_from). From then on the credit book (LedgerEntry) and
  bills are mirrored here by the hooks at the bottom, so existing bot/web flows need no change.
"""

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import gst
from app.models import Account, Bill, Business, Contact, LedgerEntry, Voucher, VoucherLine, utcnow

OPENING_NOTE = "Opening balance (imported)"  # credit-book note for opening dues (importer uses it too)

# Indian groups (Tally-style). key: (label, nature, parent). nature decides which side is "normal".
GROUPS: dict[str, tuple[str, str, str | None]] = {
    "capital": ("Capital Account", "liability", None),
    "reserves": ("Reserves & Surplus", "liability", "capital"),
    "loans": ("Loans (Liability)", "liability", None),
    "current_liabilities": ("Current Liabilities", "liability", None),
    "sundry_creditors": ("Sundry Creditors", "liability", "current_liabilities"),
    "duties_taxes": ("Duties & Taxes", "liability", "current_liabilities"),
    "provisions": ("Provisions", "liability", "current_liabilities"),
    "fixed_assets": ("Fixed Assets", "asset", None),
    "investments": ("Investments", "asset", None),
    "current_assets": ("Current Assets", "asset", None),
    "sundry_debtors": ("Sundry Debtors", "asset", "current_assets"),
    "cash": ("Cash-in-Hand", "asset", "current_assets"),
    "bank": ("Bank Accounts", "asset", "current_assets"),
    "stock": ("Stock-in-Hand", "asset", "current_assets"),
    "loans_advances": ("Loans & Advances (Asset)", "asset", "current_assets"),
    "sales": ("Sales Accounts", "income", None),
    "direct_income": ("Direct Incomes", "income", None),
    "indirect_income": ("Indirect Incomes", "income", None),
    "purchase": ("Purchase Accounts", "expense", None),
    "direct_expenses": ("Direct Expenses", "expense", None),
    "indirect_expenses": ("Indirect Expenses", "expense", None),
}

# System ledgers every business gets: key -> (name, group)
SYSTEM_ACCOUNTS: dict[str, tuple[str, str]] = {
    "capital": ("Capital", "capital"),
    "opening": ("Opening Balance Adjustment", "capital"),
    "cash": ("Cash", "cash"),
    "bank": ("Bank", "bank"),
    "sales": ("Sales", "sales"),
    "purchase": ("Purchase", "purchase"),
    "cgst_out": ("Output CGST", "duties_taxes"),
    "sgst_out": ("Output SGST", "duties_taxes"),
    "igst_out": ("Output IGST", "duties_taxes"),
    "cgst_in": ("Input CGST", "duties_taxes"),
    "sgst_in": ("Input SGST", "duties_taxes"),
    "igst_in": ("Input IGST", "duties_taxes"),
    "round_off": ("Round Off", "indirect_expenses"),
    "discount": ("Discount Allowed", "indirect_expenses"),
    "stock": ("Stock-in-Hand", "stock"),  # opening stock only; closing stock comes from engines/stock.py valuation
}

# type -> (number prefix, label). opening = opening balances when books start.
VTYPES: dict[str, tuple[str, str]] = {
    "sales": ("SAL", "Sales"),
    "purchase": ("PUR", "Purchase"),
    "receipt": ("RCT", "Receipt"),
    "payment": ("PMT", "Payment"),
    "contra": ("CON", "Contra"),
    "journal": ("JRN", "Journal"),
    "credit_note": ("CRN", "Credit Note"),
    "debit_note": ("DBN", "Debit Note"),
    "opening": ("OPN", "Opening Balance"),
}

MAX_LINES = 50


class BooksError(ValueError):
    """Voucher refused (unbalanced, wrong account, ...). Message is English for logs; `code` for UI text."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


def nature(group: str) -> str:
    return GROUPS[group][1]


def is_on(business: Business) -> bool:
    return business.books_from is not None


def year_closed(business: Business, day: date | None) -> bool:
    """The day falls in a financial year the owner has closed (engines/yearend.py): nothing dated then may be
    added, changed or deleted."""
    upto = business.books_closed_upto
    return upto is not None and day is not None and day <= upto


# ---------------- chart of accounts ----------------

def seed_chart(session: Session, business: Business) -> None:
    """Create the system ledgers that are missing (idempotent)."""
    have = set(session.scalars(select(Account.key).where(Account.business_id == business.id,
                                                         Account.key.is_not(None))))
    names = set(session.scalars(select(Account.name).where(Account.business_id == business.id)))
    for key, (name, group) in SYSTEM_ACCOUNTS.items():
        if key in have:
            continue
        if name in names:  # owner already made one with this name: adopt it
            acc = session.scalar(select(Account).where(Account.business_id == business.id, Account.name == name))
            acc.key = key
        else:
            session.add(Account(business_id=business.id, name=name, group=group, key=key))
    session.flush()


def system(session: Session, business: Business, key: str) -> Account:
    acc = session.scalar(select(Account).where(Account.business_id == business.id, Account.key == key))
    if acc is None:
        seed_chart(session, business)
        acc = session.scalar(select(Account).where(Account.business_id == business.id, Account.key == key))
    return acc


def _unique_name(session: Session, business: Business, name: str) -> str:
    base, n = name[:100], 1
    candidate = base
    while session.scalar(select(Account.id).where(Account.business_id == business.id, Account.name == candidate)):
        n += 1
        candidate = f"{base} ({n})"
    return candidate


def party(session: Session, business: Business, contact: Contact, supplier: bool = False) -> Account:
    """The ledger of a customer/supplier (created on first use under Sundry Debtors/Creditors)."""
    if contact.business_id != business.id:
        raise BooksError("wrong_business", "contact")
    acc = session.scalar(select(Account).where(Account.business_id == business.id,
                                               Account.contact_id == contact.id))
    if acc is None:
        group = "sundry_creditors" if supplier or contact.party_type == "supplier" else "sundry_debtors"
        acc = Account(business_id=business.id, name=_unique_name(session, business, contact.name), group=group,
                      contact_id=contact.id)
        session.add(acc)
        session.flush()
    return acc


def create_account(session: Session, business: Business, name: str, group: str) -> Account:
    name = " ".join((name or "").split())[:100]
    if not name:
        raise BooksError("name_needed")
    if group not in GROUPS or group in ("sundry_debtors", "sundry_creditors"):
        raise BooksError("bad_group", group)  # party ledgers come from customers/suppliers
    if session.scalar(select(Account.id).where(Account.business_id == business.id, Account.name == name)):
        raise BooksError("name_taken", name)
    acc = Account(business_id=business.id, name=name, group=group)
    session.add(acc)
    session.flush()
    return acc


def get_account(session: Session, business: Business, account_id: int) -> Account:
    acc = session.get(Account, account_id)
    if acc is None or acc.business_id != business.id:
        raise BooksError("no_account", str(account_id))
    return acc


# ---------------- vouchers ----------------

def _fy(d: date) -> str:
    return gst.fy_of(d)


def _check(session: Session, business: Business, lines: list[tuple[Account | int, int]]) -> list[tuple[int, int]]:
    if len(lines) < 2:
        raise BooksError("too_few_lines")
    if len(lines) > MAX_LINES:
        raise BooksError("too_many_lines")
    out = []
    for acc, amount in lines:
        if not isinstance(amount, int) or isinstance(amount, bool):
            raise BooksError("not_paise", repr(amount))
        if amount == 0:
            raise BooksError("zero_line")
        account = acc if isinstance(acc, Account) else session.get(Account, acc)
        if account is None or account.business_id != business.id:
            raise BooksError("wrong_business", "account")
        out.append((account.id, amount))
    if sum(a for _, a in out) != 0:
        raise BooksError("unbalanced", str(sum(a for _, a in out)))
    return out


def post(session: Session, business: Business, vtype: str, lines: list[tuple[Account | int, int]],
         at: datetime | None = None, narration: str | None = None, actor: str = "owner", *,
         on: date | None = None, contact: Contact | None = None, bill: Bill | None = None,
         entry: LedgerEntry | None = None, reverses: Voucher | None = None) -> Voucher:
    """lines: (account, signed paise) with debit > 0 and credit < 0. Refuses anything that doesn't balance."""
    if vtype not in VTYPES:
        raise BooksError("bad_type", vtype)
    checked = _check(session, business, lines)
    at = at or utcnow()
    day = on or to_ist(at).date()
    fy = _fy(day)
    if year_closed(business, day):
        raise BooksError("year_closed", fy)
    seq = (session.scalar(select(func.max(Voucher.seq)).where(
        Voucher.business_id == business.id, Voucher.vtype == vtype, Voucher.fy == fy)) or 0) + 1
    v = Voucher(business_id=business.id, vtype=vtype, fy=fy, seq=seq,
                number=f"{VTYPES[vtype][0]}/{fy[2:4]}-{fy[5:7]}/{seq:04d}", on=day,
                narration=(narration or None) and narration[:200], actor=actor[:40],
                contact_id=contact.id if contact else None, bill_id=bill.id if bill else None,
                ledger_entry_id=entry.id if entry else None, reverses_id=reverses.id if reverses else None,
                created_at=at)
    session.add(v)
    session.flush()
    for account_id, amount in checked:
        session.add(VoucherLine(business_id=business.id, voucher_id=v.id, account_id=account_id,
                                amount_paise=amount))
    session.flush()
    return v


def lines_of(session: Session, voucher: Voucher) -> list[VoucherLine]:
    return list(session.scalars(select(VoucherLine).where(VoucherLine.voucher_id == voucher.id)
                                .order_by(VoucherLine.id)))


def is_cancelled(session: Session, voucher: Voucher) -> bool:
    return bool(session.scalar(select(Voucher.id).where(Voucher.reverses_id == voucher.id)))


def cancel(session: Session, business: Business, voucher: Voucher, actor: str = "owner",
           at: datetime | None = None, reason: str | None = None, on: date | None = None) -> Voucher:
    """Reversal voucher (same type, every line flipped). A voucher is cancelled at most once. on = the reversal's
    date (a document entered by mistake is taken back on its own day, so no month shows half of it)."""
    if voucher.business_id != business.id:
        raise BooksError("wrong_business", "voucher")
    if voucher.reverses_id is not None:
        raise BooksError("is_reversal")
    if is_cancelled(session, voucher):
        raise BooksError("already_cancelled")
    flipped = [(ln.account_id, -ln.amount_paise) for ln in lines_of(session, voucher)]
    text = f"Cancels {voucher.number}" + (f": {reason}" if reason else "")
    return post(session, business, voucher.vtype, flipped, at, text, actor, on=on,
                contact=session.get(Contact, voucher.contact_id) if voucher.contact_id else None,
                reverses=voucher)


def get_voucher(session: Session, business: Business, voucher_id: int) -> Voucher:
    v = session.get(Voucher, voucher_id)
    if v is None or v.business_id != business.id:
        raise BooksError("no_voucher", str(voucher_id))
    return v


# ---------------- balances + reports ----------------

def balances(session: Session, business: Business, upto: date | None = None) -> dict[int, int]:
    """account_id -> signed balance (debit > 0)."""
    q = (select(VoucherLine.account_id, func.sum(VoucherLine.amount_paise))
         .join(Voucher, Voucher.id == VoucherLine.voucher_id)
         .where(VoucherLine.business_id == business.id))
    if upto is not None:
        q = q.where(Voucher.on <= upto)
    return {a: int(s) for a, s in session.execute(q.group_by(VoucherLine.account_id))}


def balance(session: Session, account: Account, upto: date | None = None) -> int:
    q = (select(func.coalesce(func.sum(VoucherLine.amount_paise), 0))
         .join(Voucher, Voucher.id == VoucherLine.voucher_id)
         .where(VoucherLine.business_id == account.business_id, VoucherLine.account_id == account.id))
    if upto is not None:
        q = q.where(Voucher.on <= upto)
    return int(session.scalar(q))


@dataclass
class TBRow:
    account: Account
    debit: int
    credit: int


@dataclass
class TrialBalance:
    rows: list[TBRow]
    debit: int
    credit: int

    @property
    def balanced(self) -> bool:
        return self.debit == self.credit


def trial_balance(session: Session, business: Business, upto: date | None = None) -> TrialBalance:
    bal = balances(session, business, upto)
    accounts = session.scalars(select(Account).where(Account.business_id == business.id)
                               .order_by(Account.group, Account.name))
    rows = [TBRow(a, max(bal[a.id], 0), max(-bal[a.id], 0)) for a in accounts if bal.get(a.id)]
    return TrialBalance(rows, sum(r.debit for r in rows), sum(r.credit for r in rows))


@dataclass
class LedgerLine:
    voucher: Voucher
    amount: int  # signed, debit > 0
    running: int


def ledger(session: Session, account: Account, limit: int = 500) -> list[LedgerLine]:
    rows = session.execute(
        select(Voucher, VoucherLine.amount_paise).join(VoucherLine, VoucherLine.voucher_id == Voucher.id)
        .where(VoucherLine.business_id == account.business_id, VoucherLine.account_id == account.id)
        .order_by(Voucher.on, Voucher.id).limit(limit))
    out, run = [], 0
    for v, amount in rows:
        run += amount
        out.append(LedgerLine(v, amount, run))
    return out


def vouchers(session: Session, business: Business, limit: int = 100) -> list[Voucher]:
    """Day book: latest first."""
    return list(session.scalars(select(Voucher).where(Voucher.business_id == business.id)
                                .order_by(Voucher.on.desc(), Voucher.id.desc()).limit(limit)))


# ---------------- switching on + mirroring the credit book and bills ----------------

def enable(session: Session, business: Business, actor: str = "owner", at: datetime | None = None) -> Voucher | None:
    """Switch accounting on. Today's credit-book balances become one opening voucher
    (Dr each customer, balancing line on Opening Balance Adjustment). Returns that voucher (None if no dues)."""
    if is_on(business):
        raise BooksError("already_on")
    at = at or utcnow()
    seed_chart(session, business)
    business.books_from = to_ist(at).date()
    rows = session.execute(select(LedgerEntry.contact_id, func.sum(LedgerEntry.amount_paise))
                           .where(LedgerEntry.business_id == business.id).group_by(LedgerEntry.contact_id))
    lines: list[tuple[Account | int, int]] = []
    for contact_id, total in rows:
        if total:
            lines.append((party(session, business, session.get(Contact, contact_id)), int(total)))
    if not lines:
        session.flush()
        return None
    lines.append((system(session, business, "opening"), -sum(a for _, a in lines)))
    return post(session, business, "opening", lines, at, "Credit book balances when accounting started", actor)


def start_for_new_shop(session: Session, business: Business, at: datetime) -> None:
    """New shops get accounting on from day one (founder decision 2026-12-12); existing shops switch on themselves."""
    if not is_on(business):
        enable(session, business, actor="system", at=at)


def has_opening(session: Session, business: Business, account: Account) -> bool:
    return bool(session.scalar(select(VoucherLine.id).join(Voucher, Voucher.id == VoucherLine.voucher_id).where(
        Voucher.business_id == business.id, Voucher.vtype == "opening", Voucher.reverses_id.is_(None),
        VoucherLine.account_id == account.id).limit(1)))


def post_opening(session: Session, business: Business, cash: int = 0, bank: int = 0, stock_value: int = 0,
                 actor: str = "owner", at: datetime | None = None) -> Voucher | None:
    """Opening cash, bank and stock (Dr each, Cr Opening Balance Adjustment). Each account at most once; amounts
    may be negative for an overdrawn bank. Returns None when there is nothing to post."""
    if not is_on(business):
        raise BooksError("books_off")
    lines: list[tuple[Account | int, int]] = []
    for key, amount in (("cash", cash), ("bank", bank), ("stock", stock_value)):
        if not amount:
            continue
        acc = system(session, business, key)
        if has_opening(session, business, acc):
            raise BooksError("opening_done", key)
        lines.append((acc, amount))
    if not lines:
        return None
    lines.append((system(session, business, "opening"), -sum(a for _, a in lines)))
    return post(session, business, "opening", lines, at, "Opening cash / bank / stock", actor,
                on=business.books_from)


def _bill_voucher(session: Session, bill_id: int) -> Voucher | None:
    """The bill's sales voucher that still stands (an edited bill has older, cancelled ones too)."""
    reversed_ids = select(Voucher.reverses_id).where(Voucher.reverses_id.is_not(None))
    return session.scalar(select(Voucher).where(Voucher.bill_id == bill_id, Voucher.reverses_id.is_(None),
                                                Voucher.vtype == "sales", Voucher.id.not_in(reversed_ids))
                          .order_by(Voucher.id.desc()).limit(1))


def bill_voucher(session: Session, bill_id: int) -> Voucher | None:
    return _bill_voucher(session, bill_id)


def on_bill(session: Session, business: Business, contact: Contact, bill: Bill, at: datetime,
            actor: str = "owner") -> Voucher | None:
    """Sales voucher for a bill: Dr customer (unpaid) or Cash (paid); Cr Sales (taxable), output GST, round off."""
    if not is_on(business) or bill.total_paise <= 0:
        return None
    money = "bank" if bill.paid_via in ("upi", "bank") else "cash"
    debit = system(session, business, money) if bill.paid else party(session, business, contact)
    taxable = bill.taxable_paise if bill.taxable_paise is not None else bill.total_paise
    lines: list[tuple[Account | int, int]] = [(debit, bill.total_paise), (system(session, business, "sales"),
                                                                          -taxable)]
    for key, amount in (("cgst_out", bill.cgst_paise), ("sgst_out", bill.sgst_paise),
                        ("igst_out", bill.igst_paise)):
        if amount:
            lines.append((system(session, business, key), -amount))
    if bill.round_off_paise:
        lines.append((system(session, business, "round_off"), -bill.round_off_paise))
    lines = [(a, x) for a, x in lines if x]
    text = f"Invoice {bill.invoice_no}" if bill.invoice_no else f"Bill #{bill.number}"
    return post(session, business, "sales", lines, at, text, actor, contact=contact, bill=bill)


def on_entry(session: Session, business: Business, contact: Contact, entry: LedgerEntry, via: str = "cash",
             actor: str = "owner") -> Voucher | None:
    """Mirror one credit-book row. Bill rows are skipped (on_bill posts the full invoice)."""
    if not is_on(business) or entry.bill_id is not None:
        return None
    acc = party(session, business, contact)
    amount = entry.amount_paise
    at = entry.created_at
    if entry.note == OPENING_NOTE:
        return post(session, business, "opening", [(acc, amount), (system(session, business, "opening"), -amount)],
                    at, OPENING_NOTE, actor, contact=contact, entry=entry)
    if amount > 0:  # goods/services on credit without an invoice
        return post(session, business, "sales", [(acc, amount), (system(session, business, "sales"), -amount)],
                    at, entry.note or "Credit book", actor, contact=contact, entry=entry)
    money = system(session, business, "bank" if via == "bank" else "cash")
    return post(session, business, "receipt", [(money, -amount), (acc, amount)], at,
                entry.note or "Payment received", actor, contact=contact, entry=entry)


def on_undo(session: Session, business: Business, undone: LedgerEntry, at: datetime | None = None,
            actor: str = "owner") -> Voucher | None:
    """credit.undo_last reversed `undone`: cancel the voucher that mirrored it (the bill's voucher for bill rows)."""
    if not is_on(business):
        return None
    if undone.bill_id is not None:
        v = _bill_voucher(session, undone.bill_id)
    else:
        v = session.scalar(select(Voucher).where(Voucher.ledger_entry_id == undone.id,
                                                 Voucher.reverses_id.is_(None)))
    if v is None or is_cancelled(session, v):
        return None
    return cancel(session, business, v, actor, at, "undo")
