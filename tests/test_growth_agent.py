"""Growth agent: landing page + sources, shop invites + rewards, founder growth page + prospects, Monday report."""

from datetime import UTC, date, datetime, timedelta
from urllib.parse import unquote

import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_web import OTHER, biz, csrf_of, login, web  # noqa: F401 - fixture

from app.billing import service
from app.bot.outbox import Outbox
from app.bot.pricelist import ensure_code
from app.bot.tick import run_tick
from app.config import get_settings
from app.engines import referrals
from app.founder import growth
from app.models import Prospect, Subscription
from app.web import security

NEW = "919800000077"
FOUNDER = "919899999999"


def _activate(db, fake_wa, b, ref="sub_1", days=30, now=NOW):
    sub = Subscription(business_id=b.id, provider="razorpay", provider_ref=ref, kind="plan", plan="basic",
                       period="monthly", amount_paise=19900, status="created", url="https://rzp.test/x")
    db.add(sub)
    db.commit()
    end = int((now + timedelta(days=days)).timestamp())
    entity = {"id": ref, "current_end": end}
    event = {"event": "subscription.activated", "payload": {"subscription": {"entity": entity}}}
    return service.apply_event(db, Outbox(db, fake_wa, now), "razorpay", event, now)


def _new_shop_via_web(web, fake_wa, path):  # noqa: F811
    """A new person opens path (landing or invite link), signs up and makes their shop at /setup."""
    login(web, fake_wa, NEW)  # web account with a verified mobile and no shop yet -> /setup
    web.get(path)
    page = web.get("/setup")
    r = web.post("/setup", data={"csrf": csrf_of(page.text), "name": "Murugan Hardware", "city": "Madurai",
                                 "segment": "retail", "gst_scheme": "unregistered"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app"


# ---------------- landing page + sources ----------------

def test_landing_is_tamil_first_and_remembers_the_source(web):  # noqa: F811
    web.cookies.clear()
    r = web.get("/?src=standee&tag=Ramesh-Traders")
    assert r.status_code == 200 and "இலவசமாகத் தொடங்குங்கள்" in r.text and 'href="/signup?lang=ta"' in r.text
    assert referrals.from_cookie(r.cookies.get(referrals.SOURCE_COOKIE)) == referrals.Came("standee", "ramesh-traders")
    assert "Start free trial" in web.get("/?lang=en").text
    junk = referrals.from_cookie("evil.<script>.12")
    assert junk == referrals.Came()  # made-up values are dropped


def test_logged_in_owner_goes_to_the_app(web, fake_wa):  # noqa: F811
    login(web, fake_wa, OWNER)
    r = web.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/app"


def test_signup_from_a_standee_records_source_and_tag(web, fake_wa, db):  # noqa: F811
    _new_shop_via_web(web, fake_wa, "/?src=wholesaler&tag=ramesh-traders")
    b = biz(db, NEW)
    assert (b.signup_source, b.signup_tag, b.referred_by_id) == ("wholesaler", "ramesh-traders", None)


# ---------------- invites + rewards ----------------

def test_invite_link_signup_and_reward_for_both(web, fake_wa, db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "public_base_url", "https://app.example")
    a = biz(db)
    code = ensure_code(db, a)
    db.commit()
    login(web, fake_wa, OWNER)
    page = web.get("/app/invite")
    assert f"https://app.example/join/{code}" in page.text and "<svg" in page.text and "30" in page.text
    joined = web.get(f"/join/{code}")
    assert "Sri Lakshmi Stores" in joined.text  # "<shop> invited you"
    _new_shop_via_web(web, fake_wa, f"/join/{code}")
    b = biz(db, NEW)
    assert b.referred_by_id == a.id and b.signup_source == "invite"

    a_trial_end = biz(db).trial_ends_at
    assert _activate(db, fake_wa, b) == "active"
    db.expire_all()
    a, b = biz(db), biz(db, NEW)
    assert a.trial_ends_at == a_trial_end + timedelta(days=30)  # inviter on trial: trial extended
    assert b.paid_until == NOW + timedelta(days=60) and b.referral_rewarded_at is not None
    assert any("Murugan Hardware" in m and "30" in m for m in fake_wa.texts(OWNER) + _templates(fake_wa, OWNER))
    # a renewal never rewards again
    end = int((NOW + timedelta(days=90)).timestamp())
    service.apply_event(db, Outbox(db, fake_wa, NOW), "razorpay", {"event": "subscription.charged", "payload": {
        "subscription": {"entity": {"id": "sub_1", "current_end": end}}}}, NOW)
    db.expire_all()
    assert biz(db).trial_ends_at == a_trial_end + timedelta(days=30)
    st = referrals.stats(db, biz(db))
    assert (st.joined, st.paid, st.days) == (1, 1, 30)


def _templates(fake_wa, wa_id):
    out = []
    for m in fake_wa.to(wa_id):
        if m["type"] == "template":
            out += [p.get("text", "") for c in m["template"].get("components", []) for p in c.get("parameters", [])]
    return out


def test_expired_inviter_keeps_days_for_next_payment(db, fake_wa, web):  # noqa: F811
    a, b = biz(db), biz(db, OTHER)
    a.trial_ends_at = NOW - timedelta(days=10)  # trial over, not paying
    b.referred_by_id = a.id
    db.commit()
    _activate(db, fake_wa, b)
    db.expire_all()
    assert biz(db).bonus_days == 30
    _activate(db, fake_wa, biz(db), ref="sub_2")
    db.expire_all()
    a = biz(db)
    assert a.bonus_days == 0 and a.paid_until == NOW + timedelta(days=60)


def test_no_reward_when_switched_off_and_no_self_invite(db, fake_wa, web, monkeypatch):  # noqa: F811
    a = biz(db)
    code = ensure_code(db, a)
    referrals.attach(db, a, referrals.Came(source="invite", ref=code))
    assert a.referred_by_id is None  # a shop can't invite itself
    monkeypatch.setattr(get_settings(), "referral_reward_days", 0)
    b = biz(db, OTHER)
    b.referred_by_id = a.id
    db.commit()
    _activate(db, fake_wa, b)
    db.expire_all()
    assert biz(db, OTHER).paid_until == NOW + timedelta(days=30) and biz(db).bonus_days == 0


def test_invite_page_is_owner_only(web, fake_wa, db):  # noqa: F811
    from test_web import STAFF

    from app.models import StaffUser

    db.add(StaffUser(business_id=biz(db).id, wa_id=STAFF, name="Ravi", active=True))
    db.commit()
    login(web, fake_wa, STAFF)
    r = web.get("/app/invite", follow_redirects=False)
    assert r.status_code in (303, 403)


# ---------------- founder growth page ----------------

@pytest.fixture
def founder(web, fake_wa, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "founder_wa_id", FOUNDER)
    monkeypatch.setattr(get_settings(), "founder_pin_hash", security.pin_hash("4321", iterations=1000))
    login(web, fake_wa, FOUNDER, pin="4321")
    return web


def test_growth_page_prospects_and_messages(founder, db, fake_wa):
    page = founder.get("/admin/growth")
    assert "0 of 250 paying shops" in page.text
    r = founder.post("/admin/prospects", data={"csrf": csrf_of(page.text), "name": "Selvam Electricals",
                                                "owner_name": "Selvam", "phone": "98000 00077", "area": "Simmakkal",
                                                "source": "visit", "lang": "ta"})
    assert "Added Selvam Electricals" in unquote(r.url.query)
    p = db.scalar(select(Prospect))
    assert p.phone == NEW and p.stage == "new" and p.next_on == date(2026, 12, 10)
    page = founder.get("/admin/growth?stage=due")
    assert "Selvam Electricals" in page.text and f"https://wa.me/{NEW}?text=" in page.text
    assert "%E0%AE" in page.text  # Tamil message typed into the link
    assert f"tag%3Dp{p.id}" in page.text or f"tag=p{p.id}" in unquote(page.text)
    dup = founder.post("/admin/prospects", data={"csrf": csrf_of(page.text), "name": "Again", "phone": NEW})
    assert "already on the list" in dup.text
    founder.post(f"/admin/prospects/{p.id}", data={"csrf": csrf_of(page.text), "stage": "demo",
                                                   "next_on": "2026-12-12", "note": "Wants GST bills", "lang": "en"})
    db.expire_all()
    p = db.get(Prospect, p.id)
    assert (p.stage, p.next_on, p.lang) == ("demo", date(2026, 12, 12), "en")
    assert "Thank you for your time today, Selvam" in growth.draft(p)
    qr = founder.get("/admin/growth/qr?src=wholesaler&tag=ramesh-traders")
    assert "<svg" in qr.text and "src=wholesaler&amp;tag=ramesh-traders" in qr.text


def test_prospect_signup_moves_to_trial_then_paying(db, fake_wa, web):  # noqa: F811
    p = Prospect(name="Selvam Electricals", phone=NEW, stage="contacted", created_at=NOW, updated_at=NOW)
    db.add(p)
    db.commit()
    _new_shop_via_web(web, fake_wa, "/?src=whatsapp")
    db.expire_all()
    p = db.scalar(select(Prospect))
    b = biz(db, NEW)
    assert p.business_id == b.id and p.stage == "trial"
    _activate(db, fake_wa, b)
    db.expire_all()
    assert db.scalar(select(Prospect)).stage == "paying"
    f = growth.funnel(db, NOW)
    assert f.paying == 1 and ("whatsapp", 1, 1) in f.by_source


def test_growth_page_is_founder_only(web, fake_wa):  # noqa: F811
    login(web, fake_wa, OWNER)
    assert web.get("/admin/growth").status_code == 403


# ---------------- Monday report ----------------

def test_monday_report_once_a_week(db, fake_wa, web, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings(), "founder_wa_id", FOUNDER)
    db.add(Prospect(name="Due Shop", stage="new", next_on=date(2026, 12, 14), created_at=NOW, updated_at=NOW))
    db.commit()
    monday = datetime(2026, 12, 14, 4, 0, tzinfo=UTC)  # 09:30 IST
    assert not run_tick(db, fake_wa, monday - timedelta(days=3)).growth_report  # Friday
    assert not run_tick(db, fake_wa, monday - timedelta(hours=2)).growth_report  # Monday 07:30 IST
    assert run_tick(db, fake_wa, monday).growth_report
    text = " ".join(_templates(fake_wa, FOUNDER) + fake_wa.texts(FOUNDER))
    assert "of 250" in text and "Due Shop" in text
    assert not run_tick(db, fake_wa, monday + timedelta(hours=3)).growth_report
    assert run_tick(db, fake_wa, monday + timedelta(days=7)).growth_report
    assert "+0 this week" in growth.weekly_text(db, monday, last_paying=0)


# ---------------- partners ----------------

def test_partner_link_page_and_payout(founder, db, fake_wa, monkeypatch):
    monkeypatch.setattr(get_settings(), "public_base_url", "https://app.example")
    page = founder.get("/admin/partners")
    r = founder.post("/admin/partners", data={"csrf": csrf_of(page.text), "name": "Kumar Agencies",
                                              "code": "Kumar Madurai", "commission": "300", "phone": "9800000088"})
    assert "Added Kumar Agencies" in unquote(r.url.query)
    from app.models import Partner, PartnerPayout

    p = db.scalar(select(Partner))
    assert (p.code, p.commission_paise, p.phone) == ("kumar-madurai", 30000, "919800000088")
    page = founder.get("/admin/partners")
    assert "https://app.example/p/kumar-madurai" in page.text and p.token in page.text
    taken = founder.post("/admin/partners", data={"csrf": csrf_of(page.text), "name": "Other", "code": "kumar-madurai",
                                                  "commission": "100"})
    assert "is taken" in taken.text
    _new_shop_via_web(founder, fake_wa, "/p/kumar-madurai")
    b = biz(db, NEW)
    assert (b.signup_source, b.signup_tag) == ("partner", "kumar-madurai")
    founder.cookies.clear()
    mine = founder.get(f"/partner/{p.token}")
    assert "Murugan Hardware" in mine.text and "₹300" in mine.text and mine.headers["referrer-policy"] == "no-referrer"
    assert founder.get("/partner/not-a-real-token-at-all").status_code == 404
    _activate(db, fake_wa, b)
    db.expire_all()
    from app.founder import partners

    st = partners.stats(db, db.get(Partner, p.id), NOW)
    assert (st.joined, st.paying, st.earned_paise, st.owed_paise) == (1, 1, 30000, 30000)
    db.rollback()  # end the read so the login below can write
    login(founder, fake_wa, FOUNDER, pin="4321")
    page = founder.get("/admin/partners?month=2026-12")
    assert "1 shop first paid" in page.text
    paid = {"csrf": csrf_of(page.text), "month": "2026-12", "note": "UPI 123"}
    founder.post(f"/admin/partners/{p.id}/paid", data=paid)
    again = founder.post(f"/admin/partners/{p.id}/paid", data={"csrf": csrf_of(page.text), "month": "2026-12"})
    assert "Nothing to mark" in unquote(again.url.query)
    db.expire_all()
    assert db.scalar(select(PartnerPayout)).amount_paise == 30000
    assert partners.stats(db, db.get(Partner, p.id), NOW).owed_paise == 0
    founder.post(f"/admin/partners/{p.id}/active", data={"csrf": csrf_of(page.text)})
    assert founder.get("/p/kumar-madurai", follow_redirects=False).headers["location"] == "/"
