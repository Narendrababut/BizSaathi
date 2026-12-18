"""Public web bits: app manifest, service worker, privacy notice, security headers, public media for social posts."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from app.db import get_session
from app.models import MediaAsset, SocialPost
from app.web.assets import sw_text
from app.web.deps import render

router = APIRouter(tags=["web-public"])
STATIC = Path(__file__).parent / "static"
WEB_PREFIXES = ("/app", "/admin", "/login", "/logout", "/privacy", "/terms", "/delete-account", "/card/",
                "/static/web", "/sw.js", "/manifest.webmanifest")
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
            resp.headers["Permissions-Policy"] = "camera=(self), microphone=(self), bluetooth=(self), geolocation=()"
            if request.url.path.startswith(("/app", "/admin")):
                resp.headers["Cache-Control"] = "no-store"  # shop data never stays in browser caches
        return resp


@router.get("/manifest.webmanifest")
def manifest():
    icon = "/static/web/icon-192.png"
    return JSONResponse({
        "id": "/app", "name": "BizSaathi", "short_name": "BizSaathi", "lang": "en", "dir": "ltr",
        "description": "Customers, dues, GST bills, enquiries and offers for your shop.",
        "start_url": "/app", "scope": "/", "display": "standalone", "orientation": "portrait",
        "background_color": "#f6f8f7", "theme_color": "#0b7a4b", "categories": ["business", "finance", "productivity"],
        "icons": [{"src": "/static/web/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/static/web/icon-512.png", "sizes": "512x512", "type": "image/png"},
                  # The "B" sits inside the middle 80% safe zone, so Android can crop the same file to any shape.
                  {"src": "/static/web/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}],
        # Long-press the home-screen icon.
        "shortcuts": [
            {"name": "New bill", "url": "/app/bills/new", "icons": [{"src": icon, "sizes": "192x192"}]},
            {"name": "Bill from photo", "url": "/app/bills/photo", "icons": [{"src": icon, "sizes": "192x192"}]},
            {"name": "Customers", "url": "/app/customers", "icons": [{"src": icon, "sizes": "192x192"}]},
            {"name": "Enquiries", "url": "/app/leads", "icons": [{"src": icon, "sizes": "192x192"}]},
        ],
        # BizSaathi shows up in Android's share sheet: photos, PDFs and spreadsheets from WhatsApp, Gallery, Files.
        # sw.js catches this POST; app/web/phone.py has the page.
        "share_target": {
            "action": "/app/share-in", "method": "POST", "enctype": "multipart/form-data",
            "params": {"title": "title", "text": "text", "files": [{"name": "file", "accept": [
                "image/jpeg", "image/png", "image/webp", "application/pdf", "text/csv", "text/plain", "text/xml",
                "application/xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "text/vcard", "text/x-vcard", ".pdf", ".xlsx", ".docx", ".csv", ".xml", ".txt", ".vcf"]}]},
        },
        "prefer_related_applications": False,
    }, media_type="application/manifest+json")


@router.get("/sw.js")
def service_worker():
    # no-cache: the phone asks every time, so a deploy reaches it at once (the text names the new files).
    return Response(sw_text(), media_type="text/javascript",
                    headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"})


@router.get("/privacy")
def privacy(request: Request, lang: str = "en"):
    return render(request, "privacy.html", None, lang=lang if lang in ("en", "hi", "ta", "te") else "en")


@router.get("/s/{token}.{ext}")
def social_media(token: str, ext: str, db: Session = Depends(get_session)):
    """Image / video of one of BizSaathi's own posts, for Facebook/Instagram to fetch. Drafts are not served."""
    post = db.scalar(select(SocialPost).where(SocialPost.token == token,
                                              SocialPost.status.in_(("approved", "posting", "posted"))))
    data = None if post is None else post.video if ext == "mp4" else post.image if ext == "png" else None
    if not data:
        raise HTTPException(404)
    return Response(data, media_type="video/mp4" if ext == "mp4" else "image/png",
                    headers={"Cache-Control": "public, max-age=86400"})


@router.get("/m/{token}")
def public_media(token: str, db: Session = Depends(get_session)):
    """Only media the owner chose to post publicly (posters for Facebook/Instagram). Unguessable token."""
    asset = db.scalar(select(MediaAsset).where(MediaAsset.token == token, MediaAsset.public.is_(True)))
    if asset is None:
        raise HTTPException(404)
    return Response(asset.data, media_type=asset.mime, headers={"Cache-Control": "public, max-age=86400"})
