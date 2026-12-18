"""Weeks 5-6: plans, usage limits, billing."""

import json
from datetime import timedelta

import httpx
import pytest
from conftest import NOW
from sqlalchemy import func, select
from test_week4 import CUST, OWNER, Chat, FakeAI, FakeSTT, intent

from app.billing import plans
from app.billing.provider import RazorpayProvider, sign
from app.bot import owner
from app.bot.tick import run_tick
from app.config import Settings
from app.models import Approval, Business, Contact, Subscription, SupportTicket, UsageCounter


@pytest.fixture
def ready(db, fake_wa):
    c = Chat(db, fake_wa, ai=FakeAI(), stt=FakeSTT())
    c.say("hi")
    c.tap("seg:retail")
    c.say("Sri Lakshmi Stores")
    c.say("Madurai")
    c.say("Ramesh 500")
    c.say("add Ramesh 9876543210")
    c.say("upi shop@okaxis")
    return c


def _set_used(c, n, kind="reminder"):
    plans.consume(c.db, c.business, kind, c.now)  # create the row
    row = c.db.scalar(select(UsageCounter).where(UsageCounter.business_id == c.business.id,
                                                 UsageCounter.kind == kind))
    row.count = n
    c.db.commit()


def test_month_key_is_ist():
    assert plans.month_key(NOW.replace(day=31, month=12, hour=19)) == "2027-01"  # 00:30 IST on 1 Jan


def test_reminder_counts_usage(ready):
    ready.say("remind Ramesh")
    assert plans.usage(ready.db, ready.business, "reminder", ready.now) == (1, 300)


def test_80_percent_notice(ready):
    _set_used(ready, 239)
    ready.say("remind Ramesh")
    assert any("240 of 300" in m for m in ready.wa.texts(OWNER))


def test_limit_reached_blocks_reminder(ready):
    _set_used(ready, 300)
    before = len(ready.wa.to(CUST))
    assert "used all" in ready.say("remind Ramesh")
    assert len(ready.wa.to(CUST)) == before


def test_limit_full_notice_on_last(ready):
    _set_used(ready, 299)
    ready.say("remind Ramesh")
    assert any("last of your 300" in m for m in ready.wa.texts(OWNER))


def test_bill_over_limit_still_saved(ready):
    _set_used(ready, 300)
    before = len(ready.wa.to(CUST))
    ready.say("bill Ramesh: rice 2x50")
    assert len(ready.wa.to(CUST)) == before
    assert any("used all" in m for m in ready.wa.texts(OWNER))


def test_new_month_resets(ready):
    _set_used(ready, 300)
    ready.now = NOW + timedelta(days=31)
    assert plans.usage(ready.db, ready.business, "reminder", ready.now)[0] == 0


def test_plan_command(ready):
    ready.say("remind Ramesh")
    out = ready.say("plan")
    assert "Trial" in out and "1 of 300" in out and "free trial until" in out
    assert "प्लान" in ready.say("मेरा प्लान")


def test_scheduled_reminder_over_limit_tells_owner(ready):
    ready.now = NOW.replace(hour=17)  # 22:30 IST -> reminder is queued for 9 am
    ready.say("remind Ramesh")
    _set_used(ready, 300)
    before = len(ready.wa.to(CUST))
    run_tick(ready.db, ready.wa, NOW.replace(hour=4) + timedelta(days=1))
    assert len(ready.wa.to(CUST)) == before
    assert any("used all" in m for m in ready.wa.texts(OWNER))


# ---------------- billing ----------------

@pytest.fixture
def rzp(monkeypatch):
    """Real RazorpayProvider over a mocked HTTP transport; records the API calls."""
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        n = len(calls)
        if request.url.path.endswith("/subscriptions"):
            return httpx.Response(200, json={"id": f"sub_{n}", "short_url": f"https://rzp.io/i/s{n}"})
        return httpx.Response(200, json={"id": f"plink_{n}", "short_url": f"https://rzp.io/i/p{n}"})

    settings = Settings(razorpay_key_id="rzp_test", razorpay_key_secret="x", razorpay_webhook_secret="rzp-test-secret",
                        razorpay_plans="pro_monthly=plan_PM,pro_yearly=plan_PY,basic_monthly=plan_BM")
    provider = RazorpayProvider(settings, http=httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(owner, "get_provider", lambda: provider)
    return calls


def _rzp(client, event, secret="rzp-test-secret", event_id="evt_1"):
    raw = json.dumps(event).encode()
    return client.post("/webhooks/razorpay", content=raw, headers={
        "X-Razorpay-Signature": sign(raw, secret), "X-Razorpay-Event-Id": event_id,
        "Content-Type": "application/json"})


def _sub_event(name, ref, end):
    return {"event": name, "payload": {"subscription": {"entity": {
        "id": ref, "status": "active", "current_end": int(end.timestamp())}}}}


def _buttons(c):
    return [b["reply"] for b in c.wa.to(OWNER)[-1]["interactive"]["action"]["buttons"]]


def test_upgrade_offers_yearly_first(ready):
    ready.say("upgrade")
    btns = _buttons(ready)
    assert btns[0] == {"id": "up:pro:yearly", "title": "Pro ₹1,999/yr"}
    assert [b["id"] for b in btns] == ["up:pro:yearly", "up:pro:monthly", "up:basic:monthly"]


def test_clinic_gets_clinic_plan(db, fake_wa):
    c = Chat(db, fake_wa)
    c.say("hi")
    c.tap("seg:clinic")
    c.say("Care Clinic")
    c.say("Chennai")
    c.say("upgrade")
    assert [b["id"] for b in _buttons(c)] == ["up:clinic:yearly", "up:clinic:monthly"]


def test_choose_plan_gives_link_and_pay_resends(ready, rzp):
    out = ready.tap("up:pro:yearly")
    sub = ready.db.scalar(select(Subscription))
    assert sub.plan == "pro" and sub.period == "yearly" and sub.amount_paise == 1999_00 and sub.status == "created"
    assert sub.url in out and "₹1,999/yr" in out
    assert sub.url in ready.say("pay")
    assert rzp[0] == ("/v1/subscriptions", {"plan_id": "plan_PY", "total_count": 10, "customer_notify": 1,
                                            "notes": {"business_id": str(sub.business_id), "plan": "pro",
                                                      "period": "yearly"}})
    for forged in ("up:basic:yearly", "up:gold:yearly"):  # no Razorpay plan id / not a plan -> polite error
        assert "couldn't make the payment link" in ready.tap(forged)
    assert len(rzp) == 1


def test_webhook_activates_plan(ready, client, rzp):
    ready.tap("up:pro:monthly")
    sub = ready.db.scalar(select(Subscription))
    end = NOW + timedelta(days=30)
    r = _rzp(client, _sub_event("subscription.activated", sub.provider_ref, end))
    assert r.json() == {"status": "active"}
    assert _rzp(client, _sub_event("subscription.activated", sub.provider_ref, end)).json() == {"status": "duplicate"}
    # 'charged' for the same period does not message the owner twice
    n = len(ready.wa.to(OWNER))
    _rzp(client, _sub_event("subscription.charged", sub.provider_ref, end), event_id="evt_2")
    assert len(ready.wa.to(OWNER)) == n
    ready.db.expire_all()
    b = ready.business
    assert b.plan == "pro" and b.paid_until == end.replace(microsecond=0)
    assert any("Pro* plan is active" in m for m in ready.wa.texts(OWNER))
    assert "change it" in ready.say("upgrade")
    assert "paid until" in ready.say("plan")


def test_webhook_rejects_bad_signature_and_unknown(ready, client):
    assert _rzp(client, {"event": "x"}, secret="wrong").status_code == 401
    r = _rzp(client, _sub_event("subscription.charged", "sub_unknown", NOW), event_id="evt_9")
    assert r.json() == {"status": "unknown_subscription"}


def test_payment_failed_tells_owner(ready, client, rzp):
    ready.tap("up:pro:monthly")
    sub = ready.db.scalar(select(Subscription))
    _rzp(client, {"event": "subscription.halted", "payload": {"subscription": {"entity": {"id": sub.provider_ref}}}})
    assert any("didn't go through" in m for m in ready.wa.texts(OWNER))


def test_topup(ready, client, rzp):
    out = ready.say("buy 100")
    sub = ready.db.scalar(select(Subscription).where(Subscription.kind == "topup"))
    assert sub.url in out and "₹50" in out
    paid = {"event": "payment_link.paid", "payload": {"payment_link": {"entity": {
        "id": sub.provider_ref, "amount_paid": 4000}}}}
    assert _rzp(client, paid).json() == {"status": "underpaid"}
    paid["payload"]["payment_link"]["entity"]["amount_paid"] = 5000
    assert _rzp(client, paid, event_id="evt_2").json() == {"status": "topup"}
    assert _rzp(client, paid, event_id="evt_3").json() == {"status": "duplicate"}
    ready.db.expire_all()
    assert plans.usage(ready.db, ready.business, "reminder", ready.now)[1] == 400


def test_trial_nudges_once_a_day(ready):
    def tick(days, hours=0):
        before = len(ready.wa.to(OWNER))
        run_tick(ready.db, ready.wa, NOW + timedelta(days=days, hours=hours))
        new = ready.wa.to(OWNER)[before:]
        texts = [m["text"]["body"] if m["type"] == "text" else m["template"]["components"][0]["parameters"][0]["text"]
                 for m in new]
        # festival offer drafts (test_growth) also start 20 Dec; 20 Dec is a Sunday, and its weekly summary counts
        # customers by created_at, which is the real clock: when the suite runs within that week it gets sent too
        return [t for t in texts if not t.startswith(("🪔", "📊"))]

    assert tick(10) == []
    day11 = tick(11)
    assert len(day11) == 1 and "ends in 3 days" in day11[0] and "₹1,999" in day11[0]
    assert tick(11, hours=1) == []
    assert "ends in 1 days" in tick(13)[0]
    assert "ends today" in tick(14)[0]
    assert "keeps working until" in tick(15)[0]
    assert tick(16) == [] and tick(17) == []
    assert "paused" in tick(18)[0]


def test_read_only_after_grace(ready):
    ready.say("remind Ramesh")  # trial: works
    n = len(ready.wa.to(CUST))
    ready.now = NOW + timedelta(days=16)  # trial ended 2 days ago: grace
    ready.say("remind Ramesh")
    assert len(ready.wa.to(CUST)) == n + 1
    ready.now = NOW + timedelta(days=18)
    assert "plan has ended" in ready.say("remind Ramesh")
    assert len(ready.wa.to(CUST)) == n + 1
    assert "Ramesh" in ready.say("dues")  # records still viewable
    assert "ended" in ready.say("plan")


def test_read_only_still_bills_and_keeps_books(ready):
    from app.engines import books, credit
    from app.models import Bill

    ready.now = NOW + timedelta(days=18)  # past the grace days
    n = len(ready.wa.to(CUST))
    ready.say("bill Ramesh: rice 2x60, oil 180")
    ready.db.expire_all()
    ramesh = ready.db.scalar(select(Contact).where(Contact.name == "Ramesh"))
    assert ready.db.scalar(select(Bill).where(Bill.contact_id == ramesh.id)) is not None
    assert credit.balance(ready.db, ramesh) == 50000 + 30000
    b = ready.db.get(Business, ramesh.business_id)
    assert books.is_on(b) and books.balance(ready.db, books.party(ready.db, b, ramesh)) == 80000
    assert len(ready.wa.to(CUST)) == n  # nothing went to the customer


# ---------------- founder console ----------------

FOUNDER = "919999999999"


@pytest.fixture
def founder(monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "founder_wa_id", FOUNDER)
    return FOUNDER


def _refund_ticket(c, ai, category="refund"):
    ai.intents = [intent(intent="support")]
    ai.support_script = [("tool", "open_ticket", {"category": category, "summary": "Charged twice",
                                                  "details": "Owner says paid twice in Dec"}),
                         ("answer", "I've asked the team; they'll message you.")]
    c.say("I was charged twice, I want my money back")


def test_refund_ticket_creates_approval_and_founder_decides(ready, founder):
    _refund_ticket(ready, ready.ai)
    a = ready.db.scalar(select(Approval))
    assert a.kind == "refund" and a.status == "open"
    alert = ready.wa.to(FOUNDER)[-1]["template"]["components"][0]["parameters"][0]["text"]
    assert f"approve {a.id}" in alert
    assert "Charged twice" in ready.say("approvals", frm=FOUNDER)
    out = ready.say(f"approve {a.id} Refund sent to your UPI", frm=FOUNDER)
    assert "Razorpay dashboard" in out
    assert "refund request was approved" in ready.wa.last_text(OWNER)
    assert "Refund sent" in ready.wa.last_text(OWNER)
    assert "already approved" in ready.say(f"reject {a.id} no", frm=FOUNDER)
    ready.db.expire_all()
    assert ready.db.get(SupportTicket, a.ticket_id).status == "closed"


def test_founder_reject_in_owner_language(ready, founder):
    ready.say("language hindi")
    _refund_ticket(ready, ready.ai, category="discount")
    a = ready.db.scalar(select(Approval))
    assert a.kind == "discount"
    ready.say(f"reject {a.id} Festival offer is over", frm=FOUNDER)
    assert "छूट" in ready.wa.last_text(OWNER) and "Festival offer is over" in ready.wa.last_text(OWNER)


def test_founder_tickets_reply_close(ready, founder):
    _refund_ticket(ready, ready.ai, category="human")
    t = ready.db.scalar(select(SupportTicket))
    assert ready.db.scalar(select(Approval)) is None
    assert f"#{t.id} human" in ready.say("tickets", frm=FOUNDER)
    assert "Owner says paid twice" in ready.say(f"ticket {t.id}", frm=FOUNDER)
    ready.say(f"reply {t.id} Calling you at 5 pm", frm=FOUNDER)
    assert "BizSaathi team: Calling you at 5 pm" in ready.wa.last_text(OWNER)
    assert "Closed" in ready.say(f"close {t.id}", frm=FOUNDER)
    assert "No open tickets" in ready.say("tickets", frm=FOUNDER)


def test_pause_is_a_kill_switch(ready, founder):
    bid = ready.business.id
    assert "Paused" in ready.say(f"pause {bid} spam complaints", frm=FOUNDER)
    n = len(ready.wa.to(CUST))
    assert "paused" in ready.say("remind Ramesh")
    ready.say("bill Ramesh: rice 2x50")
    assert len(ready.wa.to(CUST)) == n
    assert "Ramesh" in ready.say("dues")  # owner still works
    assert "Resumed" in ready.say(f"resume {bid}", frm=FOUNDER)
    ready.say("remind Ramesh")
    assert len(ready.wa.to(CUST)) == n + 1


def test_founder_text_that_is_not_a_command_reaches_bot(ready, founder):
    ready.say("hi", frm=FOUNDER)  # founder's own number is not a shop yet -> onboarding
    assert ready.wa.to(FOUNDER)[-1]["interactive"]["type"] == "list"
    assert ready.db.scalar(select(Business).where(Business.owner_wa_id == FOUNDER))
    assert "Founder console" in ready.say("admin", frm=FOUNDER)
    assert "No approval #99" in ready.say("approve 99", frm=FOUNDER)


def test_founder_commands_ignored_from_others(ready, founder):
    ready.say("approvals")  # owner typing it: normal bot, not the console
    assert "Open approvals" not in ready.wa.last_text(OWNER) and "No open approvals" not in ready.wa.last_text(OWNER)


def test_daily_brief(ready, founder, rzp, client):
    ready.tap("up:pro:yearly")
    sub = ready.db.scalar(select(Subscription))
    _rzp(client, _sub_event("subscription.activated", sub.provider_ref, NOW + timedelta(days=365)))
    ready.db.expire_all()
    res = run_tick(ready.db, ready.wa, NOW.replace(hour=2))  # 07:30 IST: too early
    assert not res.brief
    res = run_tick(ready.db, ready.wa, NOW)  # 11:00 IST
    assert res.brief
    brief = ready.wa.to(FOUNDER)[-1]["template"]["components"][0]["parameters"][0]["text"]
    assert "Paying: 1 · MRR: ₹166.58" in brief and "Businesses: 1" in brief
    assert not run_tick(ready.db, ready.wa, NOW + timedelta(hours=2)).brief
    assert run_tick(ready.db, ready.wa, NOW + timedelta(days=1)).brief


# ---------------- wholesale ----------------

R2 = "919876500002"


@pytest.fixture
def depot(db, fake_wa):
    c = Chat(db, fake_wa)
    c.say("hi")
    c.tap("seg:wholesale")
    c.say("Balaji Agencies")
    c.say("Salem")
    c.say("add Ramesh Traders 9876543210")
    c.say("add Kumar Stores 9876500002")
    c.say("Meena 100")  # no number: never gets broadcasts
    return c


def test_parse_order_and_pricelist():
    from app.bot import commands as C
    cmd = C.parse("order Ramesh Traders: rice 10x450, oil 5x1800", NOW)
    assert isinstance(cmd, C.Bill) and cmd.order and cmd.name == "Ramesh Traders" and len(cmd.items) == 2
    assert C.parse("pricelist: Rice 25kg 1150\nSugar 50kg 2100", NOW) == C.PriceList("Rice 25kg 1150\nSugar 50kg 2100")
    assert C.parse("price list", NOW) == C.PriceList()
    assert C.parse("send pricelist", NOW) == C.SendPriceList()


def test_wholesale_help(depot):
    assert "order Ramesh Traders" in depot.say("help")


def test_order_within_limit_is_billed(depot):
    depot.say("limit Ramesh Traders 10000")
    depot.say("order Ramesh Traders: rice 10x450, oil 2x1800")  # 8100
    assert depot.wa.to(CUST)[-1]["template"]["name"] == "bill_document"
    assert "8,100" in depot.say("Ramesh Traders")


def test_order_over_limit_is_held_until_approved(depot):
    depot.say("limit Ramesh Traders 5000")
    depot.say("Ramesh Traders 1000")
    n = len(depot.wa.to(CUST))
    out = depot.say("order Ramesh Traders: rice 10x450")  # 1000 + 4500 > 5000
    assert "Order held" in out and "₹5,500" in out
    assert len(depot.wa.to(CUST)) == n
    assert "1,000" in depot.say("Ramesh Traders")
    depot.say("order Ramesh Traders: rice 10x450")
    depot.tap("no:cmd")
    assert "1,000" in depot.say("Ramesh Traders")
    depot.say("order Ramesh Traders: rice 10x450")
    depot.tap("ok:cmd")
    assert depot.wa.to(CUST)[-1]["template"]["name"] == "bill_document"
    assert "5,500" in depot.say("Ramesh Traders")


def test_pricelist_broadcast(depot):
    assert "No price list" in depot.say("send pricelist")
    depot.say("pricelist: Rice 25kg 1150\nSugar 50kg 2100")
    assert "Sugar 50kg 2100" in depot.say("pricelist")
    depot.say("STOP", frm=R2)  # Kumar opts out
    out = depot.say("send pricelist")
    assert "to 1 customers" in out and "50" in out
    depot.tap("ok:cmd")
    tpl = depot.wa.to(CUST)[-1]["template"]
    assert tpl["name"] == "price_list"
    assert tpl["components"][0]["parameters"][1]["text"] == "Rice 25kg 1150 · Sugar 50kg 2100"
    assert not any(m.get("template", {}).get("name") == "price_list" for m in depot.wa.to(R2))
    assert "sent to 1" in depot.wa.last_text(OWNER)
    assert plans.usage(depot.db, depot.business, "broadcast", depot.now) == (1, 50)


def test_broadcast_limits(depot):
    depot.say("pricelist: Rice 1150")
    _set_used(depot, 50, kind="broadcast")
    assert "all 50 promotional" in depot.say("send pricelist")
    depot.business.plan, depot.business.paid_until = "basic", NOW + timedelta(days=30)
    depot.db.commit()
    assert "not in your plan" in depot.say("send pricelist")
    depot.business.plan = "pro"
    depot.db.commit()
    depot.now = NOW.replace(hour=17)  # 22:30 IST
    assert "9 pm" in depot.say("send pricelist")


def test_broadcast_partial_when_few_left(depot):
    depot.say("pricelist: Rice 1150")
    _set_used(depot, 49, kind="broadcast")
    out = depot.say("send pricelist")
    assert "to 1 customers" in out and "You have 2 customers" in out
    depot.tap("ok:cmd")
    assert "sent to 1" in depot.wa.last_text(OWNER)


def test_every_template_has_samples_and_all_languages():
    from app.bot.templates import TEMPLATES
    from app.scripts.templates_md import SAMPLES
    for name, t in TEMPLATES.items():
        assert len(SAMPLES[name]) == t.params, name
        assert set(t.bodies) == {"en", "hi", "ta", "te"}, name
        for body in t.bodies.values():  # Meta rejects bodies that start or end with a variable
            assert not body.startswith("{{") and not body.rstrip(".।").endswith("}}"), name


# ---------------- leads ----------------

def test_parse_leads():
    from app.bot import commands as C
    assert C.parse("lead Suresh Kumar 98765 43210 wants 2BHK near bus stand", NOW) == C.AddLead(
        "Suresh Kumar", "98765 43210", "wants 2BHK near bus stand")
    assert C.parse("leads", NOW) == C.Leads()
    cmd = C.parse("follow Suresh friday 11am", NOW)
    assert isinstance(cmd, C.FollowLead) and cmd.name == "Suresh" and cmd.when is not None
    assert C.parse("won Suresh", NOW) == C.CloseLead("Suresh", True)
    assert C.parse("lost Suresh", NOW) == C.CloseLead("Suresh", False)


def test_lead_follow_up_and_win(ready):
    assert "Enquiry saved: Suresh" in ready.say("lead Suresh 9876512345 wants 2BHK")
    assert "already an open enquiry" in ready.say("lead Suresh K 98765 12345")
    out = ready.say("leads")
    assert "Suresh (+919876512345) — wants 2BHK" in out and "next:" in out
    res = run_tick(ready.db, ready.wa, NOW + timedelta(days=1, hours=1))  # tomorrow 12:00 IST
    assert res.jobs_done >= 1
    assert any("Follow up with Suresh" in m for m in ready.wa.texts(OWNER))
    assert "follow up with Suresh" in ready.say("follow Suresh in 3 days")
    assert "Suresh" in ready.say("won Suresh") and "now a customer" in ready.wa.last_text(OWNER)
    assert "No open enquiries" in ready.say("leads")
    ready.say("Suresh 5000")
    assert "5,000" in ready.say("Suresh")
    # the 3-day follow-up was cancelled on win
    n = len(ready.wa.texts(OWNER))
    run_tick(ready.db, ready.wa, NOW + timedelta(days=4, hours=1))
    assert not any("Follow up with" in m for m in ready.wa.texts(OWNER)[n:])


def test_lead_lost_and_lookup(ready):
    ready.say("lead Suresh 9876512345")
    ready.say("lead Suma 9876512346")
    assert "More than one" in ready.say("lost Su")
    assert "No open enquiry called Ganesh" in ready.say("lost Ganesh")
    assert "Closed the enquiry from Suma" in ready.say("lost suma")
    assert "Suma" not in ready.say("leads")


def test_lead_won_reuses_existing_customer(ready):
    ready.say("lead Ramesh Bhai 9876543210")  # same number as customer Ramesh
    ready.say("won Ramesh Bhai")
    from app.models import Contact, Lead
    assert ready.db.scalar(select(func.count()).select_from(Contact)) == 1
    assert ready.db.scalar(select(Lead)).contact_id == ready.db.scalar(select(Contact)).id


# ---------------- security hardening ----------------

def test_flooding_sender_is_dropped(ready, monkeypatch):
    from app.bot import router
    monkeypatch.setattr(router, "MAX_PER_MINUTE", 3)
    n = len(ready.wa.to(OWNER))
    for _ in range(3):
        ready.say("dues")
    assert len(ready.wa.to(OWNER)) == n  # setup already sent > 3 messages this minute


def test_ai_monthly_cap(ready):
    _set_used(ready, plans.PLANS["trial"].ai, kind="ai")
    calls = ready.ai.calls
    assert "smart-help limit" in ready.say("what is the meaning of life for my shop")
    assert ready.ai.calls == calls  # Claude not called


def test_voice_monthly_cap(ready):
    _set_used(ready, plans.PLANS["trial"].ai, kind="ai")
    assert "Voice notes are paused" in ready.voice()


def test_ai_cap_ignores_read_only(ready):
    ready.now = NOW + timedelta(days=30)  # trial long over
    assert plans.consume(ready.db, ready.business, "ai", ready.now) == (True, None)


def test_mask():
    from app.logsafe import mask
    assert mask("919876543210") == "…3210" and mask(None) == "?"


def test_limits_v2_and_offer_pack(ready, client, rzp):
    assert plans.PLANS["basic"].reminders == 150 and plans.PLANS["pro"].broadcasts == 50
    assert plans.PLANS["pro"].ai == 500 and plans.PLANS["trial"] == plans.PLANS["pro"].__class__(
        "trial", 0, 0, 300, 50, 2, 500, doc_ai=50, gst_lookup=100)
    assert plans.PLANS["basic"].doc_ai == 10  # a few AI bill-photo reads on the basic plan
    ready.business.plan, ready.business.paid_until = "basic", NOW + timedelta(days=30)
    ready.db.commit()
    ready.say("pricelist: Rice 1150")
    assert "*buy offers*" in ready.say("send pricelist")  # basic: packs only
    out = ready.say("buy offers")
    assert "₹100" in out and "100 extra promotional" in out
    sub = ready.db.scalar(select(Subscription).where(Subscription.kind == "topup"))
    assert sub.counter == "broadcast" and rzp[-1][1]["amount"] == 100_00
    paid = {"event": "payment_link.paid", "payload": {"payment_link": {"entity": {
        "id": sub.provider_ref, "amount_paid": 100_00}}}}
    assert _rzp(client, paid).json() == {"status": "topup"}
    ready.db.expire_all()
    assert plans.usage(ready.db, ready.business, "broadcast", ready.now) == (0, 100)
    assert "promotional messages added" in ready.wa.last_text(OWNER)
    assert "to 1 customers" in ready.say("send pricelist")


# ---------------- price list on request ----------------

R3 = "919876500003"


def test_price_on_request_new_number(depot, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "wa_display_number", "919000012345")
    out = depot.say("pricelist: Rice 25kg 1150\nSugar 50kg 2100")
    code = depot.business.code
    assert len(code) == 6 and f"PRICE {code}" in out and "wa.me/919000012345?text=PRICE%20" in out
    assert f"/shop/{code}" in out
    depot._send({"from": R3, "type": "text", "text": {"body": f"price {code}"}, "profile_name": "Anand Stores"})
    msgs = depot.wa.to(R3)
    assert "Sugar 50kg 2100" in msgs[-2]["text"]["body"] and msgs[-1]["type"] == "interactive"
    assert "Anand Stores (+919876500003) asked for your price list" in " ".join(depot.wa.texts(OWNER))
    from app.models import Lead
    lead = depot.db.scalar(select(Lead))
    assert lead.source == "pricelist" and lead.name == "Anand Stores"
    # Yes = consent given by the customer
    depot.tap(f"plsub:{code}", frm=R3)
    c = depot.db.scalar(select(Contact).where(Contact.wa_id == R3))
    assert c.can_message and c.opt_in_source == "customer_request" and c.name == "Anand Stores"
    # second request: list only, no question, no new lead
    n = len(depot.wa.to(R3))
    depot.say(f"PRICE {code}", frm=R3)
    assert len(depot.wa.to(R3)) == n + 1
    assert depot.db.scalar(select(func.count()).select_from(Lead)) == 1


def test_price_request_no_thanks_and_unknown_code(depot):
    depot.say("pricelist: Rice 1150")
    code = depot.business.code
    depot.say(f"PRICE {code}", frm=R3)
    assert "No, thanks" in str(depot.wa.to(R3)[-1])
    assert "no updates" in depot.tap(f"plno:{code}", frm=R3)
    assert depot.db.scalar(select(Contact).where(Contact.wa_id == R3)) is None
    depot.say("PRICE 999999", frm="919876500004")  # not a shop: normal routing (onboarding)
    assert depot.wa.to("919876500004")[-1]["interactive"]["type"] == "list"


def test_price_request_respects_stop_and_pause(depot, founder):
    depot.say("pricelist: Rice 1150")
    code = depot.business.code
    depot.say("STOP", frm=R2)
    n = len(depot.wa.to(R2))
    depot.say(f"PRICE {code}", frm=R2)
    assert len(depot.wa.to(R2)) == n + 1 and "Rice 1150" in depot.wa.last_text(R2)  # list, but no question
    depot.say(f"pause {depot.business.id}", frm=FOUNDER)
    depot.say(f"PRICE {code}", frm=R2)
    assert "isn't available" in depot.wa.last_text(R2)


def test_price_request_before_list_saved(depot):
    from app.bot import pricelist
    code = pricelist.ensure_code(depot.db, depot.business)
    depot.db.commit()
    assert "hasn't shared a price list" in depot.say(f"PRICE {code}", frm=R3)


def test_shop_page(depot, client, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "wa_display_number", "919000012345")
    depot.say("pricelist: Rice 1150")
    code = depot.business.code
    r = client.get(f"/shop/{code}")
    assert r.status_code == 200 and "Balaji Agencies" in r.text and f"PRICE {code}" in r.text and "<svg" in r.text
    assert client.get("/shop/000000").status_code == 404 and client.get("/shop/abc").status_code == 404


def test_ai_cost_is_metered_per_business(ready):
    ready.ai.intents = [intent(intent="chat", reply="Hello!")]
    ready.say("good morning bhai")
    from app.models import UsageCounter
    row = ready.db.scalar(select(UsageCounter).where(UsageCounter.kind == "ai_cost"))
    assert row.count == 250 and row.business_id == ready.business.id


def test_ai_eval_scoring():
    from app.scripts.ai_eval import CASES, Case, evaluate, score

    class Perfect:
        def interpret(self, text, lang, customers, meter=None):
            meter(100)
            case = next(c for c in CASES if c.text == text)
            e = case.expect
            amount = str(e["amount"] // 100) if e.get("amount") else None
            return {"intent": e["intent"], "action": e["action"], "customer_name": e.get("customer_name"),
                    "amount": amount, "when": "tomorrow" if e.get("when") else None, "language": e.get("language")}

    r = evaluate(Perfect())
    assert r["accuracy"] == 1 and r["dangerous"] == 0 and r["paise_per_call"] == 1
    wrong = {"intent": "command", "action": "payment", "customer_name": "Ramesh", "amount": "5000"}
    assert score(Case("x", {"intent": "command", "action": "payment", "customer_name": "Ramesh",
                            "amount": 500_00}), wrong) == (False, True)


def test_ai_eval_cases_need_ai():
    """Every eval case must be something the plain parser can't read, or the AI would never see it."""
    from app.bot import commands as C
    from app.scripts.ai_eval import CASES
    parsed = [(c.text, C.parse(c.text, NOW)) for c in CASES]
    handled = [(t, p) for t, p in parsed if not isinstance(p, (C.Unknown, C.Statement))]
    assert handled == []


def test_extra_words_after_known_name_ask_instead_of_new_customer(ready):
    ready.say("Ramesh Bhai 200")  # Ramesh exists: is it him, or a new customer?
    btns = _buttons(ready)
    assert btns[0]["title"] == "Ramesh" and btns[-1]["id"] == "pick:new"
    ready.tap(btns[0]["id"])
    assert "700" in ready.say("Ramesh")


# ---------------- cost tracking ----------------

def test_month_cost_estimate(depot, founder):
    from app.billing.costs import month_cost
    depot.say("pricelist: Rice 1150")
    depot.say("send pricelist")
    depot.tap("ok:cmd")  # 2 marketing templates (Ramesh Traders, Kumar Stores) = 160 paise
    depot.say("remind Ramesh Traders")  # no dues -> nothing sent
    depot.say("Ramesh Traders 500")
    depot.say("upi depot@okaxis")
    depot.say("remind Ramesh Traders")  # 1 utility template = 12 paise
    plans.add_cost(depot.db, depot.business, 5000, depot.now)  # 50 paise of AI
    depot.voice()
    depot.db.commit()
    c = month_cost(depot.db, depot.business, depot.now)
    assert c.whatsapp == 172 and c.ai == 50 and c.voice == 17 and c.total == 239 and c.revenue == 0
    out = depot.say(f"cost {depot.business.id}", frm=FOUNDER)
    assert "WhatsApp ₹1.72" in out and "AI ₹0.50" in out and "offers 2 of 50" in out
    brief = depot.say("brief", frm=FOUNDER)
    assert "est. cost ₹2.39" in brief and "costing more than they pay: Balaji Agencies" in brief


def test_old_message_text_is_purged_daily(ready):
    from app.bot.tick import purge_old_bodies
    from app.models import MessageLog, utcnow
    old = MessageLog(direction="in", peer_wa_id=CUST, kind="text", body="my secret", status="received",
                     created_at=utcnow() - timedelta(days=200))
    ready.db.add(old)
    ready.db.commit()
    assert purge_old_bodies(ready.db, NOW) == 1
    ready.db.refresh(old)
    assert old.body is None and old.peer_wa_id == CUST
    assert ready.db.scalar(select(func.count()).select_from(MessageLog).where(MessageLog.body.is_not(None))) > 0
    assert purge_old_bodies(ready.db, NOW + timedelta(hours=1)) == 0  # once a day


@pytest.mark.parametrize("intent_kw,expected", [
    ({"action": "order", "customer_name": "Ramesh Traders", "items": [{"name": "rice", "qty": "10", "price": "450"}]},
     "order"),
    ({"action": "add_lead", "customer_name": "Suresh", "phone": "9876512345", "note": "2BHK"}, "add_lead"),
    ({"action": "lead_won", "customer_name": "Suresh"}, "won"),
    ({"action": "leads"}, "leads"),
    ({"action": "show_pricelist"}, "pricelist"),
    ({"action": "plan"}, "plan"),
])
def test_ai_knows_new_commands(intent_kw, expected):
    from app.ai.intent import to_cmd
    from app.bot import commands as C
    cmd = to_cmd(intent(**intent_kw), NOW)
    want = {"order": C.Bill, "add_lead": C.AddLead, "won": C.CloseLead, "leads": C.Leads, "pricelist": C.PriceList,
            "plan": C.PlanInfo}[expected]
    assert isinstance(cmd, want)
    if expected == "order":
        assert cmd.order and cmd.items[0].price == 450_00


def test_voice_order_is_confirmed_then_held(depot):
    depot.ai, depot.stt = FakeAI(), FakeSTT()
    depot.say("limit Ramesh Traders 1000")
    depot.ai.intents = [intent(action="order", customer_name="Ramesh Traders",
                               items=[{"name": "rice", "qty": "10", "price": "450"}])]
    depot.say("ramesh traders ka order das bori chawal saadhe chaar sau wala")
    assert depot.wa.to(OWNER)[-1]["interactive"]["action"]["buttons"][0]["reply"]["id"] == "ok:cmd"
    depot.tap("ok:cmd")  # owner confirms what the AI understood...
    assert "Order held" in depot.wa.last_text(OWNER)  # ...and the credit limit still applies
