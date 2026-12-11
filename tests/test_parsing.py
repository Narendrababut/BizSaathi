from datetime import datetime

import pytest
from conftest import NOW

from app.bot import commands as C
from app.dates import IST, parse_when, quiet_adjust, to_ist
from app.money import parse_amount


def ist(dt):
    return to_ist(dt).strftime("%Y-%m-%d %H:%M")


@pytest.mark.parametrize("text,expected", [
    ("tomorrow", "2026-12-11 10:00"),
    ("kal 5", "2026-12-11 17:00"),
    ("tomorrow 10am", "2026-12-11 10:00"),
    ("on 20 dec", "2026-12-20 10:00"),
    ("dec 20", "2026-12-20 10:00"),
    ("20/12 6:30pm", "2026-12-20 18:30"),
    ("5 jan", "2027-01-05 10:00"),  # past date this year -> next year
    ("in 3 days", "2026-12-13 10:00"),
    ("monday", "2026-12-14 10:00"),
    ("kal shaam", "2026-12-11 18:00"),
    ("5pm", "2026-12-10 17:00"),
    ("tonight", "2026-12-10 20:00"),
])
def test_parse_when(text, expected):
    assert ist(parse_when(text, NOW)) == expected


@pytest.mark.parametrize("text", ["ramesh", "15", "32 dec", "yesterday", ""])
def test_parse_when_rejects(text):
    assert parse_when(text, NOW) is None


def test_quiet_hours():
    late = datetime(2026, 12, 10, 22, 0, tzinfo=IST)
    assert ist(quiet_adjust(late)) == "2026-12-11 09:00"
    early = datetime(2026, 12, 10, 6, 0, tzinfo=IST)
    assert ist(quiet_adjust(early)) == "2026-12-10 09:00"


@pytest.mark.parametrize("text,paise", [
    ("500", 50000), ("1,250.50", 125050), ("₹2k", 200000), ("rs 1.5 lakh", 15000000), ("Rs.99", 9900),
])
def test_parse_amount(text, paise):
    assert parse_amount(text) == paise


@pytest.mark.parametrize("text", ["9876543210", "0", "abc"])
def test_parse_amount_rejects(text):
    assert parse_amount(text) is None


@pytest.mark.parametrize("text,expected", [
    ("Ramesh 500", C.Ledger("Ramesh", "credit", 50000, "")),
    ("Ramesh 500 rice", C.Ledger("Ramesh", "credit", 50000, "rice")),
    ("Ramesh Kumar ko 1,200 udhaar", C.Ledger("Ramesh Kumar", "credit", 120000, "")),
    ("Ramesh paid 200", C.Ledger("Ramesh", "payment", 20000, "")),
    ("Ramesh ne 300 jama kiye", C.Ledger("Ramesh", "payment", 30000, "kiye")),
    ("received 450 from Suresh", C.Ledger("Suresh", "payment", 45000, "")),
    ("add Ramesh 98765 43210", C.AddContact("Ramesh", "98765 43210")),
    ("add customer Lakshmi Devi +91 9876543210", C.AddContact("Lakshmi Devi", "+91 9876543210")),
    ("limit Ramesh 5000", C.Limit("Ramesh", 500000)),
    ("upi shop@okaxis", C.SetUpi("shop@okaxis")),
    ("dues", C.Dues()),
    ("overdue", C.Overdue()),
    ("undo", C.Undo()),
    ("help", C.Help()),
    ("remind Ramesh", C.Remind("Ramesh", None)),
    ("balance Ramesh", C.Statement("Ramesh")),
    ("Ramesh", C.Statement("Ramesh", explicit=False)),
])
def test_parse_commands(text, expected):
    assert C.parse(text, NOW) == expected


def test_parse_dated_commands():
    r = C.parse("remind Ramesh tomorrow 10am", NOW)
    assert isinstance(r, C.Remind) and r.name == "Ramesh" and ist(r.when) == "2026-12-11 10:00"
    p = C.parse("Ramesh will pay on 20 dec", NOW)
    assert isinstance(p, C.Promise) and p.name == "Ramesh" and ist(p.when) == "2026-12-20 10:00"
    t = C.parse("remind me tomorrow 9am call supplier", NOW)
    assert isinstance(t, C.OwnerTask) and t.text == "call supplier" and ist(t.when) == "2026-12-11 09:00"
    t2 = C.parse("remind me to pay rent on 15 dec", NOW)
    assert isinstance(t2, C.OwnerTask) and t2.text == "pay rent" and ist(t2.when) == "2026-12-15 10:00"


def test_parse_bill():
    b = C.parse("bill Ramesh: rice 2x60, oil 180, sugar 1.5 kg x 45 paid", NOW)
    assert isinstance(b, C.Bill) and b.name == "Ramesh" and b.paid
    assert [(i.name, i.qty, i.price) for i in b.items] == [
        ("rice", "2", 6000), ("oil", "1", 18000), ("sugar", "1.5", 4500)]
    assert C.parse("bill Ramesh: rice", NOW).reason == "item:rice"


def test_command_roundtrip():
    for cmd in (C.parse("Ramesh will pay on 20 dec", NOW), C.parse("bill R: rice 2x60", NOW),
                C.Ledger("A", "credit", 100)):
        assert C.from_dict(cmd.to_dict()) == cmd


# ---- natural sentences (found by the AI eval cases): the parser must read them right or not at all ----
from app.bot import commands as C2  # noqa: E402


@pytest.mark.parametrize("text,expected", [
    ("ramesh ne aaj 500 diye cash me", C2.Ledger("ramesh", "payment", 500_00, "cash")),
    ("suresh kumar took rice and dal for 1250 on credit", C2.Ledger("suresh kumar", "credit", 1250_00, "rice and dal")),
    ("lakshmi stores waale ka 2 hazaar udhaar likh do", C2.Ledger("lakshmi stores", "credit", 2000_00, "")),
    ("anand se 1.5k aaye", C2.Ledger("anand", "payment", 1500_00, "")),
    ("meena ka number 98765 43210 save karo", C2.AddContact("meena", "98765 43210")),
    ("रमेश का उधार 300 लिखो, चीनी ली", C2.Ledger("रमेश", "credit", 300_00, "चीनी ली")),
    ("Ramesh 5 sau", C2.Ledger("Ramesh", "credit", 500_00, "")),
    ("Ramesh paid 2 thousand", C2.Ledger("Ramesh", "payment", 2000_00, "")),
])
def test_natural_sentences(text, expected):
    assert C2.parse(text, NOW) == expected


@pytest.mark.parametrize("text", [
    "anand ke 3 hazaar baaki the, aaj 1000 aaye",  # two amounts
    "meena 98765 43210",  # phone, not ₹98,765
    "bill banao anand ke liye 2 kg sugar 45",  # command we can't read
    "set credit limit 5000 for suresh",
    "Sugar 50kg 2100",  # a price-list line, not a customer
    "ramesh traders ka order das bori chawal 450 wala",
])
def test_never_guess_money(text):
    assert isinstance(C2.parse(text, NOW), C2.Unknown)
