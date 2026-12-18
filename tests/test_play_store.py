"""Founder (2026-12-18): publish BizSaathi on Google Play. The Android app (android/) is a Trusted Web Activity, so
the server must vouch for it in /.well-known/assetlinks.json, and Play asks for terms, a privacy notice and a way to
ask for account deletion both inside the app and on a public web page."""

from sqlalchemy import select
from test_flow import OWNER
from test_web import STAFF, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.config import get_settings
from app.models import AuditLog, StaffUser, SupportTicket

FOUNDER = "919999999999"


def test_assetlinks_names_package_and_keys(web, monkeypatch):
    monkeypatch.setattr(get_settings(), "android_package", "in.bizsaathi.app")
    monkeypatch.setattr(get_settings(), "android_cert_sha256", "aa:bb , CC:DD,")
    r = web.get("/.well-known/assetlinks.json")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    assert r.json() == [{"relation": ["delegate_permission/common.handle_all_urls"],
                         "target": {"namespace": "android_app", "package_name": "in.bizsaathi.app",
                                    "sha256_cert_fingerprints": ["AA:BB", "CC:DD"]}}]


def test_assetlinks_empty_without_keys(web, monkeypatch):
    monkeypatch.setattr(get_settings(), "android_cert_sha256", "")
    assert web.get("/.well-known/assetlinks.json").json() == []


def test_default_fingerprint_is_the_upload_key():
    prints = [p.strip() for p in get_settings().android_cert_sha256.split(",")]
    assert len(prints) == 1 and len(prints[0].split(":")) == 32


def test_public_legal_pages(web):
    for path, words in (("/terms", "Terms"), ("/delete-account", "What is deleted"), ("/privacy", "Camera")):
        r = web.get(path)
        assert r.status_code == 200, path
        assert words in r.text
        assert "Content-Security-Policy" in r.headers
    assert 'href="/terms"' in web.get("/login").text
    assert 'href="/delete-account"' in web.get("/privacy").text


def test_owner_asks_for_deletion_once(web, fake_wa, db, monkeypatch):
    monkeypatch.setattr(get_settings(), "founder_wa_id", FOUNDER)
    login(web, fake_wa, OWNER)
    assert 'href="/app/settings/delete"' in web.get("/app/settings").text
    page = web.get("/app/settings/delete")
    assert page.status_code == 200 and "Download my data" in page.text
    csrf = page_csrf(web, "/app/settings/delete")

    r = web.post("/app/settings/delete", data={"csrf": csrf, "reason": "closing shop"}, follow_redirects=True)
    assert "Tick the box" in r.text
    assert db.scalar(select(SupportTicket).where(SupportTicket.category == "account_delete")) is None

    for _ in range(2):
        r = web.post("/app/settings/delete", data={"csrf": csrf, "confirm": "1", "reason": "closing  shop"},
                     follow_redirects=True)
        assert "Request received" in r.text
    tickets = db.scalars(select(SupportTicket).where(SupportTicket.category == "account_delete")).all()
    assert len(tickets) == 1 and tickets[0].needs_founder and tickets[0].details == "closing shop"
    assert any("Delete account asked" in str(m) for m in fake_wa.to(FOUNDER))  # owner_alert template here
    assert db.scalar(select(AuditLog).where(AuditLog.action == "account_delete_requested")) is not None
    assert "You asked to delete this account" in web.get("/app/settings/delete").text


def test_staff_cannot_ask_for_deletion(web, fake_wa, db):
    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"csrf": page_csrf(web, "/app/staff"), "phone": STAFF[2:], "name": "Ravi"})
    db.expire_all()
    assert db.scalar(select(StaffUser).where(StaffUser.wa_id == STAFF)) is not None
    login(web, fake_wa, STAFF)
    r = web.get("/app/settings/delete", follow_redirects=False)
    assert r.status_code in (303, 403)
