"""Digital visiting card redesign (founder, 2026-12-18: "Update digital visiting card ui properly"): the public card
is a real card face (logo or initials badge, name, tagline, round Call / WhatsApp / Directions / Save buttons, contact
rows), the visitor's choices are tiles, the forms show the shop on top with tap-to-pick choices, the poster prints,
and the owner sees a live preview of their card above the QR codes and the settings."""

from test_bill_design import _png
from test_card import ask, switch_on
from test_flow import OWNER
from test_web import biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.web import card


def test_initials_for_the_badge():
    assert card.initials("Sri Lakshmi Stores") == "SL"
    assert card.initials("ram & sons") == "RS"
    assert card.initials("") == "🏪"


def test_public_card_is_a_card_face_with_tiles(web, fake_wa, db):
    switch_on(web, fake_wa)
    b = biz(db)
    web.cookies.clear()
    page = web.get(f"/card/{b.code}").text
    assert 'class="vc vcard t-green"' in page and 'class="vc-logo vc-ini"' in page and ">SL<" in page
    assert 'class="vc-name"' in page and "Electricals since 1998" in page
    assert 'class="vc-act call" href="tel:+919800000001"' in page and f"/card/{b.code}/contact.vcf" in page
    assert page.count('class="vc-need"') == len(card.NEEDS) and 'class="vc-join"' in page
    assert 'class="on" aria-current="true"' in page  # language chips: the current one lit
    assert web.get(f"/card/{b.code}/logo.png").status_code == 404  # no logo yet


def test_logo_from_bill_design_shows_on_the_card(web, fake_wa, db):
    switch_on(web, fake_wa)
    csrf = page_csrf(web, "/app/settings/bill")
    r = web.post("/app/settings/bill", data={"csrf": csrf}, files={"logo": ("l.png", _png(), "image/png")},
                 follow_redirects=False)
    assert r.status_code == 303
    code = biz(db).code
    web.cookies.clear()
    page = web.get(f"/card/{code}").text
    assert f'src="/card/{code}/logo.png"' in page and "vc-ini" not in page
    logo = web.get(f"/card/{code}/logo.png")
    assert logo.status_code == 200 and logo.content.startswith(b"\x89PNG")


def test_forms_show_the_shop_and_pick_chips(web, fake_wa, db):
    switch_on(web, fake_wa)
    code = biz(db).code
    web.cookies.clear()
    order = web.get(f"/card/{code}/ask/order").text
    assert 'class="vc-mini t-green"' in order and 'class="chips radio"' in order
    assert 'name="delivery" value="pickup"' in order
    visit = web.get(f"/card/{code}/ask/visit").text
    assert 'class="vc vcard t-green"' in visit and 'name="when" value="tomorrow"' in visit
    done = ask(web, code, "callback", when="today", name="Anita", phone="9822222222")
    assert 'class="card center vc-done"' in done.text and "Thank you, Anita!" in done.text
    poster = web.get(f"/card/{code}/poster").text
    assert "data-print-page" in poster and 'class="vc-poster poster t-green"' in poster
    assert "Scan to talk to us" in poster


def test_owner_sees_preview_status_and_grouped_settings(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    off = web.get("/app/card").text
    assert 'class="vc-status off"' in off and 'class="vc-preview"' not in off and 'role="switch"' in off
    switch_on(web, fake_wa)
    page = web.get("/app/card").text
    assert 'class="vc-status on"' in page and 'class="vc-preview"' in page and 'class="qr-grid"' in page
    assert page.count('class="qr-tile') == 3  # card + one WhatsApp + offers sign-up
    assert '/app/settings/bill' in page  # no logo yet: tip to upload one
    assert 'action="/app/card"' not in page  # the form is on its own tab, not at the end of a long page
    edit = web.get("/app/card?view=edit").text
    assert edit.count('fieldset class="vc-set"') == 6 and 'class="qr-grid"' not in edit
