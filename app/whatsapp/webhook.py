import json
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot.router import handle_inbound, record_inbound
from app.config import get_settings
from app.db import SessionLocal, get_session
from app.models import MessageLog, utcnow
from app.whatsapp.client import WhatsAppClient
from app.whatsapp.signature import verify_signature

log = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks/whatsapp", tags=["whatsapp"])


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
        names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in value.get("contacts", [])}
        for msg in value.get("messages", []):
            msg = {**msg, "profile_name": names.get(msg.get("from"))}
            if record_inbound(session, msg):
                background.add_task(_process, wa, msg)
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


def _record_status(session: Session, st: dict[str, Any]) -> None:
    row = session.scalar(select(MessageLog).where(MessageLog.wa_message_id == st.get("id")))
    if row is not None:
        row.status = st.get("status", row.status)
        session.commit()


def _process(wa: WhatsAppClient, msg: dict[str, Any]) -> None:
    with SessionLocal() as s:
        handle_inbound(s, wa, msg, utcnow())
