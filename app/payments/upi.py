"""UPI payment links. WhatsApp buttons need https, so 'Pay now' opens /pay/<token>, which opens the UPI app."""

import html
import secrets
from datetime import timedelta
from urllib.parse import quote, urlencode

import segno
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Business, Contact, PayLink, utcnow
from app.money import format_inr

router = APIRouter(tags=["pay"])
LINK_TTL = timedelta(days=30)  # the page shows the shop's UPI ID and the amount due; don't keep it up forever


def upi_uri(vpa: str, payee: str, amount_paise: int, note: str) -> str:
    rupees, p = divmod(amount_paise, 100)
    q = urlencode({"pa": vpa, "pn": payee[:50], "am": f"{rupees}.{p:02d}", "cu": "INR", "tn": note[:50]},
                  quote_via=quote)
    return f"upi://pay?{q}"


def create_paylink(session: Session, business: Business, contact: Contact, amount_paise: int) -> PayLink:
    link = PayLink(token=secrets.token_urlsafe(12), business_id=business.id, contact_id=contact.id,
                   amount_paise=amount_paise)
    session.add(link)
    session.flush()
    return link


@router.get("/pay/{token}", response_class=HTMLResponse)
def pay_page(token: str, session: Session = Depends(get_session)) -> HTMLResponse:
    link = session.scalar(select(PayLink).where(PayLink.token == token))
    if link is None or utcnow() - link.created_at > LINK_TTL:
        raise HTTPException(404)  # expired links look like unknown ones
    business = session.get(Business, link.business_id)
    if not business or not business.upi_vpa:
        raise HTTPException(404)
    uri = upi_uri(business.upi_vpa, business.name or "Shop", link.amount_paise, f"{business.name} dues")
    qr = segno.make(uri, error="m").svg_inline(scale=5)
    shop, amount = html.escape(business.name or "Shop"), html.escape(format_inr(link.amount_paise))
    return HTMLResponse(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Pay {shop}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:420px;margin:40px auto;padding:0 20px;text-align:center;color:#222}}
.amt{{font-size:2.4rem;font-weight:700;margin:8px 0 24px}}a.btn{{display:block;background:#0a7d3b;color:#fff;
padding:16px;border-radius:12px;text-decoration:none;font-size:1.2rem;font-weight:600}}
.muted{{color:#666;font-size:.9rem;margin-top:20px}}</style></head><body>
<p>Pay to</p><h1>{shop}</h1><div class="amt">{amount}</div>
<a class="btn" href="{html.escape(uri)}">Pay with any UPI app</a>
<p class="muted">On a computer? Scan this with your phone's UPI app:</p>{qr}
<p class="muted">UPI ID: {html.escape(business.upi_vpa)}<br>Money goes directly to the shop. BizSaathi never holds your money.</p>
</body></html>""")
