import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.billing.webhook import router as billing_router
from app.config import get_settings
from app.db import init_db
from app.internal import router as internal_router
from app.payments.upi import router as pay_router
from app.shop_page import router as shop_router
from app.web.admin import router as admin_router
from app.web.assistant import router as assistant_router
from app.web.auth import router as web_auth_router
from app.web.books import router as books_router
from app.web.card import owner_router as card_owner_router
from app.web.card import router as card_router
from app.web.catalog import router as catalog_router
from app.web.imports import router as import_router
from app.web.pages import router as web_router
from app.web.phone import router as phone_router
from app.web.places import router as places_router
from app.web.promote import router as promote_router
from app.web.public import SecurityHeaders
from app.web.public import router as web_public_router
from app.web.purchases import router as purchases_router
from app.web.voice import router as voice_router
from app.web.wanted import router as wanted_router
from app.whatsapp.webhook import router as whatsapp_router

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    task = None
    interval = get_settings().tick_interval
    if interval > 0:
        import asyncio

        from app.ticker import run_forever

        task = asyncio.create_task(run_forever(interval))
    yield
    if task:
        task.cancel()


app = FastAPI(title="BizSaathi", lifespan=lifespan)
app.include_router(whatsapp_router)
app.include_router(pay_router)
app.include_router(internal_router)
app.include_router(billing_router)
app.include_router(shop_router)
app.include_router(card_router)
app.include_router(web_auth_router)
app.include_router(web_router)
app.include_router(phone_router)
app.include_router(card_owner_router)
app.include_router(catalog_router)
app.include_router(books_router)
app.include_router(purchases_router)
app.include_router(wanted_router)
app.include_router(places_router)
app.include_router(import_router)
app.include_router(promote_router)
app.include_router(voice_router)
app.include_router(assistant_router)
app.include_router(admin_router)
app.include_router(web_public_router)
app.add_middleware(SecurityHeaders)
app.mount("/static/web", StaticFiles(directory=Path(__file__).parent / "web" / "static"), name="web-static")


@app.get("/")
def root():
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/app")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "env": get_settings().env}
