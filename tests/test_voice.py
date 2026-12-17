"""Voice control in the web app: words -> page / search / confirm screen. Nothing is saved without a Yes."""

import pytest
from conftest import NOW
from sqlalchemy import func, select
from test_web import OTHER, OWNER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.bot import commands as C
from app.engines.voice import understand
from app.models import Contact, Item, LedgerEntry
from app.translit import skeleton, sounds_like
from app.web.strings import W

# ---------------- pure: words -> intent ----------------


@pytest.mark.parametrize("said,path", [
    ("open bills", "/app/bills"), ("Open bills.", "/app/bills"), ("बिल दिखाओ", "/app/bills"),
    ("பில்கள் திற", "/app/bills"), ("బిల్లులు తెరువు", "/app/bills"), ("please open my purchases page", "/app/purchases"),
    ("new bill", "/app/bills/new"), ("नया बिल", "/app/bills/new"), ("stock", "/app/items"), ("dues", "/app/customers"),
    ("show suppliers", "/app/suppliers"), ("सेटिंग खोलो", "/app/settings"), ("home", "/app"),
    ("trial balance", "/app/books/trial"),
])
def test_pages(said, path):
    i = understand(said, NOW)
    assert (i.kind, i.path) == ("page", path)


@pytest.mark.parametrize("said,query,target", [
    ("search Ramesh", "Ramesh", ""), ("find item sugar", "sugar", "item"), ("चीनी खोजो", "चीनी", ""),
    ("சர்க்கரை தேடு", "சர்க்கரை", ""), ("చక్కెర వెతుకు", "చక్కెర", ""), ("search customer Meena", "Meena", "customer"),
])
def test_search(said, query, target):
    i = understand(said, NOW)
    assert (i.kind, i.query, i.target) == ("search", query, target)


@pytest.mark.parametrize("said,name,kind,paise", [
    ("Ramesh 500 udhaar", "Ramesh", "credit", 50000), ("रमेश को 500 उधार", "रमेश", "credit", 50000),
    ("रमेश ने 200 दिए", "रमेश", "payment", 20000), ("ரமேஷ் 500 கடன்", "ரமேஷ்", "credit", 50000),
    ("రమేష్ 200 ఇచ్చారు", "రమేష్", "payment", 20000), ("Ramesh paid 1250.50.", "Ramesh", "payment", 125050),
])
def test_ledger_words(said, name, kind, paise):
    cmd = understand(said, NOW).cmd
    assert isinstance(cmd, C.Ledger) and (cmd.name, cmd.kind, cmd.amount) == (name, kind, paise)


@pytest.mark.parametrize("said,name", [
    ("Ramesh ka hisab", "Ramesh"), ("रमेश का हिसाब", "रमेश"), ("ரமேஷ் கணக்கு", "ரமேஷ்"), ("రమేష్ లెక్క", "రమేష్"),
])
def test_statement_words(said, name):
    cmd = understand(said, NOW).cmd
    assert isinstance(cmd, C.Statement) and cmd.name == name


def test_spoken_multiply():
    cmd = understand("bill Ramesh: sugar 2 into 45, rice 1 x 60", NOW).cmd
    assert isinstance(cmd, C.Bill) and [(i.name, i.qty, i.price) for i in cmd.items] == [("sugar", "2", 4500),
                                                                                         ("rice", "1", 6000)]


def test_names_across_scripts():
    assert skeleton("Ramesh") == skeleton("रमेश") == skeleton("ரமேஷ்") == skeleton("రమేష్")
    assert skeleton("Chandran") == skeleton("சந்திரன்")
    assert skeleton("Lakshmi") == skeleton("लक्ष्मी")
    assert sounds_like("रमेश", ["Ramesh Kumar", "Rakesh", "Suresh"]) == ["Ramesh Kumar"]
    assert sounds_like("x", ["Ramesh"]) == []


def test_voice_text_in_four_languages():
    for key, entry in W.items():
        if key.startswith("voice_"):
            assert set(entry) == {"en", "hi", "ta", "te"}, key
    assert len({len(W["voice_ex"][lang].split("|")) for lang in ("en", "hi", "ta", "te")}) == 1


# ---------------- web ----------------

def _say(client, text):
    return client.post("/app/voice", data={"text": text, "csrf": page_csrf(client, "/app/voice")},
                       follow_redirects=False)


def _customer(db, name, business=None):
    b = business or biz(db)
    c = Contact(business_id=b.id, name=name)
    db.add(c)
    db.commit()
    return c


def _entries(db):
    db.expire_all()
    return db.scalar(select(func.count(LedgerEntry.id)))


def test_mic_on_every_page_and_mic_allowed(web, fake_wa):
    login(web, fake_wa, OWNER)
    home = web.get("/app")
    assert 'data-voice-start' in home.text and 'id="voice"' in home.text and 'data-lang="en-IN"' in home.text
    assert "microphone=(self)" in home.headers["Permissions-Policy"]
    page = web.get("/app/voice").text
    assert "Ramesh 500 udhaar" in page and "through Google" in page


def test_voice_needs_login_and_csrf(web, fake_wa, db):
    assert web.post("/app/voice", data={"text": "open bills"}, follow_redirects=False).status_code == 303
    login(web, fake_wa, OWNER)
    assert web.post("/app/voice", data={"text": "open bills"}).status_code == 403


def test_voice_opens_pages(web, fake_wa):
    login(web, fake_wa, OWNER)
    assert _say(web, "open bills").headers["location"] == "/app/bills"
    assert _say(web, "பில்கள் திற").headers["location"] == "/app/bills"
    assert _say(web, "dues").headers["location"] == "/app/customers"
    assert _say(web, "summary").headers["location"] == "/app"


def test_voice_credit_needs_yes(web, fake_wa, db):
    c = _customer(db, "Ramesh")
    login(web, fake_wa, OWNER)
    before = _entries(db)
    r = _say(web, "Ramesh 500 udhaar")
    assert r.status_code == 200 and "Write ₹500 as udhaar (credit) for Ramesh?" in r.text
    assert f'action="/app/customers/{c.id}/entry"' in r.text and 'value="500"' in r.text
    assert _entries(db) == before  # nothing saved yet
    # the Yes button posts the normal entry form
    r = web.post(f"/app/customers/{c.id}/entry", data={"kind": "credit", "amount": "500", "csrf": page_csrf(web)})
    assert "New balance: ₹500" in r.text and _entries(db) == before + 1


def test_voice_hindi_name_finds_latin_customer(web, fake_wa, db):
    """Hindi speech gives 'रमेश': offered as a choice, never saved by guess."""
    c = _customer(db, "Ramesh Kumar")
    _customer(db, "Suresh")
    login(web, fake_wa, OWNER)
    r = _say(web, "रमेश ने 200 दिए")
    assert r.status_code == 200 and "Which customer did you mean?" in r.text
    assert "Ramesh Kumar" in r.text and "Suresh" not in r.text
    assert _entries(db) == 0
    r = web.post(f"/app/voice/pick/{c.id}", data={"kind": "payment", "amount": "200", "note": "",
                                                  "csrf": page_csrf(web, "/app/voice")})
    assert "Write that Ramesh Kumar paid ₹200?" in r.text and _entries(db) == 0


def test_voice_unknown_customer_offers_add(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = _say(web, "Govind 300 udhaar")
    assert "No customer called Govind" in r.text and "/app/customers/new?name=Govind" in r.text
    assert 'value="Govind"' in web.get("/app/customers/new?name=Govind").text


def test_voice_statement_and_search(web, fake_wa, db):
    c = _customer(db, "Ramesh")
    b = biz(db)
    db.add(Item(business_id=b.id, name="Sugar 1kg"))
    db.commit()
    login(web, fake_wa, OWNER)
    assert _say(web, "Ramesh ka hisab").headers["location"] == f"/app/customers/{c.id}"
    assert _say(web, "ரமேஷ் கணக்கு").headers["location"] == f"/app/customers/{c.id}"
    assert _say(web, "search ram").headers["location"] == "/app/customers?q=ram"
    assert _say(web, "रमेश खोजो").headers["location"] == "/app/customers?q=Ramesh"
    assert _say(web, "find sugar").headers["location"] == "/app/items?q=sugar"
    assert "No customer or item matches" in _say(web, "search zzz").text


def test_voice_bill_fills_form(web, fake_wa, db):
    c = _customer(db, "Ramesh Kumar")
    login(web, fake_wa, OWNER)
    r = _say(web, "bill Ramesh Kumar sugar 2 into 45 rice 1 x 60")
    assert r.status_code == 200 and "Check every line before saving" in r.text
    assert f'name="contact_id" value="{c.id}"' in r.text
    assert 'value="sugar"' in r.text and 'value="45"' in r.text and 'value="rice"' in r.text
    assert db.scalar(select(func.count()).select_from(LedgerEntry)) == 0


def test_voice_tenant_isolation(web, fake_wa, db):
    theirs = _customer(db, "Secret Customer", biz(db, OTHER))
    login(web, fake_wa, OWNER)
    r = _say(web, "Secret Customer 500 udhaar")
    assert "No customer called Secret Customer" in r.text and "Write ₹500" not in r.text
    r = web.post(f"/app/voice/pick/{theirs.id}", data={"kind": "credit", "amount": "500",
                                                       "csrf": page_csrf(web, "/app/voice")}, follow_redirects=False)
    assert r.status_code == 303 and "/app/voice" in r.headers["location"]


def test_voice_didnt_understand(web, fake_wa):
    login(web, fake_wa, OWNER)
    r = _say(web, "what is the weather like in madurai today and tomorrow please tell me")
    assert "Try one of the examples below" in r.text
