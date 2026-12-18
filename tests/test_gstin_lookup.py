"""Customer / supplier details from a GSTIN (founder 2026-12-18: "extract customer details using GST number").
State + PAN come free from the GSTIN itself; legal name, trade name, address and status come from the GST registry
through the provider (Cashfree), cached so a number is paid for once, counted against the plan's gst_lookup."""

from datetime import timedelta

import pytest
from test_web import OWNER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.billing import plans
from app.engines import gst_lookup
from app.models import GstinRecord, utcnow

REAL = "27AAACR5055K1Z7"  # published GSTIN (checksum right); registry answers below are made up

CASHFREE_OK = {
    "reference_id": 1, "GSTIN": REAL, "legal_name_of_business": "RELIANCE  INDUSTRIES LIMITED",
    "trade_name_of_business": "RELIANCE INDUSTRIES", "gst_in_status": "Active", "taxpayer_type": "Regular",
    "constitution_of_business": "Public Limited Company",
    "principal_place_address": "3rd Floor, Maker Chambers IV, Nariman Point, Mumbai, Maharashtra, 400021",
    "principal_place_split_address": {"pincode": "400021", "state": "Maharashtra"},
    "valid": True, "message": "GSTIN Exists"}


class Fake(gst_lookup.Provider):
    name = "fake"

    def __init__(self, answer):
        self.answer, self.calls = answer, 0

    def fetch(self, gstin):
        self.calls += 1
        return self.answer


@pytest.fixture
def provider():
    p = Fake(gst_lookup.parse_cashfree(CASHFREE_OK))
    gst_lookup.set_provider(p)
    yield p
    gst_lookup.set_provider(None)


def test_free_basics_state_pan_holder():
    d = gst_lookup.basics("27 aaacr 5055 k1z7")
    assert (d.gstin, d.state_code, d.state, d.pan, d.holder) == (REAL, "27", "Maharashtra", "AAACR5055K", "company")
    assert gst_lookup.basics("27AAACR5055K1Z8") is None


def test_parse_cashfree():
    got = gst_lookup.parse_cashfree(CASHFREE_OK)
    assert got["legal_name"] == "RELIANCE INDUSTRIES LIMITED" and got["trade_name"] == "RELIANCE INDUSTRIES"
    assert got["pincode"] == "400021" and got["status"] == "Active" and "Nariman Point" in got["address"]
    assert gst_lookup.parse_cashfree({"reference_id": 2, "GSTIN": REAL, "message": "GSTIN Doesn't Exist"}) == \
        {"found": False}
    split = dict(CASHFREE_OK, principal_place_address="",
                 principal_place_split_address={"building_number": "12", "street": "Anna Salai", "city": "Chennai",
                                                "district": "Chennai", "state": "Tamil Nadu", "pincode": "600002"})
    assert gst_lookup.parse_cashfree(split)["address"] == "12, Anna Salai, Chennai, Tamil Nadu, 600002"


def test_cashfree_request(monkeypatch):
    import httpx

    seen = {}

    def handler(request):
        seen["url"], seen["id"] = str(request.url), request.headers["x-client-id"]
        seen["body"] = request.content
        return httpx.Response(200, json=CASHFREE_OK)

    c = gst_lookup.Cashfree("cid", "sec", sandbox=True, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert c.fetch(REAL)["legal_name"] == "RELIANCE INDUSTRIES LIMITED"
    assert seen["url"] == "https://sandbox.cashfree.com/verification/gstin" and seen["id"] == "cid"
    assert REAL.encode() in seen["body"]
    down = gst_lookup.Cashfree("cid", "sec", client=httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(422, json={"message": "insufficient balance"}))))
    assert down.fetch(REAL) is None


def test_lookup_without_provider_is_free_only(db, web, fake_wa):
    login(web, fake_wa, OWNER)
    d, outcome = gst_lookup.lookup(db, biz(db), REAL, utcnow())
    assert outcome == "free" and d.state_code == "27" and d.legal_name == ""


def test_lookup_caches_and_counts_once(db, web, fake_wa, provider):
    login(web, fake_wa, OWNER)
    b, now = biz(db), utcnow()
    d, outcome = gst_lookup.lookup(db, b, REAL, now)
    assert outcome == "provider" and d.name == "RELIANCE INDUSTRIES" and d.active is True
    d, outcome = gst_lookup.lookup(db, b, REAL, now + timedelta(days=3))
    assert outcome == "cache" and d.legal_name == "RELIANCE INDUSTRIES LIMITED"
    assert provider.calls == 1 and plans.usage(db, b, "gst_lookup", now)[0] == 1
    rec = db.query(GstinRecord).one()
    assert not hasattr(rec, "business_id")  # public registry data, never tied to the shop that asked
    gst_lookup.lookup(db, b, REAL, now + timedelta(days=gst_lookup.CACHE_DAYS + 1))
    assert provider.calls == 2


def test_failed_call_is_not_counted_and_limit_stops(db, web, fake_wa, provider):
    login(web, fake_wa, OWNER)
    b, now = biz(db), utcnow()
    provider.answer = None
    assert gst_lookup.lookup(db, b, REAL, now)[1] == "failed"
    assert plans.usage(db, b, "gst_lookup", now)[0] == 0 and db.query(GstinRecord).count() == 0
    provider.answer = gst_lookup.parse_cashfree(CASHFREE_OK)
    used, limit = plans.usage(db, b, "gst_lookup", now)
    plans._counter(db, b, "gst_lookup", now, create=True).count = limit
    d, outcome = gst_lookup.lookup(db, b, REAL, now)
    assert outcome == "limit" and d.state == "Maharashtra" and provider.calls == 1


def test_web_lookup_fills_json(web, fake_wa, db, provider):
    login(web, fake_wa, OWNER)
    csrf = page_csrf(web, "/app/customers/new")
    page = web.get("/app/customers/new").text
    assert 'data-gstin-for="gstin"' in page and 'data-fill-company="company"' in page
    r = web.post("/app/gstin/lookup", data={"csrf": csrf, "gstin": "27aaacr5055k1z7"}).json()
    assert r["ok"] and r["state_code"] == "27" and r["name"] == "RELIANCE INDUSTRIES"
    assert r["legal_name"] == "RELIANCE INDUSTRIES LIMITED" and "Nariman Point" in r["address"]
    assert "PAN AAACR5055K" in r["message"] and not r["warn"]
    bad = web.post("/app/gstin/lookup", data={"csrf": csrf, "gstin": "27AAACR5055K1Z8"}).json()
    assert not bad["ok"] and "check code" in bad["message"]
    assert web.post("/app/gstin/lookup", data={"csrf": "x", "gstin": REAL}).status_code == 403


def test_web_lookup_warns_cancelled_and_unknown(web, fake_wa, db, provider):
    login(web, fake_wa, OWNER)
    csrf = page_csrf(web, "/app/customers/new")
    provider.answer = dict(gst_lookup.parse_cashfree(CASHFREE_OK), status="Cancelled")
    r = web.post("/app/gstin/lookup", data={"csrf": csrf, "gstin": REAL}).json()
    assert r["warn"] and "Cancelled" in r["message"]
    db.query(GstinRecord).delete()
    db.commit()
    provider.answer = {"found": False}
    r = web.post("/app/gstin/lookup", data={"csrf": csrf, "gstin": REAL}).json()
    assert r["warn"] and r["name"] == "" and "no business" in r["message"]


def test_button_on_every_gstin_form(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    assert 'data-gstin-for="b_gstin"' in web.get("/app/bills/new").text
    web.post("/app/customers/new", data={"csrf": page_csrf(web, "/app/customers/new"), "name": "Ravi"})
    from app.models import Contact

    c = db.query(Contact).filter_by(name="Ravi").one()
    assert 'data-gstin-for="cgst"' in web.get(f"/app/customers/{c.id}").text


def test_plan_page_shows_lookups_only_when_on(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    assert "GSTIN lookups" not in web.get("/app/plan").text
    gst_lookup.set_provider(Fake(None))
    try:
        assert "GSTIN lookups" in web.get("/app/plan").text
    finally:
        gst_lookup.set_provider(None)
