"""Week 4: languages, voice notes, AI fallback with confirmation, support agent."""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from conftest import NOW
from sqlalchemy import select

from app.ai.claude import AIError, ClaudeAI
from app.bot import commands as C
from app.bot.router import handle_inbound, record_inbound
from app.bot.tick import run_tick
from app.engines import credit
from app.i18n import detect_script, normalize_digits
from app.models import Business, Contact, MessageLog, SupportInteraction, SupportTicket

OWNER, CUST = "919000000001", "919876543210"


class FakeAI:
    def __init__(self):
        self.intents: list[dict] = []
        self.support_script: list = []  # ("tool", name, args) then ("answer", text)
        self.calls = 0

    def interpret(self, text, lang, customers, meter=None):
        self.calls += 1
        if meter:
            meter(250)  # 2.5 paise
        if not self.intents:
            raise AIError("no scripted intent")
        return self.intents.pop(0)

    def support(self, system, messages, tools, run_tool, meter=None):
        if meter:
            meter(1000)
        assert "<help_library>" in system and "UPI" in system
        used = []
        for step in self.support_script:
            if step[0] == "tool":
                used.append(step[1])
                self.last_tool_result = json.loads(run_tool(step[1], step[2]))
            elif step[0] == "error":
                raise AIError("boom")
            else:
                return step[1], used
        raise AIError("no answer")


class FakeSTT:
    def __init__(self, text="Ramesh 500", lang="en"):
        self.text, self.lang = text, lang

    def transcribe(self, audio, mime):
        assert audio and "audio" in mime
        return self.text, self.lang


def intent(**kw):
    base = {"intent": "command", "action": "none", "customer_name": None, "amount": None, "note": None,
            "phone": None, "when": None, "vpa": None, "task": None, "language": None, "items": [],
            "paid": False, "reply": None}
    base.update(kw)
    return base


class Chat:
    def __init__(self, db, wa, ai=None, stt=None):
        self.db, self.wa, self.ai, self.stt, self.n, self.now = db, wa, ai, stt, 0, NOW

    def _send(self, msg):
        self.n += 1
        msg["id"] = f"in{self.n}"
        assert record_inbound(self.db, msg)
        handle_inbound(self.db, self.wa, msg, self.now, ai=self.ai, stt=self.stt)

    def say(self, text, frm=OWNER):
        self._send({"from": frm, "type": "text", "text": {"body": text}})
        return self.wa.last_text(frm)

    def voice(self, frm=OWNER):
        self._send({"from": frm, "type": "audio", "audio": {"id": "media123", "voice": True}})
        return self.wa.last_text(frm)

    def tap(self, reply_id, frm=OWNER):
        self._send({"from": frm, "type": "interactive",
                    "interactive": {"type": "button_reply", "button_reply": {"id": reply_id, "title": "x"}}})
        return self.wa.last_text(frm)

    @property
    def business(self):
        return self.db.scalar(select(Business).where(Business.owner_wa_id == OWNER))


@pytest.fixture
def ai():
    return FakeAI()


@pytest.fixture
def shop(db, fake_wa, ai):
    c = Chat(db, fake_wa, ai=ai, stt=FakeSTT())
    c.say("hi")
    c.tap("seg:retail")
    c.say("Sri Lakshmi Stores")
    c.say("Madurai")
    return c


# ---------------- languages ----------------

def test_script_detection_and_digits():
    assert detect_script("रमेश 500") == "hi"
    assert detect_script("ரமேஷ் 500") == "ta"
    assert detect_script("రమేష్ 500") == "te"
    assert detect_script("Ramesh 500") is None
    assert normalize_digits("५०० ௫௦ ౫౦") == "500 50 50"


@pytest.mark.parametrize("text,expected", [
    ("रमेश 500", C.Ledger("रमेश", "credit", 50000, "")),
    ("रमेश ने ५०० जमा किए", C.Ledger("रमेश", "payment", 50000, "")),
    ("रमेश को 500 दिए", C.Ledger("रमेश", "credit", 50000, "")),
    ("रमेश ने 500 दिए", C.Ledger("रमेश", "payment", 50000, "")),
    ("ரமேஷ் வரவு 200", C.Ledger("ரமேஷ்", "payment", 20000, "")),
    ("రమేష్ అప్పు 300", C.Ledger("రమేష్", "credit", 30000, "")),
    ("बकाया", C.Dues()),
    ("language tamil", C.SetLanguage("ta")),
    ("भाषा हिंदी", C.SetLanguage("hi")),
])
def test_parse_indian_languages(text, expected):
    assert C.parse(text, NOW) == expected


def test_onboarding_in_hindi(db, fake_wa):
    c = Chat(db, fake_wa)
    c.say("नमस्ते")
    assert "आपका बिज़नेस" in fake_wa.to(OWNER)[-1]["interactive"]["body"]["text"]
    assert "नाम" in c.tap("seg:retail")
    c.say("श्री लक्ष्मी स्टोर्स")
    assert "तैयार" in c.say("मदुरै")
    assert c.business.language == "hi"


def test_owner_replies_follow_language(shop):
    assert "उधार" in shop.say("रमेश 500")
    assert shop.business.language == "hi"
    assert "English" in shop.say("language english")
    assert "on credit" in shop.say("Suresh 100")
    assert "தமிழில்" in shop.say("language tamil")
    assert "கடன்" in shop.say("Ganesh 100")


def test_customer_reminder_in_their_language(shop):
    shop.say("Ramesh 500")
    shop.say("add Ramesh 9876543210")
    shop.say("upi shop@okaxis")
    shop.say("नमस्ते", frm=CUST)  # customer writes in Hindi -> their language becomes Hindi
    shop.say("remind Ramesh")
    tpl = shop.wa.to(CUST)[-1]["template"]
    assert tpl["name"] == "payment_reminder" and tpl["language"]["code"] == "hi"
    log = shop.db.scalars(select(MessageLog).where(MessageLog.kind == "template")).all()[-1]
    assert "बकाया ₹500" in log.body


# ---------------- voice notes ----------------

def test_voice_note_confirms_before_recording(shop):
    shop.voice()
    heard = [m for m in shop.wa.to(OWNER) if m["type"] == "text"][-1]["text"]["body"]
    assert "I heard: _Ramesh 500_" in heard
    assert "Shall I do this?" in shop.wa.last_text(OWNER) and "₹500 on credit" in shop.wa.last_text(OWNER)
    assert shop.db.scalar(select(Contact)) is None  # nothing recorded yet
    assert "₹500 on credit" in shop.tap("ok:cmd")
    assert credit.balance(shop.db, shop.db.scalar(select(Contact))) == 50000
    assert "expired" in shop.tap("ok:cmd")  # can't be applied twice


def test_voice_note_cancel(shop):
    shop.voice()
    assert "cancelled" in shop.tap("no:cmd")
    assert shop.db.scalar(select(Contact)) is None


def test_voice_read_only_command_runs_directly(shop):
    shop.stt.text = "dues"
    assert "Nobody owes" in shop.voice()


def test_voice_without_stt_configured(shop):
    shop.stt = None
    assert "couldn't understand that voice note" in shop.voice()


# ---------------- AI fallback ----------------

def test_ai_command_is_confirmed_and_validated(shop, ai):
    shop.say("Ramesh 100")
    ai.intents = [intent(action="credit", customer_name="Ramesh", amount="250", note="atta")]
    r = shop.say("aaj ramesh bhai ne dhai sau ka atta liya")
    assert "Shall I do this?" in r and "Ramesh: ₹250 on credit (atta)" in r
    assert "Balance due: *₹350*" in shop.tap("ok:cmd")


def test_ai_bad_amount_is_rejected(shop, ai):
    ai.intents = [intent(action="credit", customer_name="Ramesh", amount="lots")]
    assert "didn't get that" in shop.say("ramesh ne bahut saara saamaan liya")


def test_ai_chat_and_errors(shop, ai):
    ai.intents = [intent(intent="chat", reply="You're welcome! Send *help* any time.")]
    assert "welcome" in shop.say("thank you so much")
    assert "didn't get that" in shop.say("something odd")  # AIError -> polite fallback


def test_typed_commands_never_call_ai(shop, ai):
    shop.say("Ramesh 500")
    shop.say("dues")
    shop.say("Ramesh")
    assert ai.calls == 0


# ---------------- support agent ----------------

def test_support_answers_with_tools_and_rating(shop, ai):
    shop.say("Ramesh 500")
    ai.intents = [intent(intent="support")]
    ai.support_script = [("tool", "get_customer_status", {"name": "Ramesh"}),
                         ("answer", "Ramesh's number isn't saved. Send *add Ramesh 98XXXXXXXX*.")]
    r = shop.say("why didn't my reminder go to ramesh?")
    assert "number isn't saved" in r and "Did this help?" in r
    assert ai.last_tool_result["found"] and ai.last_tool_result["number_saved"] is False
    it = shop.db.scalar(select(SupportInteraction))
    assert it.tools_used == ["get_customer_status"]
    assert "Thanks" in shop.tap(f"rate:{it.id}:up")
    assert shop.db.get(SupportInteraction, it.id).rating == "up"


def test_support_refund_goes_to_founder(shop, ai, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "founder_wa_id", "919999999999")
    ai.intents = [intent(intent="support")]
    ai.support_script = [("tool", "open_ticket", {"category": "refund", "summary": "Wants refund",
                                                  "details": "Charged twice"}),
                         ("answer", "I've asked the team; they'll message you.")]
    shop.say("I was charged twice, I want my money back")
    t = shop.db.scalar(select(SupportTicket))
    assert t.category == "refund" and t.needs_founder
    founder_msg = shop.wa.to("919999999999")[-1]
    assert founder_msg["template"]["name"] == "owner_alert"  # founder outside 24 h window


def test_support_low_rating_and_ai_failure(shop, ai):
    ai.intents = [intent(intent="support"), intent(intent="support")]
    ai.support_script = [("answer", "Some answer.")]
    shop.say("how does this work?")
    it = shop.db.scalar(select(SupportInteraction))
    assert "passed this to our team" in shop.tap(f"rate:{it.id}:down")
    assert shop.db.scalar(select(SupportTicket).where(SupportTicket.category == "low_rating"))
    ai.support_script = [("error",)]
    assert "can't answer that right now" in shop.say("another question?")


def test_support_tools_are_scoped_to_business(shop, ai):
    other = "919000000002"
    shop.say("hi", frm=other)
    shop.tap("seg:retail", frm=other)
    shop.say("Other Shop", frm=other)
    shop.say("Pune", frm=other)
    shop.say("Secret Customer 900", frm=other)
    ai.intents = [intent(intent="support")]
    ai.support_script = [("tool", "get_customer_status", {"name": "Secret Customer"}), ("answer", "ok")]
    shop.say("tell me about secret customer?")
    assert ai.last_tool_result == {"found": False}


def test_support_can_switch_language(shop, ai):
    ai.intents = [intent(intent="support")]
    ai.support_script = [("tool", "set_language", {"language": "te"}), ("answer", "సరే!")]
    r = shop.say("can you talk to me in telugu?")
    assert shop.business.language == "te" and "ఇది సహాయపడిందా?" in r


# ---------------- proactive help ----------------

def test_failed_delivery_alerts_owner_once(shop):
    shop.say("Ramesh 500")
    shop.say("add Ramesh 9876543210")
    shop.say("upi shop@okaxis")
    shop.say("remind Ramesh")
    msg = shop.db.scalars(select(MessageLog).where(MessageLog.peer_wa_id == CUST)).all()[-1]
    msg.status = "failed"
    shop.db.commit()
    assert run_tick(shop.db, shop.wa, NOW + timedelta(minutes=5)).delivery_alerts == 1
    assert "could not be delivered" in shop.wa.last_text(OWNER)
    assert run_tick(shop.db, shop.wa, NOW + timedelta(minutes=10)).delivery_alerts == 0


# ---------------- Claude wrapper ----------------

class StubMessages:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def create(self, **kw):
        self.calls.append(kw)
        return self.responses.pop(0)


def _client(responses):
    msgs = StubMessages(responses)
    return SimpleNamespace(beta=SimpleNamespace(messages=msgs)), msgs


def test_claude_support_loop_and_request_shape():
    tool_use = SimpleNamespace(type="tool_use", id="tu1", name="get_account_status", input={})
    r1 = SimpleNamespace(stop_reason="tool_use", content=[tool_use])
    r2 = SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="All good.")])
    client, msgs = _client([r1, r2])
    text, used = ClaudeAI(model="claude-opus-5-5", client=client).support(
        "sys", [{"role": "user", "content": "q"}], [], lambda n, a: '{"ok": true}')
    assert (text, used) == ("All good.", ["get_account_status"])
    first = msgs.calls[0]
    assert first["model"] == "claude-opus-5-5" and first["fallbacks"] == "default"
    assert first["betas"] == ["server-side-fallback-2026-07-01"]
    assert first["system"][0]["cache_control"] == {"type": "ephemeral"}
    second = msgs.calls[1]["messages"]
    assert second[-1]["content"][0] == {"type": "tool_result", "tool_use_id": "tu1", "content": '{"ok": true}',
                                        "is_error": False}


def test_claude_refusal_and_interpret():
    refusal = SimpleNamespace(stop_reason="refusal", content=[])
    client, _ = _client([refusal])
    with pytest.raises(AIError):
        ClaudeAI(model="m", client=client).interpret("x", "en", [])
    ok = SimpleNamespace(stop_reason="end_turn",
                         content=[SimpleNamespace(type="text", text=json.dumps(intent(intent="chat")))])
    client, msgs = _client([ok])
    assert ClaudeAI(model="m", client=client).interpret("hi", "en", ["Ramesh"])["intent"] == "chat"
    assert msgs.calls[0]["output_config"]["format"]["type"] == "json_schema"


def test_interpret_on_haiku_without_fallbacks_and_metered():
    usage = SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=2000,
                            cache_creation_input_tokens=0)
    thinking = SimpleNamespace(type="thinking", thinking="")
    ok = SimpleNamespace(stop_reason="end_turn", model="claude-haiku-5-5", usage=usage,
                         content=[thinking, SimpleNamespace(type="text", text=json.dumps(intent(intent="chat")))])
    client, msgs = _client([ok])
    costs = []
    ai = ClaudeAI(client=client, model="claude-opus-5-5", interpret_model="claude-haiku-5-5")
    assert ai.interpret("hi", "en", [], meter=costs.append)["intent"] == "chat"
    call = msgs.calls[0]
    assert call["model"] == "claude-haiku-5-5" and "fallbacks" not in call and "betas" not in call
    # (1000*0.10 + 2000*0.01 + 200*0.50) / 1e6 USD = $0.00022 -> x86 INR -> 1.892 paise -> 189 centipaise
    assert costs == [189]


def test_cost_of_opus_call():
    from app.ai.claude import cost_centipaise
    usage = SimpleNamespace(input_tokens=1500, output_tokens=200)
    # (1500*4 + 200*20)/1e6 = $0.01 -> ₹0.86 = 86 paise
    assert cost_centipaise("claude-opus-5-5", usage, 86.0) == 8600
    assert cost_centipaise("unknown-model", usage, 86.0) == 8600  # priced as Opus
