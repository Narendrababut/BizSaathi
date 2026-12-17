"""GSTIN typed or pasted the way owners do (founder on staging: "That GSTIN isn't valid" in Settings). Spaces, dashes,
lowercase, full-width or zero-width characters and O/0, I/1, S/5 mix-ups are cleaned; a GSTIN that is really wrong is
refused with the reason (length, state code, layout, check character)."""

import pytest
from test_web import OWNER, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import gst

REAL = "27AAACR5055K1Z7"  # published GSTIN, checksum known to be right


@pytest.mark.parametrize("typed", [REAL, "27 AAACR 5055 K1Z7", "27-aaacr-5055-k1z7", " 27AAACR5055K1Z7\u200b",
                                   "２７ＡＡＡＣＲ５０５５Ｋ１Ｚ７",
                                   "27AAACR5O55K1Z7", "27AAACRSO55K1Z7", "27AAACR5055K127"])
def test_typed_forms_are_cleaned(typed):
    assert gst.clean_gstin(typed) == REAL


def test_second_real_gstin():
    assert gst.clean_gstin("27AAACT2727Q1ZW") == "27AAACT2727Q1ZW"


@pytest.mark.parametrize("typed,key", [("27AAACR5055K1Z8", "gstin_check"), ("27AAACR5055K1Z", "gstin_len"),
                                       ("99AAACR5055K1Z7", "gstin_state"), ("27AAACR5055K1A7", "gstin_format")])
def test_wrong_ones_say_why(typed, key):
    assert gst.clean_gstin(typed) is None
    assert gst.gstin_problem(typed)[0] == key


def test_settings_saves_a_spaced_lowercase_gstin(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    assert 'name="gstin"' in web.get("/app/settings").text and 'maxlength="15"' not in web.get("/app/settings").text
    web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                    "gstin": "27 aaacr 5055 k1z7"})
    db.expire_all()
    assert biz(db).gstin == REAL and biz(db).state_code == "27"


def test_settings_wrong_check_character_says_so(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    r = web.post("/app/settings", data={"csrf": page_csrf(web, "/app/settings"), "gst_scheme": "regular",
                                        "gstin": "27AAACR5055K1Z8"})
    assert "check code" in r.text
    db.expire_all()
    assert biz(db).gstin is None
