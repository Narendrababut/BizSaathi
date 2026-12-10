"""POST /webhooks/razorpay: signed (HMAC-SHA256 of the raw body, header X-Razorpay-Signature), each event once."""

import hashlib
import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.billing.provider import RazorpayProvider
from app.billing.service import apply_event, record_event
from app.bot.outbox import Outbox
from app.config import get_settings
from app.db import get_session
from app.models import utcnow
from app.whatsapp.client import WhatsAppClient
from app.whatsapp.webhook import get_wa_client

log = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks/razorpay", tags=["billing"])


@router.post("")
async def receive(request: Request, session: Session = Depends(get_session),
                  wa: WhatsAppClient = Depends(get_wa_client)) -> dict[str, str]:
    raw = await request.body()
    if not get_settings().razorpay_webhook_secret:
        raise HTTPException(status_code=503, detail="billing webhook not configured")
    if not RazorpayProvider().verify_webhook(raw, request.headers.get("X-Razorpay-Signature")):
        raise HTTPException(status_code=401, detail="bad signature")
    try:
        event = json.loads(raw)
    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail="invalid json") from e
    event_id = request.headers.get("X-Razorpay-Event-Id") or hashlib.sha256(raw).hexdigest()
    if not record_event(session, "razorpay", event_id):
        return {"status": "duplicate"}
    result = apply_event(session, Outbox(session, wa, utcnow()), "razorpay", event, utcnow())
    log.info("razorpay %s -> %s", event.get("event"), result)
    return {"status": result}
