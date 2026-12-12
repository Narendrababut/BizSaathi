"""Phone app (installed PWA): manifest, share-in, camera/share hooks, Web Push crypto, alerts on/off and sending."""

import json

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from test_flow import OWNER
from test_web import STAFF, biz, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.bot import push
from app.bot.outbox import Outbox
from app.config import get_settings
from app.models import PushSubscription
from app.web import webpush
from app.web.webpush import _hmac, b64u, unb64u

FCM = "https://fcm.googleapis.com/fcm/send/abc123"


# ---------------- Web Push crypto ----------------

def test_encrypt_matches_rfc8291_test_vector():
    sender = ec.derive_private_key(int.from_bytes(unb64u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
                                   ec.SECP256R1())
    out = webpush.encrypt(b"When I grow up, I want to be a watermelon",
                          "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                          "BTBZMqHH6r4Tts7J_aSIgg", salt=unb64u("DGv6ra1nlYgDCS1FRnbzlw"), sender_private=sender)
    assert b64u(out) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PB"
        "ru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_vapid_header_is_a_valid_es256_jwt():
    key = ec.generate_private_key(ec.SECP256R1())
    header = webpush.vapid_header(FCM, key, "mailto:x@example.com", now=1_000_000)
    jwt, k = header.removeprefix("vapid t=").split(", k=")
    assert k == webpush.public_key_b64(key)
    head, claims, sig = jwt.split(".")
    assert json.loads(unb64u(claims)) == {"aud": "https://fcm.googleapis.com", "exp": 1_000_000 + 12 * 3600,
                                          "sub": "mailto:x@example.com"}
    raw = unb64u(sig)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    key.public_key().verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))  # raises if wrong


def test_private_key_round_trip_from_script_format():
    key = ec.generate_private_key(ec.SECP256R1())
    raw = b64u(key.private_numbers().private_value.to_bytes(32, "big"))
    assert webpush.public_key_b64(webpush.load_private_key(raw)) == webpush.public_key_b64(key)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    assert webpush.public_key_b64(webpush.load_private_key(pem)) == webpush.public_key_b64(key)


@pytest.mark.parametrize("url,ok", [
    (FCM, True),
    ("https://updates.push.services.mozilla.com/wpush/v2/x", True),
    ("http://fcm.googleapis.com/fcm/send/x", False),          # not https
    ("https://fcm.googleapis.com:8443/x", False),             # odd port
    ("https://169.254.169.254/latest/meta-data", False),      # SSRF: cloud metadata
    ("https://fcm.googleapis.com.evil.example/x", False),
    ("https://localhost/x", False),
    ("not a url", False),
])
def test_only_known_push_services(url, ok):
    assert webpush.endpoint_ok(url) is ok


# ---------------- a fake phone ----------------

class Phone:
    """Browser side of a push subscription: its keys, and decrypting what the push service delivers."""

    def __init__(self, endpoint=FCM):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.auth = b"0123456789abcdef"
        self.endpoint = endpoint
        self.public = self.key.public_key().public_bytes(serialization.Encoding.X962,
                                                         serialization.PublicFormat.UncompressedPoint)

    def form(self, csrf):
        return {"endpoint": self.endpoint, "p256dh": b64u(self.public), "auth": b64u(self.auth), "csrf": csrf}

    def decrypt(self, body: bytes) -> dict:
        salt, idlen = body[:16], body[20]
        as_public, ciphertext = body[21:21 + idlen], body[21 + idlen:]
        secret = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
        ikm = _hmac(_hmac(self.auth, secret), b"WebPush: info\x00" + self.public + as_public + b"\x01")
        prk = _hmac(salt, ikm)
        cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
        nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
        plain = AESGCM(cek).decrypt(nonce, ciphertext, None)
        assert plain.endswith(b"\x02")
        return json.loads(plain[:-1])


@pytest.fixture
def vapid(monkeypatch):
    key = ec.generate_private_key(ec.SECP256R1())
    monkeypatch.setattr(get_settings(), "vapid_public_key", webpush.public_key_b64(key))
    raw = key.private_numbers().private_value.to_bytes(32, "big")
    monkeypatch.setattr(get_settings(), "vapid_private_key", b64u(raw))
    return key


@pytest.fixture
def push_service(monkeypatch):
    sent, status = [], {"code": 201}

    def handler(request: httpx.Request):
        sent.append(request)
        return httpx.Response(status["code"])

    monkeypatch.setattr(push, "_client", httpx.Client(transport=httpx.MockTransport(handler)))
    return sent, status


# ---------------- alerts on/off ----------------

def test_alerts_card_hidden_without_keys(web, fake_wa):
    login(web, fake_wa, OWNER)
    more = web.get("/app/more").text
    assert 'id="install"' in more and 'id="alerts"' not in more


def test_owner_turns_alerts_on_and_gets_them(web, fake_wa, db, vapid, push_service):
    sent, _ = push_service
    login(web, fake_wa, OWNER)
    more = web.get("/app/more").text
    assert 'id="alerts"' in more and webpush.public_key_b64(vapid) in more
    phone = Phone()
    assert web.post("/app/push/subscribe", data=phone.form(page_csrf(web))).status_code == 204
    b = biz(db)
    assert db.scalar(select(PushSubscription).where(PushSubscription.business_id == b.id)) is not None

    Outbox(db, fake_wa).notify_owner(b, "New enquiry: Ramesh  wants 20 bags\ncement")
    assert len(sent) == 1
    req = sent[0]
    assert str(req.url) == FCM and req.headers["Content-Encoding"] == "aes128gcm"
    assert req.headers["Authorization"].startswith("vapid t=")
    msg = phone.decrypt(req.content)
    assert msg == {"title": "Sri Lakshmi Stores", "body": "New enquiry: Ramesh wants 20 bags cement", "url": "/app"}
    assert "New enquiry" in fake_wa.texts(OWNER)[-1]  # WhatsApp alert still goes out


def test_logout_stops_alerts(web, fake_wa, db, vapid, push_service):
    sent, _ = push_service
    login(web, fake_wa, OWNER)
    web.post("/app/push/subscribe", data=Phone().form(page_csrf(web)))
    web.post("/logout", data={"csrf": page_csrf(web)}, follow_redirects=False)
    Outbox(db, fake_wa).notify_owner(biz(db), "Payment received")
    assert sent == []


def test_gone_subscription_is_deleted(web, fake_wa, db, vapid, push_service):
    sent, status = push_service
    login(web, fake_wa, OWNER)
    web.post("/app/push/subscribe", data=Phone().form(page_csrf(web)))
    status["code"] = 410
    Outbox(db, fake_wa).notify_owner(biz(db), "hello")
    assert len(sent) == 1 and db.scalar(select(PushSubscription)) is None


def test_push_service_down_does_not_break_the_bot(web, fake_wa, db, vapid, monkeypatch):
    def boom(request):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(push, "_client", httpx.Client(transport=httpx.MockTransport(boom)))
    login(web, fake_wa, OWNER)
    web.post("/app/push/subscribe", data=Phone().form(page_csrf(web)))
    Outbox(db, fake_wa).notify_owner(biz(db), "hello")
    assert "hello" in fake_wa.texts(OWNER)[-1]
    assert db.scalar(select(PushSubscription)).failures == 1


def test_subscribe_refuses_bad_input(web, fake_wa, db, vapid):
    login(web, fake_wa, OWNER)
    csrf = page_csrf(web)
    assert web.post("/app/push/subscribe", data=Phone("https://169.254.169.254/x").form(csrf)).status_code == 400
    bad_key = Phone().form(csrf) | {"p256dh": b64u(b"\x04" + b"\x01" * 64)}  # not a point on the curve
    assert web.post("/app/push/subscribe", data=bad_key).status_code == 400
    no_csrf = Phone().form("")
    assert web.post("/app/push/subscribe", data=no_csrf).status_code == 403
    assert db.scalar(select(PushSubscription)) is None


def test_staff_cannot_turn_on_shop_alerts(web, fake_wa, db, vapid):
    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"name": "Ravi", "phone": STAFF[2:], "csrf": page_csrf(web, "/app/staff")})
    login(web, fake_wa, STAFF)
    assert 'id="alerts"' not in web.get("/app/more").text
    assert web.post("/app/push/subscribe", data=Phone().form(page_csrf(web))).status_code == 403


def test_turn_alerts_off(web, fake_wa, db, vapid, push_service):
    sent, _ = push_service
    login(web, fake_wa, OWNER)
    phone = Phone()
    web.post("/app/push/subscribe", data=phone.form(page_csrf(web)))
    r = web.post("/app/push/unsubscribe", data={"endpoint": phone.endpoint, "csrf": page_csrf(web)})
    assert r.status_code == 204
    Outbox(db, fake_wa).notify_owner(biz(db), "hello")
    assert sent == [] and db.scalar(select(PushSubscription)) is None


# ---------------- install, share, camera ----------------

def test_manifest_is_installable_with_shortcuts_and_share_target(web):
    m = web.get("/manifest.webmanifest").json()
    assert m["id"] == "/app" and m["display"] == "standalone"
    assert any(i.get("purpose") == "maskable" for i in m["icons"])
    assert {s["url"] for s in m["shortcuts"]} >= {"/app/bills/new", "/app/customers"}
    st = m["share_target"]
    assert st["action"] == "/app/share-in" and st["method"] == "POST" and st["params"]["files"][0]["name"] == "file"


def test_service_worker_handles_share_and_push(web):
    sw = web.get("/sw.js").text
    assert "/app/share-in" in sw and 'addEventListener("push"' in sw and "notificationclick" in sw


def test_share_in_page(web, fake_wa):
    login(web, fake_wa, OWNER)
    page = web.get("/app/share-in").text
    assert 'action="/app/import"' in page and "data-shared-file" in page
    # Without the service worker the POST lands on the server, which reads nothing and shows the page.
    r = web.post("/app/share-in", files={"file": ("a.jpg", b"x", "image/jpeg")}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/app/share-in?none=1")


def test_share_in_needs_login(web):
    web.cookies.clear()
    assert web.get("/app/share-in", follow_redirects=False).headers["location"] == "/login"


def test_camera_and_share_hooks_on_pages(web, fake_wa, db, monkeypatch):
    from app.main import app
    from app.web.pages import get_bill_ai

    monkeypatch.setattr(get_settings(), "wa_display_number", "919000000000")
    app.dependency_overrides[get_bill_ai] = lambda: object()
    try:
        login(web, fake_wa, OWNER)
        assert "data-camera=" in web.get("/app/customers/scan").text
        assert "data-camera=" in web.get("/app/bills/photo").text
    finally:
        app.dependency_overrides.pop(get_bill_ai, None)
    page = web.get("/app/pricelist").text
    assert "data-share-url=" in page and "https://wa.me/?text=" in page


# ---------------- BizSaathi's own contact ----------------

def test_support_contact_hidden_until_set(web):
    assert "Need help?" not in web.get("/login").text


def test_support_contact_on_login_more_privacy(web, fake_wa, monkeypatch):
    monkeypatch.setattr(get_settings(), "support_email", "help@example.com")
    monkeypatch.setattr(get_settings(), "support_phone", "98765 43210")
    for page in (web.get("/login").text, web.get("/privacy").text):
        assert "https://wa.me/919876543210" in page and "tel:+919876543210" in page
        assert "mailto:help@example.com" in page and "+91 98765 43210" in page
    login(web, fake_wa, OWNER)
    assert "mailto:help@example.com" in web.get("/app/more").text


def test_support_contact_ignores_bad_values(web, monkeypatch):
    monkeypatch.setattr(get_settings(), "support_email", "not-an-email")
    monkeypatch.setattr(get_settings(), "support_phone", "12345")
    assert "Need help?" not in web.get("/login").text
