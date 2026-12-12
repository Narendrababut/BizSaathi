"""End-to-end conversations through the router, as the founder's week-3 acceptance test."""

from datetime import timedelta

import pytest
from conftest import NOW
from sqlalchemy import select, update

from app.bot.router import handle_inbound, record_inbound
from app.bot.tick import run_tick
from app.engines import credit
from app.models import Business, Contact, LedgerEntry, MessageLog, PaymentPromise, ScheduledJob

OWNER, CUST = "919000000001", "919876543210"


class Chat:
    def __init__(self, db, wa):
        self.db, self.wa, self.now, self.n = db, wa, NOW, 0

    def _send(self, msg):
        self.n += 1
        msg["id"] = f"in{self.n}"
        assert record_inbound(self.db, msg)
        handle_inbound(self.db, self.wa, msg, self.now)

    def say(self, text, frm=OWNER):
        self._send({"from": frm, "type": "text", "text": {"body": text}})
        return self.wa.last_text(frm)

    def tap(self, reply_id, frm=OWNER, template_button=False):
        if template_button:
            self._send({"from": frm, "type": "button", "button": {"payload": reply_id, "text": reply_id}})
        else:
            self._send({"from": frm, "type": "interactive",
                        "interactive": {"type": "button_reply", "button_reply": {"id": reply_id, "title": "x"}}})
        return self.wa.last_text(frm)

    def tick(self, advance=timedelta()):
        self.now += advance
        return run_tick(self.db, self.wa, self.now)

    @property
    def business(self):
        return self.db.scalar(select(Business).where(Business.owner_wa_id == OWNER))

    def contact(self, name):
        return self.db.scalar(select(Contact).where(Contact.name == name))


@pytest.fixture
def chat(db, fake_wa):
    return Chat(db, fake_wa)


@pytest.fixture
def shop(chat):
    chat.say("hi")
    chat.tap("seg:retail")
    chat.say("Sri Lakshmi Stores")
    chat.say("madurai")
    return chat


def test_onboarding(chat):
    chat.say("hi")
    assert chat.wa.to(OWNER)[-1]["interactive"]["type"] == "list"
    assert "Please pick" in chat.say("something random")
    assert "business name" in chat.tap("seg:retail")
    assert "city" in chat.say("Sri Lakshmi Stores")
    assert "is ready" in chat.say("madurai")
    b = chat.business
    assert (b.segment, b.name, b.city, b.onboarding_step) == ("retail", "Sri Lakshmi Stores", "Madurai", "done")
    assert b.trial_ends_at == NOW + timedelta(days=14)


def test_unavailable_segment_still_gets_credit_book(chat):
    chat.say("hi")
    chat.tap("seg:clinic")
    chat.say("City Clinic")
    assert "coming soon" in chat.say("Pune")


def test_credit_book(shop):
    r = shop.say("Ramesh 500 rice")
    assert "₹500 on credit (rice)" in r and "Balance due: *₹500*" in r and "New customer" in r
    assert "Balance due: *₹300*" in shop.say("Ramesh paid 200")
    assert "₹1,300" in shop.say("Ramesh 1000")
    assert "Cancelled" in shop.say("undo") and credit.balance(shop.db, shop.contact("Ramesh")) == 30000
    shop.say("Suresh 2k")
    dues = shop.say("dues")
    assert "₹2,300" in dues and dues.index("Suresh") < dues.index("Ramesh")
    stmt = shop.say("Ramesh")
    assert "Ramesh" in stmt and "Last entries" in stmt
    assert "didn't get that" in shop.say("hello there")
    assert "₹2,000 on credit" in shop.say("Suresh 2000")  # existing customer, no "New customer" hint


def test_limit_warning(shop):
    shop.say("Ramesh 500")
    shop.say("limit Ramesh 1000")
    assert "Over the credit limit" in shop.say("Ramesh 600")


def test_ambiguous_name_asks_and_resumes(shop):
    shop.say("Ramesh Kumar 100")
    shop.say("Ramesh Iyer 100")
    r = shop.say("Ramesh 50")
    assert "Which customer" in r
    buttons = shop.wa.to(OWNER)[-1]["interactive"]["action"]["buttons"]
    assert [b["reply"]["title"] for b in buttons][-1] == "New: Ramesh"
    iyer = shop.contact("Ramesh Iyer")
    assert "₹150" in shop.tap(f"pick:{iyer.id}")
    assert shop.business.pending is None


def test_reminder_needs_number_and_upi(shop):
    shop.say("Ramesh 500")
    assert "WhatsApp number" in shop.say("remind Ramesh")
    assert "Saved" not in shop.say("add Ramesh 12345")
    assert "Updated *Ramesh*" in shop.say("add Ramesh 98765 43210")
    assert "UPI ID first" in shop.say("remind Ramesh")
    shop.say("upi lakshmi@okaxis")
    assert "Reminder sent" in shop.say("remind Ramesh")
    tpl = shop.wa.to(CUST)[-1]["template"]
    assert tpl["name"] == "payment_reminder"
    body = next(c for c in tpl["components"] if c["type"] == "body")["parameters"]
    assert [p["text"] for p in body] == ["Ramesh", "Sri Lakshmi Stores", "₹500"]


def _reminded(shop):
    shop.say("Ramesh 500")
    shop.say("add Ramesh 9876543210")
    shop.say("upi lakshmi@okaxis")
    shop.say("remind Ramesh")
    tpl = shop.wa.to(CUST)[-1]["template"]
    return next(c for c in tpl["components"] if c.get("sub_type") == "url")["parameters"][0]["text"]


def test_customer_says_paid_owner_confirms(shop):
    token = _reminded(shop)
    assert "Thank you" in shop.tap(f"paid:{token}", frm=CUST, template_button=True)
    assert "Did you receive it?" in shop.wa.last_text(OWNER)
    r = shop.tap(f"confirm:{token}")
    assert "paid ₹500" in r and "All settled" in r
    assert "already handled" in shop.tap(f"confirm:{token}")  # no double entry
    assert credit.balance(shop.db, shop.contact("Ramesh")) == 0


def test_customer_pays_later_promise_and_followup(shop):
    token = _reminded(shop)
    shop.tap(f"later:{token}", frm=CUST, template_button=True)
    assert shop.wa.to(CUST)[-1]["interactive"]["type"] == "list"
    assert "noted for 13 Dec" in shop.tap(f"promise:{token}:3", frm=CUST)
    assert "promised to pay ₹500 by 13 Dec" in shop.wa.last_text(OWNER)
    p = shop.db.scalar(select(PaymentPromise))
    assert p.status == "open"
    sent_before = len(shop.wa.to(CUST))
    # inbound rows are stamped with the wall clock; put them at the simulated time so the 24 h window below
    # doesn't depend on the day the tests run (it failed whenever the real date was 12-13 Dec 2026)
    shop.db.execute(update(MessageLog).where(MessageLog.direction == "in").values(created_at=NOW))
    shop.tick(timedelta(days=3))  # 13 Dec 11:00 IST: follow-up reminder is due
    assert len(shop.wa.to(CUST)) == sent_before + 1
    shop.tick(timedelta(hours=9))  # 20:00 IST: summary settles the promise as broken
    alert = shop.wa.to(OWNER)[-1]["template"]  # owner is outside the 24 h window -> template
    assert alert["name"] == "owner_alert"
    assert "Ramesh: still owes ₹500" in alert["components"][0]["parameters"][0]["text"]
    shop.db.refresh(p)
    assert p.status == "broken"


def test_stop_opts_out(shop):
    _reminded(shop)
    assert "won't get any more" in shop.say("STOP", frm=CUST)
    assert "asked not to get" in shop.say("remind Ramesh")
    shop.say("start reminders", frm=CUST)
    assert "Reminder sent" in shop.say("remind Ramesh")


def test_bill_pdf_sent_and_added_to_credit(shop):
    shop.say("add Ramesh 9876543210")
    r = shop.say("bill Ramesh: rice 2x60, oil 180")
    assert "Bill sent to Ramesh" in r
    doc = [m for m in shop.wa.to(OWNER) if m["type"] == "document"][-1]["document"]
    assert doc["filename"] == "Bill-1.pdf" and "₹300" in doc["caption"]
    assert shop.wa.to(CUST)[-1]["template"]["name"] == "bill_document"
    assert shop.wa.uploads[0][1][:4] == b"%PDF"
    assert credit.balance(shop.db, shop.contact("Ramesh")) == 30000
    shop.say("bill Ramesh: soap 40 paid")
    assert credit.balance(shop.db, shop.contact("Ramesh")) == 30000


def test_scheduled_and_quiet_hours(shop):
    shop.say("Ramesh 500")
    shop.say("add Ramesh 9876543210")
    shop.say("upi lakshmi@okaxis")
    assert "I'll remind *Ramesh*" in shop.say("remind Ramesh tomorrow 10am")
    assert "remind you" in shop.say("remind me tomorrow 9am call supplier")
    shop.tick(timedelta(hours=23))  # 11 Dec 10:00 IST
    assert shop.wa.to(CUST)[-1]["template"]["name"] == "payment_reminder"
    assert shop.db.scalars(select(ScheduledJob).where(ScheduledJob.status == "done")).all().__len__() == 2
    shop.now = NOW + timedelta(hours=12)  # 23:00 IST
    assert "9 am" in shop.say("remind Ramesh")


def test_daily_summary_once(shop):
    shop.say("Ramesh 500")
    shop.say("Ramesh paid 100")
    res = shop.tick(timedelta(hours=9, minutes=5))  # 20:05 IST
    assert res.summaries == 1
    assert "Collected today: ₹100" in shop.wa.last_text(OWNER)
    assert shop.tick(timedelta(minutes=5)).summaries == 0


def test_contact_card(shop):
    shop._send({"from": OWNER, "type": "contacts", "contacts": [
        {"name": {"formatted_name": "Meena"}, "phones": [{"phone": "+91 98400 12345", "wa_id": "919840012345"}]}]})
    assert "Saved: Meena" in shop.wa.last_text(OWNER)
    assert shop.contact("Meena").can_message


def test_tenant_isolation(shop, fake_wa):
    shop.say("Ramesh 500")
    other = "919000000002"
    shop.say("hi", frm=other)
    shop.tap("seg:retail", frm=other)
    shop.say("Other Shop", frm=other)
    shop.say("Chennai", frm=other)
    assert "don't have a customer" in shop.say("remind Ramesh", frm=other)
    assert "Nobody owes" in shop.say("dues", frm=other)
    assert shop.db.scalars(select(LedgerEntry)).all().__len__() == 1


def test_overdue_lists_oldest_first(shop):
    assert "Nobody has owed" in shop.say("overdue")
    shop.say("Ramesh 500")
    shop.tick(timedelta(days=45))
    shop.say("Suresh 2000")
    shop.tick(timedelta(days=30))  # Ramesh 75 days, Suresh 30 days (not yet overdue)
    r = shop.say("overdue")
    assert "Ramesh" in r and "75d" in r and "Suresh" not in r and "₹500" in r
    shop.say("Ramesh paid 500")
    assert "Nobody has owed" in shop.say("overdue")
