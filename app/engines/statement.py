"""Customer statement (like Khatabook's "Share statement"): every credit, payment and return in a period with the
running balance, the balance brought forward and the balance now, as a page and an A4 PDF the owner shares from
their own WhatsApp. Read-only, from the credit book (credit.effective_entries: undone rows drop out)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from app.dates import to_ist
from app.engines import credit
from app.models import Business, Contact


@dataclass
class Row:
    day: date
    text: str
    debit: int  # the customer owes more (goods on credit)
    credit: int  # paid or returned
    balance: int


@dataclass
class Statement:
    start: date
    end: date
    opening: int
    rows: list[Row] = field(default_factory=list)

    @property
    def closing(self) -> int:
        return self.rows[-1].balance if self.rows else self.opening

    @property
    def debits(self) -> int:
        return sum(r.debit for r in self.rows)

    @property
    def credits(self) -> int:
        return sum(r.credit for r in self.rows)


WORDS = {"credit": "Goods / credit", "payment": "Payment received", "return": "Goods returned"}


def build(session, contact: Contact, start: date, end: date) -> Statement:
    entries = credit.effective_entries(session, contact)
    opening = sum(e.amount_paise for e in entries if to_ist(e.created_at).date() < start)
    st = Statement(start=start, end=end, opening=opening)
    bal = opening
    for e in entries:
        day = to_ist(e.created_at).date()
        if day < start or day > end:
            continue
        bal += e.amount_paise
        text = e.note or WORDS.get(e.kind, e.kind)
        st.rows.append(Row(day=day, text=text, debit=max(e.amount_paise, 0), credit=max(-e.amount_paise, 0),
                           balance=bal))
    return st


def _bal(paise: int) -> str:
    from app.engines.bills import _rs

    if paise > 0:
        return f"{_rs(paise)} due"
    if paise < 0:
        return f"{_rs(-paise)} advance"
    return _rs(0)


def pdf(business: Business, contact: Contact, st: Statement) -> bytes:
    from app.engines import bill_design
    from app.engines.bills import _head, _latin, _rs, _ScaledPDF

    d = bill_design.of(business)
    p = _ScaledPDF(format="A4")
    p.set_auto_page_break(True, 15)
    p.add_page()
    units = 180
    from types import SimpleNamespace

    _head(p, business, SimpleNamespace(invoice_no=None), d, units, gst_doc=False)
    p.ln(3)
    p.set_font("Helvetica", "B", 13)
    p.cell(units, 8, "STATEMENT OF ACCOUNT", align="C", new_x="LMARGIN", new_y="NEXT")
    p.set_font("Helvetica", "", 10)
    who = contact.name + (f" ({contact.company})" if contact.company else "")
    p.cell(units, 6, _latin(f"Customer: {who}"), new_x="LMARGIN", new_y="NEXT")
    if contact.wa_id:
        p.cell(units, 6, f"Ph: {contact.wa_id[-10:]}", new_x="LMARGIN", new_y="NEXT")
    p.cell(units, 6, f"Period: {st.start:%d %b %Y} to {st.end:%d %b %Y}", new_x="LMARGIN", new_y="NEXT")
    p.ln(3)
    cols = (("Date", 24, "L"), ("Details", 76, "L"), ("Debit", 26, "R"), ("Credit", 26, "R"), ("Balance", 28, "R"))
    p.set_font("Helvetica", "B", 9)
    for h, w, a in cols:
        p.cell(w, 7, h, border="B", align=a)
    p.ln()
    p.set_font("Helvetica", "", 9)
    p.cell(100, 6, "Balance brought forward")
    p.cell(52, 6, "")
    p.cell(28, 6, _rs(st.opening), align="R", new_x="LMARGIN", new_y="NEXT")
    for r in st.rows:
        p.cell(24, 6, f"{r.day:%d-%m-%Y}")
        p.cell(76, 6, _latin(r.text)[:48])
        p.cell(26, 6, _rs(r.debit) if r.debit else "", align="R")
        p.cell(26, 6, _rs(r.credit) if r.credit else "", align="R")
        p.cell(28, 6, _rs(r.balance), align="R", new_x="LMARGIN", new_y="NEXT")
    p.set_font("Helvetica", "B", 10)
    p.cell(100, 8, "Total", border="T")
    p.cell(26, 8, _rs(st.debits), border="T", align="R")
    p.cell(26, 8, _rs(st.credits), border="T", align="R")
    p.cell(28, 8, "", border="T", new_x="LMARGIN", new_y="NEXT")
    p.cell(units, 8, _latin(f"Balance on {st.end:%d %b %Y}: {_bal(st.closing)}"), new_x="LMARGIN", new_y="NEXT")
    p.set_font("Helvetica", "", 9)
    if business.upi_vpa and st.closing > 0:
        p.cell(units, 6, _latin(f"Pay by UPI: {business.upi_vpa}"), new_x="LMARGIN", new_y="NEXT")
    p.ln(2)
    p.set_text_color(130)
    p.set_font("Helvetica", "", 8)
    p.cell(units, 5, "Statement made with BizSaathi", new_x="LMARGIN", new_y="NEXT")
    return bytes(p.output())
