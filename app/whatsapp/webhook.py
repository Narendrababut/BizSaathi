import json
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal, get_session
from app.models import MessageLog
from app.whatsapp.client import WhatsAppClient
from app.whatsapp.signature import verify_signature

log = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp"])

# Week-1 placeholder reply. Replaced by the onboarding agent in weeks 2–3.
WELCOME = (
    "Namaste! 🙏 This is BizSaathi, your business assistant on WhatsApp. "
    "We're getting ready to launch — we'll message you soon."
)


def get_wa_client() -> WhatsAppClient:
    return WhatsAppClient()


@router.get("")
def verify(
    mode: str = Query(alias="hub.mode"),
    token: str = Query(alias="hub.verify_token"),
    challenge: str = Query(alias="hub.challenge"),
) -> Response:
    """Meta calls this once when the webhook URL is registered."""
    if mode == "subscribe" and token == get_settings().wa_verify_token:
        return Response(content=challenge, media_type="text/plain")
    raise HTTPException(status_code=403, detail="verification failed")


@router.post("")
async def receive(
    request: Request,
    background: BackgroundTasks,
    session: Session = Depends(get_session),
    wa: WhatsAppClient = Depends(get_wa_client),
) -> dict[str, str]:
    raw = await request.body()
    secret = get_settings().wa_app_secret
    if secret and not verify_signature(raw, request.headers.get("X-Hub-Signature-256"), secret):
        raise HTTPException(status_code=401, detail="bad signature")

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail="invalid json") from e

    for value in _values(payload):
        for msg in value.get("messages", []):
            if _record_inbound(session, msg):
                background.add_task(_reply, wa, msg["from"])
        for st in value.get("statuses", []):
            _record_status(session, st)

    # Always 200 quickly so Meta doesn't retry; real work runs in the background.
    return {"status": "ok"}


def _values(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        change.get("value", {})
        for entry in payload.get("entry", [])
        for change in entry.get("changes", [])
        if change.get("field") == "messages"
    ]


def _record_inbound(session: Session, msg: dict[str, Any]) -> bool:
    """Store an inbound message. Returns False if this message id was already processed."""
    kind = msg.get("type", "unknown")
    body = msg.get("text", {}).get("body") if kind == "text" else None
    session.add(MessageLog(
        direction="in", wa_message_id=msg["id"], peer_wa_id=msg["from"], kind=kind, body=body,
    ))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        log.info("duplicate inbound message %s ignored", msg["id"])
        return False
    return True


def _record_status(session: Session, st: dict[str, Any]) -> None:
    row = session.scalar(select(MessageLog).where(MessageLog.wa_message_id == st.get("id")))
    if row is not None:
        row.status = st.get("status", row.status)
        session.commit()


def _reply(wa: WhatsAppClient, to: str) -> None:
    try:
        result = wa.send_text(to, WELCOME)
        wa_id = result.get("messages", [{}])[0].get("id")
        status = "sent"
    except Exception:
        log.exception("reply to %s failed", to)
        wa_id, status = None, "failed"
    with SessionLocal() as s:
        s.add(MessageLog(
            direction="out", wa_message_id=None if wa_id == "dry-run" else wa_id,
            peer_wa_id=to, kind="text", body=WELCOME, status=status,
        ))
        s.commit()
