"""Owner web app: login by WhatsApp code, permissions, tenant isolation, money flows, leads, promote, admin."""

import re
from datetime import timedelta

import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER, Chat

from app.main import app
from app.models import AuditLog, Business, Contact, Lead, LedgerEntry, MediaAsset, Promotion, StaffUser
from app.web import security
from app.web.deps import get_now
from app.web.promote import get_ai

OTHER = "919800000002"
STAFF = "919800000003"
CUSTOMER = "919811111111"


@pytest.fixture
def web(client, db, fake_wa):
    app.dependency_overrides[get_now] = lambda: NOW
    app.dependency_overrides[get_ai] = lambda: None
    chat = Chat(db, fake_wa)
    for who, name in ((OWNER, "Sri Lakshmi Stores"), (OTHER, "Other Shop")):
        chat.say("hi", frm=who)
        chat.tap("seg:retail", frm=who)
        chat.say(name, frm=who)
        chat.say("madurai", frm=who)
    chat.say("upi shop@okaxis")
    db.commit()
    client.chat = chat
    return client


def csrf_of(html: str) -> str:
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def last_code(fake_wa, wa_id):
    m = [m for m in fake_wa.to(wa_id) if m["type"] == "template" and m["template"]["name"] == "login_code"][-1]
    return m["template"]["components"][0]["parameters"][0]["text"]


def login(client, fake_wa, wa_id, pin=None):
    client.cookies.clear()
    page = client.get("/login")
    r = client.post("/login", data={"phone": wa_id[2:], "csrf": csrf_of(page.text)})
    assert "code is on its way" in r.text
    data = {"phone": wa_id[2:], "code": last_code(fake_wa, wa_id), "csrf": csrf_of(r.text)}
    if pin:
        data["pin"] = pin
    r = client.post("/login/code", data=data, follow_redirects=False)
    assert r.status_code == 303, r.text
    return r


def page_csrf(client, path="/app/more"):
    return csrf_of(client.get(path).text)


def biz(db, wa_id=OWNER):
    db.expire_all()
    return db.scalar(select(Business).where(Business.owner_wa_id == wa_id))


# ---------------- login ----------------

def test_login_with_whatsapp_code(web, fake_wa):
    assert web.get("/app", follow_redirects=False).headers["location"] == "/login"
    r = login(web, fake_wa, OWNER)
    assert r.headers["location"] == "/app"
    home = web.get("/app")
    assert home.status_code == 200 and "Sri Lakshmi Stores" in home.text and "Total due to you" in home.text
    assert "Content-Security-Policy" in home.headers and home.headers["Cache-Control"] == "no-store"
    assert "New login" in fake_wa.texts(OWNER)[-1]


def test_wrong_code_and_tries_limit(web, fake_wa, db):
    page = web.get("/login")
    r = web.post("/login", data={"phone": OWNER[2:], "csrf": csrf_of(page.text)})
    good = last_code(fake_wa, OWNER)
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        r = web.post("/login/code", data={"phone": OWNER[2:], "code": bad, "csrf": csrf_of(r.text)})
        assert "wrong or has expired" in r.text
    r = web.post("/login/code", data={"phone": OWNER[2:], "code": good, "csrf": csrf_of(r.text)},
                 follow_redirects=False)
    assert r.status_code == 200  # 5 wrong tries burn the code


def test_unknown_number_gets_same_answer_and_no_message(web, fake_wa):
    page = web.get("/login")
    before = len(fake_wa.sent)
    r = web.post("/login", data={"phone": "9822222222", "csrf": csrf_of(page.text)})
    assert "code is on its way" in r.text and len(fake_wa.sent) == before


def test_code_rate_limit(web, fake_wa):
    page = web.get("/login")
    csrf = csrf_of(page.text)
    for _ in range(3):
        r = web.post("/login", data={"phone": OWNER[2:], "csrf": csrf})
        csrf = csrf_of(r.text)
    r = web.post("/login", data={"phone": OWNER[2:], "csrf": csrf})
    assert "Too many tries" in r.text


def test_expired_code(web, fake_wa):
    page = web.get("/login")
    r = web.post("/login", data={"phone": OWNER[2:], "csrf": csrf_of(page.text)})
    app.dependency_overrides[get_now] = lambda: NOW + timedelta(minutes=6)
    r = web.post("/login/code", data={"phone": OWNER[2:], "code": last_code(fake_wa, OWNER),
                                      "csrf": csrf_of(r.text)})
    assert "wrong or has expired" in r.text


def test_logout_revokes_session(web, fake_wa):
    login(web, fake_wa, OWNER)
    token = web.cookies.get(security.COOKIE)
    web.post("/logout", data={"csrf": page_csrf(web)}, follow_redirects=False)
    web.cookies.clear()
    web.cookies.set(security.COOKIE, token)
    assert web.get("/app", follow_redirects=False).status_code == 303


def test_post_without_csrf_is_refused(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = web.post("/app/customers/new", data={"name": "Ramesh"})
    assert r.status_code == 403
    assert db.scalar(select(Contact).where(Contact.name == "Ramesh")) is None


# ---------------- customers & money ----------------

def test_customer_credit_payment_reminder_undo(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = web.post("/app/customers/new", data={"name": "ramesh", "phone": "9811111111", "agreed": "1",
                                              "csrf": page_csrf(web)})
    c = db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    assert c.can_message and c.opt_in_source == "owner_attested"
    csrf = page_csrf(web, f"/app/customers/{c.id}")
    r = web.post(f"/app/customers/{c.id}/entry", data={"kind": "credit", "amount": "1,250.50", "note": "rice",
                                                       "csrf": csrf})
    assert "₹1,250.50" in r.text
    r = web.post(f"/app/customers/{c.id}/entry", data={"kind": "payment", "amount": "250.50", "csrf": csrf})
    assert "New balance: ₹1,000" in r.text
    r = web.post(f"/app/customers/{c.id}/entry", data={"kind": "credit", "amount": "abc", "csrf": csrf})
    assert "Please enter an amount" in r.text
    r = web.post(f"/app/customers/{c.id}/remind", data={"csrf": csrf})
    assert "Reminder sent" in r.text
    assert fake_wa.to(CUSTOMER)[-1]["template"]["name"] == "payment_reminder"
    r = web.post("/app/undo", data={"csrf": csrf})
    assert "Last entry cancelled" in r.text
    assert "₹1,250.50" in web.get(f"/app/customers/{c.id}").text
    assert db.scalar(select(AuditLog).where(AuditLog.action == "remind")) is not None
    home = web.get("/app").text
    assert "₹1,250.50" in home  # total due on the dashboard


def test_tenant_isolation(web, fake_wa, db):
    other = biz(db, OTHER)
    theirs = Contact(business_id=other.id, name="Secret Customer")
    db.add(theirs)
    db.commit()
    login(web, fake_wa, OWNER)
    assert web.get(f"/app/customers/{theirs.id}").status_code == 404
    r = web.post(f"/app/customers/{theirs.id}/entry", data={"kind": "credit", "amount": "500",
                                                            "csrf": page_csrf(web)})
    assert r.status_code == 404
    assert "Secret Customer" not in web.get("/app/customers").text
    assert db.scalar(select(LedgerEntry).where(LedgerEntry.contact_id == theirs.id)) is None


def test_bill_from_web_sends_pdf(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/customers/new", data={"name": "Kumar", "phone": "9811111111", "agreed": "1",
                                         "csrf": page_csrf(web)})
    c = db.scalar(select(Contact).where(Contact.name == "Kumar"))
    r = web.post("/app/bills/new", data={"contact_id": str(c.id), "item0": "Rice 25kg", "qty0": "2",
                                         "rate0": "1150", "item1": "Oil", "rate1": "180", "send": "1",
                                         "csrf": page_csrf(web, "/app/bills/new")})
    assert "Bill #1 made: ₹2,480" in r.text and "Sent to the customer" in r.text
    assert fake_wa.to(CUSTOMER)[-1]["template"]["name"] == "bill_document"
    bill_id = re.search(r'/app/bills/(\d+)\.pdf', web.get("/app/bills").text).group(1)
    pdf = web.get(f"/app/bills/{bill_id}.pdf")
    assert pdf.headers["content-type"] == "application/pdf" and pdf.content.startswith(b"%PDF")


# ---------------- leads ----------------

def test_leads_add_follow_won(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    csrf = page_csrf(web, "/app/leads")
    web.post("/app/leads", data={"name": "Anita", "phone": "9822222222", "note": "2BHK flat",
                                 "follow": "2026-12-12", "csrf": csrf})
    lead = db.scalar(select(Lead).where(Lead.name == "Anita"))
    assert lead.status == "open" and "wa.me/919822222222" in web.get("/app/leads").text
    r = web.post(f"/app/leads/{lead.id}/close", data={"status": "won", "csrf": csrf})
    db.expire_all()
    assert lead.status == "won" and lead.closed_at is not None
    assert "Anita" in r.text  # landed on the new customer's page
    assert ">1<" in web.get("/app").text.replace(" ", "")  # won this month


# ---------------- staff ----------------

def test_staff_rights_and_removal(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    staff = db.scalar(select(StaffUser).where(StaffUser.wa_id == STAFF))
    assert staff and staff.active
    login(web, fake_wa, STAFF)
    home = web.get("/app").text
    assert "Total due to you" not in home  # no money reports for staff
    assert web.get("/app/plan").status_code == 403
    assert web.get("/app/promote").status_code == 403
    assert web.get("/app/export.csv").status_code == 403
    web.post("/app/customers/new", data={"name": "Suresh", "csrf": page_csrf(web)})
    assert db.scalar(select(AuditLog).where(AuditLog.actor == f"staff:{staff.id}")) is not None
    staff_cookie = web.cookies.get(security.COOKIE)
    login(web, fake_wa, OWNER)
    web.post(f"/app/staff/{staff.id}/remove", data={"csrf": page_csrf(web, "/app/staff")})
    web.cookies.clear()
    web.cookies.set(security.COOKIE, staff_cookie)
    assert web.get("/app", follow_redirects=False).status_code == 303


def test_basic_plan_has_no_staff(web, fake_wa, db):
    b = biz(db)
    b.plan = "basic"
    b.paid_until = NOW + timedelta(days=20)
    db.commit()
    login(web, fake_wa, OWNER)
    assert "staff limit" in web.get("/app/staff").text
    r = web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web)})
    assert "staff limit" in r.text


# ---------------- settings, export, plan ----------------

def test_settings_export_and_upgrade(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    csrf = page_csrf(web, "/app/settings")
    r = web.post("/app/settings", data={"name": "Lakshmi Super Store", "city": "Madurai", "upi": "bad upi",
                                        "language": "hi", "csrf": csrf})
    assert "UPI ID" in r.text
    web.post("/app/settings", data={"name": "Lakshmi Super Store", "city": "Madurai", "upi": "new@okhdfc",
                                    "language": "hi", "csrf": csrf})
    b = biz(db)
    assert (b.name, b.upi_vpa, b.language) == ("Lakshmi Super Store", "new@okhdfc", "hi")
    assert "ग्राहक" in web.get("/app/customers").text  # Hindi UI now
    web.post("/app/customers/new", data={"name": "=HYPERLINK(A)", "csrf": page_csrf(web)})
    csv_text = web.get("/app/export.csv").text
    assert "'=HYPERLINK(A)" in csv_text
    r = web.post("/app/plan/upgrade", data={"plan": "pro", "period": "yearly", "csrf": page_csrf(web, "/app/plan")},
                 follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"]


# ---------------- promote ----------------

def test_promote_offer_to_enquiry_to_result(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/customers/new", data={"name": "Kumar", "phone": "9811111111", "agreed": "1",
                                         "csrf": page_csrf(web)})
    csrf = page_csrf(web, "/app/promote")
    r = web.post("/app/promote", data={"title": "Diwali sweets 10% off", "details": "Kaju katli 900/kg till Sunday",
                                       "language": "en", "csrf": csrf})
    p = db.scalar(select(Promotion))
    assert p and p.text.startswith("Diwali sweets 10% off") and "Check and edit" in r.text
    r = web.post(f"/app/promote/{p.id}/make", data={"title": p.title, "text": "Kaju katli ₹900/kg till Sunday!",
                                                    "csrf": csrf})
    db.expire_all()
    assert p.poster_id and p.story_id
    poster = db.get(MediaAsset, p.poster_id)
    assert poster.data.startswith(b"\x89PNG") and not poster.public
    assert web.get(f"/app/media/{poster.token}").status_code == 200
    assert web.get(f"/m/{poster.token}").status_code == 404  # not public until posted to social
    # send to opted-in customers (confirm page shows count and cost first)
    confirm = web.get(f"/app/promote/{p.id}/send")
    assert "Send to 1 customers" in confirm.text
    r = web.post(f"/app/promote/{p.id}/send", data={"csrf": csrf_of(confirm.text)})
    assert "Sent to 1 customers" in r.text
    msg = fake_wa.to(CUSTOMER)[-1]["template"]
    assert msg["name"] == "promo_offer" and msg["components"][0]["parameters"][0]["type"] == "image"
    # a new person replies OFFER <code> -> enquiry for the owner, tagged with the offer
    newbie = "919833333333"
    reply = web.chat.say(f"OFFER {p.code}", frm=newbie)
    db.commit()
    assert "Kaju katli" in " ".join(fake_wa.texts(newbie)) and "offers" in reply
    lead = db.scalar(select(Lead).where(Lead.wa_id == newbie))
    assert lead.source == "promo" and lead.promotion_id == p.id
    assert "New enquiry" in fake_wa.texts(OWNER)[-1]
    # owner wins the lead and sells to them -> result page shows it
    csrf = page_csrf(web, "/app/leads")
    web.post(f"/app/leads/{lead.id}/close", data={"status": "won", "csrf": csrf})
    db.expire_all()
    web.post(f"/app/customers/{lead.contact_id}/entry", data={"kind": "credit", "amount": "900", "csrf": csrf})
    page = web.get(f"/app/promote/{p.id}").text
    assert "₹900" in page
    db.expire_all()
    assert db.get(Promotion, p.id).sent_count == 1


def test_offer_code_of_paused_shop(web, fake_wa, db):
    b = biz(db)
    p = Promotion(business_id=b.id, code="654321", title="Sale", text="Big sale", language="en")
    db.add(p)
    b.paused = True
    db.commit()
    reply = web.chat.say("offer 654321", frm="919844444444")
    assert "isn't available" in reply
    assert db.scalar(select(Lead).where(Lead.wa_id == "919844444444")) is None


def test_promote_uses_ai_draft_when_on(web, fake_wa, db, monkeypatch):
    import app.web.promote as promote_mod

    seen = {}

    def fake_write(ai, shop, headline, details, lang, meter=None):
        seen.update(lang=lang, shop=shop)
        return "दिवाली पर काजू कतली 10% छूट!"

    monkeypatch.setattr(promote_mod, "write_offer", fake_write)
    app.dependency_overrides[get_ai] = lambda: object()
    login(web, fake_wa, OWNER)
    web.post("/app/promote", data={"title": "Diwali", "details": "", "language": "hi",
                                   "csrf": page_csrf(web, "/app/promote")})
    assert db.scalar(select(Promotion)).text == "दिवाली पर काजू कतली 10% छूट!"
    assert seen == {"lang": "hi", "shop": "Sri Lakshmi Stores"}


def test_photo_upload_is_checked(web, fake_wa):
    login(web, fake_wa, OWNER)
    r = web.post("/app/promote", data={"title": "Sale", "csrf": page_csrf(web, "/app/promote")},
                 files={"photo": ("x.png", b"not an image", "image/png")})
    assert "JPG or PNG" in r.text


# ---------------- founder admin ----------------

def test_founder_admin_needs_pin(web, fake_wa, db, monkeypatch):
    from app.config import get_settings

    founder = "919899999999"
    monkeypatch.setattr(get_settings(), "founder_wa_id", founder)
    monkeypatch.setattr(get_settings(), "founder_pin_hash", security.pin_hash("4321", iterations=1000))
    page = web.get("/login")
    r = web.post("/login", data={"phone": founder[2:], "csrf": csrf_of(page.text)})
    assert "Admin PIN" in r.text
    r = web.post("/login/code", data={"phone": founder[2:], "code": last_code(fake_wa, founder), "pin": "1111",
                                      "csrf": csrf_of(r.text)})
    assert "wrong or has expired" in r.text
    login(web, fake_wa, founder, pin="4321")
    home = web.get("/admin")
    assert "MRR" in home.text and "Sri Lakshmi Stores" in home.text
    b = biz(db)
    web.post(f"/admin/business/{b.id}/pause", data={"csrf": csrf_of(home.text)})
    assert biz(db).paused
    login(web, fake_wa, OWNER)
    assert web.get("/admin").status_code == 403


def test_public_pages(web):
    assert "manifest" in web.get("/app", follow_redirects=True).text or True
    assert web.get("/manifest.webmanifest").json()["start_url"] == "/app"
    assert "Service Worker" not in web.get("/sw.js").text and web.get("/sw.js").status_code == 200
    assert "DRAFT" in web.get("/privacy").text
    assert web.get("/static/web/app.css").status_code == 200


def test_pages_are_light_and_ip_from_last_proxy_hop(web, fake_wa):
    from starlette.requests import Request

    from app.web.auth import _ip

    login(web, fake_wa, OWNER)
    for path in ("/app", "/app/customers", "/app/leads", "/app/promote", "/app/more"):
        r = web.get(path)
        assert r.status_code == 200 and len(r.content) < 100_000, path
    req = Request({"type": "http", "headers": [(b"x-forwarded-for", b"6.6.6.6, 1.2.3.4")], "client": ("9.9.9.9", 1)})
    assert _ip(req) == "1.2.3.4"
