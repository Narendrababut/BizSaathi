"""Growth automations: win-back, usual-order nudges, thank-you + review, festival drafts, referrals, enquiry reply
nudges, escalating reminders, today's actions, weekly summary."""

import re
from datetime import timedelta

import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER, Chat
from test_web import biz, csrf_of, login, page_csrf

from app.billing import plans
from app.bot import growth as gbot
from app.bot.outbox import Outbox
from app.config import get_settings
from app.engines import credit, growth
from app.main import app
from app.models import Business, Lead, PaymentPromise, Promotion, ScheduledJob
from app.web.deps import get_now
from app.web.promote import get_ai

A, B, C = "919811111111", "919822222222", "919833333333"


@pytest.fixture
def shop(db, fake_wa):
    chat = Chat(db, fake_wa)
    chat.say("hi")
    chat.tap("seg:retail")
    chat.say("Sri Lakshmi Stores")
    chat.say("madurai")
    chat.say("upi shop@okaxis")
    db.commit()
    return chat


def _cust(db, b, name, wa_id, consent=True):
    return credit.create_contact(db, b, name, wa_id, "owner_attested" if consent else None)


def notes(fake_wa, wa_id=OWNER):
    """What the owner was told: free text inside the 24 h window, owner_alert template outside it."""
    out = []
    for m in fake_wa.to(wa_id):
        if m["type"] == "text":
            out.append(m["text"]["body"])
        elif m["type"] == "template" and m["template"]["name"] == "owner_alert":
            out.append(m["template"]["components"][0]["parameters"][0]["text"])
    return out


def templates_to(fake_wa, wa_id):
    return [m["template"]["name"] for m in fake_wa.to(wa_id) if m["type"] == "template"]


# ---------------- 1. win-back ----------------

def test_lapsed_customers(shop, db):
    b = shop.business
    old = _cust(db, b, "Old Buyer", A)
    recent = _cust(db, b, "Recent Buyer", B)
    silent = _cust(db, b, "No Consent", C, consent=False)
    credit.add_entry(db, b, old, "credit", 50000, at=NOW - timedelta(days=40))
    credit.add_entry(db, b, recent, "credit", 50000, at=NOW - timedelta(days=3))
    credit.add_entry(db, b, silent, "credit", 50000, at=NOW - timedelta(days=40))
    assert [c.name for c in growth.lapsed(db, b, NOW)] == ["Old Buyer"]
    assert growth.lapsed(db, b, NOW, 60) == []


def test_winback_offer_goes_only_to_lapsed(shop, db, fake_wa, client):
    app.dependency_overrides[get_now] = lambda: NOW
    app.dependency_overrides[get_ai] = lambda: None
    b = shop.business
    credit.add_entry(db, b, _cust(db, b, "Old Buyer", A), "credit", 50000, at=NOW - timedelta(days=40))
    credit.add_entry(db, b, _cust(db, b, "Recent Buyer", B), "credit", 50000, at=NOW - timedelta(days=3))
    db.commit()
    login(client, fake_wa, OWNER)
    home = client.get("/app").text
    assert "1 customers haven" in home and "/app/promote?winback=1" in home
    assert "We miss you" in client.get("/app/promote?winback=1").text
    csrf = page_csrf(client, "/app/promote")
    client.post("/app/promote", data={"title": "We miss you!", "details": "10% off", "csrf": csrf})
    p = db.scalar(select(Promotion))
    client.post(f"/app/promote/{p.id}/make", data={"title": p.title, "text": p.text, "csrf": csrf})
    page = client.get(f"/app/promote/{p.id}").text
    assert "customers who stopped coming (1)" in page
    confirm = client.get(f"/app/promote/{p.id}/send?aud=lapsed30")
    assert "Send to 1 customers" in confirm.text and 'action="/app/promote/' in confirm.text
    action = re.search(r'action="(/app/promote/\d+/send\?aud=\w+)"', confirm.text).group(1)
    r = client.post(action, data={"csrf": csrf_of(confirm.text)})
    assert "Sent to 1 customers" in r.text
    assert templates_to(fake_wa, A) == ["promo_offer"] and templates_to(fake_wa, B) == []


# ---------------- 2. usual order ----------------

def test_reorder_due_and_send(shop, db, fake_wa):
    b = shop.business
    c = _cust(db, b, "Regular", A)
    for d in (30, 20, 10):
        credit.add_entry(db, b, c, "credit", 30000, at=NOW - timedelta(days=d))
    once = _cust(db, b, "Once", B)
    credit.add_entry(db, b, once, "credit", 30000, at=NOW - timedelta(days=10))
    due = growth.reorder_due(db, b, NOW)
    assert [(r.contact.name, r.every) for r in due] == [("Regular", 10)]
    used = plans.usage(db, b, "broadcast", NOW)[0]
    assert gbot.send_reorder(db, Outbox(db, fake_wa, NOW), b, c, NOW) == "sent"
    assert templates_to(fake_wa, A) == ["reorder_nudge"]
    assert plans.usage(db, b, "broadcast", NOW)[0] == used + 1
    assert growth.reorder_due(db, b, NOW) == []  # nudged this cycle
    # quiet hours: refused
    late = NOW.replace(hour=17)  # 22:30 IST
    assert gbot.send_reorder(db, Outbox(db, fake_wa, late), b, once, late) in ("broadcast_quiet", "no_consent")


def test_reorder_alert_once_when_window_opens(shop, db, fake_wa):
    b = shop.business
    c = _cust(db, b, "Regular", A)
    for d in (28, 18, 8):
        credit.add_entry(db, b, c, "credit", 30000, at=NOW - timedelta(days=d))
    db.commit()
    ob = Outbox(db, fake_wa, NOW)
    assert gbot.reorder_alert(db, ob, b, NOW) == 1  # due in 2 days -> window opens today
    assert "usually buy around now: Regular" in notes(fake_wa)[-1]
    later = NOW + timedelta(days=1)
    assert gbot.reorder_alert(db, Outbox(db, fake_wa, later), b, later) == 0


def test_web_reorder_button(shop, db, fake_wa, client):
    app.dependency_overrides[get_now] = lambda: NOW
    b = shop.business
    c = _cust(db, b, "Regular", A)
    for d in (30, 20, 10):
        credit.add_entry(db, b, c, "credit", 30000, at=NOW - timedelta(days=d))
    db.commit()
    login(client, fake_wa, OWNER)
    home = client.get("/app").text
    assert "Due for their usual order" in home and "buys every 10 days" in home
    r = client.post(f"/app/customers/{c.id}/reorder", data={"csrf": csrf_of(home)})
    assert "Sent to Regular" in r.text and templates_to(fake_wa, A) == ["reorder_nudge"]


# ---------------- 3. thank-you + review ----------------

def test_thanks_after_payment(shop, db, fake_wa):
    b = shop.business
    b.thanks_on, b.review_url = True, "https://g.page/r/sri/review"
    paid = _cust(db, b, "Payer", A)
    nocon = _cust(db, b, "Quiet", B, consent=False)
    credit.add_entry(db, b, paid, "credit", 50000, at=NOW - timedelta(days=5))
    credit.add_entry(db, b, paid, "payment", 50000, at=NOW - timedelta(hours=20))
    credit.add_entry(db, b, nocon, "credit", 50000, at=NOW - timedelta(days=5))
    credit.add_entry(db, b, nocon, "payment", 50000, at=NOW - timedelta(hours=20))
    ob = Outbox(db, fake_wa, NOW)
    assert gbot.thank_payers(db, ob, b, NOW) == 1
    msg = fake_wa.to(A)[-1]["template"]
    assert msg["name"] == "thanks_review"
    assert msg["components"][0]["parameters"][2]["text"] == "https://g.page/r/sri/review"
    credit.add_entry(db, b, paid, "payment", 100, at=NOW + timedelta(days=2))
    later = NOW + timedelta(days=3)
    assert gbot.thank_payers(db, Outbox(db, fake_wa, later), b, later) == 0  # once in 30 days


def test_settings_growth_switches(shop, db, fake_wa, client):
    app.dependency_overrides[get_now] = lambda: NOW
    login(client, fake_wa, OWNER)
    csrf = page_csrf(client, "/app/settings")
    r = client.post("/app/settings", data={"review_url": "javascript:alert(1)", "thanks_on": "1", "csrf": csrf})
    assert "Google review link" in r.text and not biz(db).review_url
    client.post("/app/settings", data={"review_url": "https://g.page/r/sri/review", "thanks_on": "1",
                                       "auto_remind": "1", "csrf": csrf})
    b = biz(db)
    assert b.review_url == "https://g.page/r/sri/review" and b.thanks_on and b.auto_remind
    client.post("/app/settings", data={"review_url": "", "thanks_on": "1", "csrf": csrf})
    b = biz(db)
    assert not b.thanks_on and not b.auto_remind  # thanks needs a link; unticked box = off


# ---------------- 4. festivals ----------------

def test_festival_draft_seven_days_before(shop, db, fake_wa):
    b = shop.business
    day = NOW + timedelta(days=10)  # 20 Dec: Christmas in 5 days
    made = gbot.festival_drafts(db, Outbox(db, fake_wa, day), b, day)
    assert [p.title for p in made] == ["Christmas offer"]
    assert made[0].festival == "christmas:2026" and made[0].poster_id is None
    assert "Christmas is on 25 Dec" in notes(fake_wa)[-1] and f"/app/promote/{made[0].id}/edit" in \
        notes(fake_wa)[-1]
    assert gbot.festival_drafts(db, Outbox(db, fake_wa, day), b, day + timedelta(days=1)) == []


def test_festivals_follow_language(shop, db, fake_wa):
    b = shop.business
    day = NOW + timedelta(days=30)  # 9 Jan: Pongal (ta) and Sankranti (hi/te/en) on 15 Jan
    assert [p.festival for p in gbot.festival_drafts(db, Outbox(db, fake_wa, day), b, day)] == ["sankranti:2027"]
    b.language = "ta"
    b2 = b  # same shop switching language still gets Pongal once
    assert [p.festival for p in gbot.festival_drafts(db, Outbox(db, fake_wa, day), b2, day)] == ["pongal:2027"]


# ---------------- 5. referrals ----------------

def test_referral_share_link(shop, db, fake_wa, monkeypatch):
    monkeypatch.setattr(get_settings(), "wa_display_number", "919000000000")
    b = shop.business
    p = Promotion(business_id=b.id, code="654321", title="Diwali sweets", text="Kaju katli 10% off.", created_at=NOW)
    db.add(p)
    db.commit()
    shop.say("OFFER 654321", frm=A)
    reply = fake_wa.texts(A)[0]
    m = re.search(r"OFFER%20654321%20([0-9A-F]{6})", reply)
    assert m and "Share this offer" in reply
    shop.say(f"offer 654321 {m.group(1).lower()}", frm=B)
    db.commit()
    lead = db.scalar(select(Lead).where(Lead.wa_id == B))
    assert lead.source == "referral" and lead.referred_by == A and lead.promotion_id == p.id
    assert "referral" in notes(fake_wa)[-1]
    # a made-up ref code is just a normal enquiry
    shop.say("OFFER 654321 ABCDEF", frm=C)
    db.commit()
    lead = db.scalar(select(Lead).where(Lead.wa_id == C))
    assert lead.source == "promo" and lead.referred_by is None


# ---------------- 6. enquiry reply nudge + going cold ----------------

def test_enquiry_reply_nudge(shop, db, fake_wa):
    b = shop.business
    db.add(Promotion(business_id=b.id, code="111222", title="Sale", text="Sale.", created_at=NOW))
    db.commit()
    shop.say("OFFER 111222", frm=A)
    shop.say("OFFER 111222", frm=B)
    db.commit()
    jobs = db.scalars(select(ScheduledJob).where(ScheduledJob.kind == "lead_nudge")).all()
    assert len(jobs) == 2 and jobs[0].run_at == NOW + timedelta(hours=2)
    # owner plans a follow-up for B -> no nudge for B
    from app.engines import leads

    lead_b = db.scalar(select(Lead).where(Lead.wa_id == B))
    leads.set_follow_up(db, b, lead_b, NOW + timedelta(days=2))
    db.commit()
    before = len(notes(fake_wa))
    shop.tick(timedelta(hours=2, minutes=1))
    nudges = [t for t in notes(fake_wa)[before:] if "asked about your shop 2 hours ago" in t]
    assert len(nudges) == 1 and A in nudges[0]


def test_going_cold(shop, db, client, fake_wa):
    app.dependency_overrides[get_now] = lambda: NOW
    b = shop.business
    lead = Lead(business_id=b.id, name="Cold Kumar", wa_id=A, created_at=NOW - timedelta(days=4),
                next_follow_up=NOW - timedelta(days=1))
    fresh = Lead(business_id=b.id, name="Fresh Kumar", wa_id=B, created_at=NOW - timedelta(hours=1),
                 next_follow_up=NOW + timedelta(days=1))
    db.add_all([lead, fresh])
    db.commit()
    assert growth.is_cold(lead, NOW) and not growth.is_cold(fresh, NOW)
    login(client, fake_wa, OWNER)
    page = client.get("/app/leads").text
    assert page.count("going cold") == 1


# ---------------- 7. escalating reminders ----------------

def test_auto_reminders_escalate_then_reset(shop, db, fake_wa):
    b = shop.business
    b.auto_remind, b.trial_ends_at = True, NOW + timedelta(days=60)  # runs past the 14-day trial
    c = _cust(db, b, "Late Payer", A)
    young = _cust(db, b, "New Debt", B)
    credit.add_entry(db, b, c, "credit", 200000, at=NOW - timedelta(days=10))
    credit.add_entry(db, b, young, "credit", 50000, at=NOW - timedelta(days=2))
    db.commit()

    def run(day):
        now = NOW + timedelta(days=day)
        return gbot.auto_reminders(db, Outbox(db, fake_wa, now), b, now)

    assert run(0) == {"gentle": 1, "firm": 0, "call": 0}
    assert templates_to(fake_wa, A) == ["payment_reminder"] and templates_to(fake_wa, B) == []
    assert run(1) == {"gentle": 0, "firm": 0, "call": 0}  # wait a week
    assert run(7) == {"gentle": 1, "firm": 1, "call": 0}  # A firm; B's debt now 9 days old -> gentle
    assert templates_to(fake_wa, A)[-1] == "payment_reminder_firm"
    assert run(14)["call"] == 1 and "Late Payer" in notes(fake_wa)[-1] and "phone call" in notes(fake_wa)[-1]
    assert run(21)["call"] == 1 and "New Debt" in notes(fake_wa)[-1]  # B reaches the call step; A told once
    assert sum("Late Payer" in n for n in notes(fake_wa)) == 1
    credit.add_entry(db, b, c, "payment", 1000, at=NOW + timedelta(days=22))
    assert run(28)["gentle"] >= 1 and templates_to(fake_wa, A)[-1] == "payment_reminder"  # payment restarts it


def test_broken_promise_gets_firm_reminder(shop, db, fake_wa):
    b = shop.business
    b.auto_remind = True
    c = _cust(db, b, "Promiser", A)
    credit.add_entry(db, b, c, "credit", 100000, at=NOW - timedelta(days=3))
    db.add(PaymentPromise(business_id=b.id, contact_id=c.id, due_at=NOW - timedelta(days=1),
                          balance_at_promise_paise=100000, status="broken"))
    db.commit()
    assert gbot.auto_reminders(db, Outbox(db, fake_wa, NOW), b, NOW)["firm"] == 1
    assert templates_to(fake_wa, A) == ["payment_reminder_firm"]


def test_auto_reminders_off_by_default(shop, db, fake_wa):
    b = shop.business
    c = _cust(db, b, "Late Payer", A)
    credit.add_entry(db, b, c, "credit", 200000, at=NOW - timedelta(days=10))
    db.commit()
    shop.tick()
    assert templates_to(fake_wa, A) == []


# ---------------- 8. today's actions ----------------

def test_today_actions(shop, db, fake_wa, client):
    app.dependency_overrides[get_now] = lambda: NOW
    b = shop.business
    big = _cust(db, b, "Big Due", A)
    credit.add_entry(db, b, big, "credit", 500000, at=NOW - timedelta(days=70))
    db.add(Lead(business_id=b.id, name="Hot Lead", wa_id=B, source="promo", created_at=NOW - timedelta(hours=1)))
    db.commit()
    acts = growth.today_actions(db, b, NOW, owner=True)
    assert [a.key for a in acts][:2] == ["act_new_lead", "act_call"]
    assert [a.key for a in growth.today_actions(db, b, NOW, owner=False)] == ["act_new_lead"]  # staff: no money
    login(client, fake_wa, OWNER)
    home = client.get("/app").text
    assert "Today&#39;s top actions" in home and "Call Big Due: ₹5,000 due for over 60 days" in home


# ---------------- 9. weekly summary ----------------

def test_weekly_summary_on_sunday(shop, db, fake_wa):
    b = shop.business
    c = _cust(db, b, "Payer", A)
    credit.add_entry(db, b, c, "credit", 100000, at=NOW - timedelta(days=2))
    credit.add_entry(db, b, c, "payment", 40000, at=NOW - timedelta(days=1))
    db.add(Lead(business_id=b.id, name="Enquirer", wa_id=B, source="promo", created_at=NOW))
    db.commit()
    shop.tick()  # Thursday: daily run, no weekly
    assert not any("Your week" in t for t in notes(fake_wa))
    shop.tick(timedelta(days=3))  # Sunday 13 Dec, 11:00 IST
    weekly = [t for t in notes(fake_wa) if "Your week" in t]
    assert len(weekly) == 1 and "Collected: ₹400" in weekly[0] and "Try one offer" in weekly[0]
    shop.tick(timedelta(hours=1))
    assert len([t for t in notes(fake_wa) if "Your week" in t]) == 1
    assert db.get(Business, b.id).last_weekly_on is not None


def test_daily_run_skips_paused_and_night(shop, db, fake_wa):
    b = shop.business
    night = NOW.replace(hour=16)  # 21:30 IST
    assert gbot.run_daily(db, Outbox(db, fake_wa, night), night) == 0
    b.paused = True
    db.commit()
    assert gbot.run_daily(db, Outbox(db, fake_wa, NOW), NOW) == 0
