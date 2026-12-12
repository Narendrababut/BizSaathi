"""Owner alerts as phone notifications (Web Push), next to the WhatsApp alert. Never raises: a dead phone or a slow
push service must not stop the bot. Off when VAPID keys are not set."""

import logging
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Business, PushSubscription, WebSession, utcnow
from app.web import webpush

log = logging.getLogger(__name__)
MAX_FAILURES = 5
BODY_CHARS = 240
_client: httpx.Client | None = None  # tests put a fake transport here


def enabled() -> bool:
    s = get_settings()
    return bool(s.vapid_public_key and s.vapid_private_key)


def live_subscriptions(session: Session, business_id: int, now: datetime) -> list[PushSubscription]:
    """Only phones whose owner login is still valid: logout / logout-all / expiry ends the alerts too."""
    return list(session.scalars(
        select(PushSubscription).join(WebSession, WebSession.id == PushSubscription.web_session_id)
        .where(PushSubscription.business_id == business_id, WebSession.business_id == business_id,
               WebSession.role == "owner", WebSession.revoked.is_(False), WebSession.expires_at > now)))


def notify_owner(session: Session, business: Business, body: str, url: str = "/app",
                 now: datetime | None = None) -> int:
    """Send to each of the owner's phones that turned alerts on. Returns how many accepted it."""
    if not enabled():
        return 0
    now = now or utcnow()
    subs = live_subscriptions(session, business.id, now)
    if not subs:
        return 0
    s = get_settings()
    try:
        key = webpush.load_private_key(s.vapid_private_key)
    except ValueError:
        log.error("VAPID_PRIVATE_KEY is not a valid P-256 key; phone alerts off")
        return 0
    text = " ".join(body.split())
    short = text[:BODY_CHARS] + ("…" if len(text) > BODY_CHARS else "")
    payload = {"title": business.name or "BizSaathi", "body": short, "url": url if url.startswith("/app") else "/app"}
    ok = 0
    for sub in subs:
        try:
            webpush.send(sub.endpoint, sub.p256dh, sub.auth, payload, key, s.vapid_subject, client=_client)
            sub.failures = 0
            ok += 1
        except webpush.Gone:
            session.delete(sub)
        except Exception:  # noqa: BLE001 - network/push-service trouble: count it, try again next alert
            log.warning("push to business %s failed", business.id, exc_info=True)
            sub.failures += 1
            if sub.failures >= MAX_FAILURES:
                session.delete(sub)
    session.flush()
    return ok
