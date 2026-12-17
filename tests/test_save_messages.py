"""Save messages across the app (founder: "Shop setting save error doesn't look good; verify all the menus").
Done = a toast that goes by itself; refused = a red "Not saved yet" box pointing at the box at fault, with what was
typed kept; refusals carried over a redirect (fail()) show red, never as a green "done" note."""

import re
from urllib.parse import parse_qs, urlsplit

from test_web import OWNER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

BAD_GSTIN = "27AAACR5055K1Z8"  # check character wrong


def _settings(web, **data):
    return web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), **data}, follow_redirects=False)


def test_settings_refused_keeps_what_was_typed_and_points_at_the_gstin(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    was_city = biz(db).city
    r = _settings(web, name="Lakshmi Traders", city="Madurai Town", gst_scheme="regular", gstin=BAD_GSTIN,
                  address="12 North Masi St", upi="shop@okaxis")
    assert r.status_code == 200
    html = r.text
    assert 'role="alert"' in html and 'data-field="gstin"' in html and "Not saved yet" in html
    assert "last character" in html  # the reason, not just "invalid"
    for typed in (BAD_GSTIN, "Lakshmi Traders", "Madurai Town", "12 North Masi St"):
        assert f'value="{typed}"' in html, typed  # nothing typed is lost
    assert re.search(r'<option value="regular"\s+selected', html)
    assert 'class="toast' not in html
    db.expire_all()
    assert biz(db).city == was_city and biz(db).gstin is None  # nothing saved


def test_settings_bad_upi_and_review_link_say_what_is_expected(web, fake_wa):
    login(web, fake_wa, OWNER)
    r = _settings(web, upi="shop okaxis")
    assert 'data-field="upi"' in r.text and "name@bank" in r.text
    r = _settings(web, review_url="g.page/r/abc")
    assert 'data-field="review_url"' in r.text and "https://" in r.text


def test_settings_saved_is_a_toast(web, fake_wa):
    login(web, fake_wa, OWNER)
    r = _settings(web, name="Lakshmi Traders", city="Madurai", gst_scheme="unregistered")
    assert r.status_code == 303
    page = web.get(r.headers["location"]).text
    assert "data-toast" in page and "toast-ok" in page and "Shop settings saved" in page
    assert "data-error" not in page


def test_refusal_after_a_redirect_is_red_not_green(web, fake_wa):
    login(web, fake_wa, OWNER)
    r = web.post("/app/staff", data={"csrf": page_csrf(web, "/app/staff"), "phone": "12", "name": "Ravi"},
                 follow_redirects=False)
    assert r.status_code == 303 and "k=error" in r.headers["location"]
    page = web.get(r.headers["location"]).text
    assert 'class="alert"' in page and "data-toast" not in page


def test_message_kind_cannot_be_changed_in_the_link(web, fake_wa):
    login(web, fake_wa, OWNER)
    r = web.post("/app/staff", data={"csrf": page_csrf(web, "/app/staff"), "phone": "12", "name": "Ravi"},
                 follow_redirects=False)
    url = urlsplit(r.headers["location"])
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    forged = f"{url.path}?msg={q['msg']}&s={q['s']}"  # kind dropped: would show the refusal as "done"
    page = web.get(forged).text
    assert "data-toast" not in page and "data-error" not in page


def test_new_customer_name_error_points_at_the_name(web, fake_wa):
    login(web, fake_wa, OWNER)
    r = web.post("/app/customers/new", data={"csrf": page_csrf(web, "/app/customers/new"), "name": "9876543210",
                                             "phone": "98765"})
    assert 'data-field="name"' in r.text and "letters" in r.text and 'value="98765"' in r.text
