import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.billing.webhook import router as billing_router
from app.config import get_settings
from app.db import init_db
from app.internal import router as internal_router
from app.payments.upi import router as pay_router
from app.shop_page import router as shop_router
from app.whatsapp.webhook import router as whatsapp_router

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="BizSaathi", lifespan=lifespan)
app.include_router(whatsapp_router)
app.include_router(pay_router)
app.include_router(internal_router)
app.include_router(billing_router)
app.include_router(shop_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "env": get_settings().env}
