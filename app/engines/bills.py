"""Bills: totals in plain code (money.py), PDF via fpdf2. Built-in PDF fonts lack '₹', so PDFs print 'Rs.'."""

from datetime import datetime

from fpdf import FPDF
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import credit
from app.models import Bill, Business, Contact
from app.money import format_inr, line_total


def create_bill(session: Session, business: Business, contact: Contact, items: list[dict], paid: bool,
                at: datetime | None = None) -> Bill:
    """items: [{"name", "qty", "price"}] with price in paise. Unpaid bills go to the credit book."""
    lines = [{"name": i["name"], "qty": i["qty"], "price_paise": i["price"],
              "total_paise": line_total(i["qty"], i["price"])} for i in items]
    number = (session.scalar(select(func.max(Bill.number)).where(Bill.business_id == business.id)) or 0) + 1
    bill = Bill(business_id=business.id, contact_id=contact.id, number=number, items=lines,
                total_paise=sum(x["total_paise"] for x in lines), paid=paid)
    if at is not None:
        bill.created_at = at
    session.add(bill)
    session.flush()
    if not paid:
        credit.add_entry(session, business, contact, "credit", bill.total_paise, f"Bill #{number}", bill_id=bill.id,
                         at=at)
    return bill


def _rs(paise: int) -> str:
    return format_inr(paise).replace("₹", "Rs. ")


def _latin(s: str) -> str:
    return s.encode("latin-1", "replace").decode("latin-1")


def render_pdf(business: Business, contact: Contact, bill: Bill, created: datetime | None = None) -> bytes:
    pdf = FPDF(format="A5")
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 9, _latin(business.name or "Bill"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    if business.city:
        pdf.cell(0, 5, _latin(business.city), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    when = to_ist(created or bill.created_at).strftime("%d %b %Y, %I:%M %p")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, _latin(f"Bill no. {bill.number}    {when}"), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, _latin(f"To: {contact.name}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    widths = (62, 20, 23, 23)
    pdf.set_font("Helvetica", "B", 10)
    for w, h, align in zip(widths, ("Item", "Qty", "Rate", "Amount"), "LRRR", strict=True):
        pdf.cell(w, 7, h, border="B", align=align)
    pdf.ln()
    pdf.set_font("Helvetica", "", 10)
    for it in bill.items:
        row = (_latin(it["name"])[:34], str(it["qty"]), _rs(it["price_paise"]), _rs(it["total_paise"]))
        for w, v, align in zip(widths, row, "LRRR", strict=True):
            pdf.cell(w, 7, v, align=align)
        pdf.ln()
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(sum(widths[:3]), 9, "Total", border="T", align="R")
    pdf.cell(widths[3], 9, _rs(bill.total_paise), border="T", align="R")
    pdf.ln(12)
    pdf.set_font("Helvetica", "", 9)
    status = "PAID" if bill.paid else "Added to your account (unpaid)"
    pdf.cell(0, 5, status, new_x="LMARGIN", new_y="NEXT")
    if business.upi_vpa and not bill.paid:
        pdf.cell(0, 5, _latin(f"Pay by UPI: {business.upi_vpa}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_text_color(130)
    pdf.cell(0, 5, "Sent with BizSaathi", new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
