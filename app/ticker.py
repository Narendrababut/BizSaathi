"""Built-in scheduler: runs the same tick as POST /internal/tick every TICK_INTERVAL seconds inside the web
process. For hosts whose cron can't run every 5 minutes (DigitalOcean App Platform: 15 minutes minimum).
Safe if it ever overlaps an external tick: jobs are claimed atomically and daily sends are dated."""

import asyncio
import logging

from app.bot.tick import run_tick
from app.db import SessionLocal
from app.models import utcnow
from app.whatsapp.webhook import get_wa_client

log = logging.getLogger(__name__)


def tick_once() -> None:
    with SessionLocal() as session:
        result = run_tick(session, get_wa_client(), utcnow())
    if result.jobs_done or result.jobs_failed:
        log.info("tick: %s", result)


async def run_forever(interval: int) -> None:
    await asyncio.sleep(min(interval, 30))  # let the app finish starting
    while True:
        try:
            await asyncio.to_thread(tick_once)
        except Exception:  # noqa: BLE001 - keep ticking; the next run retries
            log.exception("built-in tick failed")
        await asyncio.sleep(interval)
