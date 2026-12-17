"""Visiting card -> offers list: a visitor who ticks yes becomes a customer who agreed to offers (Promote reaches
them) and is shown the shop's WhatsApp group invite link. WhatsApp itself never lets us add them to a group."""

from sqlalchemy import select
from test_card import VISITOR, _fresh_limits, ask, switch_on, token_of  # noqa: F401 - fixture
from test_flow import OWNER
from test_web import biz, login, page_csrf, web  # noqa: F401 - web is a fixture

from app.bot import sending
from app.models import Contact
from app.web import card

GROUP = "https://chat.whatsapp.com/AbCdEfGhIj1234567890"


def join(web, code, **fields):  # noqa: F811
    page = web.get(f"/card/{code}/join")
    assert page.status_code == 200
    return web.post(f"/card/{code}/join", data={"token": token_of(page.text), "lang": "en"} | fields)


def test_scan_join_adds_to_offers_list_and_shows_group(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa, group_link=GROUP)
    b = biz(db)
    assert b.card_group_link == GROUP
    owner_page = web.get("/app/card").text
    assert "Offers sign-up QR" in owner_page and f"/card/{b.code}/join" in owner_page
    assert web.get(f"/card/{b.code}/qr.png?to=join").content.startswith(b"\x89PNG")
    assert card.qr_target(b.code, "join").endswith(f"/card/{b.code}/join")
    web.cookies.clear()
    home = web.get(f"/card/{b.code}").text
    assert f"/card/{b.code}/join" in home and "Get our offers on WhatsApp" in home
    r = join(web, b.code, name="Anita", phone="98222 22222")  # no tick: nothing saved
    assert r.status_code == 400 and "tick the box" in r.text
    assert db.scalar(select(Contact).where(Contact.wa_id == VISITOR)) is None
    r = join(web, b.code, name="Anita", phone="98222 22222", agree="1")
    assert r.status_code == 200 and "You're on" in r.text.replace("&#39;", "'")
    assert GROUP in r.text and "Join our WhatsApp group" in r.text
    c = db.scalar(select(Contact).where(Contact.business_id == b.id, Contact.wa_id == VISITOR))
    assert c.name == "Anita" and c.can_message and c.opt_in_source == "card"
    assert c in sending.broadcast_recipients(db, b)  # Promote offers reach them
    assert "joined your offers list" in fake_wa.texts(OWNER)[-1]
    assert fake_wa.to(VISITOR) == []
    again = join(web, b.code, name="Anita", phone="9822222222", agree="1")
    assert "already on" in again.text
    assert len(db.scalars(select(Contact).where(Contact.wa_id == VISITOR)).all()) == 1


def test_existing_customer_without_consent_joins_but_stopped_number_stays_stopped(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa)
    b = biz(db)
    from app.engines import credit
    from app.models import utcnow

    known = credit.create_contact(db, b, "Ravi", "919833333333")
    stopped = credit.create_contact(db, b, "Mala", "919844444444", opt_in_source="self")
    stopped.opted_out_at = utcnow()
    db.commit()
    web.cookies.clear()
    r = join(web, b.code, name="Ravi K", phone="9833333333", agree="1")
    db.refresh(known)
    assert known.can_message and known.name == "Ravi"  # name kept
    assert "Join our WhatsApp group" not in r.text  # no group link saved
    r = join(web, b.code, name="Mala", phone="9844444444", agree="1")
    db.refresh(stopped)
    assert not stopped.can_message and "START REMINDERS" in r.text


def test_request_form_tick_also_joins(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa, group_link=GROUP)
    b = biz(db)
    web.cookies.clear()
    assert "send me offers" in web.get(f"/card/{b.code}/ask/callback").text
    ask(web, b.code, "callback", when="today", name="Kiran", phone="98555 55555")  # not ticked
    assert not db.scalar(select(Contact).where(Contact.wa_id == "919855555555"))
    r = ask(web, b.code, "price", product="Wire", name="Anita", phone="98222 22222", offers="1")
    assert GROUP in r.text
    c = db.scalar(select(Contact).where(Contact.wa_id == VISITOR))
    assert c.can_message and "joined your offers list" in fake_wa.texts(OWNER)[-1]


def test_group_link_is_checked(web, fake_wa, db):  # noqa: F811
    login(web, fake_wa, OWNER)
    csrf = page_csrf(web, "/app/card")
    r = web.post("/app/card", data={"on": "1", "group_link": "https://evil.example/join", "csrf": csrf})
    assert "chat.whatsapp.com/ or" in r.text and biz(db).card_group_link is None
    ok = "https://whatsapp.com/channel/0029VaAbCdEfGh123456"
    web.post("/app/card", data={"on": "1", "group_link": ok, "csrf": csrf})
    assert biz(db).card_group_link == ok


def test_new_sales_bill_defaults_to_cash(web, fake_wa, db):  # noqa: F811
    login(web, fake_wa, OWNER)
    page = web.get("/app/bills/new").text
    assert '<option value="cash" selected>' in page and '<option value="credit" selected>' not in page
