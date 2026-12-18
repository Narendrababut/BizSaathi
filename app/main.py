import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.billing.webhook import router as billing_router
from app.config import get_settings
from app.db import init_db
from app.internal import router as internal_router
from app.payments.upi import router as pay_router
from app.shop_page import router as shop_router
from app.web.admin import router as admin_router
from app.web.assistant import router as assistant_router
from app.web.auth import router as web_auth_router
from app.web.bill_design import router as bill_design_router
from app.web.books import router as books_router
from app.web.card import owner_router as card_owner_router
from app.web.card import router as card_router
from app.web.catalog import router as catalog_router
from app.web.expenses import router as expenses_router
from app.web.growth import router as growth_router
from app.web.imports import router as import_router
from app.web.labels import router as labels_router
from app.web.legal import router as legal_router
from app.web.orderlists import router as orderlists_router
from app.web.pages import router as web_router
from app.web.phone import router as phone_router
from app.web.places import router as places_router
from app.web.prices import router as prices_router
from app.web.promote import router as promote_router
from app.web.public import SecurityHeaders
from app.web.public import router as web_public_router
from app.web.purchases import router as purchases_router
from app.web.quotes import router as quotes_router
from app.web.reports import router as reports_router
from app.web.stock_count import router as stock_count_router
from app.web.voice import router as voice_router
from app.web.wanted import router as wanted_router
from app.whatsapp.webhook import router as whatsapp_router

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    import asyncio

    from app.engines import bills

    if bills.UNICODE:  # the bold PDF font takes seconds to make: make it now, not inside the first bill's Save
        asyncio.get_running_loop().run_in_executor(None, bills._bold_font)
    task = None
    interval = get_settings().tick_interval
    if interval > 0:
        from app.ticker import run_forever

        task = asyncio.create_task(run_forever(interval))
    yield
    if task:
        task.cancel()


def docs_urls(env: str) -> dict:
    """API docs only on a developer's machine: on staging/production they listed every endpoint to anyone (test pass
    2026-12-18)."""
    on = env == "dev"
    return {"docs_url": "/docs" if on else None, "redoc_url": "/redoc" if on else None,
            "openapi_url": "/openapi.json" if on else None}


app = FastAPI(title="BizSaathi", lifespan=lifespan, **docs_urls(get_settings().env))
app.include_router(whatsapp_router)
app.include_router(pay_router)
app.include_router(internal_router)
app.include_router(billing_router)
app.include_router(shop_router)
app.include_router(card_router)
app.include_router(web_auth_router)
app.include_router(growth_router)
app.include_router(web_router)
app.include_router(phone_router)
app.include_router(card_owner_router)
app.include_router(labels_router)
app.include_router(catalog_router)
app.include_router(books_router)
app.include_router(purchases_router)
app.include_router(orderlists_router)
app.include_router(wanted_router)
app.include_router(stock_count_router)
app.include_router(prices_router)
app.include_router(expenses_router)
app.include_router(quotes_router)
app.include_router(reports_router)
app.include_router(places_router)
app.include_router(bill_design_router)
app.include_router(import_router)
app.include_router(promote_router)
app.include_router(voice_router)
app.include_router(assistant_router)
app.include_router(admin_router)
app.include_router(web_public_router)
app.include_router(legal_router)
app.add_middleware(SecurityHeaders)


@app.exception_handler(StarletteHTTPException)
async def _page_errors(request: Request, exc: StarletteHTTPException):
    """A staff member who opens an owner-only page in the web app (a link, an old bookmark, a Save they can't do)
    gets Home with the message, not a raw {"detail": ...} page. API callers and other errors are unchanged."""
    if exc.status_code == 403 and request.url.path.startswith("/app") and "text/html" in request.headers.get(
            "accept", "") and isinstance(exc.detail, str):
        from app.web.deps import back

        dest = back("/app", exc.detail)
        return RedirectResponse(dest.headers["Location"], status_code=303)
    return await http_exception_handler(request, exc)
app.mount("/static/web", StaticFiles(directory=Path(__file__).parent / "web" / "static"), name="web-static")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "env": get_settings().env}
