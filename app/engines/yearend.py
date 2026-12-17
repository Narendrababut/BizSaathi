"""Year-end closing for the Indian financial year (1 April - 31 March).

The books here are one running set (as in Tally), so what a closed year leaves behind is already the next year's
start without posting anything:
- cash, bank, what customers owe, what is owed to suppliers, GST ledgers and capital keep running: their balance on
  31 March is the opening balance on 1 April;
- closing stock on 31 March (stock.py valuation, weighted average) is the next year's opening stock (reports.pnl
  takes the opening stock as the valuation the day before the period starts);
- the year's profit stays with capital on the balance sheet (shown as "profit up to <closing day>").

What closing adds:
- a summary of the year (sales, purchases, GST, profit, closing stock, money and dues at 31 March), kept as it was
  on the day of closing (YearClose.summary), with checks the owner should look at first;
- the lock: Business.books_closed_upto. Nothing dated on or before it can be added, changed or deleted (books.post
  refuses it, and bills / purchases / returns / stock counts and adjustments say so before trying);
- years close in order, only after 31 March has passed; the owner can reopen the last closed year (logged).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import books, gst, reports, stock
from app.models import Business, StockCount, Voucher, YearClose, utcnow


class YearError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code, self.detail = code, detail


def bounds(fy: str) -> tuple[date, date]:
    """'2025-26' -> (1 Apr 2025, 31 Mar 2026)."""
    try:
        start = int(fy[:4])
    except (TypeError, ValueError):
        raise YearError("bad_year", str(fy)[:10]) from None
    if len(fy) != 7 or fy[4] != "-" or fy[5:] != str(start + 1)[2:]:
        raise YearError("bad_year", fy[:10])
    return date(start, 4, 1), date(start + 1, 3, 31)


def next_fy(fy: str) -> str:
    return gst.fy_of(bounds(fy)[1] + timedelta(days=1))


def prev_fy(fy: str) -> str:
    return gst.fy_of(bounds(fy)[0] - timedelta(days=1))


def first_fy(session: Session, business: Business) -> str | None:
    """The first year that has anything in the books (or the year the books started)."""
    first = session.scalar(select(func.min(Voucher.on)).where(Voucher.business_id == business.id))
    days = [d for d in (first, business.books_from) if d is not None]
    return gst.fy_of(min(days)) if days else None


def to_close(session: Session, business: Business) -> str | None:
    """The year that closes next: the one after the last closed year, else the first year of the books."""
    if business.books_closed_upto is not None:
        return gst.fy_of(business.books_closed_upto + timedelta(days=1))
    return first_fy(session, business)


def years(session: Session, business: Business, today: date) -> list[str]:
    """Every year from the first one of the books to this one, newest first."""
    first = first_fy(session, business) or gst.fy_of(today)
    out, fy = [], gst.fy_of(today)
    while True:
        out.append(fy)
        if fy <= first:
            return out
        fy = prev_fy(fy)


def is_closed(business: Business, fy: str) -> bool:
    return books.year_closed(business, bounds(fy)[1])


def last_close(session: Session, business: Business, fy: str) -> YearClose | None:
    return session.scalar(select(YearClose).where(YearClose.business_id == business.id, YearClose.fy == fy)
                          .order_by(YearClose.id.desc()).limit(1))


@dataclass
class Summary:
    fy: str
    start: date
    end: date
    sales: int  # net of credit notes, before GST
    purchases: int  # net of supplier credit notes (with GST where it is a cost)
    direct_expenses: int
    other_income: int  # direct + indirect incomes
    indirect_expenses: int
    opening_stock: int
    closing_stock: int
    gross_profit: int
    net_profit: int
    gst_collected: int  # output CGST + SGST + IGST of the year
    gst_paid_on_buying: int  # input CGST + SGST + IGST claimed in the year
    written_off: int  # stock adjustments out (damaged, expired, lost, given free, own use), at average cost
    cash: int  # at 31 March
    bank: int
    customers_owe: int
    owed_to_suppliers: int
    negative_items: list[str]  # items whose stock was below zero on 31 March
    balanced: bool

    @property
    def gst_net(self) -> int:
        return self.gst_collected - self.gst_paid_on_buying

    def as_dict(self) -> dict:
        d = dict(self.__dict__)
        d["start"], d["end"] = self.start.isoformat(), self.end.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> Summary:
        d = dict(d)
        d["start"], d["end"] = date.fromisoformat(d["start"]), date.fromisoformat(d["end"])
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


GST_OUT = ("cgst_out", "sgst_out", "igst_out")
GST_IN = ("cgst_in", "sgst_in", "igst_in")


def summary(session: Session, business: Business, fy: str, upto: date | None = None) -> Summary:
    """The year's figures from the books and the stock (upto = today for a year not over yet)."""
    start, end = bounds(fy)
    end = min(end, upto) if upto is not None else end
    p = reports.pnl(session, business, start, end)
    moved = reports._period_balances(session, business, start, end)
    sys_id = {k: books.system(session, business, k).id for k in GST_OUT + GST_IN + ("cash", "bank")}
    bs = reports.balance_sheet(session, business, end)
    debtors = next((x.amount for x in bs.assets if x.name.startswith("Sundry Debtors")), 0)
    creditors = next((x.amount for x in bs.liabilities if x.name.startswith("Sundry Creditors")), 0)
    bal = books.balances(session, business, end)
    written_off = 0
    for sc in session.scalars(select(StockCount).where(StockCount.business_id == business.id,
                                                       StockCount.kind == "adjust", StockCount.on >= start,
                                                       StockCount.on <= end, StockCount.cancelled_at.is_(None))):
        written_off += sum(-int(ln.get("value") or 0) for ln in sc.lines if int(ln.get("value") or 0) < 0)
    negative = [r.item.name for r in stock.summary(session, business, end) if r.qty < 0]
    return Summary(
        fy=fy, start=start, end=end, sales=p._sum(p.sales), purchases=p._sum(p.purchases),
        direct_expenses=p._sum(p.direct_expenses), other_income=p._sum(p.direct_income) + p._sum(p.indirect_income),
        indirect_expenses=p._sum(p.indirect_expenses), opening_stock=p.opening_stock, closing_stock=p.closing_stock,
        gross_profit=p.gross_profit, net_profit=p.net_profit,
        gst_collected=-sum(moved.get(sys_id[k], 0) for k in GST_OUT),
        gst_paid_on_buying=sum(moved.get(sys_id[k], 0) for k in GST_IN),
        written_off=written_off, cash=bal.get(sys_id["cash"], 0), bank=bal.get(sys_id["bank"], 0),
        customers_owe=debtors, owed_to_suppliers=creditors, negative_items=negative[:50],
        balanced=bs.balanced and books.trial_balance(session, business, end).balanced)


def close(session: Session, business: Business, fy: str, actor: str = "owner",
          at: datetime | None = None) -> YearClose:
    """Close the year: its summary is kept and nothing dated in it can change any more."""
    at = at or utcnow()
    if not books.is_on(business):
        raise YearError("books_off")
    start, end = bounds(fy)
    if to_ist(at).date() <= end:
        raise YearError("not_over", end.strftime("%d %b %Y"))
    if is_closed(business, fy):
        raise YearError("already_closed", fy)
    want = to_close(session, business)
    if want is not None and fy != want:
        raise YearError("in_order", want)
    s = summary(session, business, fy)
    yc = YearClose(business_id=business.id, fy=fy, summary=s.as_dict(), actor=actor[:40], created_at=at)
    session.add(yc)
    business.books_closed_upto = end
    session.flush()
    return yc


def reopen(session: Session, business: Business, fy: str, actor: str = "owner",
           at: datetime | None = None) -> YearClose:
    """Open the last closed year again (a mistake found after closing). Only the latest closed year."""
    at = at or utcnow()
    start, end = bounds(fy)
    if business.books_closed_upto != end:
        raise YearError("not_last", fy)
    yc = last_close(session, business, fy)
    if yc is not None:
        yc.reopened_at = at
    earlier = start - timedelta(days=1)
    business.books_closed_upto = earlier if session.scalar(select(YearClose.id).where(
        YearClose.business_id == business.id, YearClose.fy == gst.fy_of(earlier),
        YearClose.reopened_at.is_(None))) else None
    session.flush()
    return yc


def first_open_day(business: Business) -> date | None:
    """The oldest day a document may still carry (None = no year closed)."""
    upto = business.books_closed_upto
    return upto + timedelta(days=1) if upto is not None else None
