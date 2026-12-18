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


# ---------- BizSaathi's own Page + Instagram (founder social posts, app/founder/social.py) ----------
# Same Graph API calls as above, split into steps: Instagram videos (Reels) must finish processing before they
# can be published, so the tick creates the container, checks it on the next run and publishes when FINISHED.

def fb_photo(page_id: str, token: str, image_url: str, message: str, client: httpx.Client | None = None) -> dict:
    r = _call("POST", f"{page_id}/photos", client, url=image_url, message=message, access_token=token)
    return {"id": r.get("id", ""), "post_id": r.get("post_id") or r.get("id", "")}


def fb_video(page_id: str, token: str, video_url: str, description: str, client: httpx.Client | None = None) -> dict:
    r = _call("POST", f"{page_id}/videos", client, file_url=video_url, description=description, access_token=token)
    return {"id": r.get("id", ""), "post_id": r.get("post_id") or ""}


def ig_container(ig_id: str, token: str, caption: str, image_url: str = "", video_url: str = "",
                 client: httpx.Client | None = None) -> str:
    if video_url:
        return _call("POST", f"{ig_id}/media", client, media_type="REELS", video_url=video_url, caption=caption,
                     share_to_feed="true", access_token=token)["id"]
    return _call("POST", f"{ig_id}/media", client, image_url=image_url, caption=caption, access_token=token)["id"]


def ig_status(container_id: str, token: str, client: httpx.Client | None = None) -> str:
    """FINISHED | IN_PROGRESS | ERROR | EXPIRED | PUBLISHED."""
    return _call("GET", container_id, client, fields="status_code", access_token=token).get("status_code", "")


def ig_publish(ig_id: str, container_id: str, token: str, client: httpx.Client | None = None) -> str:
    return _call("POST", f"{ig_id}/media_publish", client, creation_id=container_id, access_token=token).get("id", "")


def _values(data: list[dict]) -> dict[str, int]:
    out = {}
    for m in data:
        vals = m.get("values") or [{}]
        v = vals[-1].get("value", m.get("total_value", {}).get("value"))
        if isinstance(v, int | float):
            out[m.get("name", "")] = int(v)
    return out


def fb_metrics(post_id: str, token: str, client: httpx.Client | None = None) -> dict[str, int]:
    """Views (post_media_view), people reached, reactions, comments, shares. Meta renamed the view metrics in
    2025-26 (post_impressions* deprecated): fall back to the unique-viewers metric alone if the first ask fails."""
    out: dict[str, int] = {}
    for metrics in ("post_media_view,post_total_media_view_unique", "post_total_media_view_unique"):
        try:
            got = _values(_call("GET", f"{post_id}/insights", client, metric=metrics, access_token=token)
                          .get("data", []))
        except SocialError:
            continue
        out["views"] = got.get("post_media_view", got.get("post_total_media_view_unique", 0))
        out["reach"] = got.get("post_total_media_view_unique", 0)
        break
    try:
        r = _call("GET", post_id, client, access_token=token,
                  fields="reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0),shares")
        out["likes"] = int(r.get("reactions", {}).get("summary", {}).get("total_count", 0))
        out["comments"] = int(r.get("comments", {}).get("summary", {}).get("total_count", 0))
        out["shares"] = int(r.get("shares", {}).get("count", 0))
    except SocialError:
        pass
    return out


def ig_metrics(media_id: str, token: str, client: httpx.Client | None = None) -> dict[str, int]:
    for metrics in ("views,reach,likes,comments,shares,saved", "reach,likes,comments,saved"):
        try:
            got = _values(_call("GET", f"{media_id}/insights", client, metric=metrics, access_token=token)
                          .get("data", []))
        except SocialError:
            continue
        return {"views": got.get("views", got.get("reach", 0)), "reach": got.get("reach", 0),
                "likes": got.get("likes", 0), "comments": got.get("comments", 0),
                "shares": got.get("shares", 0), "saves": got.get("saved", 0)}
    return {}


def followers(account_id: str, token: str, client: httpx.Client | None = None) -> int | None:
    try:
        return int(_call("GET", account_id, client, fields="followers_count", access_token=token)
                   .get("followers_count"))
    except (SocialError, TypeError, ValueError):
        return None
