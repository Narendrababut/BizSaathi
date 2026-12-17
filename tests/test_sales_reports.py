"""Founder (2026-12-17), from the study of the leading billing apps: sales reports (by item with profit, by
customer, by day) and a customer statement to share. Profit = sales before GST - the goods' cost from the price
batch they were sold from; cancelled bills don't count, returns come off; an item with no purchase price is never
given a made-up profit."""

import io
from datetime import date
from decimal import Decimal

import pypdf
from openpyxl import load_workbook
from sqlalchemy import select
from test_flow import NOW, OWNER
from test_purchase_e2e import FAN, _post
from test_purchases import _web_shop
from test_save_routes import _bill
from test_web import OTHER, STAFF, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import returns, salesreport, statement
from app.models import Bill, Contact


def _shop_with_sales(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _post(web, [FAN])  # 4 fans, final purchase rate ₹900 before GST (GST claimed back)
    _bill(web, item0="Ceiling Fan 1200mm", qty0="2", rate0="1200", gst0="18", item1="Fitting labour", qty1="1",
          rate1="500", gst1="18")
    _bill(web, new_name="Suresh", item0="Ceiling Fan 1200mm", qty0="1", rate0="1300", gst0="18")
    return b


def test_sales_by_item_customer_day_with_profit(web, fake_wa, db):
    b = _shop_with_sales(web, fake_wa, db)
    rep = salesreport.build(db, b, date(2026, 12, 1), date(2026, 12, 31))
    fan = next(r for r in rep.items if r.name == "Ceiling Fan 1200mm")
    labour = next(r for r in rep.items if r.name == "Fitting labour")
    assert (fan.qty, fan.taxable, fan.cost, fan.profit) == (Decimal(3), 370000, 270000, 100000)
    assert fan.margin_pct == 27.0
    assert labour.profit is None and not labour.cost_known  # not in the item list: no cost, no profit made up
    assert rep.bills == 2 and rep.taxable == 420000 and rep.unknown_cost == 50000 and rep.profit == 100000
    assert rep.sales == 420000 + rep.tax and [p.name for p in rep.parties] == ["Ramesh", "Suresh"]
    assert rep.parties[0].due_now == rep.parties[0].sales  # billed on credit
    assert len(rep.days) == 1 and rep.days[0].bills == 2
    html = web.get("/app/reports").text
    assert "Ceiling Fan 1200mm" in html and "profit ₹1,000 (27.0%)" in html and "no purchase price" in html
    assert "Sales reports" in web.get("/app/more").text and 'href="/app/reports"' in web.get("/app").text
    assert "Ramesh" in web.get("/app/reports?view=customers").text
    assert "2 bills" in web.get("/app/reports?view=days").text
    wb = load_workbook(io.BytesIO(web.get("/app/reports.xlsx").content))
    assert wb.sheetnames == ["Sales by item", "Sales by customer", "Sales by day"]
    rows = [r for r in wb["Sales by item"].iter_rows(values_only=True) if r and r[0] == "Ceiling Fan 1200mm"]
    assert rows[0][4:7] == (3700.0, 2700.0, 1000.0)


def test_cancelled_bills_and_returns(web, fake_wa, db):
    b = _shop_with_sales(web, fake_wa, db)
    first, second = db.scalars(select(Bill).order_by(Bill.id)).all()
    returns.cancel_bill(db, b, second, at=NOW, reason="mistake")
    returns.credit_note(db, b, first, [Decimal(1), Decimal(0)], at=NOW)
    db.commit()
    rep = salesreport.build(db, b, date(2026, 12, 1), date(2026, 12, 31))
    fan = next(r for r in rep.items if r.name == "Ceiling Fan 1200mm")
    assert (fan.qty, fan.taxable, fan.cost, fan.profit) == (Decimal(1), 120000, 90000, 30000)
    assert rep.bills == 1 and rep.returns > 0 and rep.net == rep.sales - rep.returns
    assert salesreport.build(db, b, date(2026, 11, 1), date(2026, 11, 30)).bills == 0


def test_customer_statement_page_and_pdf(web, fake_wa, db):
    _shop_with_sales(web, fake_wa, db)
    c = db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    web.post(f"/app/customers/{c.id}/entry", data={"kind": "payment", "amount": "1000", "via": "upi",
                                                     "csrf": page_csrf(web, f"/app/customers/{c.id}")})
    st = statement.build(db, c, date(2026, 12, 1), date(2026, 12, 31))
    assert st.opening == 0 and len(st.rows) == 2 and st.rows[1].credit == 100000
    assert st.closing == st.rows[0].debit - 100000
    assert statement.build(db, c, date(2026, 12, 11), date(2026, 12, 31)).opening == st.closing  # before = b/f
    page = web.get(f"/app/customers/{c.id}").text
    assert f'href="/app/customers/{c.id}/statement"' in page and f'/app/quotes/new?contact={c.id}' in page
    html = web.get(f"/app/customers/{c.id}/statement?start=2026-12-01&end=2026-12-31").text
    assert "Statement: Ramesh" in html and "data-share-file" in html
    text = "\n".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(
        web.get(f"/app/customers/{c.id}/statement.pdf?start=2026-12-01&end=2026-12-31").content)).pages)
    assert "STATEMENT OF ACCOUNT" in text and "Ramesh" in text and "Balance brought forward" in text
    assert "due" in text


def test_who_sees_what(web, fake_wa, db):
    _shop_with_sales(web, fake_wa, db)
    c = db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    login(web, fake_wa, STAFF)
    assert web.get("/app/reports").status_code == 403 and web.get("/app/reports.xlsx").status_code == 403
    assert web.get(f"/app/customers/{c.id}/statement").status_code == 200  # staff already see the customer
    login(web, fake_wa, OTHER)
    assert web.get(f"/app/customers/{c.id}/statement").status_code == 404
    assert web.get(f"/app/customers/{c.id}/statement.pdf").status_code == 404
