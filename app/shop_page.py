"""GET /shop/{code}: printable page with the shop's WhatsApp QR. Scanning it opens WhatsApp with "PRICE <code>"
typed, so retailers get the price list free. Shows only the shop's name and city."""

import html

import segno
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot.pricelist import wa_link
from app.db import get_session
from app.models import Business

router = APIRouter(tags=["shop"])


@router.get("/shop/{code}", response_class=HTMLResponse)
def shop_page(code: str, session: Session = Depends(get_session)) -> HTMLResponse:
    b = session.scalar(select(Business).where(Business.code == code)) if code.isdigit() else None
    if b is None or b.paused:
        raise HTTPException(404)
    link = wa_link(code)
    name, city = html.escape(b.name or "Our shop"), html.escape(b.city or "")
    qr = segno.make(link, error="m").svg_inline(scale=8) if link else ""
    button = f'<a class="btn" href="{html.escape(link)}">Open WhatsApp</a>' if link else ""
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{name} price list</title>
<style>body{{font-family:system-ui,sans-serif;text-align:center;margin:2rem;color:#222}}
.code{{font-size:2rem;font-weight:700;letter-spacing:.1em}}.btn{{display:inline-block;padding:.8rem 1.4rem;
background:#1a7f37;color:#fff;border-radius:.5rem;text-decoration:none;margin:1rem}}
@media print{{.btn{{display:none}}}}</style></head><body>
<h1>{name}</h1><p>{city}</p>
<p>Today's price list on WhatsApp, free. Scan, or send this message:</p>
<p class="code">PRICE {html.escape(code)}</p>{qr}<br>{button}
<p><small>आज की रेट लिस्ट · இன்றைய விலைப் பட்டியல் · ఈరోజు ధరల లిస్ట్</small></p>
</body></html>""")
