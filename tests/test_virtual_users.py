"""What the virtual shopkeepers (vusers/, founder 2026-12-19: "virtual users ... so the application can become
stronger") found, and the harness itself kept working in CI.

Found on their first run: (1) the same New bill form sent twice (Back after Make bill and tap it again, or a request
the phone sends again on a weak network) made two bills with two invoice numbers; (2) in Tamil the Home screen was
39 px wider than the phone ("3 வாடிக்கையாளர்களிடமிருந்து" can't wrap), so the phone zoomed out and the Menu tab
slid off the screen.
"""

import os
import re

import layout_check as lc
import pytest
from sqlalchemy import select
from test_flow import OWNER
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.models import Bill, Business

try:
    import playwright  # noqa: F401
    HAVE = bool(lc.chrome_path())
except ImportError:
    HAVE = False

needs_chrome = pytest.mark.skipif(not HAVE and not os.environ.get("CI"), reason="needs Chrome + playwright")


def _bill_form(web):
    html = web.get("/app/bills/new").text
    key = re.search(r'name="form_key" value="([^"]+)"', html).group(1)
    return {"csrf": page_csrf(web, "/app/bills/new"), "form_key": key, "contact_id": "walkin", "pay": "cash",
            "item0": "Rice 1kg", "qty0": "2", "rate0": "60"}


def test_same_bill_form_sent_twice_makes_one_bill(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    data = _bill_form(web)
    a = web.post("/app/bills/new", data=data, follow_redirects=False)
    b = web.post("/app/bills/new", data=data, follow_redirects=False)
    assert a.status_code == b.status_code == 303
    assert a.headers["location"].split("?")[0] == b.headers["location"].split("?")[0]
    assert "already" in web.get(b.headers["location"]).text
    assert len(list(db.scalars(select(Bill)))) == 1


def test_each_new_bill_form_gets_its_own_key(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/bills/new", data=_bill_form(web))
    web.post("/app/bills/new", data=_bill_form(web))  # Next bill: a fresh form
    assert len(list(db.scalars(select(Bill)))) == 2


def test_form_key_kept_when_the_form_comes_back_with_an_error(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    data = _bill_form(web) | {"contact_id": "", "new_name": ""}  # no customer picked: refused, form shown again
    r = web.post("/app/bills/new", data=data)
    assert f'name="form_key" value="{data["form_key"]}"' in r.text
    web.post("/app/bills/new", data=data | {"contact_id": "walkin"})
    web.post("/app/bills/new", data=data | {"contact_id": "walkin"})
    assert len(list(db.scalars(select(Bill)))) == 1


def test_a_made_up_form_key_is_ignored(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    data = _bill_form(web) | {"form_key": "x' or 1=1 --"}
    web.post("/app/bills/new", data=data)
    web.post("/app/bills/new", data=data)
    assert [b.form_key for b in db.scalars(select(Bill))] == [None, None]


@needs_chrome
@pytest.mark.parametrize("lang", ["ta", "te"])
def test_no_shop_page_is_wider_than_the_phone(web, fake_wa, db, lang):
    login(web, fake_wa, OWNER)
    lc.seed(web, db)
    db.scalar(select(Business).where(Business.owner_wa_id == OWNER)).language = lang
    db.commit()
    faults = lc.run(web, lc.pages(db), measure="wide")
    assert not faults, f"Pages wider than the phone in {lang}:\n" + "\n".join(
        f"{p}: {rows[:3]}" for p, rows in faults.items())


# ---------- the harness itself ----------

def test_virtual_users_never_run_on_production():
    from vusers.run import allowed

    assert allowed("http://127.0.0.1:8000", False) is None
    assert allowed("https://whale-app-3nqe2.ondigitalocean.app", True) is None
    assert allowed("https://whale-app-3nqe2.ondigitalocean.app", False)  # shared server: needs --staging
    assert "refused" in allowed("https://bizsaathi.in", True)
    assert "refused" in allowed("https://some-prod.ondigitalocean.app", True)


def test_seeding_refuses_production_and_real_whatsapp(monkeypatch):
    from app.scripts import virtual_shops

    monkeypatch.setenv("ENV", "production")
    assert virtual_shops.refuse_unsafe()
    monkeypatch.setenv("ENV", "staging")
    monkeypatch.setenv("WA_ACCESS_TOKEN", "EAAG-real")
    assert "WhatsApp" in virtual_shops.refuse_unsafe()
    monkeypatch.setenv("WA_ACCESS_TOKEN", "")
    assert virtual_shops.refuse_unsafe() is None


def test_seeded_test_shops_are_marked_and_have_valid_made_up_gstins(db):
    from app.engines import gst
    from app.scripts import virtual_shops

    rows = virtual_shops.seed("Vshop@2026test")
    assert len(rows) == len(virtual_shops.SHOPS)
    for b in db.scalars(select(Business).where(Business.signup_source == "virtual_user")):
        assert b.name.startswith("[TEST] ") and b.owner_wa_id.startswith("91999990")
        assert b.gstin is None or gst.clean_gstin(b.gstin) == b.gstin
    assert virtual_shops.seed("Vshop@2026test") == rows  # seeding again changes nothing (same shops, same ids)


def test_a_virtual_shop_day_runs_clean_in_process(client, db):
    """One persona's whole day (items, purchase, bills, payment, quotation -> bill, expense, stock adjust, order
    list, every screen, edge cases, staff) through the TestClient: the harness and the app agree."""
    import random

    from app.scripts import virtual_shops
    from vusers import checks
    from vusers.day import Shop
    from vusers.http import Log, User
    from vusers.personas import BY_KEY

    virtual_shops.seed("Vshop@2026test")
    p = BY_KEY["en_electrical"]
    log = Log()
    owner = User("http://testserver", "owner", f"99999000{p.index:02d}", "Vshop@2026test", log, client=client)
    shop = Shop(p, owner, None, "t1", random.Random(3))
    assert owner.login()
    before = checks.stock_now(owner, [g.name for g in p.goods])
    shop.run()
    log.problems += checks.stock_moved("check", before, checks.stock_now(owner, [g.name for g in p.goods]),
                                       shop.book)
    assert len(shop.book.bills) >= p.bills_a_day
    assert not [x.line() for x in log.problems]
