"""Weeks 5-6: plans and usage limits."""

from datetime import timedelta

import pytest
from conftest import NOW
from sqlalchemy import select
from test_week4 import CUST, OWNER, Chat, FakeAI, FakeSTT  # noqa: F401

from app.billing import plans
from app.bot.tick import run_tick
from app.models import UsageCounter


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
    assert plans.usage(ready.db, ready.business, "reminder", ready.now) == (1, 100)


def test_80_percent_notice(ready):
    _set_used(ready, 79)
    ready.say("remind Ramesh")
    assert any("80 of 100" in m for m in ready.wa.texts(OWNER))


def test_limit_reached_blocks_reminder(ready):
    _set_used(ready, 100)
    before = len(ready.wa.to(CUST))
    assert "used all" in ready.say("remind Ramesh")
    assert len(ready.wa.to(CUST)) == before


def test_limit_full_notice_on_last(ready):
    _set_used(ready, 99)
    ready.say("remind Ramesh")
    assert any("last of your 100" in m for m in ready.wa.texts(OWNER))


def test_bill_over_limit_still_saved(ready):
    _set_used(ready, 100)
    before = len(ready.wa.to(CUST))
    ready.say("bill Ramesh: rice 2x50")
    assert len(ready.wa.to(CUST)) == before
    assert any("used all" in m for m in ready.wa.texts(OWNER))


def test_new_month_resets(ready):
    _set_used(ready, 100)
    ready.now = NOW + timedelta(days=31)
    assert plans.usage(ready.db, ready.business, "reminder", ready.now)[0] == 0


def test_plan_command(ready):
    ready.say("remind Ramesh")
    out = ready.say("plan")
    assert "Trial" in out and "1 of 100" in out and "free trial until" in out
    assert "प्लान" in ready.say("मेरा प्लान")


def test_scheduled_reminder_over_limit_tells_owner(ready):
    ready.now = NOW.replace(hour=17)  # 22:30 IST -> reminder is queued for 9 am
    ready.say("remind Ramesh")
    _set_used(ready, 100)
    before = len(ready.wa.to(CUST))
    run_tick(ready.db, ready.wa, NOW.replace(hour=4) + timedelta(days=1))
    assert len(ready.wa.to(CUST)) == before
    assert any("used all" in m for m in ready.wa.texts(OWNER))
