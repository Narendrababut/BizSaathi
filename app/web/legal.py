"""Pages Google Play asks for: Digital Asset Links for the Android app, terms, and account deletion.

The Android app (android/) is a Trusted Web Activity: Chrome shows these same pages full screen once
/.well-known/assetlinks.json names the app's package and signing keys. Account deletion: Play wants a way to ask
for it inside the app (/app/settings/delete, owner only) and a public page that explains it (/delete-account).
Deleting a shop touches every table, so the request becomes a founder ticket; nothing is deleted here.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot.outbox import Outbox
from app.config import get_settings
from app.dates import to_ist
from app.db import get_session
from app.models import SupportTicket
from app.web.deps import Viewer, audit, back, csrf_ok, fail, get_now, owner_viewer, render, shop_viewer
from app.whatsapp.webhook import get_wa_client

router = APIRouter(tags=["web-legal"])
DELETE_CATEGORY = "account_delete"


def fingerprints() -> list[str]:
    raw = get_settings().android_cert_sha256
    return [f.strip().upper() for f in raw.split(",") if f.strip()]


@router.get("/.well-known/assetlinks.json")
def assetlinks():
    """Lets the Play app open BizSaathi full screen (no address bar). Empty list = no app trusted."""
    prints = fingerprints()
    body = [] if not prints else [{
        "relation": ["delegate_permission/common.handle_all_urls"],
        "target": {"namespace": "android_app", "package_name": get_settings().android_package,
                   "sha256_cert_fingerprints": prints}}]
    return JSONResponse(body, headers={"Cache-Control": "public, max-age=3600"})


@router.get("/terms")
def terms(request: Request):
    return render(request, "terms.html", None)


@router.get("/delete-account")
def delete_account_info(request: Request):
    return render(request, "delete_account.html", None)


def _pending(db: Session, business_id: int) -> SupportTicket | None:
    return db.scalar(select(SupportTicket).where(SupportTicket.business_id == business_id,
                                                 SupportTicket.category == DELETE_CATEGORY,
                                                 SupportTicket.status == "open"))


@router.get("/app/settings/delete")
def delete_page(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    t = _pending(db, v.business.id)
    day = to_ist(t.created_at).strftime("%d %b %Y") if t else None
    return render(request, "delete_request.html", v, pending=day, tab="more", back_to="/app/settings")


async def _owner_post(v: Viewer = Depends(csrf_ok)) -> Viewer:
    return owner_viewer(shop_viewer(v))


@router.post("/app/settings/delete")
def delete_request(confirm: str = Form(""), reason: str = Form(""), v: Viewer = Depends(_owner_post),
                   db: Session = Depends(get_session), now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    if confirm != "1":
        raise fail("/app/settings/delete", v.t("del_need_tick"))
    b = v.business
    if _pending(db, b.id) is None:
        reason = " ".join(reason.split())[:250]
        db.add(SupportTicket(business_id=b.id, category=DELETE_CATEGORY, needs_founder=True,
                             summary=f"Delete account: {b.name or b.id}"[:300], details=reason or None,
                             created_at=now))
        audit(db, v, "account_delete_requested", reason, now)
        founder = get_settings().founder_wa_id
        if founder:
            Outbox(db, wa, now).notify(founder, f"🗑 Delete account asked — {b.name} (#{b.id}, +{b.owner_wa_id})"
                                                f"{': ' + reason if reason else ''}", None, "en")
        db.commit()
    raise back("/app/settings/delete", v.t("del_sent"))
