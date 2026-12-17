"""/app/reports (owner): sales by item with profit, by customer, by day, for today / this month / last month / this
financial year / any dates, plus the Excel file (engines/salesreport.py). /app/customers/{id}/statement: the
customer's statement for a period, as a page and a PDF to share (engines/statement.py; owner and staff, who already
see the customer page)."""

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.db import get_session
from app.engines import salesreport, sheets, statement
from app.web.deps import Viewer, audit, get_now, owner_viewer, render, shop_viewer
from app.web.pages import _contact

router = APIRouter(prefix="/app", tags=["web-reports"])

VIEWS = ("items", "customers", "days")
PRESETS = ("today", "month", "last_month", "fy")
MAX_DAYS = 400


def period(preset: str, start: str, end: str, today: date) -> tuple[date, date, str]:
    """Dates typed win over a preset; a bad or reversed range falls back to this month."""
    try:
        s, e = date.fromisoformat(start), date.fromisoformat(end)
        if s <= e <= today and (e - s).days <= MAX_DAYS:
            return s, e, ""
    except ValueError:
        pass
    first = today.replace(day=1)
    if preset == "today":
        return today, today, "today"
    if preset == "last_month":
        last = first - timedelta(days=1)
        return last.replace(day=1), last, "last_month"
    if preset == "fy":
        y = today.year if today.month >= 4 else today.year - 1
        return date(y, 4, 1), today, "fy"
    return first, today, "month"


@router.get("/reports")
def reports_page(request: Request, view: str = "items", p: str = "month", start: str = "", end: str = "",
                 v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    today = to_ist(now).date()
    s, e, preset = period(p, start, end, today)
    rep = salesreport.build(db, v.business, s, e)
    return render(request, "reports.html", v, tab="more", rep=rep, view=view if view in VIEWS else "items",
                  preset=preset, presets=PRESETS, today=today.isoformat(), q=f"p={preset}&start={s}&end={e}")


@router.get("/reports.xlsx")
def reports_xlsx(p: str = "month", start: str = "", end: str = "", v: Viewer = Depends(owner_viewer),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    s, e, _ = period(p, start, end, to_ist(now).date())
    rep = salesreport.build(db, v.business, s, e)
    sh = sheets.Sheet("Sales by item", v.business.name or "", sheets.period(s, e))
    sh.heading("Item", "Unit", "Qty", "Sales incl. GST", "Sales before GST", "Cost", "Profit", "Margin %")
    for r in rep.items:
        sh.row(r.name, r.unit, float(r.qty), sheets.rs(r.sales), sheets.rs(r.taxable),
               sheets.rs(r.cost) if r.cost_known else "", sheets.rs(r.profit) if r.cost_known else "",
               r.margin_pct if r.margin_pct is not None else "")
    sh.blank()
    sh.row("Total sales (incl. GST)", "", "", sheets.rs(rep.net))
    sh.row("Profit on items with a known cost", "", "", "", "", sheets.rs(rep.cost), sheets.rs(rep.profit))
    sh.new_sheet("Sales by customer")
    sh.heading("Customer", "Bills", "Sales", "Due now")
    for r in rep.parties:
        sh.row(r.name, r.bills, sheets.rs(r.sales), sheets.rs(r.due_now))
    sh.new_sheet("Sales by day")
    sh.heading("Date", "Bills", "Sales")
    for r in rep.days:
        sh.row(r.day.strftime("%d-%m-%Y"), r.bills, sheets.rs(r.sales))
    audit(db, v, "export", f"sales report {s}..{e}", now)
    db.commit()
    return Response(sh.bytes(), media_type=sheets.XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{sheets.filename("sales", e)}"'})


def _st_period(start: str, end: str, today: date) -> tuple[date, date]:
    try:
        s, e = date.fromisoformat(start), date.fromisoformat(end)
        if s <= e:
            return s, min(e, today)
    except ValueError:
        pass
    y = today.year if today.month >= 4 else today.year - 1
    return date(y, 4, 1), today  # this financial year


@router.get("/customers/{contact_id:int}/statement")
def statement_page(request: Request, contact_id: int, start: str = "", end: str = "",
                   v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session),
                   now: datetime = Depends(get_now)):
    c = _contact(db, v, contact_id)
    s, e = _st_period(start, end, to_ist(now).date())
    st = statement.build(db, c, s, e)
    return render(request, "statement.html", v, tab="customers", c=c, st=st, today=to_ist(now).date().isoformat(),
                  fname=f"Statement-{''.join(ch for ch in c.name if ch.isalnum())[:30] or c.id}.pdf")


@router.get("/customers/{contact_id:int}/statement.pdf")
def statement_pdf(contact_id: int, start: str = "", end: str = "", v: Viewer = Depends(shop_viewer),
                  db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    c = _contact(db, v, contact_id)
    s, e = _st_period(start, end, to_ist(now).date())
    data = statement.pdf(v.business, c, statement.build(db, c, s, e))
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="Statement-{c.id}.pdf"'})
