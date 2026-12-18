"""Order lists (founder 2026-12-18: "Wanted list = the list for a vendor"): many items under one supplier or a general
list for all suppliers, several lists per supplier, share on WhatsApp, PDF, edit/delete, mark ordered."""

import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import _shop
from test_wanted import _buy, _item
from test_web import OTHER, STAFF, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import orderlists, purchases, wanted
from app.engines.orderlists import OrderListError
from app.models import OrderList, StaffUser, Supplier, WantedItem


def _supplier(db, b):
    _buy(db, b, "P0", ("Hammer", "1"))
    return db.scalar(select(Supplier).where(Supplier.business_id == b.id))


def test_lists_per_supplier_general_and_typed(db):
    b = _shop(db, "regular")
    s = _supplier(db, b)
    a = orderlists.create(db, b, "tn supplier", title="Monday", at=NOW)
    a2 = orderlists.create(db, b, s.name, at=NOW)  # a second list for the same supplier
    g = orderlists.create(db, b, "", at=NOW)  # general: any supplier
    t = orderlists.create(db, b, "New Traders", "98400 11111", at=NOW)  # not a known supplier yet
    assert (a.supplier_id, a2.supplier_id, g.supplier_id, t.supplier_id) == (s.id, s.id, None, None)
    assert orderlists.supplier_name(db, g) is None and orderlists.supplier_name(db, t) == "New Traders"
    assert orderlists.phone_of(db, t) == "919840011111"
    with pytest.raises(OrderListError, match="bad_phone"):
        orderlists.create(db, b, "X", "123", at=NOW)
    orderlists.update(db, b, g, "New Traders", title="Paint", at=NOW)
    assert (g.supplier_name, g.title) == ("New Traders", "Paint")


def test_add_lines_merge_from_wanted_and_edit(db):
    b = _shop(db, "regular")
    _item(db, b, "Drill", opening="1", reorder="3")  # low: suggest 5
    r1 = wanted.add(db, b, "Putty", "2", "Ramesh", at=NOW)
    r2 = wanted.add(db, b, "putty", "3", "Suresh", at=NOW)
    ol = orderlists.create(db, b, "", at=NOW)
    ps = orderlists.picks(db, b, ol)
    assert [(p.kind, p.name, p.qty) for p in ps] == [("req", "Putty", "2"), ("req", "putty", "3"),
                                                      ("low", "Drill", "5")]
    n = orderlists.add_picked(db, b, ol, [r1.id, r2.id], {ps[2].id: "8"}, NOW)
    assert n == 3
    assert [(x["name"], x["qty"], x["unit"], x["wanted_ids"]) for x in ol.lines] == [
        ("Putty", "5", None, sorted([r1.id, r2.id])), ("Drill", "8", "pcs", [])]
    assert orderlists.picks(db, b, ol) == []  # all on this list now
    other = orderlists.create(db, b, "Someone", at=NOW)
    assert [p.on for p in orderlists.picks(db, b, other)] == [[f"#{ol.id}"]] * 3
    orderlists.add_line(db, b, ol, "drill", "2", at=NOW)  # same item + unit: qty added
    orderlists.add_line(db, b, ol, "Tile cutter", "", "box", at=NOW)
    assert [orderlists.line_text(x) for x in ol.lines] == ["Putty - 5", "Drill - 10 pcs", "Tile cutter - box"]
    orderlists.save_lines(db, b, ol, {0: "6"}, {2}, NOW)
    assert [orderlists.line_text(x) for x in ol.lines] == ["Putty - 6", "Drill - 10 pcs"]
    for bad, call in (("bad_qty", lambda: orderlists.add_line(db, b, ol, "x", "0")),
                      ("no_name", lambda: orderlists.add_line(db, b, ol, " ")),
                      ("bad_qty", lambda: orderlists.save_lines(db, b, ol, {0: "abc"}, set()))):
        with pytest.raises(OrderListError, match=bad):
            call()
    text = orderlists.share_text(db, b, ol, "Order list", "Any supplier")
    assert text == "Order list - Ganesh Hardware\nAny supplier\n\n1. Putty - 6\n2. Drill - 10 pcs"


def test_mark_ordered_purchase_arrives_unmark_and_delete(db):
    b = _shop(db, "regular")
    s = _supplier(db, b)
    _item(db, b, "Drill", opening="1", reorder="3")
    req = wanted.add(db, b, "Putty", "2", "Ramesh", at=NOW)
    ol = orderlists.create(db, b, s.name, at=NOW)
    with pytest.raises(OrderListError, match="empty"):
        orderlists.mark_ordered(db, b, ol, at=NOW)
    ps = orderlists.picks(db, b, ol)
    orderlists.add_picked(db, b, ol, [req.id], {p.id: p.qty for p in ps if p.kind == "low"}, NOW)
    orderlists.add_line(db, b, ol, "Wire 1.5 sqmm", "90", "m", at=NOW)
    orderlists.mark_ordered(db, b, ol, at=NOW)
    assert ol.status == "ordered" and req.status == "ordered"
    w = wanted.build(db, b)
    assert w.open == [] and w.low == [] and sorted(x.name for x in w.ordered) == ["Drill", "Putty", "Wire 1.5 sqmm"]
    with pytest.raises(OrderListError, match="ordered"):
        orderlists.add_line(db, b, ol, "x", "1")
    pb = _buy(db, b, "P1", ("Drill", "5"), ("Putty", "2"))
    assert orderlists.arrived(db, ol) == {0, 1}
    purchases.cancel(db, b, pb, at=NOW)
    assert orderlists.arrived(db, ol) == set()
    made = ol.lines[2]["made"][0]
    orderlists.unmark(db, b, ol, at=NOW)
    db.refresh(req)
    assert ol.status == "draft" and req.status == "open" and db.get(WantedItem, made).status == "dropped"
    assert [p.name for p in orderlists.picks(db, b)] == ["Putty", "Drill"]
    orderlists.mark_ordered(db, b, ol, at=NOW)
    orderlists.delete(db, b, ol, at=NOW)
    db.refresh(req)
    assert req.status == "open" and db.scalar(select(OrderList)) is None


def test_other_business_cannot_see_or_change(db):
    b = _shop(db, "regular")
    b2 = _shop(db, "regular", wa="919000000032")
    ol = orderlists.create(db, b, "", at=NOW)
    req = wanted.add(db, b, "Putty", at=NOW)
    with pytest.raises(OrderListError, match="not_found"):
        orderlists.get(db, b2, ol.id)
    with pytest.raises(OrderListError, match="not_found"):
        orderlists.delete(db, b2, ol)
    ol2 = orderlists.create(db, b2, "", at=NOW)
    assert orderlists.add_picked(db, b2, ol2, [req.id], {}, NOW) == 0
    assert orderlists.lists(db, b2) == [ol2]


def test_pdf(db):
    b = _shop(db, "regular")
    ol = orderlists.create(db, b, "New Traders", "9840011111", "Monday", "Deliver by Friday", at=NOW)
    orderlists.add_line(db, b, ol, "சிமெண்ட்", "10", "bag", at=NOW)
    words = {"title": "Order list", "to": "To", "general": "Any", "item": "Item", "qty": "Qty", "unit": "Unit",
             "date": "Date", "note": "Note", "made": "Made with BizSaathi"}
    out = orderlists.pdf(db, b, ol, words)
    assert out.startswith(b"%PDF")


def test_web_order_lists(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items/new"), "name": "Bulb", "gst_rate": "12",
                                 "price": "50", "purchase": "30", "opening": "2", "reorder": "4", "unit": "pcs"})
    csrf = page_csrf(web, "/app/wanted")
    web.post("/app/wanted", data={"csrf": csrf, "name": "Wall putty", "qty": "2", "asked_by": "Ramesh"})
    page = web.get("/app/wanted").text
    assert "Order lists" in page and "/app/wanted/lists/new" in page and "No order lists yet" in page
    form = web.get("/app/wanted/lists/new").text
    assert "Add everything on To order now (2)" in form
    r = web.post("/app/wanted/lists", data={"csrf": csrf, "supplier": "Sri Traders", "phone": "9840011111",
                                            "title": "Monday", "add_all": "1"})
    assert "Order list saved" in r.text and "Sri Traders" in r.text
    b = biz(db)
    ol = db.scalar(select(OrderList).where(OrderList.business_id == b.id))
    assert [orderlists.line_text(x) for x in ol.lines] == ["Wall putty - 2", "Bulb - 6 pcs"]
    assert "https://wa.me/919840011111?text=Order%20list" in r.text and "Bulb%20-%206%20pcs" in r.text
    assert f"/app/wanted/lists/{ol.id}.pdf" in r.text
    # a second list for the same supplier + a general one
    web.post("/app/wanted/lists", data={"csrf": csrf, "supplier": "Sri Traders"})
    web.post("/app/wanted/lists", data={"csrf": csrf})
    page = web.get("/app/wanted").text
    assert "Order lists (3)" in page and "Any supplier (general list)" in page
    ol_id = ol.id
    base = f"/app/wanted/lists/{ol_id}"
    r = web.post(base + "/line", data={"csrf": csrf, "name": "Tile cutter", "qty": "1", "unit": "pcs"})
    assert "Tile cutter added" in r.text
    assert "Quantity must be" in web.post(base + "/line", data={"csrf": csrf, "name": "x", "qty": "-1"}).text
    web.post(base + "/lines", data={"csrf": csrf, "q0": "4", "q1": "6", "q2": "1"})
    web.post(base + "/lines", data={"csrf": csrf, "q0": "4", "q1": "6", "q2": "1", "remove": "2"})
    db.expire_all()
    assert [orderlists.line_text(x) for x in db.get(OrderList, ol_id).lines] == ["Wall putty - 4", "Bulb - 6 pcs"]
    pdf = web.get(base + ".pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    r = web.post(base + "/edit", data={"csrf": csrf, "supplier": "Sri Traders", "phone": "", "title": "Tuesday"})
    assert "Tuesday" in r.text and "WhatsApp will ask whom" in r.text
    r = web.post(base + "/ordered", data={"csrf": csrf})
    assert "Marked as ordered" in r.text and "Not ordered yet" in r.text
    page = web.get("/app/wanted").text
    assert "On order (2)" in page
    assert "Not ordered yet" in web.post(base + "/unorder", data={"csrf": csrf}).text
    # another shop: 404, nothing changed
    login(web, fake_wa, OTHER)
    assert web.get(base).status_code == 404
    assert web.post(base + "/delete", data={"csrf": page_csrf(web, "/app/wanted")}).status_code == 404
    login(web, fake_wa, OWNER)
    r = web.post(base + "/delete", data={"csrf": page_csrf(web, "/app/wanted")})
    assert "Order list deleted" in r.text
    db.expire_all()
    assert db.get(OrderList, ol_id) is None


def test_staff_can_use_order_lists(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    assert db.scalar(select(StaffUser).where(StaffUser.wa_id == STAFF)) is not None
    login(web, fake_wa, STAFF)
    r = web.post("/app/wanted/lists", data={"csrf": page_csrf(web, "/app/wanted"), "supplier": "Sri Traders"})
    assert "Order list saved" in r.text
    db.expire_all()
    assert db.scalar(select(OrderList)).actor.startswith("staff:")
