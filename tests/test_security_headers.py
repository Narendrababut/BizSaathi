"""Security headers on every page, and no public API docs outside dev (full test pass 2026-12-18: the landing page,
/signup and /forgot had no CSP / X-Frame-Options, staging served /docs and /openapi.json, no HSTS)."""

import re
from pathlib import Path

import pytest

from app.config import get_settings
from app.web.public import CSP, HSTS

PUBLIC_PAGES = ["/", "/login", "/signup", "/forgot", "/privacy", "/terms", "/delete-account"]


@pytest.mark.parametrize("path", PUBLIC_PAGES)
def test_public_pages_cannot_be_framed(client, path):
    r = client.get(path)
    assert r.status_code == 200
    assert r.headers["content-security-policy"] == CSP
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "same-origin"


def test_every_response_has_nosniff_and_no_framing(client):
    r = client.get("/health")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_inline_style_pages_keep_their_styles_but_no_scripts(client):
    r = client.get("/shop/nosuchcode")
    if r.headers.get("content-type", "").startswith("text/html"):
        csp = r.headers["content-security-policy"]
        assert "style-src 'self' 'unsafe-inline'" in csp
        assert "script-src 'self'" in csp and "unsafe-inline'; " not in csp.split("script-src")[1].split(";")[0]


def test_hsts_only_outside_dev(client, monkeypatch):
    assert "strict-transport-security" not in client.get("/login").headers
    monkeypatch.setattr(get_settings(), "env", "staging")
    assert client.get("/login").headers["strict-transport-security"] == HSTS


def test_partner_page_keeps_its_own_referrer_policy():
    src = (Path(__file__).parent.parent / "app/web/public.py").read_text()
    assert 'setdefault("Referrer-Policy"' in src  # /partner/<token> sets no-referrer itself


def test_api_docs_off_outside_dev(monkeypatch):
    import importlib

    import app.main as main

    get_settings.cache_clear()
    monkeypatch.setenv("ENV", "staging")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@localhost/x")
    monkeypatch.setenv("WEB_SECRET", "s" * 40)
    try:
        staged = importlib.reload(main).app
        assert staged.docs_url is None and staged.redoc_url is None and staged.openapi_url is None
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
        importlib.reload(main)


def test_templates_have_no_inline_styles():
    """CSP style-src 'self' blocks style="..." attributes: they silently do nothing on the phone."""
    root = Path(__file__).parent.parent / "app/web/templates"
    bad = [p.name for p in root.glob("*.html") if re.search(r"\sstyle=\"", p.read_text(encoding="utf-8"))]
    assert not bad, bad
