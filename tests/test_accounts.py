"""Web accounts: sign-up by mobile or email, one-time codes, password login + lockout, reset, Google sign-in,
first-time setup, and linking a shop that started on WhatsApp."""

from datetime import timedelta

import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER, Chat
from test_web import PASSWORD, csrf_of, ensure_user

from app.accounts import google, service
from app.accounts.passwords import acceptable, check_password, hash_password
from app.accounts.senders import get_mailer, get_sms
from app.main import app
from app.models import Business, StaffUser, User, WebSession
from app.web import security
from app.web.auth import get_google_exchange
from app.web.deps import get_now

NEW = "919700000001"
STAFF = "919700000003"


class FakeSms:
    def __init__(self):
        self.sent = []

    def send_code(self, mobile, code):
        self.sent.append((mobile, code))

    def last(self, mobile):
        return [c for m, c in self.sent if m == mobile][-1]


class FakeMail:
    def __init__(self):
        self.sent = []

    def send(self, to, subject, body, code=None):
        self.sent.append((to, subject, body, code))

    def last(self, to):
        return [c for t, _, _, c in self.sent if t == to][-1]


@pytest.fixture
def web(client, db, fake_wa):
    app.dependency_overrides[get_now] = lambda: NOW
    client.sms, client.mail = FakeSms(), FakeMail()
    app.dependency_overrides[get_sms] = lambda: client.sms
    app.dependency_overrides[get_mailer] = lambda: client.mail
    return client


def at(minutes):
    app.dependency_overrides[get_now] = lambda: NOW + timedelta(minutes=minutes)


def form(web, path):
    return csrf_of(web.get(path).text)


def signup(web, ident, password=PASSWORD, name="Ravi Kumar"):
    return web.post("/signup", data={"name": name, "ident": ident, "password": password,
                                     "csrf": form(web, "/signup")})


def verify(web, ident, code):
    return web.post("/verify", data={"ident": ident, "code": code, "csrf": csrf_of(web.get("/login").text)},
                    follow_redirects=False)


def setup_details(web, name="Kumar Power Tools", city="coimbatore", segment="wholesale"):
    return web.post("/setup", data={"name": name, "city": city, "segment": segment,
                                    "csrf": form(web, "/setup")}, follow_redirects=False)


# ---------------- passwords ----------------

def test_password_hash_and_rules():
    h = hash_password("Shop@2026pw")
    assert h.startswith("scrypt$") and check_password("Shop@2026pw", h)
    assert not check_password("shop@2026pw", h) and not check_password("x", "garbage") and not check_password("x", None)
    assert hash_password("Shop@2026pw") != h  # salted
    assert not acceptable("short") and not acceptable("12345678") and acceptable("Kumar#Tools9")


# ---------------- sign-up ----------------

def test_signup_by_mobile_then_setup_creates_business(web, db):
    r = signup(web, NEW[2:])
    assert "We sent a 6-digit code to +919700000001" in r.text
    r = verify(web, NEW, web.sms.last(NEW))
    assert r.headers["location"] == "/setup"
    assert "Type of business" in web.get("/setup").text  # mobile already verified: straight to details
    assert web.get("/app", follow_redirects=False).headers["location"] == "/setup"
    r = setup_details(web)
    assert r.headers["location"] == "/app"
    db.expire_all()
    b = db.scalar(select(Business).where(Business.owner_wa_id == NEW))
    u = db.scalar(select(User).where(User.mobile == NEW))
    assert b.owner_user_id == u.id and b.name == "Kumar Power Tools" and b.city == "Coimbatore"
    assert b.segment == "wholesale" and b.onboarding_step == "done" and b.trial_ends_at == NOW + timedelta(days=14)
    assert "Kumar Power Tools" in web.get("/app").text


def test_signup_by_email_needs_mobile_for_the_shop(web, db):
    r = signup(web, "Ravi@Example.com")
    assert "ravi@example.com" in r.text and web.mail.sent[-1][1] == "Your BizSaathi code"
    r = verify(web, "ravi@example.com", web.mail.last("ravi@example.com"))
    assert r.headers["location"] == "/setup"
    page = web.get("/setup").text
    assert "linked to your mobile number" in page
    r = web.post("/setup", data={"name": "X Shop", "city": "Pune", "segment": "retail", "csrf": csrf_of(page)},
                 follow_redirects=False)
    assert db.scalar(select(Business).where(Business.name == "X Shop")) is None  # no verified mobile yet
    r = web.post("/setup/mobile", data={"mobile": NEW[2:], "csrf": form(web, "/setup")})
    assert "+919700000001" in r.text
    r = web.post("/setup/mobile/verify", data={"mobile": NEW, "code": web.sms.last(NEW), "csrf": csrf_of(r.text)},
                 follow_redirects=False)
    assert r.headers["location"] == "/setup"
    assert setup_details(web).headers["location"] == "/app"
    db.expire_all()
    u = db.scalar(select(User).where(User.email == "ravi@example.com"))
    assert u.mobile == NEW and db.scalar(select(Business).where(Business.owner_user_id == u.id)) is not None
    # and now either identifier logs in
    web.cookies.clear()
    r = web.post("/login", data={"ident": "RAVI@example.com", "password": PASSWORD, "csrf": form(web, "/login")},
                 follow_redirects=False)
    assert r.headers["location"] == "/app"


def test_signup_refuses_weak_password_bad_identifier_and_existing_account(web, db):
    assert "stronger password" in signup(web, NEW[2:], password="12345678").text
    assert "10-digit mobile number or an email" in signup(web, "12345").text
    assert web.sms.sent == []
    ensure_user(NEW)
    assert "already exists" in signup(web, NEW[2:]).text and web.sms.sent == []


def test_unverified_account_cannot_log_in(web, db):
    signup(web, NEW[2:])
    r = web.post("/login", data={"ident": NEW[2:], "password": PASSWORD, "csrf": form(web, "/login")})
    assert "verified yet" in r.text and web.cookies.get(security.COOKIE) is None


def test_someone_else_cannot_take_over_unverified_signup_without_the_code(web, db):
    signup(web, NEW[2:], password="Attacker#123")
    signup(web, NEW[2:], password="RealOwner#123")  # the real owner retries: their password wins
    verify(web, NEW, web.sms.last(NEW))
    db.expire_all()
    assert check_password("RealOwner#123", db.scalar(select(User).where(User.mobile == NEW)).password_hash)


# ---------------- codes ----------------

def test_wrong_code_tries_and_expiry(web):
    signup(web, NEW[2:])
    good = web.sms.last(NEW)
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        assert "wrong or has expired" in verify(web, NEW, bad).text
    assert verify(web, NEW, good).status_code == 200  # 5 wrong tries burn the code
    at(1)
    web.post("/verify/resend", data={"ident": NEW, "csrf": form(web, "/login")})
    fresh = web.sms.last(NEW)
    at(12)
    assert "wrong or has expired" in verify(web, NEW, fresh).text  # 10-minute life


def test_code_rate_limit(web):
    for _ in range(3):
        signup(web, NEW[2:])
    assert "Too many tries" in signup(web, NEW[2:]).text and len(web.sms.sent) == 3


# ---------------- password login ----------------

def test_lockout_after_five_wrong_passwords(web, db):
    ensure_user(NEW)
    for _ in range(5):
        r = web.post("/login", data={"ident": NEW[2:], "password": "wrong-one", "csrf": form(web, "/login")})
        assert "password is wrong" in r.text
    r = web.post("/login", data={"ident": NEW[2:], "password": PASSWORD, "csrf": form(web, "/login")})
    assert "Too many wrong passwords" in r.text
    at(16)
    r = web.post("/login", data={"ident": NEW[2:], "password": PASSWORD, "csrf": form(web, "/login")},
                 follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/setup"


def test_unknown_account_gets_the_same_answer(web):
    r = web.post("/login", data={"ident": "nobody@example.com", "password": PASSWORD, "csrf": form(web, "/login")})
    assert "password is wrong" in r.text


def test_login_needs_the_page_token(web):
    ensure_user(NEW)
    r = web.post("/login", data={"ident": NEW[2:], "password": PASSWORD, "csrf": "forged"})
    assert web.cookies.get(security.COOKIE) is None and "password is wrong" in r.text


# ---------------- forgot password + shops from WhatsApp ----------------

def whatsapp_shop(db, fake_wa):
    chat = Chat(db, fake_wa)
    chat.say("hi")
    chat.tap("seg:retail")
    chat.say("Sri Lakshmi Stores")
    chat.say("madurai")
    db.commit()


def test_whatsapp_owner_sets_a_password_and_gets_their_shop(web, db, fake_wa):
    whatsapp_shop(db, fake_wa)
    r = web.post("/forgot", data={"ident": OWNER[2:], "csrf": form(web, "/forgot")})
    assert "If this belongs to a BizSaathi account" in r.text
    r = web.post("/reset", data={"ident": OWNER, "code": web.sms.last(OWNER), "password": "Lakshmi#2026",
                                 "csrf": csrf_of(r.text)}, follow_redirects=False)
    assert r.headers["location"] == "/app"
    assert "Sri Lakshmi Stores" in web.get("/app").text
    db.expire_all()
    u = db.scalar(select(User).where(User.mobile == OWNER))
    assert db.scalar(select(Business).where(Business.owner_wa_id == OWNER)).owner_user_id == u.id


def test_forgot_for_unknown_sends_nothing_and_says_the_same(web, db):
    r = web.post("/forgot", data={"ident": NEW[2:], "csrf": form(web, "/forgot")})
    assert "If this belongs to a BizSaathi account" in r.text and web.sms.sent == []
    r = web.post("/reset", data={"ident": NEW, "code": "123456", "password": "Whatever#99", "csrf": csrf_of(r.text)})
    assert "wrong or has expired" in r.text and db.scalar(select(User)) is None


def test_reset_logs_out_other_browsers(web, db):
    ensure_user(NEW)
    web.post("/login", data={"ident": NEW[2:], "password": PASSWORD, "csrf": form(web, "/login")})
    old = web.cookies.get(security.COOKIE)
    web.cookies.clear()
    r = web.post("/forgot", data={"ident": NEW[2:], "csrf": form(web, "/forgot")})
    web.post("/reset", data={"ident": NEW, "code": web.sms.last(NEW), "password": "Brand#New99",
                             "csrf": csrf_of(r.text)})
    assert db.scalar(select(WebSession).where(WebSession.token_hash == security.keyed_hash(old))).revoked


def test_invited_staff_signs_up_with_their_mobile(web, db, fake_wa):
    whatsapp_shop(db, fake_wa)
    b = db.scalar(select(Business).where(Business.owner_wa_id == OWNER))
    db.add(StaffUser(business_id=b.id, wa_id=STAFF, name="Mani"))
    db.commit()
    signup(web, STAFF[2:], name="Mani")
    assert verify(web, STAFF, web.sms.last(STAFF)).headers["location"] == "/app"
    db.expire_all()
    row = db.scalar(select(WebSession).where(WebSession.revoked.is_(False)))
    assert row.role == "staff" and row.business_id == b.id


def test_setup_mobile_already_owned_by_another_account(web, db):
    ensure_user(NEW)
    signup(web, "ravi@example.com")
    verify(web, "ravi@example.com", web.mail.last("ravi@example.com"))
    r = web.post("/setup/mobile", data={"mobile": NEW[2:], "csrf": form(web, "/setup")})
    assert "already belongs to another account" in r.text and web.sms.sent == []


# ---------------- Google ----------------

@pytest.fixture
def google_on(monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "google_client_id", "cid.apps.googleusercontent.com")
    monkeypatch.setattr(get_settings(), "google_client_secret", "csecret")


def test_google_sign_in(web, db, google_on):
    seen = {}

    def fake_exchange(code, nonce, now):
        seen["nonce"] = nonce
        return google.GoogleId("g-123", "ravi@gmail.com", True, "Ravi") if code == "good" else None

    app.dependency_overrides[get_google_exchange] = lambda: fake_exchange
    assert "Continue with Google" in web.get("/login").text
    r = web.get("/login/google", follow_redirects=False)
    assert r.headers["location"].startswith(google.AUTH_URL) and "state=" in r.headers["location"]
    state = web.cookies.get("bs_g")
    assert web.get("/login/google/callback", params={"state": "forged", "code": "good"}).status_code == 200
    assert web.cookies.get(security.COOKIE) is None  # wrong state: refused
    r = web.get("/login/google/callback", params={"state": state, "code": "good"}, follow_redirects=False)
    assert r.headers["location"] == "/setup" and len(seen["nonce"]) == 32
    db.expire_all()
    u = db.scalar(select(User).where(User.google_sub == "g-123"))
    assert u.email == "ravi@gmail.com" and u.email_verified_at is not None and u.password_hash is None
    # an unverified Google email is refused
    app.dependency_overrides[get_google_exchange] = lambda: (
        lambda c, n, now: google.GoogleId("g-9", "x@gmail.com", False, None))
    web.cookies.clear()
    web.get("/login/google", follow_redirects=False)
    r = web.get("/login/google/callback", params={"state": web.cookies.get("bs_g"), "code": "x"})
    assert "Google sign-in didn" in r.text


def test_google_id_token_checks(google_on):
    import base64
    import json

    def token(**claims):
        body = {"iss": "https://accounts.google.com", "aud": "cid.apps.googleusercontent.com", "sub": "s1",
                "email": "A@B.com", "email_verified": True, "nonce": "n1", "exp": int(NOW.timestamp()) + 600}
        body.update(claims)
        enc = base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
        return f"h.{enc}.sig"

    class R:
        def __init__(self, tok, status=200):
            self.status_code, self._tok = status, tok

        def json(self):
            return {"id_token": self._tok}

    ok = google.exchange("c", "n1", NOW, post=lambda *a, **k: R(token()))
    assert ok.sub == "s1" and ok.email == "a@b.com" and ok.email_verified
    for bad in ({"aud": "other"}, {"nonce": "n2"}, {"iss": "https://evil.example"},
                {"exp": int(NOW.timestamp()) - 1}):
        assert google.exchange("c", "n1", NOW, post=lambda *a, b=bad, **k: R(token(**b))) is None
    assert google.exchange("c", "n1", NOW, post=lambda *a, **k: R(token(), status=400)) is None


def test_identifier_parsing():
    assert service.parse_identifier(" 98765 43210 ").value == "919876543210"
    assert service.parse_identifier("Ravi@Shop.IN").value == "ravi@shop.in"
    assert service.parse_identifier("not-an-email@") is None and service.parse_identifier("") is None
