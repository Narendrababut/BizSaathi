"""Google sign-in (OpenID Connect, authorization-code flow). The ID token comes straight from Google's token
endpoint over TLS in our own server-side request, which OpenID Connect allows to use without checking its
signature; we still check issuer, audience, expiry, nonce and email_verified."""

import base64
import json
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode

import httpx

from app.config import get_settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # nosec B105 - a URL, not a password
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}


@dataclass
class GoogleId:
    sub: str
    email: str | None
    email_verified: bool
    name: str | None


def enabled() -> bool:
    s = get_settings()
    return bool(s.google_client_id and s.google_client_secret)


def redirect_uri() -> str:
    return get_settings().public_base_url.rstrip("/") + "/login/google/callback"


def auth_url(state: str, nonce: str) -> str:
    q = {"client_id": get_settings().google_client_id, "redirect_uri": redirect_uri(), "response_type": "code",
         "scope": "openid email profile", "state": state, "nonce": nonce, "prompt": "select_account"}
    return f"{AUTH_URL}?{urlencode(q)}"


def _payload(id_token: str) -> dict:
    part = id_token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


def exchange(code: str, nonce: str, now: datetime, post=httpx.post) -> GoogleId | None:
    s = get_settings()
    try:
        r = post(TOKEN_URL, timeout=15, data={"code": code, "client_id": s.google_client_id,
                                              "client_secret": s.google_client_secret,
                                              "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})
        if r.status_code != 200:
            return None
        p = _payload(r.json()["id_token"])
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        return None
    if (p.get("iss") not in ISSUERS or p.get("aud") != s.google_client_id or p.get("nonce") != nonce
            or int(p.get("exp", 0)) <= now.timestamp() or not p.get("sub")):
        return None
    return GoogleId(str(p["sub"]), (p.get("email") or "").lower() or None, p.get("email_verified") is True,
                    p.get("name"))
