"""Wanted list: customer requests + low-stock items to order, shared with the supplier, marked arrived by the
purchase bill, and kept per business."""

from datetime import date

import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_gst_scheme import TN, _shop
from test_web import OTHER, STAFF, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import bills, credit, purchases, wanted
from app.engines.gst import LineIn
from app.engines.purchases import PurchaseIn
from app.engines.wanted import WantedError
from app.models import Item, StaffUser, WantedItem


def _item(db, b, name="Drill", opening="10", reorder=None, unit="pcs"):
    it = Item(business_id=b.id, name=name, hsn="8467", unit=unit, gst_bp=1800, price_paise=250000,
              purchase_paise=200000, opening_stock=opening, reorder_level=reorder)
    db.add(it)
    db.flush()
    return it


def _buy(db, b, no, *lines, kind="purchase"):
    return purchases.record(db, b, PurchaseIn(kind, "TN Supplier", no, date(2026, 12, 9),
                                              [LineIn(n, q, 100000, "8467", "pcs", 1800) for n, q in lines],
                                              supplier_gstin=TN), at=NOW)


def test_add_requests_and_checks(db):
    b = _shop(db, "regular")
    it = _item(db, b)
    w = wanted.add(db, b, "  drill ", "2", "Ramesh", "98400 12345", "13 mm", at=NOW)
    assert (w.name, w.qty, w.phone, w.item_id, w.status) == ("Drill", "2", "919840012345", it.id, "open")
    other = wanted.add(db, b, "Wall putty 20kg", at=NOW)
    assert other.item_id is None and other.qty is None and other.phone is None
    for bad, kw in (("no_name", {"name": " "}), ("bad_qty", {"name": "x", "qty": "0"}),
                    ("bad_qty", {"name": "x", "qty": "-1"}), ("bad_qty", {"name": "x", "qty": "abc"}),
                    ("bad_phone", {"name": "x", "phone": "12345"})):
        with pytest.raises(WantedError, match=bad):
            wanted.add(db, b, **kw)


def test_low_stock_and_order_list(db):
    b = _shop(db, "regular")
    _item(db, b, "Drill", opening="1", reorder="3")  # low: 1 on hand, warn at 3 -> refill to 6 = order 5
    _item(db, b, "Hammer", opening="10", reorder="3")  # not low
    wanted.add(db, b, "Putty", "2", "Ramesh", at=NOW)
    wanted.add(db, b, "putty", "3", "Suresh", at=NOW)
    wanted.add(db, b, "Tile cutter", at=NOW)
    w = wanted.build(db, b)
    assert [x.item.name for x in w.low] == ["Drill"] and w.low[0].suggest == "5"
    assert w.to_order == 4
    assert wanted.order_lines(w) == [("Putty", "5"), ("Tile cutter", ""), ("Drill", "5 pcs")]
    assert wanted.share_text(b, w, "Order list") == (
        "Order list - Ganesh Hardware\n1. Putty - 5\n2. Tile cutter\n3. Drill - 5 pcs")
    # one request without a qty: the merged line says no qty rather than a wrong total
    wanted.add(db, b, "Putty", at=NOW)
    assert wanted.order_lines(wanted.build(db, b))[0] == ("Putty", "")


def test_sales_make_low_and_ordering_hides_it_until_it_arrives(db):
    b = _shop(db, "regular")
    drill = _item(db, b, "Drill", opening="5", reorder="2")
    assert wanted.build(db, b).low == []
    c = credit.create_contact(db, b, "Ramesh")
    bills.create_invoice(db, b, c, [LineIn("Drill", "4", 250000, "8467", "pcs", 1800)], paid=False, at=NOW)
    w = wanted.build(db, b)
    assert [x.item.name for x in w.low] == ["Drill"] and w.low[0].suggest == "3"
    row = wanted.order_low_item(db, b, drill, "6", at=NOW)
    w = wanted.build(db, b)
    assert w.low == [] and w.ordered == [row] and w.to_order == 0
    pb = _buy(db, b, "P1", ("Drill", "6"))
    db.refresh(row)
    assert row.status == "arrived" and row.purchase_id == pb.id
    assert wanted.build(db, b).arrived == [row]


def test_purchase_marks_requests_arrived_and_cancel_undoes(db):
    b = _shop(db, "regular")
    asked = wanted.add(db, b, "Putty", "2", "Ramesh", "9840012345", at=NOW)
    ordered = wanted.set_status(db, b, wanted.add(db, b, "PUTTY", at=NOW), "ordered", NOW)
    unrelated = wanted.add(db, b, "Tile cutter", at=NOW)
    dropped = wanted.set_status(db, b, wanted.add(db, b, "Putty", at=NOW), "dropped", NOW)
    _buy(db, b, "CN1", ("Putty", "1"), kind="return")  # a supplier credit note brings nothing in
    assert asked.status == "open"
    pb = _buy(db, b, "P1", ("putty", "5"))
    for x in (asked, ordered, unrelated, dropped):
        db.refresh(x)
    assert (asked.status, ordered.status, unrelated.status, dropped.status) == ("arrived", "arrived", "open",
                                                                                "dropped")
    purchases.cancel(db, b, pb, at=NOW)
    db.refresh(asked)
    assert asked.status == "ordered" and asked.purchase_id is None
    wanted.set_status(db, b, asked, "done", NOW)
    assert asked not in wanted.build(db, b).arrived + wanted.build(db, b).ordered


def test_other_business_rows_are_not_visible_or_changeable(db):
    b = _shop(db, "regular")
    b2 = _shop(db, "regular", wa="919000000032")
    x = wanted.add(db, b, "Putty", at=NOW)
    assert wanted.build(db, b2).open == []
    with pytest.raises(WantedError, match="not_found"):
        wanted.get(db, b2, x.id)
    with pytest.raises(WantedError, match="not_found"):
        wanted.set_status(db, b2, x, "dropped")
    with pytest.raises(WantedError, match="not_found"):
        wanted.order_low_item(db, b2, _item(db, b), "1")
    _buy(db, b2, "P1", ("Putty", "5"))
    db.refresh(x)
    assert x.status == "open"


def test_web_wanted_list(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/items", data={"csrf": page_csrf(web, "/app/items"), "name": "Bulb", "gst_rate": "12",
                                 "price": "50", "purchase": "30", "opening": "2", "reorder": "4", "unit": "pcs"})
    csrf = page_csrf(web, "/app/wanted")
    r = web.post("/app/wanted", data={"csrf": csrf, "name": "Wall putty", "qty": "2", "asked_by": "Ramesh",
                                      "phone": "9840012345", "note": "white"})
    assert "Wall putty added to the wanted list" in r.text
    assert "Quantity must be a number" in web.post("/app/wanted", data={"csrf": csrf, "name": "x", "qty": "0"}).text
    page = web.get("/app/wanted").text
    assert "Wall putty" in page and "Ramesh" in page and "Bulb" in page and "Low stock" in page
    assert "https://wa.me/?text=Order%20list" in page
    assert "Wall%20putty%20-%202" in page and "Bulb%20-%206%20pcs" in page
    assert "2 things to order" in web.get("/app").text
    b = biz(db)
    row = db.scalar(select(WantedItem).where(WantedItem.business_id == b.id))
    bulb = db.scalar(select(Item).where(Item.business_id == b.id))
    web.post(f"/app/wanted/{row.id}", data={"csrf": csrf, "action": "ordered"})
    web.post(f"/app/wanted/low/{bulb.id}", data={"csrf": csrf, "qty": "10"})
    page = web.get("/app/wanted").text
    assert "On order (2)" in page and "Nothing to order right now" in page
    web.post(f"/app/wanted/{row.id}", data={"csrf": csrf, "action": "arrived"})
    page = web.get("/app/wanted").text
    assert "Arrived: tell the customer" in page and "https://wa.me/919840012345?text=Hello%20Ramesh" in page
    web.post(f"/app/wanted/{row.id}", data={"csrf": csrf, "action": "done"})
    db.expire_all()
    assert db.get(WantedItem, row.id).status == "done"
    # another shop can't touch it
    login(web, fake_wa, OTHER)
    r = web.post(f"/app/wanted/{row.id}", data={"csrf": page_csrf(web, "/app/wanted"), "action": "reopen"})
    assert "Not found" in r.text
    db.expire_all()
    assert db.get(WantedItem, row.id).status == "done" and "Wall putty" not in web.get("/app/wanted").text


def test_staff_can_note_requests(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    assert db.scalar(select(StaffUser).where(StaffUser.wa_id == STAFF)) is not None
    login(web, fake_wa, STAFF)
    web.post("/app/wanted", data={"csrf": page_csrf(web, "/app/wanted"), "name": "Cable 1.5 sqmm", "qty": "90"})
    db.expire_all()
    row = db.scalar(select(WantedItem).where(WantedItem.name == "Cable 1.5 sqmm"))
    assert row.actor.startswith("staff:") and row.business_id == biz(db).id
