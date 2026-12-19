"""Founder (2026-12-18): "View previous purchase bills should be inside purchase bill, proper filters to be provided
to filter and identify the correct bill. Likewise view sales should be inside Sales bill." Both bill screens have a
New bill | Past bills switch on top, and the past list filters by words, period or From-To dates, status, an item on
the bill, amount from-to, and sorts."""

from datetime import UTC, date, datetime

from sqlalchemy import select
from test_flow import OWNER
from test_save_routes import _bill
from test_web import login
from test_web import web as web  # noqa: F401 - fixture

from app.models import Bill, PurchaseBill, Supplier
from app.web import pastbills as pb

TODAY = date(2026, 12, 18)  # a Friday


def test_periods():
    assert (pb.period(TODAY).start, pb.period(TODAY).end) == (date(2026, 12, 1), date(2026, 12, 31))
    assert pb.period(TODAY, "today").start == TODAY == pb.period(TODAY, "today").end
    assert pb.period(TODAY, "yesterday").start == date(2026, 12, 17)
    assert pb.period(TODAY, "week").start == date(2026, 12, 14)  # Monday
    lm = pb.period(TODAY, "last_month")
    assert (lm.start, lm.end) == (date(2026, 11, 1), date(2026, 11, 30))
    assert pb.period(TODAY, "fy").start == date(2026, 4, 1)
    lfy = pb.period(TODAY, "last_fy")
    assert (lfy.start, lfy.end) == (date(2025, 4, 1), date(2026, 3, 31))
    assert pb.period(date(2027, 2, 3), "fy").start == date(2026, 4, 1)  # Jan-Mar belongs to the year from last April
    feb = pb.period(TODAY, month="2026-02")
    assert (feb.key, feb.start, feb.end) == ("2026-02", date(2026, 2, 1), date(2026, 2, 28))
    c = pb.period(TODAY, "month", frm="2026-12-10", to="2026-12-05")  # dates win; turned round when reversed
    assert (c.key, c.start, c.end) == ("custom", date(2026, 12, 5), date(2026, 12, 10))
    assert pb.period(TODAY, frm="2026-12-10").end == TODAY
    assert pb.period(TODAY, "nonsense").key == "month" and pb.period(TODAY, month="2026-13").key == "month"


def test_item_words_and_amounts():
    lines = [{"name": "Cement bag 50kg"}, {"name": "TMT bar", "hsn": "7214"}]
    assert pb.has_item(lines, pb.words("bag cement")) and pb.has_item(lines, ["7214"])
    assert not pb.has_item(lines, pb.words("steel")) and pb.has_item(lines, [])
    assert pb.amount("1,500") == 150000 and pb.amount("2k") == 200000 and pb.amount("") is None
    assert pb.amount("abc") is None
    assert pb.in_amount(500, None, None) and pb.in_amount(500, 500, 500) and not pb.in_amount(500, 501, None)


def test_sales_screen_has_new_and_past_bills(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    new = web.get("/app/bills/new").text
    assert 'class="billtabs"' in new and 'href="/app/bills"' in new and "Past sales bills" in new
    assert 'aria-current="page"><b class="plus"' in new  # New bill is the one lit
    past = web.get("/app/bills").text
    assert 'href="/app/bills/new" data-tabswap class=""' in past
    assert 'href="/app/bills" data-tabswap class="on" aria-current="page"' in past
    assert "<title>Sales bill" in past or "Sales bill" in past
    more = web.get("/app/more").text
    assert "'/app/bills'" not in more and 'href="/app/bills/new"' in more  # past bills live inside Sales bill now


def test_sales_filters(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    _bill(web)  # Ramesh, cement 2 x 350 = 700 on credit
    _bill(web, new_name="Suresh", item0="TMT bar", qty0="10", rate0="80", pay="cash")  # 800 paid
    _bill(web, new_name="Mohan", item0="Paint", qty0="1", rate0="1500")  # 1,500 on credit
    ramesh, suresh, mohan = db.scalars(select(Bill).order_by(Bill.id)).all()
    from app.models import Contact

    db.get(Contact, mohan.contact_id).wa_id = "919876500011"
    db.commit()
    assert "Bills: 3 · Total ₹3,000" in web.get("/app/bills").text
    assert "Bills: 1 · Total ₹800" in web.get("/app/bills?item=tmt").text
    assert "Bills: 1 · Total ₹700" in web.get("/app/bills?item=bag+cement").text
    assert "Bills: 2 · Total ₹2,300" in web.get("/app/bills?amin=750").text
    assert "Bills: 2 · Total ₹1,500" in web.get("/app/bills?amax=1k").text
    assert "Bills: 1 · Total ₹1,500" in web.get("/app/bills?q=98765").text  # customer's phone
    html = web.get("/app/bills?sort=big").text
    assert html.index(f"/app/bills/{mohan.id}\"") < html.index(f"/app/bills/{suresh.id}\"") \
        < html.index(f"/app/bills/{ramesh.id}\"")
    old = web.get("/app/bills?sort=old").text
    assert old.index(f"/app/bills/{ramesh.id}\"") < old.index(f"/app/bills/{mohan.id}\"")
    # the item names show on each row, so the right bill can be told apart
    assert "Paint" in web.get("/app/bills").text
    # a bill made last month: only with that month / last month / dates / the year
    ramesh.created_at = datetime(2026, 11, 20, 6, 0, tzinfo=UTC)
    suresh.cancelled_at = datetime(2026, 12, 18, 6, 0, tzinfo=UTC)
    db.commit()
    assert "Bills: 1 · Total ₹1,500" in web.get("/app/bills").text  # cancelled not counted
    assert "Bills: 1 · Total ₹700" in web.get("/app/bills?period=last_month").text
    assert "Bills: 1 · Total ₹700" in web.get("/app/bills?frm=2026-11-15&to=2026-11-25").text
    assert "Bills: 2 · Total ₹2,200" in web.get("/app/bills?period=fy").text
    can = web.get("/app/bills?status=cancelled").text
    assert f'href="/app/bills/{suresh.id}"' in can and f'href="/app/bills/{mohan.id}"' not in can
    assert f'href="/app/bills/{suresh.id}"' not in web.get("/app/bills?status=unpaid").text
    # chips keep the other filters; More filters opens and says how many are on; Clear goes back to the start
    html = web.get("/app/bills?frm=2026-11-01&to=2026-12-31&item=paint").text
    assert 'href="/app/bills?frm=2026-11-01&amp;item=paint&amp;to=2026-12-31&amp;status=unpaid"' in html
    assert '<details class="more" open>' in html and "2 on" in html
    assert 'class="btn alt sm" href="/app/bills">✕ Clear filters' in html
    assert '<option value="custom" selected>' in html


def test_purchase_screen_and_filters(web, fake_wa, db):
    import supplier_doc as sd
    from test_purchases import _form_of, _upload, _web_shop

    _web_shop(db)
    login(web, fake_wa, OWNER)
    new = web.get("/app/purchases/new").text
    assert 'class="billtabs"' in new and "Past purchase bills" in new and 'href="/app/purchases"' in new
    web.post("/app/purchases", data=_form_of(_upload(web, sd.pdf(sd.text_invoice())).text))
    bill = db.scalar(select(PurchaseBill))
    sup = db.get(Supplier, bill.supplier_id)
    month = bill.doc_date.strftime("%Y-%m")
    page = web.get(f"/app/purchases?month={month}").text
    assert 'href="/app/purchases" data-tabswap class="on" aria-current="page"' in page
    assert f"/app/purchases/{bill.id}\"" in page
    first = bill.lines[0]["name"].split()[0]
    assert f"/app/purchases/{bill.id}\"" in web.get(f"/app/purchases?period=all&item={first}").text
    assert f"/app/purchases/{bill.id}\"" not in web.get("/app/purchases?period=all&item=zzzz").text
    if sup.gstin:
        assert f"/app/purchases/{bill.id}\"" in web.get(f"/app/purchases?period=all&q={sup.gstin[:6]}").text
    assert f"/app/purchases/{bill.id}\"" in web.get("/app/purchases?period=all&amin=20000&amax=21000").text
    assert f"/app/purchases/{bill.id}\"" not in web.get("/app/purchases?period=all&amin=30000").text
    assert f"/app/purchases/{bill.id}\"" not in web.get("/app/purchases?period=all&kind=cancelled").text
    assert f"/app/purchases/{bill.id}\"" in web.get("/app/purchases?period=all&kind=purchase").text
    d = bill.doc_date.isoformat()
    assert f"/app/purchases/{bill.id}\"" in web.get(f"/app/purchases?frm={d}&to={d}").text
    assert "'/app/purchases'" not in web.get("/app/more").text


def _back(html):
    import re

    m = re.search(r'<a href="([^"]*)" class="back" data-back', html)
    return m.group(1) if m else None


def test_bill_screens_back_and_tools_are_the_same(web, fake_wa, db):
    """Founder 2026-12-19: Back went Home from sales but walked Past -> More on purchases; Past sales bills had no
    Back; photo/document + quotation buttons sat differently on each screen; More had its own photo tiles."""
    login(web, fake_wa, OWNER)
    for new, past in (("/app/bills/new", "/app/bills"), ("/app/purchases/new", "/app/purchases")):
        a, b = web.get(new).text, web.get(past).text
        assert _back(a) == "/app" and _back(b) == "/app"  # both tabs leave the screen the same way
        tools = lambda h: h.split('class="actions tools billtools">')[1].split("</div>")[0]  # noqa: E731
        assert tools(a) == tools(b) and "Photo or document" in tools(a)
        assert a.count("Photo or document") == 1 and b.count("data-tabswap") == 2
    assert "Quotations" in web.get("/app/bills").text.split("billtools")[1][:400]
    assert "Make a quotation instead" not in web.get("/app/bills/new").text
    more = web.get("/app/more").text
    assert "/app/bills/photo" not in more and "/app/purchases/upload" not in more
    assert "/app/bills/new" in more and "/app/purchases/new" in more
