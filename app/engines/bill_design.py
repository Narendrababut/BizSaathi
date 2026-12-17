"""How a shop's bills look (founder: "bill format customise option as per the user requirements").

One Design per shop, kept as JSON in Business.bill_design: which parts are printed, the shop's own words (a heading
for simple bills, a line under the shop name, a contact line, terms, a closing line), a logo and a signature image
(MediaAsset kind "logo" / "sign"), font size and heading colour. bills.render_* and receipt.build read it.

What the law asks for on a tax invoice / bill of supply (Rule 46 / 49: GSTIN, invoice no and date, buyer, HSN, taxable
value, tax split, place of supply, total in words, signatory) is always printed whatever is switched off here: the
switches only add to or trim the shop's own parts and simple bills. Nothing here touches amounts."""

from dataclasses import dataclass, field, fields

from sqlalchemy.orm import object_session

FONTS = {"small": 0.9, "normal": 1.0, "large": 1.15}
COLORS = {"black": (0, 0, 0), "blue": (21, 67, 145), "green": (16, 110, 60), "maroon": (128, 20, 32),
          "purple": (90, 40, 130)}
LIMITS = {"title": 30, "tagline": 80, "contact": 80, "footer": 120, "terms": 500, "sign_label": 40}
TERMS_LINES = 6

# switches: name -> (group, default). Defaults print what bills printed before this page existed (plus the UPI QR).
# On a tax invoice / bill of supply the parts the law needs are printed whatever their switch says (REQUIRED_GST).
PARTS = {
    "logo": ("shop", True),  # logo at the top (when one is uploaded)
    "address": ("shop", True),  # shop address
    "contact": ("shop", True),  # phone / contact line
    "shop_gstin": ("shop", True),  # shop GSTIN on simple bills of a GST shop
    "buyer_name": ("buyer", True),  # "To: <customer>"
    "buyer_phone": ("buyer", False),
    "buyer_address": ("buyer", False),
    "buyer_gstin": ("buyer", True),
    "place_supply": ("buyer", False),  # place of supply on simple bills
    "serial": ("lines", False),  # # column
    "hsn": ("lines", False),  # HSN/SAC column
    "unit": ("lines", True),  # unit after the quantity (pcs, kg)
    "rate": ("lines", True),  # price per unit column
    "discount": ("lines", False),  # discount column (simple bills show the final price)
    "gst_rate": ("lines", False),  # GST % column
    "round_off": ("totals", True),
    "gst_note": ("totals", True),  # "Prices include GST Rs x"
    "tax_split": ("totals", False),  # CGST / SGST / IGST lines under the total of a simple bill
    "words": ("totals", False),  # total in words
    "pay_mode": ("pay", True),  # "Paid by cash / UPI / bank"
    "balance": ("pay", True),  # paid now / balance due
    "upi_id": ("pay", True),  # "Pay by UPI: shop@okaxis" on an unpaid bill
    "upi_qr": ("pay", True),  # UPI QR on an unpaid bill
    "bank": ("pay", True),  # bank details
    "terms": ("end", True),  # the terms text below (when typed)
    "signature": ("end", False),  # signature box on simple bills
    "footer": ("end", True),  # closing line ("Thank you! Visit again")
    "branding": ("end", True),  # "Made with BizSaathi"
}
SHOW = {k: default for k, (_, default) in PARTS.items()}
GROUPS = ("shop", "buyer", "lines", "totals", "pay", "end")
REQUIRED_GST = {"address", "shop_gstin", "buyer_name", "buyer_address", "buyer_gstin", "place_supply", "serial", "hsn",
                "unit", "rate", "discount", "gst_rate", "round_off", "tax_split", "words", "signature"}


@dataclass
class Design:
    title: str = ""  # heading of a simple bill ("Estimate", "Cash memo"); "" = BILL / INVOICE
    tagline: str = ""  # under the shop name ("Electricals & hardware since 1998")
    contact: str = ""  # contact line; "" = the shop's public phone
    terms: str = ""  # printed under the totals, up to TERMS_LINES lines
    footer: str = "Thank you! Visit again"
    sign_label: str = "Authorised signatory"
    font: str = "normal"
    color: str = "black"
    logo_id: int | None = None
    sign_id: int | None = None
    show: dict = field(default_factory=lambda: dict(SHOW))
    logo: bytes | None = None  # image bytes, loaded by of(); not stored in the JSON
    sign: bytes | None = None

    def on(self, part: str, gst_doc: bool = False) -> bool:
        """Is this part printed? gst_doc: on a tax invoice / bill of supply the parts the law needs always are."""
        if gst_doc and part in REQUIRED_GST:
            return True
        return bool(self.show.get(part, SHOW.get(part, False)))

    @property
    def scale(self) -> float:
        return FONTS.get(self.font, 1.0)

    @property
    def rgb(self) -> tuple[int, int, int]:
        return COLORS.get(self.color, COLORS["black"])

    def terms_lines(self) -> list[str]:
        return [x.strip() for x in (self.terms or "").splitlines() if x.strip()][:TERMS_LINES]

    def to_json(self) -> dict:
        out = {f.name: getattr(self, f.name) for f in fields(self) if f.name not in ("logo", "sign")}
        out["show"] = {k: bool(self.show.get(k, d)) for k, d in SHOW.items()}
        return out


def _text(value, key: str) -> str:
    s = str(value or "").replace("\r", "")
    if key != "terms":
        s = " ".join(s.split())
    return s[:LIMITS[key]].strip()


def clean(raw: dict | None) -> Design:
    """A Design from stored JSON or a form's values: unknown keys dropped, texts trimmed to their limits."""
    raw = raw if isinstance(raw, dict) else {}
    d = Design()
    for key in LIMITS:
        if key in raw:
            setattr(d, key, _text(raw.get(key), key))
    d.font = raw.get("font") if raw.get("font") in FONTS else "normal"
    d.color = raw.get("color") if raw.get("color") in COLORS else "black"
    for key in ("logo_id", "sign_id"):
        try:
            setattr(d, key, int(raw[key]) if raw.get(key) else None)
        except (TypeError, ValueError):
            setattr(d, key, None)
    show = raw.get("show") if isinstance(raw.get("show"), dict) else {}
    d.show = {k: bool(show.get(k, default)) for k, default in SHOW.items()}
    return d


def of(business, load_images: bool = True) -> Design:
    """The shop's design, with its logo/signature bytes when the business row is in a session."""
    d = clean(getattr(business, "bill_design", None))
    if load_images:
        load(d, business)
    return d


def load(d: Design, business) -> Design:
    from app.models import MediaAsset

    db = object_session(business) if business is not None else None
    for key, kind in (("logo_id", "logo"), ("sign_id", "sign")):
        asset_id = getattr(d, key)
        a = db.get(MediaAsset, asset_id) if db is not None and asset_id else None
        ok = a is not None and a.business_id == business.id and a.kind == kind
        setattr(d, kind, a.data if ok else None)
    return d


def from_form(form, current: Design) -> Design:
    """The page's form -> Design (images stay as they are; uploads are handled by the web page)."""
    raw = {key: form.get(key, "") for key in LIMITS}
    raw.update(font=form.get("font"), color=form.get("color"), logo_id=current.logo_id, sign_id=current.sign_id,
               show={k: form.get(f"show_{k}") == "1" for k in SHOW})
    return clean(raw)


def prepare_image(data: bytes, kind: str) -> bytes | None:
    """An uploaded logo / signature: EXIF dropped, transparency on white, at most 600 px, PNG. None if unusable."""
    import io

    from PIL import Image, ImageOps

    if not data or len(data) > 5 * 1024 * 1024:
        return None
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in ("JPEG", "PNG", "WEBP"):
                return None
            im = ImageOps.exif_transpose(im).convert("RGBA")
            white = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(white, im).convert("RGB")
            bbox = ImageOps.invert(im.convert("L")).getbbox()  # trim the white border around it
            if bbox:
                im = im.crop(bbox)
            im.thumbnail((600, 600 if kind == "logo" else 240))
            out = io.BytesIO()
            im.save(out, "PNG")
            return out.getvalue()
    except (OSError, Image.DecompressionBombError, ValueError):
        return None


def thermal(data: bytes, dots: int, max_h: int) -> "object":
    """A logo / signature as a 1-bit image for a thermal printer, at most 2/3 of the paper wide, centred."""
    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("L")
        im.thumbnail((dots * 2 // 3, max_h))
        bw = im.convert("1")  # Floyd-Steinberg dither
    out = Image.new("1", (dots, bw.height), 1)
    out.paste(bw, ((dots - bw.width) // 2, 0))
    return out
