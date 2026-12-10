"""Endpoints for Cloud Scheduler. Protected by a shared token header (set TICK_TOKEN)."""

import hmac
from dataclasses import asdict

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.bot.tick import run_tick
from app.config import get_settings
from app.db import get_session
from app.models import utcnow
from app.whatsapp.client import WhatsAppClient
from app.whatsapp.webhook import get_wa_client

router = APIRouter(prefix="/internal", tags=["internal"])


@router.post("/tick")
def tick(
    x_tick_token: str = Header(default=""),
    session: Session = Depends(get_session),
    wa: WhatsAppClient = Depends(get_wa_client),
) -> dict:
    expected = get_settings().tick_token
    if not expected or not hmac.compare_digest(x_tick_token, expected):
        raise HTTPException(status_code=403)
    return asdict(run_tick(session, wa, utcnow()))
