"""Post an offer poster to the owner's own Facebook Page and Instagram business account (Meta Graph API).
Needs META_APP_ID / META_APP_SECRET and Meta app review (pages_manage_posts, instagram_content_publish).
The owner connects once and approves every post; we never post on our own."""

import logging
from urllib.parse import urlencode

import httpx

from app.config import get_settings

log = logging.getLogger(__name__)
SCOPES = "pages_show_list,pages_read_engagement,pages_manage_posts,instagram_basic,instagram_content_publish"


class SocialError(Exception):
    pass


def enabled() -> bool:
    s = get_settings()
    return bool(s.meta_app_id and s.meta_app_secret)


def _graph(path: str) -> str:
    return f"https://graph.facebook.com/{get_settings().wa_graph_version}/{path}"


def redirect_uri() -> str:
    return f"{get_settings().public_base_url}/app/social/callback"


def connect_url(state: str) -> str:
    s = get_settings()
    return (f"https://www.facebook.com/{s.wa_graph_version}/dialog/oauth?"
            + urlencode({"client_id": s.meta_app_id, "redirect_uri": redirect_uri(), "state": state,
                         "scope": SCOPES, "response_type": "code"}))


def _call(method: str, path: str, client: httpx.Client | None = None, **params) -> dict:
    c = client or httpx.Client(timeout=30)
    try:
        r = c.request(method, _graph(path), params=params if method == "GET" else None,
                      data=params if method != "GET" else None)
    except httpx.HTTPError as e:
        raise SocialError(f"network: {e}") from e
    if r.status_code >= 400:
        raise SocialError(f"{r.status_code}: {r.text[:300]}")
    return r.json()


def accounts_from_code(code: str, client: httpx.Client | None = None) -> list[dict]:
    """OAuth code -> the owner's Pages (with page tokens) and linked Instagram business accounts.
    Returns [{"network", "account_id", "name", "token"}]."""
    s = get_settings()
    short = _call("GET", "oauth/access_token", client, client_id=s.meta_app_id, client_secret=s.meta_app_secret,
                  redirect_uri=redirect_uri(), code=code)["access_token"]
    long = _call("GET", "oauth/access_token", client, grant_type="fb_exchange_token", client_id=s.meta_app_id,
                 client_secret=s.meta_app_secret, fb_exchange_token=short)["access_token"]
    pages = _call("GET", "me/accounts", client, access_token=long,
                  fields="id,name,access_token,instagram_business_account{id,username}").get("data", [])
    out = []
    for p in pages[:1]:  # one Page per shop for now
        out.append({"network": "facebook", "account_id": p["id"], "name": p.get("name"), "token": p["access_token"]})
        ig = p.get("instagram_business_account")
        if ig:
            out.append({"network": "instagram", "account_id": ig["id"], "name": ig.get("username"),
                        "token": p["access_token"]})
    return out


def post(network: str, account_id: str, token: str, image_url: str, caption: str,
         client: httpx.Client | None = None) -> str:
    """Returns the post id."""
    if network == "facebook":
        return _call("POST", f"{account_id}/photos", client, url=image_url, caption=caption,
                     access_token=token).get("id", "")
    if network == "instagram":
        created = _call("POST", f"{account_id}/media", client, image_url=image_url, caption=caption,
                        access_token=token)["id"]
        done = _call("POST", f"{account_id}/media_publish", client, creation_id=created, access_token=token)
        return done.get("id", "")
    raise SocialError(f"unknown network {network}")
