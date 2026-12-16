"""The assistant box: Claude picks tools (scripted fake API client here, the real ClaudeAI tool loop). Read-only tools
answer; bills, purchases, udhaar/payments, reminders and price changes only come back as cards and change nothing
until the owner presses the card's button. Staff get no owner tools. Hidden when AI is off."""

import json
from types import SimpleNamespace

import pytest
from conftest import NOW
from sqlalchemy import func, select
from test_web import OTHER, OWNER, STAFF, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.agent import assistant
from app.agent.tools import Toolbox, tools_for
from app.ai.claude import AIError, ClaudeAI
from app.billing import plans
from app.config import get_settings
from app.engines import credit
from app.main import app
from app.models import AuditLog, Contact, Item, LedgerEntry, PurchaseBill, StaffUser, UsageCounter
from app.web.assistant import get_agent_ai

CUSTOMER = "919811111111"


def text(t):
    return SimpleNamespace(type="text", text=t)


def call(tool, n=1, **args):
    return SimpleNamespace(type="tool_use", id=f"toolu_{n}", name=tool, input=args)


def reply(*blocks):
    stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
    return SimpleNamespace(content=list(blocks), stop_reason=stop, model="claude-haiku-5-5",
                           usage=SimpleNamespace(input_tokens=2000, output_tokens=200, cache_read_input_tokens=0,
                                                 cache_creation_input_tokens=0))


class FakeClient:
    """Stands in for anthropic.Anthropic(): answers from a script, keeps every request."""

    def __init__(self, *script):
        self.script, self.requests = list(script), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(json.loads(json.dumps(kw, default=lambda o: o.__dict__)))
        if not self.script:
            raise AssertionError("unexpected API call")
        return self.script.pop(0)

    def tool_results(self, i=1):
        return [b for b in self.requests[i]["messages"][-1]["content"] if b["type"] == "tool_result"]


@pytest.fixture
def ai_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "ai_enabled", True)

    def use(*script):
        fake = FakeClient(*script)
        app.dependency_overrides[get_agent_ai] = lambda: ClaudeAI(client=fake)
        return fake

    return use


def _customer(db, name="Ravi", owes=150000, wa=CUSTOMER, business=None):
    b = business or biz(db)
    c = Contact(business_id=b.id, name=name, wa_id=wa, opted_in_at=NOW if wa else None,
                opt_in_source="owner_attested" if wa else None)
    db.add(c)
    db.flush()
    if owes:
        credit.add_entry(db, b, c, "credit", owes, "cement", at=NOW)
    db.commit()
    return c


def _ask(web, words, history=""):
    return web.post("/app/assistant", data={"text": words, "history": history,
                                            "csrf": page_csrf(web, "/app/assistant")})


# ---------------- hidden when AI is off ----------------

def test_hidden_when_ai_off(web, fake_wa):
    login(web, fake_wa, OWNER)
    assert web.get("/app/assistant", follow_redirects=False).headers["location"] == "/app/voice"
    home = web.get("/app").text
    assert 'action="/app/assistant"' not in home and 'href="/app/assistant"' not in home


def test_box_on_home_when_ai_on(web, fake_wa, ai_on):
    ai_on()
    login(web, fake_wa, OWNER)
    home = web.get("/app").text
    assert 'action="/app/assistant"' in home and 'href="/app/assistant"' in home
    assert "Ask BizSaathi" in web.get("/app/assistant").text


# ---------------- read-only tools answer directly ----------------

def test_how_much_does_ravi_owe(web, fake_wa, db, ai_on):
    _customer(db)
    fake = ai_on(reply(call("customer_balance", name="ravi")),
                 reply(text("Ravi owes you ₹1,500, pending for 0 days.")))
    login(web, fake_wa, OWNER)
    before = db.scalar(select(func.count(LedgerEntry.id)))
    r = _ask(web, "How much does Ravi owe?")
    assert r.status_code == 200 and "Ravi owes you ₹1,500" in r.text
    out = json.loads(fake.tool_results()[0]["content"])
    assert out["owes"] == "₹1,500" and out["whatsapp_reminders_possible"] is True
    first = fake.requests[0]
    assert first["model"] == "claude-haiku-5-5" and "fallbacks" not in first  # Haiku: cheap, no fallbacks param
    assert first["output_config"] == {"effort": "low"}
    assert "How much does Ravi owe?" in first["messages"][-1]["content"]
    names = {t["name"] for t in first["tools"]}
    assert {"draft_purchase_bill", "draft_price_change", "sales_summary"} <= names
    assert all(t["strict"] and t["input_schema"]["additionalProperties"] is False for t in first["tools"])
    db.expire_all()
    b = biz(db)
    assert plans.usage(db, b, "ai", NOW)[0] == 1  # one plan unit per question
    cost = db.scalar(select(UsageCounter.count).where(UsageCounter.business_id == b.id, UsageCounter.kind == "ai_cost"))
    assert cost and cost > 0  # both API calls metered
    assert db.scalar(select(func.count(LedgerEntry.id))) == before  # nothing changed
    assert db.scalar(select(AuditLog).where(AuditLog.action == "assistant")).detail.endswith("customer_balance")


def test_follow_up_carries_earlier_turns(web, fake_wa, db, ai_on):
    fake = ai_on(reply(text("Sure.")))
    login(web, fake_wa, OWNER)
    hist = json.dumps([{"q": "How much does Ravi owe?", "a": "Ravi owes ₹1,500."}])
    r = _ask(web, "and remind him", hist)
    msgs = fake.requests[0]["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user"]
    assert msgs[1]["content"] == "Ravi owes ₹1,500." and "Ravi owes ₹1,500." in r.text
    assert "and remind him" in r.text


def test_tools_stay_in_their_own_shop(db, web):
    _customer(db, "Secret Customer", business=biz(db, OTHER), wa=None)
    box = Toolbox(db, biz(db), NOW)
    with pytest.raises(Exception, match="No customer"):
        box.run("customer_balance", {"name": "Secret Customer"})
    assert json.loads(box.run("top_dues", {}))["customers_owing"] == 0


def test_find_items_stock_price_place(db, web):
    from app.models import ShopPlace

    b = biz(db)
    rack = ShopPlace(business_id=b.id, name="Rack 3", note="left wall")
    db.add(rack)
    db.flush()
    db.add(Item(business_id=b.id, name="Drill bit 6mm", price_paise=4500, opening_stock="12", place_id=rack.id,
                cost_paise=3000))
    db.commit()
    out = json.loads(Toolbox(db, b, NOW).run("find_items", {"query": "6mm drill"}))
    it = out["items"][0]
    assert it["selling_price"] == "₹45" and it["in_stock"] == "12" and it["kept_at"] == "Rack 3 (left wall)"
    assert "purchase_cost" in it
    staff = json.loads(Toolbox(db, b, NOW, is_owner=False).run("find_items", {"query": "drill"}))
    assert "purchase_cost" not in staff["items"][0]  # staff never see costs


# ---------------- changes only come back as cards ----------------

def test_purchase_from_godrej_is_a_card_then_the_filled_form(web, fake_wa, db, ai_on):
    lines = [{"item": "R32 cylinder", "qty": "3", "rate": "", "line_total": "41,536"}]
    ai_on(reply(call("draft_purchase_bill", supplier="Godrej", lines=lines, bill_total="41,536")),
          reply(text("I prepared the purchase from Godrej. Please check and save it.")))
    login(web, fake_wa, OWNER)
    r = _ask(web, "Bought 3 R32 cylinders from Godrej at 41,536")
    assert "Purchase from Godrej" in r.text and "₹41,536" in r.text
    assert "3 × ₹13,845.33" in r.text  # price of one worked out in our code
    assert db.scalar(select(func.count(PurchaseBill.id))) == 0  # nothing saved
    payload = r.text.split('name="payload" value="')[1].split('"')[0]
    import html

    form = web.post("/app/assistant/open", data={"kind": "purchase", "payload": html.unescape(payload),
                                                 "csrf": page_csrf(web, "/app/assistant")})
    assert form.status_code == 200
    assert "Godrej" in form.text and "R32 cylinder" in form.text and "13845.33" in form.text
    assert "Filled in by the assistant" in form.text
    assert db.scalar(select(func.count(PurchaseBill.id))) == 0  # still nothing saved: the owner saves the form


def test_sales_bill_card_opens_prefilled_bill(web, fake_wa, db, ai_on):
    c = _customer(db, "Ramesh", owes=0)
    db.add(Item(business_id=biz(db).id, name="Cement bag", price_paise=40000))
    db.commit()
    lines = [{"item": "Cement bag", "qty": "2", "rate": "", "line_total": ""}]
    ai_on(reply(call("draft_sales_bill", customer="ramesh", lines=lines, paid=False)), reply(text("Check the bill.")))
    login(web, fake_wa, OWNER)
    r = _ask(web, "bill Ramesh 2 cement bags")
    assert "Bill for Ramesh" in r.text and "rate from item list" in r.text
    import html

    payload = html.unescape(r.text.split('name="payload" value="')[1].split('"')[0])
    assert json.loads(payload)["contact_id"] == c.id
    form = web.post("/app/assistant/open", data={"kind": "sale", "payload": payload,
                                                 "csrf": page_csrf(web, "/app/assistant")})
    assert form.status_code == 200 and "Cement bag" in form.text and 'value="400"' in form.text


def test_udhaar_card_saves_only_on_yes(web, fake_wa, db, ai_on):
    c = _customer(db, owes=0)
    ai_on(reply(call("draft_ledger_entry", kind="credit", customer="Ravi", amount="2k", note="paint")),
          reply(text("Prepared ₹2,000 udhaar for Ravi. Please confirm.")))
    login(web, fake_wa, OWNER)
    r = _ask(web, "ravi 2k udhaar paint")
    assert "Write ₹2,000 as udhaar (credit) for Ravi?" in r.text
    assert credit.balance(db, c) == 0
    assert f'action="/app/customers/{c.id}/entry"' in r.text and 'name="amount" value="2000"' in r.text
    web.post(f"/app/customers/{c.id}/entry", data={"kind": "credit", "amount": "2000", "note": "paint",
                                                    "csrf": page_csrf(web, "/app/assistant")})
    db.expire_all()
    assert credit.balance(db, c) == 200000


def test_unknown_customer_entry_goes_to_pick_list(web, fake_wa, db, ai_on):
    ai_on(reply(call("draft_ledger_entry", kind="payment", customer="Mohan", amount="500", note="")),
          reply(text("Choose the customer.")))
    login(web, fake_wa, OWNER)
    r = _ask(web, "mohan paid 500")
    assert "Choose the customer" in r.text
    import html

    payload = html.unescape(r.text.split('name="payload" value="')[1].split('"')[0])
    page = web.post("/app/assistant/open", data={"kind": "pick", "payload": payload,
                                                 "csrf": page_csrf(web, "/app/assistant")})
    assert "Mohan" in page.text and "/app/customers/new?name=Mohan" in page.text


def test_reminder_sent_only_after_confirm(web, fake_wa, db, ai_on):
    c = _customer(db)
    ai_on(reply(call("draft_payment_reminder", customer="Ravi")), reply(text("Ready to send. Please confirm.")))
    login(web, fake_wa, OWNER)
    r = _ask(web, "remind ravi to pay")
    assert "Send Ravi a WhatsApp payment reminder for ₹1,500?" in r.text
    assert fake_wa.to(CUSTOMER) == []  # nothing sent yet
    web.post(f"/app/customers/{c.id}/remind", data={"csrf": page_csrf(web, "/app/assistant")})
    assert fake_wa.to(CUSTOMER)[-1]["template"]["name"] == "payment_reminder"


def test_price_change_card(web, fake_wa, db, ai_on):
    b = biz(db)
    it = Item(business_id=b.id, name="Wall putty", price_paise=90000)
    db.add(it)
    db.commit()
    ai_on(reply(call("draft_price_change", item="wall putty", new_price="950")), reply(text("Please confirm.")))
    login(web, fake_wa, OWNER)
    r = _ask(web, "make wall putty 950")
    assert "Change the selling price of Wall putty from ₹900 to ₹950?" in r.text
    db.expire_all()
    assert db.get(Item, it.id).price_paise == 90000
    r = web.post("/app/assistant/price", data={"item_id": it.id, "price": "950",
                                               "csrf": page_csrf(web, "/app/assistant")})
    db.expire_all()
    assert db.get(Item, it.id).price_paise == 95000 and "Selling price of Wall putty is now ₹950" in r.text


def test_bad_amount_goes_back_to_the_ai(web, fake_wa, db, ai_on):
    _customer(db)
    fake = ai_on(reply(call("draft_ledger_entry", kind="credit", customer="Ravi", amount="some", note="")),
                 reply(text("How much udhaar should I write for Ravi?")))
    login(web, fake_wa, OWNER)
    r = _ask(web, "ravi udhaar")
    res = fake.tool_results()[0]
    assert res["is_error"] and "Could not read the amount" in res["content"]
    assert "How much udhaar" in r.text and "/entry" not in r.text.split("How much udhaar")[1]


# ---------------- staff, limits, failures, voice ----------------

def test_staff_get_no_owner_tools(web, fake_wa, db, ai_on):
    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    assert db.scalar(select(StaffUser).where(StaffUser.wa_id == STAFF))
    fake = ai_on(reply(text("Hello.")))
    login(web, fake_wa, STAFF)
    _ask(web, "sales today?")
    names = {t["name"] for t in fake.requests[0]["tools"]}
    assert not names & {"draft_purchase_bill", "draft_price_change", "sales_summary", "supplier_balance",
                        "low_stock"}
    assert "staff member" in fake.requests[0]["messages"][-1]["content"]
    with pytest.raises(Exception, match="Only the shop owner"):
        Toolbox(db, biz(db), NOW, is_owner=False).run("sales_summary", {})
    r = web.post("/app/assistant/price", data={"item_id": 1, "price": "1", "csrf": page_csrf(web, "/app")})
    assert r.status_code == 403


def test_plan_limit_stops_before_any_call(web, fake_wa, db, ai_on, monkeypatch):
    fake = ai_on()
    monkeypatch.setattr(plans, "consume", lambda *a, **k: (False, None))
    login(web, fake_wa, OWNER)
    r = _ask(web, "how much does ravi owe")
    assert "AI allowance is used up" in r.text and fake.requests == []


def test_ai_failure_is_polite(web, fake_wa, db, ai_on):
    ai_on(SimpleNamespace(content=[], stop_reason="refusal", model="claude-haiku-5-5",
                          usage=SimpleNamespace(input_tokens=10, output_tokens=0)))
    login(web, fake_wa, OWNER)
    r = _ask(web, "hello")
    assert "answer just now" in r.text
    assert plans.usage(db, biz(db), "ai", NOW)[0] == 1


def test_voice_falls_back_to_the_assistant(web, fake_wa, db, ai_on):
    fake = ai_on(reply(call("low_stock")), reply(text("Nothing is running low.")))
    login(web, fake_wa, OWNER)
    r = web.post("/app/voice", data={"text": "kya kuch maal khatam hone wala hai", "csrf": page_csrf(web)})
    assert "Nothing is running low." in r.text and len(fake.requests) == 2
    fake = ai_on()  # our own parser understood: no AI call
    r = web.post("/app/voice", data={"text": "customers", "csrf": page_csrf(web)}, follow_redirects=False)
    assert r.status_code == 303 and fake.requests == []


def test_voice_without_ai_unchanged(web, fake_wa):
    login(web, fake_wa, OWNER)
    r = web.post("/app/voice", data={"text": "kya kuch maal khatam hone wala hai", "csrf": page_csrf(web)})
    assert "understand that" in r.text


def test_ask_engine_directly(db, web):
    """ask() is channel-free (for later WhatsApp / scheduled use)."""
    _customer(db)
    fake = FakeClient(reply(call("top_dues")), reply(text("Ravi owes ₹1,500.")))
    ans = assistant.ask(db, biz(db), ClaudeAI(client=fake), "who owes me?", NOW)
    assert ans.text == "Ravi owes ₹1,500." and ans.tools_used == ["top_dues"] and ans.proposals == []
    assert json.loads(fake.tool_results()[0]["content"])["top"][0]["name"] == "Ravi"
    with pytest.raises(AIError):
        assistant.ask(db, biz(db), ClaudeAI(client=FakeClient(*[reply(call("top_dues", n=i)) for i in range(6)])),
                      "loop", NOW)
    assert len(tools_for(False)) < len(tools_for(True))
