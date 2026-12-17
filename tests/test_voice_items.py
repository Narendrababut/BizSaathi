"""Voice: a spoken list of goods is a bill, never a customer's name. Item names come from the shop's item list,
quantities and units as said, rates only when said (else the item list's price). The 🎤 panel first shows what was
understood (/app/voice/understand: reads only, no AI, nothing saved)."""

import pytest
from sqlalchemy import func, select
from test_voice import _customer, _entries, _say
from test_web import OWNER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import spoken
from app.models import Bill, Contact, Item

NAMES = ["Cement bag", "Wall putty", "Sugar 1kg", "Rice", "Paint bucket 10L"]


def _lines(text, names=NAMES):
    return [(ln.name, ln.qty, ln.unit, ln.rate) for ln in spoken.parse(text, names).lines]


# ---------------- pure: words -> lines ----------------

@pytest.mark.parametrize("said,lines", [
    ("sugar 2 kg rice 5 kg", [("Sugar 1kg", "2", "", ""), ("Rice", "5", "", "")]),
    ("2 cement bag 1 paint bucket", [("Cement bag", "2", "", ""), ("Paint bucket 10L", "1", "", "")]),
    ("sugar 2 x 45 rice 1 x 60", [("Sugar 1kg", "2", "", "45"), ("Rice", "1", "", "60")]),
    ("10 cement bags 380", [("Cement bag", "10", "", "380")]),
    ("cement 10 bags at 380 each, wall putty 2", [("Cement bag", "10", "", "380"), ("Wall putty", "2", "", "")]),
    ("wall putty 3 bags 900 rupees", [("Wall putty", "3", "", "900")]),
    ("do bag cement aur ek wall putty", [("Cement bag", "2", "", ""), ("Wall putty", "1", "", "")]),
    ("2 kg sugar and 5 kg rice", [("Sugar 1kg", "2", "", ""), ("Rice", "5", "", "")]),
    ("sand 2 tons, bricks 500 pieces", [("sand", "2", "ton", ""), ("bricks", "500", "pcs", "")]),
    ("चीनी 2 किलो चावल 5 किलो", [("चीनी", "2", "kg", ""), ("चावल", "5", "kg", "")]),
    ("அரிசி 5 கிலோ", [("அரிசி", "5", "kg", "")]),
    ("సిమెంట్ 10 బస్తాలు", [("సిమెంట్", "10", "bag", "")]),
    ("2kg sugar", [("Sugar 1kg", "2", "", "")]),
])
def test_spoken_lines(said, lines):
    assert _lines(said) == lines


def test_item_matching_is_only_ever_sure():
    assert spoken.match_item(["bags", "cement"], NAMES) == "Cement bag"  # word order, plural
    assert spoken.match_item(["putty"], NAMES) == "Wall putty"  # every said word inside one name
    assert spoken.match_item(["cement"], ["Cement bag", "UltraTech Cement 50kg"]) == ""  # two fit: ask, don't guess
    assert spoken.match_item(["Ramesh"], NAMES) == ""
    assert spoken.match_item(["रमेश"], ["Ramesh"]) == "Ramesh"  # sound across scripts
    assert spoken.match_item(["चावल"], ["Wall putty"]) == ""  # too far apart


def test_known_goods_and_counted():
    sp = spoken.parse("sugar 2 kg rice 5 kg", NAMES)
    assert sp.known and sp.goods and sp.counted
    sp = spoken.parse("tiles 10 boxes", NAMES)
    assert not sp.known and sp.goods  # not in the list, no rate: the AI may write it better
    sp = spoken.parse("what is the weather like today and tomorrow", NAMES)
    assert not sp.goods and not sp.counted
    assert spoken.parse("Ramesh 500", NAMES).goods is False  # a name and an amount, not goods


# ---------------- web: the reported bug ----------------

def _items(db):
    b = biz(db)
    db.add_all([Item(business_id=b.id, name="Cement bag", unit="bag", price_paise=40000),
                Item(business_id=b.id, name="Wall putty", price_paise=90000),
                Item(business_id=b.id, name="Sugar 1kg", price_paise=4500)])
    db.commit()


def test_list_of_items_opens_a_bill_not_a_customer(web, fake_wa, db):
    """Before: 'cement 10 bags' was ₹10 udhaar for a customer called 'cement' -> 'No customer called cement'."""
    _items(db)
    login(web, fake_wa, OWNER)
    for said in ("cement 10 bags", "2 cement bags 1 wall putty", "sugar 2 kg, wall putty 1"):
        r = _say(web, said)
        assert r.status_code == 200 and "No customer called" not in r.text and "Which customer" not in r.text, said
        assert "Check every line before saving" in r.text and 'name="item0"' in r.text, said
    r = _say(web, "2 cement bags 1 wall putty")
    assert 'value="Cement bag"' in r.text and 'value="Wall putty"' in r.text
    assert 'value="400"' in r.text and 'value="900"' in r.text  # rates from the item list
    assert _entries(db) == 0 and db.scalar(select(func.count(Bill.id))) == 0
    assert db.scalar(select(func.count(Contact.id))) == 0  # no customer made from an item name


def test_customer_and_goods_in_one_sentence(web, fake_wa, db):
    _items(db)
    c = _customer(db, "Ramesh")
    login(web, fake_wa, OWNER)
    for said in ("Ramesh ko 2 cement bag", "Ramesh sugar 2 kg wall putty 1", "cement 2 bags for Ramesh",
                 "रमेश को 2 cement bag", "bill Ramesh 2 cement bags"):
        r = _say(web, said)
        assert f'name="contact_id" value="{c.id}"' in r.text, said
        assert 'value="Cement bag"' in r.text or 'value="Sugar 1kg"' in r.text, said
    assert _entries(db) == 0


def test_money_words_still_make_ledger_entries(web, fake_wa, db):
    _items(db)
    _customer(db, "Ramesh")
    login(web, fake_wa, OWNER)
    assert "Write ₹500 as udhaar (credit) for Ramesh?" in _say(web, "Ramesh 500 udhaar").text
    assert "Write ₹500 as udhaar (credit) for Ramesh?" in _say(web, "Ramesh 500").text
    assert "Write that Ramesh paid ₹200?" in _say(web, "Ramesh paid 200").text
    assert _entries(db) == 0


def test_one_item_name_opens_the_item(web, fake_wa, db):
    _items(db)
    login(web, fake_wa, OWNER)
    assert _say(web, "wall putty").headers["location"] == "/app/items?q=Wall%20putty"


def test_list_without_ai_and_unknown_goods(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = _say(web, "sand 2 tons bricks 500 pieces")  # nothing in the item list yet
    assert 'value="sand"' in r.text and 'value="bricks"' in r.text and "No customer called" not in r.text


# ---------------- web: what the panel shows first ----------------

def _understand(client, text):
    r = client.post("/app/voice/understand", data={"text": text, "csrf": page_csrf(client, "/app/voice")})
    assert r.status_code == 200
    return r.json()


def test_understand_shows_before_acting(web, fake_wa, db):
    _items(db)
    _customer(db, "Ramesh")
    login(web, fake_wa, OWNER)
    d = _understand(web, "Ramesh ko 2 cement bag 1 wall putty")
    assert d["kind"] == "bill" and d["say"] == "New bill for Ramesh" and not d["auto"]
    assert d["lines"] == ["2 × Cement bag", "1 × Wall putty"]
    d = _understand(web, "open bills")
    assert d["kind"] == "go" and d["auto"]
    d = _understand(web, "Ramesh 500 udhaar")
    assert d["kind"] == "ledger" and "₹500" in d["say"] and not d["auto"]
    d = _understand(web, "purchase from Sharma Traders cement 10 bags 380")
    assert d["kind"] == "purchase" and "Sharma Traders" in d["say"] and d["lines"] == ["10 × Cement bag @ ₹380"]
    d = _understand(web, "what is the weather like in madurai today and tomorrow")
    assert d["kind"] == "unknown" and not d["ok"]
    assert _entries(db) == 0


def test_understand_needs_csrf(web, fake_wa):
    login(web, fake_wa, OWNER)
    assert web.post("/app/voice/understand", data={"text": "open bills"}).status_code == 403


def test_panel_has_language_chips_and_big_mic(web, fake_wa):
    login(web, fake_wa, OWNER)
    home = web.get("/app").text
    assert 'class="mic-fab"' in home and 'data-voice-toggle' in home
    assert 'data-understand="/app/voice/understand"' in home
    for label in ("English", "Hinglish", "हिन्दी", "தமிழ்", "తెలుగు"):
        assert f">{label}</button>" in home
    assert 'name="text" rows="2" maxlength="500"' in home


def test_ai_on_tidies_unknown_goods_and_falls_back_to_what_was_heard(web, fake_wa, db):
    from test_bill_photo import FakeAI

    from app.main import app
    from app.web.pages import get_bill_ai

    ai = FakeAI(None)  # the AI finds no bill in it
    app.dependency_overrides[get_bill_ai] = lambda: ai
    try:
        login(web, fake_wa, OWNER)
        r = _say(web, "tiles 10 boxes, grout 2 packets")
        assert ai.contents and ai.contents[-1].source == "voice"  # asked the AI first (names not in the list)
        assert 'value="tiles"' in r.text and 'value="grout"' in r.text  # then our own reading
    finally:
        app.dependency_overrides.pop(get_bill_ai, None)


def test_mic_button_is_a_clear_icon_with_a_label(web, fake_wa):
    """The floating mic was a small emoji on green (founder: "visibility is less"): white SVG + "Speak"."""
    login(web, fake_wa, OWNER)
    home = web.get("/app").text
    fab = home[home.index('class="mic-fab"'):]
    fab = fab[:fab.index("</a>")]
    assert '<svg class="mic-svg"' in fab and ">Speak</span>" in fab and "🎤" not in fab
    css = web.get("/static/web/app.css").text
    assert ".mic-fab{" in css and "color:#fff" in css[css.index(".mic-fab{"):][:400]


# ---------------- phone test pass 2026-12-17: names, small quantities, phone numbers ----------------

def test_new_customer_said_with_ko_or_for(web, fake_wa, db):
    """Before: 'Mohan ko 5 cement bag' (Mohan not a customer yet) made a line '5 × Mohan ko'."""
    _items(db)
    login(web, fake_wa, OWNER)
    for said, who in (("Mohan ko 5 cement bag", "Mohan"), ("Mohan Kumar ke liye 2 wall putty", "Mohan Kumar"),
                      ("2 cement bags for Mohan", "Mohan")):
        d = _understand(web, said)
        assert d["kind"] == "bill" and d["say"] == f"New bill for {who}", said
        assert not any("Mohan" in ln for ln in d["lines"]), said
    r = _say(web, "Mohan ko 5 cement bag")
    assert 'name="new_name"' in r.text and 'value="Mohan"' in r.text and 'value="Cement bag"' in r.text
    assert db.scalar(select(func.count(Contact.id))) == 0  # nothing saved before Make bill


def test_first_name_of_the_only_matching_customer(web, fake_wa, db):
    _items(db)
    c = _customer(db, "Ramesh Kumar")
    login(web, fake_wa, OWNER)
    assert _understand(web, "Ramesh ko 2 cement bag")["say"] == "New bill for Ramesh Kumar"
    assert f'name="contact_id" value="{c.id}"' in _say(web, "Ramesh ko 2 cement bag").text


def test_few_pieces_of_an_unlisted_thing_are_a_bill_not_rupees(web, fake_wa, db):
    """Before: 'Suresh ko 2 shampoo' was 'Write ₹2 as udhaar for Suresh' (shampoo not in the item list)."""
    _customer(db, "Suresh")
    login(web, fake_wa, OWNER)
    for said in ("Suresh ko 2 shampoo", "Suresh 2 shampoo", "सुरेश को 2 एलईडी बल्ब"):
        d = _understand(web, said)
        assert d["kind"] == "bill" and d["say"] == "New bill for Suresh", said
    assert _understand(web, "Suresh 500")["kind"] == "ledger"
    assert _understand(web, "Suresh 50 liye")["kind"] == "ledger"
    assert _understand(web, "Suresh 500 udhaar")["kind"] == "ledger"
    assert _entries(db) == 0


def test_name_and_mobile_number_adds_a_customer(web, fake_wa, db):
    """Before: 'Mohan 9876543210' made a bill line of 9876543210 × Mohan."""
    login(web, fake_wa, OWNER)
    for said in ("Mohan 9876543210", "naya grahak Mohan 98765 43210", "new customer Mohan 9876543210"):
        d = _understand(web, said)
        assert d["kind"] == "command" and d["say"].startswith("Add customer Mohan ("), said
    r = _say(web, "naya grahak Mohan 9876543210")
    assert r.status_code == 200 and 'value="Mohan"' in r.text and "9876543210" in r.text
    assert db.scalar(select(func.count(Contact.id))) == 0


@pytest.mark.parametrize("said, path", [("gst report", "/app/gst"), ("open gst", "/app/gst"),
                                        ("wanted list", "/app/wanted"), ("my card", "/app/card"),
                                        ("stock value", "/app/stock")])
def test_more_pages_by_voice(web, fake_wa, said, path):
    login(web, fake_wa, OWNER)
    assert _say(web, said).headers["location"] == path
