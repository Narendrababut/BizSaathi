"""No button or field touches the next one, on any shop page at phone width (founder, 2026-12-18: "Many buttons are
touching to next fields, proper spacing not applied across"; "why testing was not done at this level").

Draws every page in headless Chrome (tests/layout_check.py) and fails with the list of pairs closer than
layout_check.MIN_GAP px. Needs Chrome/Chromium and the playwright package (dev extra); skipped without them on a
dev machine, but never skipped in CI. LAYOUT_SHOTS=<folder> also saves a full-page screenshot of every page.
"""

import os

import layout_check as lc
import pytest
from test_flow import OWNER
from test_web import biz, login
from test_web import web as web  # noqa: F401 - fixture

try:
    import playwright  # noqa: F401
    HAVE = bool(lc.chrome_path())
except ImportError:
    HAVE = False

needs_chrome = pytest.mark.skipif(not HAVE and not os.environ.get("CI"), reason="needs Chrome + playwright")


def _report(faults):
    lines = []
    for path, pairs in faults.items():
        lines.append(path)
        lines += [f"    {a}  <->  {b}: {gap} px" for a, b, gap in pairs[:12]]
        if len(pairs) > 12:
            lines.append(f"    ... {len(pairs) - 12} more")
    return "\n".join(lines)


def _shots(sub):
    d = os.environ.get("LAYOUT_SHOTS")
    if d:
        os.makedirs(os.path.join(d, sub), exist_ok=True)
        return os.path.join(d, sub)
    return None


@needs_chrome
def test_shop_pages_have_room_between_buttons_and_fields(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    lc.seed(web, db)
    faults = lc.run(web, lc.pages(db), shots_dir=_shots("shop"))
    assert not faults, "Buttons/fields touching at 390 px:\n" + _report(faults)


@needs_chrome
def test_public_pages_have_room_between_buttons_and_fields(web, fake_wa, db):
    b = biz(db)
    b.card_on, b.card_phone = True, "919840012345"
    db.commit()
    faults = lc.run(web, lc.public_pages(db), shots_dir=_shots("public"))
    assert not faults, "Buttons/fields touching at 390 px:\n" + _report(faults)
