"""Web Push to the owner's phone (browser notifications), with no extra dependencies.

RFC 8291 (message encryption, aes128gcm) + RFC 8292 (VAPID) on top of `cryptography`, sent with httpx.
Only push-service hosts we know are ever contacted: the endpoint comes from the browser, so an open list would let
anyone make our server POST to an address of their choice (SSRF).
"""

import base64
import json
import logging
import os
import time
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

log = logging.getLogger(__name__)

# Chrome / Samsung Internet / Edge on Android use FCM; Firefox uses Mozilla's service; others for completeness.
PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com")
PUSH_SUFFIXES = (".notify.windows.com", ".push.apple.com")
RECORD_SIZE = 4096


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(text: str) -> bytes:
    text = text.strip()
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def endpoint_ok(endpoint: str) -> bool:
    try:
        parts = urlsplit(endpoint)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    return (parts.scheme == "https" and parts.port in (None, 443) and len(endpoint) <= 500
            and (host in PUSH_HOSTS or host.endswith(PUSH_SUFFIXES)))


def keys_ok(p256dh: str, auth: str) -> bool:
    try:
        pub, secret = unb64u(p256dh), unb64u(auth)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub)
    except (ValueError, TypeError):
        return False
    return len(pub) == 65 and len(secret) == 16


def _hmac(key: bytes, data: bytes) -> bytes:
    h = hmac.HMAC(key, hashes.SHA256())
    h.update(data)
    return h.finalize()


def encrypt(plaintext: bytes, p256dh: str, auth: str, *, salt: bytes | None = None,
            sender_private: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """One aes128gcm record (RFC 8291 section 3). salt/sender_private only fixed in tests (RFC test vector)."""
    ua_public = unb64u(p256dh)
    auth_secret = unb64u(auth)
    salt = salt or os.urandom(16)
    as_private = sender_private or ec.generate_private_key(ec.SECP256R1())
    as_public = as_private.public_key().public_bytes(serialization.Encoding.X962,
                                                     serialization.PublicFormat.UncompressedPoint)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    ecdh_secret = as_private.exchange(ec.ECDH(), ua_key)
    prk_key = _hmac(auth_secret, ecdh_secret)
    ikm = _hmac(prk_key, b"WebPush: info\x00" + ua_public + as_public + b"\x01")
    prk = _hmac(salt, ikm)
    cek = _hmac(prk, b"Content-Encoding: aes128gcm\x00\x01")[:16]
    nonce = _hmac(prk, b"Content-Encoding: nonce\x00\x01")[:12]
    if len(plaintext) > RECORD_SIZE - 16 - 1 - 86:
        raise ValueError("push message too long")
    body = AESGCM(cek).encrypt(nonce, plaintext + b"\x02", None)
    header = salt + RECORD_SIZE.to_bytes(4, "big") + bytes([len(as_public)]) + as_public
    return header + body


def load_private_key(value: str) -> ec.EllipticCurvePrivateKey:
    """VAPID_PRIVATE_KEY: raw 32-byte key in base64url (what `python -m app.scripts.vapid_keys` prints) or PEM."""
    value = value.strip().replace("\\n", "\n")
    if value.startswith("-----BEGIN"):
        key = serialization.load_pem_private_key(value.encode(), password=None)
        if not isinstance(key, ec.EllipticCurvePrivateKey):
            raise ValueError("VAPID key must be an EC P-256 key")
        return key
    return ec.derive_private_key(int.from_bytes(unb64u(value), "big"), ec.SECP256R1())


def public_key_b64(private: ec.EllipticCurvePrivateKey) -> str:
    return b64u(private.public_key().public_bytes(serialization.Encoding.X962,
                                                  serialization.PublicFormat.UncompressedPoint))


def vapid_header(endpoint: str, private: ec.EllipticCurvePrivateKey, subject: str, now: float | None = None) -> str:
    parts = urlsplit(endpoint)
    claims = {"aud": f"{parts.scheme}://{parts.netloc}", "exp": int((now or time.time()) + 12 * 3600), "sub": subject}
    signing_input = (b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode()) + "."
                     + b64u(json.dumps(claims, separators=(",", ":")).encode()))
    r, s = decode_dss_signature(private.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256())))
    jwt = signing_input + "." + b64u(r.to_bytes(32, "big") + s.to_bytes(32, "big"))
    return f"vapid t={jwt}, k={public_key_b64(private)}"


class Gone(Exception):
    """The phone unsubscribed or the browser data was cleared: delete the subscription."""


def send(endpoint: str, p256dh: str, auth: str, payload: dict, private: ec.EllipticCurvePrivateKey, subject: str,
         client: httpx.Client | None = None, ttl: int = 24 * 3600) -> None:
    if not endpoint_ok(endpoint):
        raise Gone("endpoint not allowed")
    body = encrypt(json.dumps(payload, ensure_ascii=False).encode(), p256dh, auth)
    headers = {"Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(ttl),
               "Urgency": "normal", "Authorization": vapid_header(endpoint, private, subject)}
    own = client is None
    client = client or httpx.Client(timeout=5)
    try:
        res = client.post(endpoint, content=body, headers=headers)
    finally:
        if own:
            client.close()
    if res.status_code in (404, 410):
        raise Gone(str(res.status_code))
    res.raise_for_status()
