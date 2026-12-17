"""Simple or GST bill chosen on the New bill screen (founder: "based on selection at bill generation the system should
have an option to display SGST CGST IGST"). A shop without a GSTIN picks GST bill, types its GSTIN there, and the form
comes back as a tax invoice with the lines kept; CGST+SGST for a customer in the shop's state, IGST for another state.
A GST shop can pick Simple bill: GST is still recorded, the saved bill opens in the simple print style."""

from sqlalchemy import select
from test_web import OWNER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.models import Bill


def _gstin(first14: str) -> str:
    from app.engines import gst

    for ch in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if gst.clean_gstin(first14 + ch):
            return first14 + ch
    raise AssertionError


TN = _gstin("33AAACR5055K1Z")
KA = _gstin("29AAACR5055K1Z")


def _post(web, url, **extra):
    data = {"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ramesh", "pay": "cash",
            "item0": "Drill", "qty0": "2", "rate0": "1000", "hsn0": "8467", "gst0": "18"} | extra
    return web.post(url, data=data, follow_redirects=False)


def test_new_bill_offers_simple_or_gst(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    page = web.get("/app/bills/new").text
    assert "data-gst-pick" in page and 'name="want_gst" value="1"' in page and 'name="shop_gstin"' in page
    assert page.index("data-gst-pick") < page.index('name="item0"')  # chosen before the lines


def test_gst_bill_without_gstin_asks_for_it_and_keeps_lines(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = _post(web, "/app/bills/new", want_gst="1")
    assert r.status_code == 200 and "needs your shop" in r.text and 'value="Drill"' in r.text
    assert db.scalar(select(Bill)) is None
    r = _post(web, "/app/bills/gst-on", want_gst="1", shop_gstin="33ABCDE")
    assert "has 7 letters" in r.text and biz(db).gstin is None
    r = _post(web, "/app/bills/gst-on", want_gst="1", shop_gstin=TN.lower(), shop_legal="Sahana Enterprises")
    b = biz(db)
    db.refresh(b)
    assert b.gstin == TN and b.gst_scheme == "regular" and b.state_code == "33" and b.legal_name == "Sahana Enterprises"
    assert "GSTIN saved" in r.text and 'value="Drill"' in r.text and 'name="gst0"' in r.text
    assert 'name="print_style" value="gst"' in r.text  # now a GST shop: the choice is how it prints
    r = _post(web, "/app/bills/new", print_style="gst")
    bill = db.scalar(select(Bill))
    assert r.status_code == 303 and bill.invoice_no and bill.cgst_paise == bill.sgst_paise == 18000
    assert bill.igst_paise == 0 and "style=" not in r.headers["location"]
    page = web.get(r.headers["location"]).text
    assert 'value="gst" checked' in page and "CGST" in page


def test_gstin_typed_with_make_bill_switches_too(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = _post(web, "/app/bills/new", want_gst="1", shop_gstin=TN)
    assert r.status_code == 200 and "GSTIN saved" in r.text and db.scalar(select(Bill)) is None
    db.refresh(biz(db))
    assert biz(db).gstin == TN


def test_customer_in_another_state_gets_igst(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    _post(web, "/app/bills/gst-on", want_gst="1", shop_gstin=TN)
    r = _post(web, "/app/bills/new", b_gstin=KA, b_company="Ramesh Traders")
    bill = db.scalar(select(Bill))
    assert r.status_code == 303 and bill.igst_paise == 36000 and bill.cgst_paise == 0
    page = web.get(f"/app/bills/{bill.id}").text
    assert "IGST" in page[page.index("data-gst-split"):]
    assert 'data-split="inter"' in web.get("/app/bills/new").text


def test_simple_pick_on_a_gst_shop_opens_the_simple_print(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    _post(web, "/app/bills/gst-on", want_gst="1", shop_gstin=TN)
    r = _post(web, "/app/bills/new", print_style="simple")
    bill = db.scalar(select(Bill))
    assert bill.cgst_paise == 18000  # GST still recorded
    assert "made=1&style=simple" in r.headers["location"]
    page = web.get(r.headers["location"]).text
    assert 'value="simple" checked' in page and f"/app/bills/{bill.id}.pdf?size=a5&amp;style=simple" in page


def test_staff_cannot_switch_the_shop_to_gst(web, fake_wa, db):
    from test_web import STAFF

    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    web.post("/logout", data={"csrf": page_csrf(web)})
    login(web, fake_wa, STAFF)
    assert 'name="shop_gstin"' not in web.get("/app/bills/new").text
    r = _post(web, "/app/bills/new", want_gst="1", shop_gstin=TN)
    assert "Only the owner" in r.text and biz(db).gstin is None
    assert _post(web, "/app/bills/gst-on", shop_gstin=TN).status_code in (302, 303, 403)
    db.refresh(biz(db))
    assert biz(db).gstin is None


def test_gstin_typed_in_settings_is_kept_even_on_not_registered(web, fake_wa, db):
    """Founder on staging: GSTIN typed in Settings, but New bill still asked for it. The GST type select was left on
    "Not registered", which threw the GSTIN away; a newly typed GSTIN now means a registered (regular) shop."""
    login(web, fake_wa, OWNER)
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "unregistered",
                                    "gstin": TN})
    db.expire_all()
    b = biz(db)
    assert b.gstin == TN and b.gst_scheme == "regular" and b.state_code == "33"
    page = web.get("/app/bills/new").text
    assert 'name="print_style" value="gst"' in page and 'name="shop_gstin"' not in page  # no GSTIN box asked
    r = _post(web, "/app/bills/new")
    bill = db.scalar(select(Bill))
    assert r.status_code == 303 and bill.cgst_paise == bill.sgst_paise == 18000


def test_bad_gstin_in_settings_is_not_dropped_silently(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "unregistered",
                                        "gstin": "33ABCDE"})
    assert "has 7 letters" in r.text


def test_stored_gstin_is_used_when_gst_bill_is_picked(web, fake_wa, db):
    b = biz(db)
    b.gstin, b.gst_scheme = TN, "unregistered"  # older data: GSTIN kept but shop marked not registered
    db.commit()
    login(web, fake_wa, OWNER)
    assert f'value="{TN}"' in web.get("/app/bills/new").text  # box filled from Settings
    r = _post(web, "/app/bills/new", want_gst="1")
    db.expire_all()
    assert "GSTIN saved" in r.text and biz(db).gst_scheme == "regular"


def test_floating_mic_hidden_on_forms_with_the_save_bar():
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / "app/web/static/app.css").read_text()
    assert "body:has(.savebar) .mic-fab{display:none}" in css
