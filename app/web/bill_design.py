"""/app/settings/bill: the shop's bill design (engines/bill_design.py), owner only.

Switches for every part of a bill, the shop's own words, logo + signature images, text size and heading colour.
Preview draws a made-up sample bill with what is on the form (nothing saved) in any size and style; Save stores
Business.bill_design. Logo / signature are MediaAsset kind "logo" / "sign" of this business only."""

from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.db import get_session
from app.engines import bill_design, bills, gst
from app.models import Bill, Business, Contact
from app.web.deps import Viewer, audit, back, fail, get_now, owner_viewer, render
from app.web.pages import owner_post
from app.web.promote import _asset

router = APIRouter(prefix="/app", tags=["web-bill-design"])
MAX_BYTES = 5 * 1024 * 1024
PAGE = "/app/settings/bill"


def sample(business: Business, now: datetime) -> tuple[Contact, Bill]:
    """A made-up bill (never saved) that has every part a bill can show: HSN, units, a discount, GST when the shop
    charges it, a customer with phone, address and GSTIN, part paid so the balance and the UPI QR show."""
    taxed = gst.charges_gst(business)
    numbered = gst.numbered_doc(business)
    state = business.state_code or "33"
    lines = [gst.LineIn("Ceiling fan 1200 mm", "2", 185000, hsn="8414", unit="pcs", gst_bp=1800,
                        discount=("pct", 500)),
             gst.LineIn("Copper wire 1.5 sq mm", "3", 132000, hsn="8544", unit="coil", gst_bp=1800),
             gst.LineIn("LED bulb 9 W", "10", 9000, hsn="8539", unit="pcs", gst_bp=1200)]
    t = gst.compute(lines, intra=True, taxed=taxed, round_rupee=True if numbered else None)
    contact = Contact(business_id=business.id, name="Ramesh Kumar", wa_id="919876543210",
                      address="12, Gandhi Road, Chennai", company="Sri Ram Electricals")
    buyer = {"name": "Ramesh Kumar", "company": "Sri Ram Electricals", "phone": "919876543210",
             "address": "12, Gandhi Road, Chennai"}
    if taxed:
        buyer["gstin"] = next(g for g in (f"{state}AAACR5055K1Z{c}" for c in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ")
                              if gst.clean_gstin(g))
    bill = Bill(business_id=business.id, contact_id=0, number=101, items=t.lines, total_paise=t.total, paid=False,
                discount_paise=t.discount, taxable_paise=t.taxable, cgst_paise=t.cgst, sgst_paise=t.sgst,
                igst_paise=t.igst, round_off_paise=t.round_off, buyer=buyer, created_at=now,
                paid_now_paise=50000, paid_via="cash")
    if numbered:
        bill.doc_kind = "tax_invoice" if taxed else "bill_of_supply"
        bill.fy = gst.fy_of(now.date())
        bill.invoice_no = gst.invoice_no(business.invoice_prefix or "INV", bill.fy, 101)
        bill.place_of_supply = state
    return contact, bill


def _image_url(d: bill_design.Design, kind: str) -> str:
    return f"{PAGE}/image/{kind}" if getattr(d, f"{kind}_id") and getattr(d, kind) else ""


@router.get("/settings/bill")
def design_page(request: Request, v: Viewer = Depends(owner_viewer)):
    d = bill_design.of(v.business)
    groups = [(g, [(k, k in bill_design.REQUIRED_GST) for k, (gg, _) in bill_design.PARTS.items() if gg == g])
              for g in bill_design.GROUPS]
    return render(request, "bill_design.html", v, tab="more", d=d, groups=groups, limits=bill_design.LIMITS,
                  fonts=list(bill_design.FONTS), colors=list(bill_design.COLORS), logo_url=_image_url(d, "logo"),
                  sign_url=_image_url(d, "sign"), gst_shop=bool(v.business.gstin), sizes=bills.SIZES)


@router.get("/settings/bill/image/{kind}")
def design_image(kind: str, v: Viewer = Depends(owner_viewer)):
    if kind not in ("logo", "sign"):
        raise HTTPException(404, v.t("not_found"))
    data = getattr(bill_design.of(v.business), kind)
    if not data:
        raise HTTPException(404, v.t("not_found"))
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, no-store"})


async def _upload(u: UploadFile | None, kind: str) -> bytes | None | bool:
    """Prepared image bytes; None = nothing chosen; False = not a usable picture."""
    if u is None or not u.filename:
        return None
    return bill_design.prepare_image(await u.read(MAX_BYTES + 1), kind) or False


async def _form_design(request: Request, v: Viewer, logo: UploadFile | None, sign: UploadFile | None
                       ) -> tuple[bill_design.Design, dict]:
    form = await request.form()
    current = bill_design.of(v.business)
    d = bill_design.from_form(form, current)
    d.logo, d.sign = current.logo, current.sign
    new = {"logo": await _upload(logo, "logo"), "sign": await _upload(sign, "sign")}
    for kind in ("logo", "sign"):
        if form.get(f"remove_{kind}") == "1":
            setattr(d, f"{kind}_id", None)
            setattr(d, kind, None)
        elif new[kind]:
            setattr(d, kind, new[kind])
    return d, new


@router.post("/settings/bill")
async def design_save(request: Request, logo: UploadFile | None = File(None), sign: UploadFile | None = File(None),
                      v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                      now: datetime = Depends(get_now)):
    d, new = await _form_design(request, v, logo, sign)
    if new["logo"] is False or new["sign"] is False:
        raise fail(PAGE, v.t("bd_bad_image"))
    for kind in ("logo", "sign"):
        if new[kind]:
            setattr(d, f"{kind}_id", _asset(db, v.business.id, kind, "image/png", new[kind], now).id)
    v.business.bill_design = d.to_json()
    audit(db, v, "bill_design", ", ".join(k for k, on in d.show.items() if on)[:300], now)
    db.commit()
    raise back(PAGE, v.t("bd_saved"))


@router.post("/settings/bill/reset")
async def design_reset(v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                       now: datetime = Depends(get_now)):
    cur = bill_design.of(v.business, load_images=False)
    fresh = bill_design.Design(logo_id=cur.logo_id, sign_id=cur.sign_id)
    v.business.bill_design = fresh.to_json()
    audit(db, v, "bill_design_reset", "", now)
    db.commit()
    raise back(PAGE, v.t("bd_reset_done"))


@router.post("/settings/bill/preview")
async def design_preview(request: Request, logo: UploadFile | None = File(None),
                         sign: UploadFile | None = File(None), v: Viewer = Depends(owner_post),
                         now: datetime = Depends(get_now)):
    """The sample bill with the form's design (not saved), as a PDF in the size and style picked."""
    d, new = await _form_design(request, v, logo, sign)
    if new["logo"] is False or new["sign"] is False:
        raise fail(PAGE, v.t("bd_bad_image"))
    form = await request.form()
    size = form.get("preview_size") if form.get("preview_size") in bills.SIZES else None
    style = form.get("preview_style") if form.get("preview_style") in bills.STYLES else None
    contact, bill = sample(v.business, now)
    pdf = bills.render_pdf(v.business, contact, bill, now, size=size, style=style, design=d)
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": 'inline; filename="Sample.pdf"',
                                                               "Cache-Control": "no-store"})

