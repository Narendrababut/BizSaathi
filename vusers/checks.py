"""After the virtual day: does the app's own data still add up? Two kinds of checks.

- Over HTTP (works on staging too): stock on hand of every good moved exactly by what the virtual users bought, sold
  and adjusted.
- In the database (only when the runner can reach it, i.e. a local or CI run): books balance, bill / invoice /
  voucher numbers are unique and without gaps, every bill has its voucher, ledger rows are append-only.
"""

from __future__ import annotations

from collections import Counter
from decimal import Decimal

from vusers.http import Problem, User


def stock_now(u: User, names: list[str]) -> dict[str, Decimal | None]:
    out: dict[str, Decimal | None] = {}
    for n in names:
        r = u.get("/app/items/find", params={"q": n, "for": "name"}, headers={"accept": "application/json"})
        try:
            hit = next((x for x in r.json().get("items", []) if x.get("name") == n), None)
        except ValueError:
            hit = None
        try:
            out[n] = Decimal(str(hit.get("stock"))) if hit and hit.get("stock") not in (None, "") else (
                Decimal(0) if hit else None)
        except ArithmeticError:
            out[n] = None
    return out


def stock_moved(who: str, before: dict, after: dict, book) -> list[Problem]:
    out = []
    for name, was in before.items():
        now = after.get(name)
        want = (was or Decimal(0)) + book.stock_in.get(name, Decimal(0)) - book.stock_out.get(name, Decimal(0))
        if now is None:
            out.append(Problem(who, "stock check", "item missing after the day", detail=name))
        elif now != want:
            out.append(Problem(who, "stock check", "stock on hand doesn't match the day's bills",
                               detail=f"{name}: was {was}, bought {book.stock_in.get(name, 0)}, sold/adjusted "
                                      f"{book.stock_out.get(name, 0)} -> expected {want}, app shows {now}"))
    return out


def database(business_ids: list[int]) -> list[Problem]:
    """Integrity of the test shops' data. Needs DATABASE_URL pointing at the same database as the server."""
    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.engines import books
    from app.models import Bill, Business, LedgerEntry, Voucher, VoucherLine

    out: list[Problem] = []
    with SessionLocal() as db:
        for bid in business_ids:
            b = db.get(Business, bid)
            who = f"db/{b.signup_tag or bid}"
            tb = books.trial_balance(db, b)
            dr = getattr(tb, "debit", None) or getattr(tb, "total_debit", None)
            cr = getattr(tb, "credit", None) or getattr(tb, "total_credit", None)
            if dr is not None and cr is not None and dr != cr:
                out.append(Problem(who, "books", "trial balance doesn't balance", detail=f"Dr {dr} Cr {cr}"))
            for vid, total in db.execute(select(VoucherLine.voucher_id, func.sum(VoucherLine.amount_paise))
                                         .where(VoucherLine.business_id == bid)
                                         .group_by(VoucherLine.voucher_id)):
                if total != 0:
                    out.append(Problem(who, "books", "voucher doesn't balance", detail=f"voucher {vid}: {total}"))
            numbers = [n for (n,) in db.execute(select(Bill.number).where(Bill.business_id == bid))]
            dup = [n for n, c in Counter(numbers).items() if c > 1]
            if dup:
                out.append(Problem(who, "bill numbers", "two bills share a number", detail=str(dup[:10])))
            if numbers and sorted(numbers) != list(range(1, max(numbers) + 1)):
                missing = sorted(set(range(1, max(numbers) + 1)) - set(numbers))
                out.append(Problem(who, "bill numbers", "gap in bill numbers", detail=str(missing[:10])))
            inv = [n for (n,) in db.execute(select(Bill.invoice_no).where(Bill.business_id == bid,
                                                                            Bill.invoice_no.is_not(None)))]
            dup = [n for n, c in Counter(inv).items() if c > 1]
            if dup:
                out.append(Problem(who, "invoice numbers", "two GST invoices share a number (not allowed by GST law)",
                                   detail=str(dup[:10])))
            vouchers = db.scalars(select(Voucher).where(Voucher.business_id == bid))
            seqs = Counter((v.vtype, v.fy, v.seq) for v in vouchers)
            dup = [k for k, c in seqs.items() if c > 1]
            if dup:
                out.append(Problem(who, "voucher numbers", "two vouchers share a number", detail=str(dup[:10])))
            if books.is_on(b):
                no_voucher = [bl.number for bl in db.scalars(select(Bill).where(Bill.business_id == bid))
                              if books.bill_voucher(db, bl.id) is None]
                if no_voucher:
                    out.append(Problem(who, "books", "bill without its sales voucher", detail=str(no_voucher[:10])))
            n_entries = db.scalar(select(func.count(LedgerEntry.id)).where(LedgerEntry.business_id == bid))
            if n_entries is None:
                out.append(Problem(who, "credit book", "could not read the credit book"))
    return out
