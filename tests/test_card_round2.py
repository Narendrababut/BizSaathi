"""Visiting card round 2 (founder, 2026-12-19: "Digital visiting card needs further improvement"; "Why join group not
visible properly, each requires multiple action"): the WhatsApp group opens in ONE tap straight from the card (and
from its own QR), colour themes, Pay by UPI, Share, GST badge, email + website, and the card as a picture."""

from test_card import switch_on
from test_web import biz, page_csrf
from test_web import web as web  # noqa: F401 - fixture

GROUP = "https://chat.whatsapp.com/AbCdEfGhIjKlMnOpQrStUv"


def test_group_is_one_tap_from_the_card(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa, group_link=GROUP)
    owner = web.get("/app/card").text
    code = biz(db).code
    assert f"/card/{code}/qr.png?to=group" in owner and 'class="joinqr"' in owner  # group QR tile for the counter
    web.cookies.clear()
    page = web.get(f"/card/{code}").text
    assert 'class="vc-group"' in page and f'href="{GROUP}"' in page
    assert page.index('class="vc-group"') < page.index("vc-join")  # the group button comes first
    r = web.get(f"/card/{code}/group", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == GROUP
    assert web.get(f"/card/{code}/qr.png?to=group").content.startswith(b"\x89PNG")


def test_without_a_group_link_the_owner_is_told(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa)
    owner = web.get("/app/card").text
    assert "#cgroup" in owner
    code = biz(db).code
    web.cookies.clear()
    assert 'class="vc-group"' not in web.get(f"/card/{code}").text
    r = web.get(f"/card/{code}/group", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith(f"/card/{code}")


def test_theme_email_website_saved_and_shown(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa, theme="maroon", email="Shop@Gmail.com", website="www.myshop.in")
    b = biz(db)
    assert b.card_theme == "maroon" and b.card_email == "shop@gmail.com" and b.card_website == "https://www.myshop.in"
    web.cookies.clear()
    page = web.get(f"/card/{b.code}").text
    assert "vc vcard t-maroon" in page and "mailto:shop@gmail.com" in page and ">myshop.in<" in page
    assert "data-share-url" in page  # Share button


def test_unknown_theme_is_green(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa, theme="neon")
    assert biz(db).card_theme is None


def test_bad_email_and_website_refused(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa)
    for field, value, words in (("email", "shop@", "full email address"), ("website", "javascript:alert(1)",
                                                                           "website address")):
        r = web.post("/app/card", data={"on": "1", "phone": "98000 00001", field: value,
                                        "csrf": page_csrf(web, "/app/card")})
        assert words in r.text
    b = biz(db)
    assert b.card_email is None and b.card_website is None


def test_pay_needs_upi_and_the_tick(web, fake_wa, db):  # noqa: F811
    b = biz(db)
    b.upi_vpa = None
    db.commit()
    switch_on(web, fake_wa, pay="1")
    assert not biz(db).card_pay  # no UPI ID yet
    web.cookies.clear()
    assert "upi://" not in web.get(f"/card/{b.code}").text
    b = biz(db)
    b.upi_vpa = "shop@okaxis"
    db.commit()
    switch_on(web, fake_wa, pay="1")
    b = biz(db)
    assert b.card_pay
    web.cookies.clear()
    page = web.get(f"/card/{b.code}").text
    assert "upi://pay?pa=shop%40okaxis" in page or "upi://pay?pa=shop@okaxis" in page


def test_gst_badge_and_card_picture(web, fake_wa, db):  # noqa: F811
    switch_on(web, fake_wa)
    b = biz(db)
    b.gstin = "33ABCDE1234F1Z5"
    db.commit()
    web.cookies.clear()
    page = web.get(f"/card/{b.code}").text
    assert 'class="vc-chip"' in page and "33ABCDE1234F1Z5" in page
    r = web.get(f"/card/{b.code}/card.png")
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    from io import BytesIO

    from PIL import Image
    assert Image.open(BytesIO(r.content)).size == (1080, 1350)


def test_edit_is_its_own_tab_at_the_top(web, fake_wa, db):  # noqa: F811
    """Founder: "Visiting Card lengthy scroll to edit": Edit card is one tap on top, the form comes first."""
    switch_on(web, fake_wa)
    page = web.get("/app/card").text
    assert 'href="/app/card?view=edit"' in page and "data-card-modes" in page
    edit = web.get("/app/card?view=edit").text
    main = edit[edit.index("<main"):]
    assert main.index('action="/app/card"') < main.index('fieldset class="vc-set"') and "vc-preview" not in main
    r = web.post("/app/card", data={"on": "1", "phone": "123", "csrf": page_csrf(web, "/app/card?view=edit")},
                 follow_redirects=False)
    assert r.headers["location"].startswith("/app/card?view=edit")  # a refusal goes back to the form
    assert "view=edit#cgroup" in page  # "Add group link" opens the form at that box
