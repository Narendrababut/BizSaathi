"""Founder (2026-12-17): Home's quick buttons showed as plain links on a phone after a deploy. The service worker
served the old app.css from its cache (cache-first, same link every version). Now the links carry the files'
version (?v=), sw.js is never cached and names its cache after that version, and Home has no floating Speak
button over the cards (a Speak tile instead)."""

import re

from test_flow import OWNER
from test_web import login
from test_web import web as web  # noqa: F401 - fixture

from app.web import assets


def test_pages_link_versioned_css_and_js(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    html = web.get("/app").text
    v = assets.VERSION
    assert re.fullmatch(r"[0-9a-f]{10}", v)
    assert f'href="/static/web/app.css?v={v}"' in html
    assert f'src="/static/web/app.js?v={v}"' in html
    assert web.get(f"/static/web/app.css?v={v}").status_code == 200


def test_service_worker_names_the_version_and_is_not_cached(web):
    r = web.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-cache"
    assert "__ASSET_V__" not in r.text
    assert f'var V = "{assets.VERSION}"' in r.text
    assert 'cache: "reload"' in r.text


def test_version_changes_with_the_css(tmp_path, monkeypatch):
    for name in assets.FILES:
        (tmp_path / name).write_bytes((assets.STATIC / name).read_bytes())
    monkeypatch.setattr(assets, "STATIC", tmp_path)
    before = assets._version()
    (tmp_path / "app.css").write_text("body{}", encoding="utf-8")
    assert assets._version() != before


def test_home_has_speak_tile_and_hides_floating_button(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    html = web.get("/app").text
    nav = html[html.index('<nav class="card tiles quick"'):]
    nav = nav[:nav.index("</nav>")]
    assert 'href="/app/voice" data-voice-start' in nav
    css = (assets.STATIC / "app.css").read_text(encoding="utf-8")
    assert "body:has(nav.quick) .mic-fab{display:none}" in css
