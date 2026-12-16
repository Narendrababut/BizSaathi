"""First-time setup asks for GST registration (optional): not registered, regular or composition."""

from sqlalchemy import select
from test_accounts import NEW, form, signup, verify
from test_accounts import web as web  # noqa: F401 - fixture
from test_gst_scheme import TN
from test_web import csrf_of

from app.engines import books
from app.models import Business


def test_setup_with_optional_gst(web, db):
    signup(web, NEW[2:])
    verify(web, NEW, web.sms.last(NEW))
    page = web.get("/setup").text
    assert "GST registration" in page
    r = web.post("/setup", data={"name": "Kumar Tools", "city": "Hosur", "segment": "retail",
                                     "gst_scheme": "regular", "gstin": "", "csrf": csrf_of(page)})
    assert "need their GSTIN" in r.text
    r = web.post("/setup", data={"name": "Kumar Tools", "city": "Hosur", "segment": "retail",
                                     "gst_scheme": "regular", "gstin": TN, "csrf": form(web, "/setup")},
                     follow_redirects=False)
    assert r.headers["location"] == "/app"
    b = db.scalar(select(Business).where(Business.owner_wa_id == NEW))
    assert b.gst_scheme == "regular" and b.gstin == TN and b.state_code == "33"
    assert books.is_on(b)  # new shops start with the books on


def test_setup_unregistered_keeps_state(web, db):
    signup(web, NEW[2:])
    verify(web, NEW, web.sms.last(NEW))
    web.post("/setup", data={"name": "Kumar Tools", "city": "Hosur", "segment": "retail",
                                 "gst_scheme": "unregistered", "state": "33", "csrf": form(web, "/setup")})
    b = db.scalar(select(Business).where(Business.owner_wa_id == NEW))
    assert b.gst_scheme == "unregistered" and b.gstin is None and b.state_code == "33"


def test_setup_gstin_typed_on_not_registered_is_kept(web, db):
    signup(web, NEW[2:])
    verify(web, NEW, web.sms.last(NEW))
    web.post("/setup", data={"name": "Sahana Enterprises", "city": "Chennai", "segment": "retail",
                             "gst_scheme": "unregistered", "gstin": TN, "csrf": form(web, "/setup")})
    b = db.scalar(select(Business).where(Business.owner_wa_id == NEW))
    assert b.gstin == TN and b.gst_scheme == "regular" and b.state_code == "33"
