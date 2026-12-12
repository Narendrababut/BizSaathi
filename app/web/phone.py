"""Phone-app extras for the installed web app (PWA): alerts on/off for this phone, files shared in from other apps."""

from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import bill_photo
from app.bot import push
from app.db import get_session
from app.models import PushSubscription
from app.web.deps import Viewer, audit, back, get_now, render, shop_viewer
from app.web.pages import get_bill_ai, owner_post
from app.web.webpush import endpoint_ok, keys_ok

router = APIRouter(prefix="/app", tags=["web-phone"])


@router.post("/push/subscribe")
async def push_subscribe(endpoint: str = Form(""), p256dh: str = Form(""), auth: str = Form(""),
                         v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                         now: datetime = Depends(get_now)):
    """Called by app.js after the owner allowed notifications. Owner only: alerts are about the whole shop."""
    if not push.enabled() or not endpoint_ok(endpoint) or not keys_ok(p256dh, auth):
        return Response(status_code=400)
    sub = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
    if sub is None:
        sub = PushSubscription(endpoint=endpoint, created_at=now)
        db.add(sub)
    # Same phone, new login (maybe another shop): the alerts follow the current login only.
    sub.business_id, sub.web_session_id = v.business.id, v.row.id
    sub.p256dh, sub.auth, sub.failures = p256dh, auth, 0
    audit(db, v, "push_on", "", now)
    db.commit()
    return Response(status_code=204)


@router.post("/push/unsubscribe")
async def push_unsubscribe(endpoint: str = Form(""), v: Viewer = Depends(owner_post),
                           db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    sub = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == endpoint,
                                                   PushSubscription.business_id == v.business.id))
    if sub is not None:
        db.delete(sub)
        audit(db, v, "push_off", "", now)
        db.commit()
    return Response(status_code=204)


@router.get("/share-in")
def share_in(request: Request, v: Viewer = Depends(shop_viewer), ai=Depends(get_bill_ai)):
    """Where Android's share sheet lands. The service worker keeps the shared file for a moment and app.js puts it
    into the form the owner picks; each form is the normal upload form (CSRF, limits, confirm before saving)."""
    return render(request, "share_in.html", v, tab="more", ai_on=ai is not None, accept=bill_photo.ACCEPT)


@router.post("/share-in")
def share_in_without_worker():
    """Only reached when the service worker is not running (first visit, cleared data). The file is not read."""
    raise back("/app/share-in?none=1")
