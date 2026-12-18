"""Digital visiting card: owner switches it on, QR + public page, guided questions -> enquiry + owner alert."""

import re

import pytest
from sqlalchemy import select
from test_flow import OWNER
from test_web import biz, login, page_csrf, web  # noqa: F401 - web is a fixture

from app.models import Item, Lead
from app.web import card

VISITOR = "919822222222"


@pytest.fixture(autouse=True)
def _fresh_limits():
    card._hits.clear()
    yield
    card._hits.clear()


def switch_on(web, fake_wa, **extra):  # noqa: F811
    login(web, fake_wa, OWNER)
    data = {"on": "1", "phone": "98000 00001", "tagline": "Electricals since 1998", "hours": "9 am - 8 pm",
            "map_url": "https://maps.app.goo.gl/abc123", "csrf": page_csrf(web, "/app/card")} | extra
    r = web.post("/app/card", data=data)
    assert r.status_code == 200 and "Saved." in r.text
    return r


def token_of(html: str) -> str:
    return re.search(r'name="token" value="([^"]+)"', html).group(1)


def ask(web, code, need, **fields):  # noqa: F811
    page = web.get(f"/card/{code}/ask/{need}")
    assert page.status_code == 200
    return web.post(f"/card/{code}/ask/{need}", data={"token": token_of(page.text), "lang": "en"} | fields)


def test_card_is_off_until_owner_switches_it_on(web, fake_wa, db):  # noqa: F811
    login(web, fake_wa, OWNER)
    page = web.get("/app/card")
    assert page.status_code == 200 and "Your card is off" in page.text
    code = biz(db).code
    assert web.get(f"/card/{code}").status_code == 404
    assert web.get(f"/card/{code}/qr.png").status_code == 404


def test_owner_turns_card_on_and_gets_qr(web, fake_wa, db):  # noqa: F811
    r = switch_on(web, fake_wa)
    b = biz(db)
    assert b.card_on and b.card_phone == "919800000001" and b.card_tagline == "Electricals since 1998"
    assert "<svg" in r.text and f"/card/{b.code}" in r.text
    png = web.get(f"/card/{b.code}/qr.png")
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG")
    assert web.get(f"/card/{b.code}/qr.svg").headers["content-type"].startswith("image/svg")
    assert "Scan to talk to us" in web.get(f"/card/{b.code}/poster").text
    web.cookies.clear()  # the public card needs no login
    page = web.get(f"/card/{b.code}")
    assert page.status_code == 200 and "Sri Lakshmi Stores" in page.text
    assert "How can we help you?" in page.text and "tel:+919800000001" in page.text
    assert f"/card/{b.code}/wa/follow" in page.text and "maps.app.goo.gl/abc123" in page.text
    assert "script-src 'self'" in page.headers["content-security-policy"]
    for need in card.NEEDS:
        assert f"/card/{b.code}/ask/{need}" in page.text
    vcf = web.get(f"/card/{b.code}/contact.vcf")
    assert "TEL;TYPE=CELL,VOICE:+919800000001" in vcf.text and "FN:Sri Lakshmi Stores" in vcf.text


def test_card_settings_are_checked(web, fake_wa, db):  # noqa: F811
    login(web, fake_wa, OWNER)
    csrf = page_csrf(web, "/app/card")
    r = web.post("/app/card", data={"on": "1", "phone": "12345", "csrf": csrf})
    assert "10-digit" in r.text and not biz(db).card_on
    r = web.post("/app/card", data={"on": "1", "map_url": "https://evil.example/maps", "csrf": csrf})
    assert "Google Maps link" in r.text and not biz(db).card_on
    r = web.post("/app/card", data={"on": "1", "phone": "", "csrf": csrf})  # enquiries only, no public number
    b = biz(db)
    assert b.card_on and b.card_phone is None
    assert "tel:" not in web.get(f"/card/{b.code}").text
    assert web.post("/app/card", data={"on": "1"}).status_code == 403  # no CSRF


def test_price_question_becomes_enquiry_and_alerts_owner(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa)
    b = biz(db)
    db.add(Item(business_id=b.id, name="Havells wire 2.5 sq mm"))
    db.commit()
    web.cookies.clear()
    form = web.get(f"/card/{b.code}/ask/price")
    assert "Which product?" in form.text and "Havells wire 2.5 sq mm" in form.text  # item suggestions
    r = ask(web, b.code, "price", product="Havells wire 2.5 sq mm", qty="3 coils", name="Anita", phone="98222 22222")
    assert r.status_code == 200 and "Thank you, Anita!" in r.text
    lead = db.scalar(select(Lead).where(Lead.wa_id == VISITOR))
    assert lead.source == "card" and lead.name == "Anita" and lead.status == "open"
    assert "Havells wire 2.5 sq mm" in lead.note and "3 coils" in lead.note
    alert = fake_wa.texts(OWNER)[-1]
    assert "visiting card" in alert and "Anita" in alert and "+919822222222" in alert and "3 coils" in alert
    # directed on: WhatsApp the shop with the request already typed
    assert "https://wa.me/919800000001?text=" in r.text and "Anita" in r.text
    assert fake_wa.to(VISITOR) == []  # the visitor gets nothing from us
    # it shows in the owner's enquiries
    login(web, fake_wa, OWNER)
    assert "visiting card" in web.get("/app/leads").text


def test_each_need_asks_its_own_questions(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa)
    code = biz(db).code
    web.cookies.clear()
    assert "Pick up or delivery?" in web.get(f"/card/{code}/ask/order").text
    assert "When should we call?" in web.get(f"/card/{code}/ask/callback").text
    visit = web.get(f"/card/{code}/ask/visit").text
    assert "When will you come?" in visit and "Directions" in visit
    assert "How can we help?" in web.get(f"/card/{code}/ask/other").text
    assert web.get(f"/card/{code}/ask/hack").status_code == 404

    ask(web, code, "order", items="10 switches, 2 MCB", delivery="delivery", address="Anna Nagar", name="Ravi",
        phone="9833333333")
    order = db.scalar(select(Lead).where(Lead.wa_id == "919833333333"))
    assert "Place an order" in order.note and "Deliver to me" in order.note and "Anna Nagar" in order.note

    ask(web, code, "callback", when="now", topic="bulk rate", name="Meena", phone="9844444444")
    cb = db.scalar(select(Lead).where(Lead.wa_id == "919844444444"))
    tomorrow = db.scalar(select(Lead).where(Lead.wa_id == "919833333333")).next_follow_up
    assert "Call me back" in cb.note and "Right now" in cb.note
    assert cb.next_follow_up < tomorrow  # a call-now request is due at once, not tomorrow


def test_card_in_customers_language(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa)
    code = biz(db).code
    web.cookies.clear()
    assert "हम आपकी क्या मदद करें?" in web.get(f"/card/{code}?lang=hi").text
    assert "எப்படி உதவலாம்" in web.get(f"/card/{code}?lang=ta").text


def test_bad_or_missing_answers_are_asked_again(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa)
    code = biz(db).code
    web.cookies.clear()
    r = ask(web, code, "price", product="Cement", name="Anita", phone="123")
    assert r.status_code == 400 and "10-digit mobile" in r.text and 'value="Cement"' in r.text
    r = ask(web, code, "other", message="", name="Anita", phone="9822222222")
    assert r.status_code == 400 and "what you need" in r.text
    assert db.scalar(select(Lead).where(Lead.wa_id == VISITOR)) is None


def test_spam_guards(web, fake_wa, db, monkeypatch):  # noqa: F811
    switch_on(web, fake_wa)
    code = biz(db).code
    web.cookies.clear()
    fields = {"product": "Cement", "name": "Bot", "phone": "9822222222", "lang": "en"}
    # no / forged / expired form token
    assert web.post(f"/card/{code}/ask/price", data=fields).status_code == 400
    assert web.post(f"/card/{code}/ask/price", data=fields | {"token": "1.abc"}).status_code == 400
    old = card.form_token(code, now=1_000_000)
    assert not card.token_ok(code, old) and card.token_ok(code, card.form_token(code))
    assert not card.token_ok("999999", card.form_token(code))  # a token is for one shop only
    # honeypot: looks fine to a bot, saves nothing
    r = ask(web, code, "price", website="http://spam", **{k: v for k, v in fields.items() if k != "lang"})
    assert r.status_code == 200 and db.scalar(select(Lead).where(Lead.wa_id == VISITOR)) is None
    # per-IP limit
    for i in range(card.IP_LIMIT):
        assert ask(web, code, "other", message="hi", name=f"P{i}", phone=f"98555555{i:02d}").status_code == 200
    assert ask(web, code, "other", message="hi", name="Px", phone="9855555599").status_code == 429


def test_repeat_visitor_updates_their_enquiry(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa)
    code = biz(db).code
    web.cookies.clear()
    ask(web, code, "price", product="Cement", name="Anita", phone="9822222222")
    ask(web, code, "price", product="Sand", name="Anita", phone="9822222222")
    rows = db.scalars(select(Lead).where(Lead.wa_id == VISITOR)).all()
    assert len(rows) == 1 and "Cement" in rows[0].note and "Sand" in rows[0].note


def test_paused_shop_card_is_gone(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa)
    b = biz(db)
    b.paused = True
    db.commit()
    assert web.get(f"/card/{b.code}").status_code == 404


def test_staff_sees_card_but_cannot_change_it(web, fake_wa, db):  # noqa: F811
    from test_web import STAFF

    switch_on(web, fake_wa)
    csrf = page_csrf(web, "/app/staff")
    web.post("/app/staff", data={"name": "Raju", "phone": STAFF[2:], "role": "staff", "csrf": csrf})
    login(web, fake_wa, STAFF)
    page = web.get("/app/card")
    assert page.status_code == 200 and "<svg" in page.text and 'action="/app/card"' not in page.text
    assert web.post("/app/card", data={"on": "", "csrf": page_csrf(web)}).status_code == 403
    assert biz(db).card_on


def test_two_numbers_orders_and_follow_up(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa, order_phone="97000 00009")
    b = biz(db)
    assert b.card_phone == "919800000001" and b.card_order_phone == "919700000009"
    owner_page = web.get("/app/card").text
    assert "QR codes that open WhatsApp" in owner_page and _qrs(owner_page) == 3  # card + order + follow-up
    web.cookies.clear()
    page = web.get(f"/card/{b.code}").text
    assert "WhatsApp to order" in page and "WhatsApp for enquiries" in page and "+91 97000 00009" in page
    # the WhatsApp QRs open a chat with the right person straight away
    r = web.get(f"/card/{b.code}/wa/order", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("https://wa.me/919700000009?text=")
    r = web.get(f"/card/{b.code}/wa/follow?lang=hi", follow_redirects=False)
    assert r.headers["location"].startswith("https://wa.me/919800000001?text=")
    assert web.get(f"/card/{b.code}/wa/boss").status_code == 404
    assert web.get(f"/card/{b.code}/qr.png?to=order").content.startswith(b"\x89PNG")
    assert web.get(f"/card/{b.code}/qr.png?to=boss").status_code == 404
    assert card.qr_target(b.code, "order").endswith(f"/card/{b.code}/wa/order")
    # an order goes to the order number, a price question to the follow-up number
    r = ask(web, b.code, "order", items="10 switches", name="Ravi", phone="9833333333")
    assert "https://wa.me/919700000009?text=" in r.text
    r = ask(web, b.code, "price", product="Cement", name="Anita", phone="9822222222")
    assert "https://wa.me/919800000001?text=" in r.text
    vcf = web.get(f"/card/{b.code}/contact.vcf").text
    assert "+919800000001" in vcf and "+919700000009" in vcf


def test_one_number_serves_both(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa, order_phone="98000 00001")  # same as the follow-up number
    b = biz(db)
    assert b.card_order_phone is None
    assert _qrs(web.get("/app/card").text) == 2  # card + one WhatsApp QR
    r = web.get(f"/card/{b.code}/wa/order", follow_redirects=False)
    assert r.headers["location"].startswith("https://wa.me/919800000001")
    web.cookies.clear()
    assert "WhatsApp to order" not in web.get(f"/card/{b.code}").text
    csrf_page = login(web, fake_wa, OWNER) and page_csrf(web, "/app/card")
    r = web.post("/app/card", data={"on": "1", "phone": "9800000001", "order_phone": "123", "csrf": csrf_page})
    assert "10-digit" in r.text


def test_whatsapp_only_or_whatsapp_and_calls(web, fake_wa, db):  # noqa: F811
    # default: enquiry number takes calls, order number is WhatsApp only
    switch_on(web, fake_wa, order_phone="97000 00009")
    b = biz(db)
    assert b.card_phone_calls and not b.card_order_calls
    web.cookies.clear()
    page = web.get(f"/card/{b.code}").text
    assert "tel:+919800000001" in page and "tel:+919700000009" not in page
    assert '+91 97000 00009 <span class="vc-note">WhatsApp only</span>' in page and "WhatsApp to order" in page
    vcf = web.get(f"/card/{b.code}/contact.vcf").text
    assert "TEL;TYPE=CELL,VOICE:+919800000001" in vcf and "TEL;TYPE=CELL:+919700000009" in vcf
    # after an order, the call button goes to someone who takes calls
    r = ask(web, b.code, "order", items="10 switches", name="Ravi", phone="9833333333")
    assert "https://wa.me/919700000009?text=" in r.text and "tel:+919800000001" in r.text
    # swap: enquiries WhatsApp only, orders WhatsApp & calls
    switch_on(web, fake_wa, order_phone="97000 00009", phone_mode="wa", order_mode="calls")
    web.cookies.clear()
    page = web.get(f"/card/{b.code}").text
    assert "tel:+919700000009" in page and "tel:+919800000001" not in page
    assert '+91 98000 00001 <span class="vc-note">WhatsApp only</span>' in page
    # both take calls: two call buttons
    switch_on(web, fake_wa, order_phone="97000 00009", phone_mode="calls", order_mode="calls")
    web.cookies.clear()
    page = web.get(f"/card/{b.code}").text
    assert "Call for enquiries" in page and "Call to order" in page
    # one number, WhatsApp only: no call button at all
    switch_on(web, fake_wa, order_phone="", phone_mode="wa")
    web.cookies.clear()
    page = web.get(f"/card/{b.code}").text
    assert "tel:" not in page and f"/card/{b.code}/wa/follow" in page
    r = ask(web, b.code, "price", product="Cement", name="Anita", phone="9822222222")
    assert "tel:" not in r.text and "https://wa.me/919800000001?text=" in r.text


def _qrs(page: str) -> int:
    """QR codes on a page (the mic buttons are SVG icons too)."""
    return page.count("<svg") - page.count('<svg class="mic-svg"') - page.count('class="joinqr"')
