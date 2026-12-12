"""Purchase bills from suppliers: supplier invoices and credit notes posted into the books.

Amounts are always our own maths (gst.compute), never the reader's or the AI's. The total printed on the document is
kept as written_paise: within ₹1 of our exact amount it becomes the round-off; further off, the owner is warned
(`mismatch`) and our amount is used.

Vouchers (append-only, books.post):
- purchase:   Dr Purchase (taxable), Dr Input CGST/SGST/IGST, Dr/Cr Round Off, Cr Supplier (total)
- return:     debit_note, every line the other way round (Dr Supplier, Cr Purchase + Input GST)
- payment:    Dr Supplier, Cr Cash/Bank
Stock moves come later with inventory (plan item 4).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import books, gst
from app.models import Account, Business, PurchaseBill, Supplier, Voucher, utcnow

ROUND_LIMIT = 100  # paise: a printed total this close to our exact amount is the supplier's round-off
KINDS = ("purchase", "return")


class PurchaseError(ValueError):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


@dataclass
class PurchaseIn:
    kind: str  # purchase | return
    supplier_name: str
    doc_no: str
    doc_date: date
    lines: list[gst.LineIn]
    supplier_gstin: str = ""
    supplier_address: str = ""
    ref_no: str = ""
    written_paise: int | None = None


@dataclass
class Worked:
    totals: gst.Totals
    intra: bool
    written_paise: int | None = None
    mismatch: int = 0  # written - ours, when more than ROUND_LIMIT apart (0 = fine or nothing written)
    warnings: list[str] = field(default_factory=list)


def clean_doc_no(raw: str | None) -> str:
    return re.sub(r"[^A-Za-z0-9/-]", "", raw or "")[:40]


def own_state(business: Business) -> str:
    return business.state_code or (business.gstin or "")[:2]


def work_out(business: Business, supplier_gstin: str, lines: list[gst.LineIn],
             written_paise: int | None = None) -> Worked:
    """Our totals for a supplier document. Inter-state (IGST) when the supplier's GSTIN state differs from ours."""
    if not lines:
        raise PurchaseError("no_lines")
    g = gst.clean_gstin(supplier_gstin) or ""
    mine = own_state(business)
    intra = not g or not mine or g[:2] == mine
    t = gst.compute(lines, intra=intra, taxed=True, round_rupee=False)
    exact = t.total
    w = Worked(totals=t, intra=intra, written_paise=written_paise)
    if written_paise is not None and abs(written_paise - exact) <= ROUND_LIMIT:
        t.round_off, t.total = written_paise - exact, written_paise
    else:
        rounded = (exact + 50) // 100 * 100  # half-up to the rupee, as most suppliers print
        t.round_off, t.total = rounded - exact, rounded
        if written_paise is not None:
            w.mismatch = written_paise - t.total
    if t.total <= 0:
        raise PurchaseError("zero_total")
    return w


# ---------------- suppliers ----------------

def _account(session: Session, business: Business, name: str) -> Account:
    acc = Account(business_id=business.id, name=books._unique_name(session, business, name),
                  group="sundry_creditors")
    session.add(acc)
    session.flush()
    return acc


def find_supplier(session: Session, business: Business, name: str, gstin: str = "") -> Supplier | None:
    g = gst.clean_gstin(gstin)
    if g:
        s = session.scalar(select(Supplier).where(Supplier.business_id == business.id, Supplier.gstin == g))
        if s:
            return s
    name = " ".join((name or "").split())
    if not name:
        return None
    return session.scalar(select(Supplier).where(Supplier.business_id == business.id,
                                                 func.lower(Supplier.name) == name.lower(),
                                                 Supplier.gstin.is_(None) if g else Supplier.id.is_not(None)))


def supplier_for(session: Session, business: Business, name: str, gstin: str = "", address: str = "",
                 phone: str = "") -> Supplier:
    """The supplier with this GSTIN (else this name), created with its creditor ledger on first use."""
    g = gst.clean_gstin(gstin)
    if gstin and not g:
        raise PurchaseError("bad_gstin")
    s = find_supplier(session, business, name, g or "")
    if s is not None:
        if g and not s.gstin:
            s.gstin, s.state_code = g, g[:2]
        if address and not s.address:
            s.address = address[:300]
        return s
    name = " ".join((name or "").split())[:120]
    if not name:
        raise PurchaseError("name_needed")
    base, n = name, 1
    while session.scalar(select(Supplier.id).where(Supplier.business_id == business.id, Supplier.name == name)):
        n += 1
        name = f"{base[:110]} ({n})"
    s = Supplier(business_id=business.id, name=name, gstin=g, state_code=g[:2] if g else None,
                 address=(address or "")[:300] or None, phone=(phone or "")[:15] or None,
                 account_id=_account(session, business, name).id)
    session.add(s)
    session.flush()
    return s


def get_supplier(session: Session, business: Business, supplier_id: int) -> Supplier:
    s = session.get(Supplier, supplier_id)
    if s is None or s.business_id != business.id:
        raise PurchaseError("no_supplier")
    return s


def suppliers(session: Session, business: Business) -> list[tuple[Supplier, int]]:
    """(supplier, amount owed in paise; negative = they owe us), biggest owed first."""
    bal = books.balances(session, business)
    rows = [(s, -bal.get(s.account_id, 0)) for s in
            session.scalars(select(Supplier).where(Supplier.business_id == business.id))]
    return sorted(rows, key=lambda r: (-r[1], r[0].name.lower()))


def owed(session: Session, supplier: Supplier) -> int:
    return -books.balance(session, session.get(Account, supplier.account_id))


# ---------------- purchase bills ----------------

def is_duplicate(session: Session, business: Business, supplier: Supplier, kind: str, doc_no: str) -> bool:
    return bool(session.scalar(select(PurchaseBill.id).where(
        PurchaseBill.business_id == business.id, PurchaseBill.supplier_id == supplier.id,
        PurchaseBill.kind == kind, PurchaseBill.doc_no == doc_no)))


def record(session: Session, business: Business, p: PurchaseIn, actor: str = "owner",
           at: datetime | None = None) -> PurchaseBill:
    """Save a supplier invoice / credit note and post its voucher. Refuses duplicates (same supplier + number)."""
    if not books.is_on(business):
        raise PurchaseError("books_off")
    if p.kind not in KINDS:
        raise PurchaseError("bad_kind", p.kind)
    doc_no = clean_doc_no(p.doc_no)
    if not doc_no:
        raise PurchaseError("doc_no_needed")
    at = at or utcnow()
    if p.doc_date > to_ist(at).date():
        raise PurchaseError("future_date")
    w = work_out(business, p.supplier_gstin, p.lines, p.written_paise)
    s = supplier_for(session, business, p.supplier_name, p.supplier_gstin, p.supplier_address)
    if is_duplicate(session, business, s, p.kind, doc_no):
        raise PurchaseError("duplicate", doc_no)
    t = w.totals
    sign = 1 if p.kind == "purchase" else -1  # purchase: debits to purchase/GST; return: the other way round
    lines: list[tuple[Account | int, int]] = [(books.system(session, business, "purchase"), sign * t.taxable)]
    for key, amount in (("cgst_in", t.cgst), ("sgst_in", t.sgst), ("igst_in", t.igst)):
        if amount:
            lines.append((books.system(session, business, key), sign * amount))
    if t.round_off:
        lines.append((books.system(session, business, "round_off"), sign * t.round_off))
    lines.append((s.account_id, -sign * t.total))
    lines = [(a, x) for a, x in lines if x]
    what = "Purchase invoice" if p.kind == "purchase" else "Supplier credit note"
    text = f"{what} {doc_no} from {s.name}"
    voucher = books.post(session, business, "purchase" if p.kind == "purchase" else "debit_note", lines, at,
                         text, actor, on=p.doc_date)
    pb = PurchaseBill(business_id=business.id, supplier_id=s.id, kind=p.kind, doc_no=doc_no, doc_date=p.doc_date,
                      ref_no=clean_doc_no(p.ref_no) or None, lines=t.lines, taxable_paise=t.taxable,
                      cgst_paise=t.cgst, sgst_paise=t.sgst, igst_paise=t.igst, round_off_paise=t.round_off,
                      total_paise=t.total, written_paise=p.written_paise, voucher_id=voucher.id, actor=actor[:40],
                      created_at=at)
    session.add(pb)
    session.flush()
    return pb


def get_bill(session: Session, business: Business, bill_id: int) -> PurchaseBill:
    pb = session.get(PurchaseBill, bill_id)
    if pb is None or pb.business_id != business.id:
        raise PurchaseError("no_bill")
    return pb


def bills(session: Session, business: Business, supplier: Supplier | None = None,
          limit: int = 200) -> list[PurchaseBill]:
    q = select(PurchaseBill).where(PurchaseBill.business_id == business.id)
    if supplier is not None:
        q = q.where(PurchaseBill.supplier_id == supplier.id)
    return list(session.scalars(q.order_by(PurchaseBill.doc_date.desc(), PurchaseBill.id.desc()).limit(limit)))


def cancel(session: Session, business: Business, pb: PurchaseBill, actor: str = "owner",
           at: datetime | None = None) -> Voucher:
    """Entered by mistake: the voucher is reversed (books.cancel); the number can then be entered again."""
    if pb.business_id != business.id:
        raise PurchaseError("no_bill")
    if pb.cancelled_at is not None:
        raise PurchaseError("already_cancelled")
    at = at or utcnow()
    v = books.cancel(session, business, books.get_voucher(session, business, pb.voucher_id), actor, at)
    pb.cancelled_at = at
    pb.doc_no = f"{pb.doc_no[:30]}~x{pb.id}"  # frees the number for a corrected entry
    session.flush()
    return v


def pay(session: Session, business: Business, supplier: Supplier, amount_paise: int, via: str = "cash",
        actor: str = "owner", at: datetime | None = None, note: str = "") -> Voucher:
    """Money paid to a supplier: Dr Supplier, Cr Cash/Bank."""
    if not books.is_on(business):
        raise PurchaseError("books_off")
    if supplier.business_id != business.id:
        raise PurchaseError("no_supplier")
    if not isinstance(amount_paise, int) or amount_paise <= 0:
        raise PurchaseError("bad_amount")
    if via not in ("cash", "bank"):
        raise PurchaseError("bad_via", via)
    text = f"Paid to {supplier.name}" + (f": {note}" if note else "")
    return books.post(session, business, "payment", [(supplier.account_id, amount_paise),
                                                      (books.system(session, business, via), -amount_paise)],
                      at, text[:200], actor)
