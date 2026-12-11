"""Public web bits: app manifest, service worker, privacy notice, security headers, public media for social posts."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from app.db import get_session
from app.models import MediaAsset
from app.web.deps import render

router = APIRouter(tags=["web-public"])
STATIC = Path(__file__).parent / "static"
WEB_PREFIXES = ("/app", "/admin", "/login", "/logout", "/privacy", "/static/web", "/sw.js", "/manifest.webmanifest")
CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self'; script-src 'self'; "
       "connect-src 'self'; frame-ancestors 'none'; form-action 'self' https://*.razorpay.com https://rzp.io "
       "https://www.facebook.com; base-uri 'none'; object-src 'none'")


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        resp = await call_next(request)
        if request.url.path.startswith(WEB_PREFIXES):
            resp.headers["Content-Security-Policy"] = CSP
            resp.headers["X-Frame-Options"] = "DENY"
            resp.headers["X-Content-Type-Options"] = "nosniff"
            resp.headers["Referrer-Policy"] = "same-origin"
            resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            if request.url.path.startswith(("/app", "/admin")):
                resp.headers["Cache-Control"] = "no-store"  # shop data never stays in browser caches
        return resp


@router.get("/manifest.webmanifest")
def manifest():
    return JSONResponse({
        "name": "BizSaathi", "short_name": "BizSaathi", "start_url": "/app", "scope": "/", "display": "standalone",
        "background_color": "#f6f8f7", "theme_color": "#0b7a4b",
        "icons": [{"src": "/static/web/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/static/web/icon-512.png", "sizes": "512x512", "type": "image/png"}],
    }, media_type="application/manifest+json")


@router.get("/sw.js")
def service_worker():
    return FileResponse(STATIC / "sw.js", media_type="text/javascript", headers={"Service-Worker-Allowed": "/"})


@router.get("/privacy")
def privacy(request: Request, lang: str = "en"):
    return render(request, "privacy.html", None, lang=lang if lang in ("en", "hi", "ta", "te") else "en")


@router.get("/m/{token}")
def public_media(token: str, db: Session = Depends(get_session)):
    """Only media the owner chose to post publicly (posters for Facebook/Instagram). Unguessable token."""
    asset = db.scalar(select(MediaAsset).where(MediaAsset.token == token, MediaAsset.public.is_(True)))
    if asset is None:
        raise HTTPException(404)
    return Response(asset.data, media_type=asset.mime, headers={"Cache-Control": "public, max-age=86400"})
