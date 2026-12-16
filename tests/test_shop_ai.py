"""The shop's own AI switch (Settings, Business.ai_on): off for new shops unless AI_SHOP_DEFAULT, shown only when the
server has AI (AI_ENABLED). Off = no assistant, no AI on photos/camera/voice/rack photos/offer text, and WhatsApp free
text is not sent to the AI. The real dependency path is used here (no override of the AI getters)."""

import pytest
from test_assistant import FakeClient, call, reply, text
from test_web import OWNER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture
from test_week4 import Chat, FakeAI, FakeSTT

import app.ai.claude as claude_mod
from app.ai.claude import ClaudeAI
from app.config import get_settings
from app.main import app
from app.models import AuditLog, Business, shop_ai
from app.web.assistant import get_agent_ai


@pytest.fixture
def server_ai(monkeypatch):
    """The server has AI (AI_ENABLED) and get_ai() returns a client on a scripted fake API."""
    monkeypatch.setattr(get_settings(), "ai_enabled", True)
    fake = FakeClient()
    monkeypatch.setattr(claude_mod, "get_ai", lambda: ClaudeAI(client=fake))
    app.dependency_overrides.pop(get_agent_ai, None)
    return fake


def _switch(db, on: bool):
    b = biz(db)
    b.ai_on = on
    db.commit()


def _save_settings(web, **extra):
    data = {"name": "Sri Lakshmi Stores", "csrf": page_csrf(web, "/app/settings"), **extra}
    return web.post("/app/settings", data=data)


def test_new_shops_start_with_ai_off(db, fake_wa, monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_shop_default", False)
    c = Chat(db, fake_wa)
    c.say("hi")
    c.tap("seg:retail")
    c.say("New Shop")
    c.say("Madurai")
    assert c.business.ai_on is False
    monkeypatch.setattr(get_settings(), "ai_shop_default", True)
    db.add(Business(owner_wa_id="919800000099"))
    db.commit()
    assert db.query(Business).filter_by(owner_wa_id="919800000099").one().ai_on is True


def test_shop_ai_needs_both_switches(db, web, monkeypatch):
    b = biz(db)
    b.ai_on = True
    assert not shop_ai(b)  # server has no AI
    monkeypatch.setattr(get_settings(), "ai_enabled", True)
    assert shop_ai(b)
    b.ai_on = False
    assert not shop_ai(b) and not shop_ai(None)


def test_switch_off_hides_everything(web, fake_wa, db, server_ai):
    _switch(db, False)
    login(web, fake_wa, OWNER)
    assert web.get("/app/assistant", follow_redirects=False).headers["location"] == "/app/voice"
    home = web.get("/app").text
    assert 'action="/app/assistant"' not in home and 'href="/app/assistant"' not in home
    assert "read by AI" not in web.get("/app/bills/photo").text  # photo reading / camera drafts need AI
    assert 'id="snap"' not in web.get("/app/bills/new").text
    r = web.post("/app/voice", data={"text": "kya kuch maal khatam hone wala hai", "csrf": page_csrf(web)})
    assert "understand that" in r.text and server_ai.requests == []  # no fallback to the assistant


def test_owner_switches_ai_on_and_off_in_settings(web, fake_wa, db, server_ai):
    _switch(db, False)
    login(web, fake_wa, OWNER)
    page = web.get("/app/settings").text
    assert "Use AI in my shop" in page and 'name="ai_on" value="1" >' in page
    _save_settings(web, ai_on="1", ai_shown="1")
    db.expire_all()
    assert biz(db).ai_on is True
    assert db.query(AuditLog).filter_by(action="ai_on").count() == 1
    assert 'href="/app/assistant"' in web.get("/app").text
    assert "read by AI" in web.get("/app/bills/photo").text
    server_ai.script += [reply(call("top_dues")), reply(text("Nobody owes you money."))]
    r = web.post("/app/assistant", data={"text": "who owes me?", "csrf": page_csrf(web, "/app/assistant")})
    assert "Nobody owes you money." in r.text
    _save_settings(web, ai_shown="1")  # box unticked
    db.expire_all()
    assert biz(db).ai_on is False
    assert db.query(AuditLog).filter_by(action="ai_off").count() == 1


def test_no_switch_without_server_ai(web, fake_wa, db):
    _switch(db, True)
    login(web, fake_wa, OWNER)
    assert "Use AI in my shop" not in web.get("/app/settings").text
    _save_settings(web)  # the switch wasn't on the page: saving other settings leaves it as it was
    db.expire_all()
    assert biz(db).ai_on is True


def test_staff_cannot_change_the_switch(web, fake_wa, db, server_ai):
    from test_web import STAFF

    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    login(web, fake_wa, STAFF)
    assert web.get("/app/settings").status_code == 403


def test_whatsapp_free_text_skips_ai_when_off(db, fake_wa):
    ai = FakeAI()
    ai.intents.append({"intent": "chat", "action": "none", "reply": "Hello from AI"})
    c = Chat(db, fake_wa, ai=ai, stt=FakeSTT())
    c.say("hi")
    c.tap("seg:retail")
    c.say("Sri Lakshmi Stores")
    c.say("Madurai")
    b = c.business
    b.ai_on = False
    db.commit()
    c.say("kuch samajh nahi aaya bhai")
    assert ai.calls == 0
    b.ai_on = True
    db.commit()
    assert c.say("kuch samajh nahi aaya bhai") == "Hello from AI" and ai.calls == 1
