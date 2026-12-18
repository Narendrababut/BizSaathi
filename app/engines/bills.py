"""Bills: totals in plain code (money.py), PDF via fpdf2. PDFs use the bundled Noto fonts (app/promote/fonts, OFL)
with HarfBuzz shaping, so names in Hindi, Tamil and Telugu and the ₹ sign print correctly. If the fonts or uharfbuzz
are missing, PDFs fall back to Helvetica with 'Rs.' and Latin-1 text."""

from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from fpdf import FPDF
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.engines import books, credit, gst, stock
from app.models import Bill, Business, Contact, utcnow
from app.money import format_inr, line_total


def create_bill(session: Session, business: Business, contact: Contact, items: list[dict], paid: bool,
                at: datetime | None = None) -> Bill:
    """items: [{"name", "qty", "price"}] with price in paise. Unpaid bills go to the credit book."""
    lines = [{"name": i["name"], "qty": i["qty"], "price_paise": i["price"],
              "total_paise": line_total(i["qty"], i["price"])} for i in items]
    number = (session.scalar(select(func.max(Bill.number)).where(Bill.business_id == business.id)) or 0) + 1
    exact = sum(x["total_paise"] for x in lines)
    total = gst.to_rupee(exact)  # the final total is rounded to the nearest rupee like every other bill
    bill = Bill(business_id=business.id, contact_id=contact.id, number=number, items=lines,
                total_paise=total, paid=paid, taxable_paise=exact, round_off_paise=total - exact)
    if at is not None:
        bill.created_at = at
    session.add(bill)
    session.flush()
    books.on_bill(session, business, contact, bill, at or bill.created_at)
    stock.on_bill(session, business, bill)
    if not paid:
        credit.add_entry(session, business, contact, "credit", bill.total_paise, f"Bill #{number}", bill_id=bill.id,
                         at=at)
    return bill


def _next_number(session: Session, business: Business) -> int:
    return (session.scalar(select(func.max(Bill.number)).where(Bill.business_id == business.id)) or 0) + 1


def place_of_supply(business: Business, buyer: dict) -> str | None:
    g = buyer.get("gstin")
    return (g[:2] if g else None) or buyer.get("state_code") or business.state_code


PAY_MODES = ("cash", "upi", "bank")


def bill_time(day, now: datetime) -> datetime:
    """The moment a bill dated `day` (IST) is recorded: now for today, else noon IST of that day."""
    from datetime import time

    from app.dates import IST

    if day == to_ist(now).date():
        return now
    return datetime.combine(day, time(12, 0), IST).astimezone(now.tzinfo)


def earliest_bill_date(now: datetime, business: Business | None = None):
    """The oldest date a bill may carry: the 1st of April of last financial year, so bills missed earlier (this
    year or last year, before the books for last year are closed) can still be entered with their real date. Once
    a year is closed (engines/yearend.py), the day after it at the earliest."""
    today = to_ist(now).date()
    start = today.year if today.month >= 4 else today.year - 1
    first = today.replace(year=start - 1, month=4, day=1)
    if business is not None and business.books_closed_upto is not None:
        first = max(first, business.books_closed_upto + timedelta(days=1))
    return first


def date_problem(day, now: datetime, business: Business | None = None) -> str | None:
    """Bills may be dated back to the start of last financial year (missed bills entered late), never in the
    future, and never in a closed year."""
    if business is not None and books.year_closed(business, day):
        return "year_closed_date"
    if day > to_ist(now).date() or day < earliest_bill_date(now):
        return "bad_bill_date"
    return None


def past_month(day, now: datetime) -> bool:
    """The bill is dated in an earlier month than today: its month's GST return may already be filed."""
    today = to_ist(now).date()
    return (day.year, day.month) < (today.year, today.month)


def books_via(mode: str | None) -> str:
    """Where the money lands in the books: UPI and bank transfers go to Bank, cash to Cash."""
    return "bank" if mode in ("upi", "bank") else "cash"


def create_invoice(session: Session, business: Business, contact: Contact, lines: list[gst.LineIn], paid: bool,
                   at: datetime | None = None, bill_discount: int = 0, buyer: dict | None = None,
                   via: str = "cash", paid_now: int = 0) -> Bill:
    """Bill with discounts; a GST tax invoice (CGST+SGST or IGST, FY invoice number) when the shop has a GSTIN.
    All maths in engines/gst.py. paid = paid in full now (via cash | upi | bank). Otherwise the bill goes to the
    credit book, and paid_now (part-payment at the counter) is recorded straight after as a payment."""
    at = at or utcnow()
    buyer = {k: v for k, v in (buyer or {}).items() if v} | {"name": contact.name}
    taxed = gst.charges_gst(business)
    numbered = gst.numbered_doc(business)
    pos = place_of_supply(business, buyer) if numbered else None
    t = gst.compute(lines, bill_discount, intra=(pos == business.state_code), taxed=taxed,
                    round_rupee=True if numbered else None)
    bill = Bill(business_id=business.id, contact_id=contact.id, number=_next_number(session, business),
                items=t.lines, total_paise=t.total, paid=paid, discount_paise=t.discount, taxable_paise=t.taxable,
                cgst_paise=t.cgst, sgst_paise=t.sgst, igst_paise=t.igst, round_off_paise=t.round_off,
                buyer=buyer, created_at=at, paid_via=(via if via in PAY_MODES else "cash") if paid else None)
    if numbered:
        bill.doc_kind = "tax_invoice" if taxed else "bill_of_supply"
        fy = gst.fy_of(to_ist(at).date())
        seq = (session.scalar(select(func.count(Bill.id)).where(Bill.business_id == business.id, Bill.fy == fy))
               or 0) + 1
        bill.fy, bill.place_of_supply = fy, pos
        bill.invoice_no = gst.invoice_no(business.invoice_prefix or "INV", fy, seq)
    session.add(bill)
    session.flush()
    books.on_bill(session, business, contact, bill, at)
    stock.on_bill(session, business, bill)
    if not paid and bill.total_paise > 0:
        note = f"Invoice {bill.invoice_no}" if bill.invoice_no else f"Bill #{bill.number}"
        credit.add_entry(session, business, contact, "credit", bill.total_paise, note, bill_id=bill.id, at=at)
        part = min(max(paid_now, 0), bill.total_paise)
        if part:
            bill.paid_now_paise, bill.paid_via = part, via if via in PAY_MODES else "cash"
            credit.add_entry(session, business, contact, "payment", part, f"Paid at billing ({note}, {bill.paid_via})",
                             at=at, via=books_via(via))
    return bill


FONT_DIR = Path(__file__).resolve().parents[1] / "promote" / "fonts"
_SCRIPTS = ("Devanagari", "Tamil", "Telugu")


def _unicode_ok() -> bool:
    try:
        import uharfbuzz  # noqa: F401 - needed by fpdf2 text shaping
    except ImportError:
        return False
    return all((FONT_DIR / f"NotoSans{n}.ttf").exists() for n in ("",) + _SCRIPTS)


UNICODE = _unicode_ok()


@lru_cache(maxsize=1)
def _bold_font() -> str:
    """NotoSans.ttf is a variable font; making its bold instance takes ~2 s, so it is made once per process."""
    import tempfile

    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer

    out = Path(tempfile.gettempdir()) / "bizsaathi-NotoSans-Bold.ttf"
    if not out.exists():
        bold = instancer.instantiateVariableFont(TTFont(str(FONT_DIR / "NotoSans.ttf")), {"wght": 700})
        tmp = out.with_suffix(f".{id(bold)}.tmp")
        bold.save(str(tmp))
        tmp.replace(out)
    return str(out)


class _PDF(FPDF):
    """FPDF with the Noto fonts: every set_font("Helvetica", ...) in this module becomes Noto when available."""

    def __init__(self, **kw):
        super().__init__(**kw)
        if UNICODE:
            self.add_font("Noto", "", str(FONT_DIR / "NotoSans.ttf"))
            self.add_font("Noto", "B", _bold_font())
            for n in _SCRIPTS:
                self.add_font(f"Noto{n}", "", str(FONT_DIR / f"NotoSans{n}.ttf"))
            self.set_fallback_fonts([f"Noto{n}" for n in _SCRIPTS], exact_match=False)
            self.set_text_shaping(True)

    def set_font(self, family=None, style="", size=0):
        if UNICODE and family == "Helvetica":
            family = "Noto"
        return super().set_font(family, style, size)


class _ScaledPDF(_PDF):
    """The A4 invoice layout on any page: widths written for a 180 mm body are scaled to this page's body, and on a
    smaller page the fonts and line heights shrink with it (A5 = 0.71 of the widths, 0.8 of the font)."""

    k_w = k_f = 1

    def __init__(self, **kw):
        super().__init__(**kw)
        self.k_w = (self.w - self.l_margin - self.r_margin) / 180
        self.k_f = 1 if self.k_w > 0.95 else 0.8

    def set_font(self, family=None, style="", size=0):
        return super().set_font(family, style, size * self.k_f if size else size)

    def cell(self, w=None, h=None, *args, **kw):
        return super().cell(w * self.k_w if w else w, h * self.k_f if h else h, *args, **kw)

    def multi_cell(self, w, h=None, *args, **kw):
        return super().multi_cell(w * self.k_w if w else w, h * self.k_f if h else h, *args, **kw)

    def ln(self, h=None):
        return super().ln(h * self.k_f if h else h)


def _rs(paise: int) -> str:
    return format_inr(paise) if UNICODE else format_inr(paise).replace("₹", "Rs. ")


def _latin(s: str) -> str:
    return s if UNICODE else s.encode("latin-1", "replace").decode("latin-1")


SIZES = ("58", "80", "a5", "a4")
STYLES = ("simple", "gst")


def bill_format(business: Business, bill: Bill, size: str | None = None, style: str | None = None) -> tuple[str, str]:
    """The size and style a bill is drawn in: what was asked, else the shop's default, else automatic (A4 tax invoice
    for a GST bill, A5 simple bill otherwise). A plain bill has no GST to show, so it is always simple."""
    size = size if size in SIZES else business.bill_size if business.bill_size in SIZES else None
    style = style if style in STYLES else business.bill_style if business.bill_style in STYLES else None
    style = style or ("gst" if bill.invoice_no else "simple")
    if not bill.invoice_no:
        style = "simple"
    return size or ("a4" if style == "gst" else "a5"), style


def render_pdf(business: Business, contact: Contact, bill: Bill, created: datetime | None = None,
               size: str | None = None, style: str | None = None, design=None) -> bytes:
    """The bill as a PDF in any format (bill_format): 58/80 mm till roll (engines/receipt.py), A5 or A4 page;
    simple = each line's final price (after discount, with GST) and the total; gst = the full tax invoice.
    design: the shop's bill design (engines/bill_design.py); None = the saved one."""
    size, style = bill_format(business, bill, size, style)
    if size in ("58", "80"):
        from app.engines import receipt

        rows = receipt.build(business, contact, bill, int(size), style=style, design=design)
        return receipt.pdf(rows, int(size))
    if style == "gst":
        return render_gst_pdf(business, contact, bill, created, size=size, design=design)
    return render_simple_pdf(business, contact, bill, created, size=size, design=design)


def _look(business: Business, design):
    from app.engines import bill_design

    return design if design is not None else bill_design.of(business)


def _ink(pdf: FPDF, d, on: bool = True) -> None:
    """Headings in the design's colour; body text black."""
    pdf.set_text_color(*(d.rgb if on else (0, 0, 0)))
    pdf.set_draw_color(*(d.rgb if on else (0, 0, 0)))


def _image(pdf: FPDF, data: bytes, x: float, y: float, w: float, h: float) -> tuple[float, float]:
    """Draw an image to fit inside w x h mm (aspect kept); returns the size used."""
    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        iw, ih = im.size
    k = min(w / iw, h / ih)
    pdf.image(io.BytesIO(data), x=x, y=y, w=iw * k, h=ih * k)
    return iw * k, ih * k


def _head(pdf: _ScaledPDF, business: Business, bill: Bill, d, units: float, gst_doc: bool) -> None:
    """Shop block: logo on the right, name in the design colour, tagline, address, contact, GSTIN."""
    top = pdf.get_y()
    logo_mm = 0.0
    if d.logo and d.on("logo"):
        side = 22 * pdf.k_f
        w, h = _image(pdf, d.logo, pdf.w - pdf.r_margin - side * 1.6, top, side * 1.6, side)
        logo_mm = w + 3
        pdf._logo_bottom = top + h
    width = units - logo_mm / pdf.k_w
    _ink(pdf, d)
    pdf.set_font("Helvetica", "B", 16 if not gst_doc else 13)
    pdf.multi_cell(width, 8 if not gst_doc else 7, _latin(business.legal_name or business.name or "Bill"),
                   new_x="LMARGIN", new_y="NEXT")
    _ink(pdf, d, False)
    if gst_doc and business.legal_name and business.name and business.legal_name != business.name:
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(width, 5, _latin(business.name), new_x="LMARGIN", new_y="NEXT")
    if d.tagline:
        pdf.set_font("Helvetica", "", 9)
        pdf.multi_cell(width, 5, _latin(d.tagline), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    contact = d.contact or (f"Ph: {business.card_phone[-10:]}" if business.card_phone else "")
    shop_gstin = business.gstin and (gst_doc or (bill.invoice_no and d.on("shop_gstin")))
    lines = [business.address or business.city if d.on("address", gst_doc) else "",
             contact if d.on("contact") else "", f"GSTIN: {business.gstin}" if shop_gstin else ""]
    if gst_doc:
        lines.append(f"State: {gst.STATES.get(business.state_code or '', '')} ({business.state_code})")
    for line in lines:
        if line:
            pdf.multi_cell(width, 5, _latin(line), new_x="LMARGIN", new_y="NEXT")
    bottom = getattr(pdf, "_logo_bottom", 0)
    if bottom > pdf.get_y():
        pdf.set_y(bottom)


def _buyer_lines(contact: Contact, bill: Bill, d, gst_doc: bool) -> list[str]:
    buyer = bill.buyer or {}
    walk_in = contact is None or contact.name == credit.CASH_SALE
    out = []
    name = buyer.get("name") or ("" if walk_in else contact.name)
    name = "" if name == credit.CASH_SALE else name
    if d.on("buyer_name", gst_doc):
        if buyer.get("company"):
            out.append(buyer["company"])
        if name and name != buyer.get("company"):
            out.append(name)
    phone = buyer.get("phone") or ("" if walk_in else contact.wa_id or "")
    if phone and d.on("buyer_phone"):
        out.append(f"Ph: {phone[-10:]}")
    address = buyer.get("address") or ("" if walk_in else contact.address or "")
    if address and d.on("buyer_address", gst_doc):
        out.append(address)
    if d.on("buyer_gstin", gst_doc):
        out.append(f"GSTIN: {buyer['gstin']}" if buyer.get("gstin") else ("Unregistered" if gst_doc and out else ""))
    return [x for x in out if x]


def _quote(bill: Bill) -> str | None:
    """A quotation drawn with the bill code (engines/quotes.as_bill) carries its number here."""
    return getattr(bill, "quote_no", None)


def _pay_lines(business: Business, bill: Bill, d, gst_doc: bool) -> list[str]:
    if _quote(bill):  # nothing is owed on a quotation: say how long the prices hold instead
        out = [f"Prices valid until {bill.quote_valid.strftime('%d %b %Y')}"]
        if getattr(bill, "quote_note", None):
            out.append(bill.quote_note)
        if business.bank_details and d.on("bank"):
            out.append(f"Bank: {business.bank_details}")
        return out
    out = []
    if bill.paid and bill.paid_via and d.on("pay_mode"):
        out.append(f"Paid by {dict(cash='cash', upi='UPI', bank='bank transfer').get(bill.paid_via, bill.paid_via)}")
    if d.on("balance"):
        status = "PAID" if bill.paid else ("Payment due" if gst_doc else "Added to your account (unpaid)")
        if bill.paid_now_paise:
            status = f"Paid {_rs(bill.paid_now_paise)}, balance {_rs(bill.total_paise - bill.paid_now_paise)} due"
        out.append(status)
    if business.upi_vpa and not bill.paid and d.on("upi_id"):
        out.append(f"Pay by UPI: {business.upi_vpa}")
    if business.bank_details and d.on("bank"):
        out.append(f"Bank: {business.bank_details}")
    return out


def _upi_qr(pdf: FPDF, business: Business, bill: Bill, d, top: float) -> float:
    """UPI QR for an unpaid bill on the right, level with the payment lines (top); returns its bottom (or top)."""
    due = bill.total_paise - (bill.paid_now_paise or 0)
    if not (business.upi_vpa and not bill.paid and due > 0 and not bill.cancelled_at and d.on("upi_qr")) \
            or _quote(bill):
        return top
    import io

    import segno

    from app.payments.upi import upi_uri

    buf = io.BytesIO()
    segno.make(upi_uri(business.upi_vpa, business.name or "", due, f"Bill {bill.invoice_no or bill.number}"),
               error="m").save(buf, kind="png", scale=6, border=2)
    side = 26 * pdf.k_f
    if top + side + 6 > pdf.h - pdf.b_margin:
        pdf.add_page()
        top = pdf.get_y()
    x = pdf.w - pdf.r_margin - side
    pdf.image(io.BytesIO(buf.getvalue()), x=x, y=top, w=side, h=side)
    y = pdf.get_y()
    pdf.set_font("Helvetica", "", 7)
    pdf.set_xy(x - 6, top + side)
    pdf.cell(side / pdf.k_w + 12 / pdf.k_w, 4, _latin(f"Scan to pay {_rs(due)}"), align="C")
    pdf.set_y(y)
    return top + side + 5 * pdf.k_f


def _end(pdf: _ScaledPDF, business: Business, bill: Bill, d, gst_doc: bool, units: float) -> None:
    """Payment lines, UPI QR, terms, signature, closing line, branding."""
    full = units
    pdf.set_font("Helvetica", "", 9)
    top = pdf.get_y()
    qr_bottom = _upi_qr(pdf, business, bill, d, top)
    if qr_bottom > top:  # the QR sits on the right: the lines keep clear of it
        units -= (30 * pdf.k_f) / pdf.k_w
    pdf.set_y(max(top, pdf.get_y()))
    pdf.set_font("Helvetica", "", 9)
    for line in _pay_lines(business, bill, d, gst_doc):
        pdf.multi_cell(units, 5, _latin(line), new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(max(pdf.get_y(), qr_bottom))
    units = full
    terms = d.terms_lines() if d.on("terms") else []
    if terms:
        pdf.ln(2)
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(units, 5, "Terms & conditions", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "", 8)
        for n, line in enumerate(terms, 1):
            pdf.multi_cell(units, 4.5, _latin(f"{n}. {line}" if len(terms) > 1 else line), new_x="LMARGIN",
                           new_y="NEXT")
    if d.on("signature", gst_doc):
        if pdf.get_y() + 34 * pdf.k_f > pdf.h - pdf.b_margin:  # keep "For shop", signature and label together
            pdf.add_page()
        pdf.ln(4)
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(units, 5, _latin(f"For {business.legal_name or business.name or ''}"), align="R", new_x="LMARGIN",
                 new_y="NEXT")
        if d.sign:
            w, h = 40 * pdf.k_f, 14 * pdf.k_f
            x = pdf.w - pdf.r_margin - w
            used = _image(pdf, d.sign, x, pdf.get_y() + 1, w, h)
            pdf.set_x(pdf.l_margin)
            pdf.set_y(pdf.get_y() + used[1] + 2)
        else:
            pdf.ln(8)
        pdf.cell(units, 5, _latin(d.sign_label or "Authorised signatory"), align="R", new_x="LMARGIN", new_y="NEXT")
    if d.footer and d.on("footer"):
        pdf.ln(3)
        _ink(pdf, d)
        pdf.set_font("Helvetica", "B", 10)
        pdf.multi_cell(units, 6, _latin(d.footer), align="C", new_x="LMARGIN", new_y="NEXT")
        _ink(pdf, d, False)
    if d.on("branding"):
        pdf.ln(2)
        pdf.set_text_color(130)
        pdf.set_font("Helvetica", "", 8)
        brand = ("Quotation made with BizSaathi" if _quote(bill)
                 else "Computer-generated invoice. Made with BizSaathi." if gst_doc else "Sent with BizSaathi")
        pdf.cell(units, 5, brand,
                 new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0)


def final_unit(it: dict) -> int:
    """Price per unit the customer pays on a line (after discounts, with GST): the line total over the quantity,
    for showing only (the bill's own amounts stay as engines/gst.py made them)."""
    from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

    try:
        q = Decimal(str(it.get("qty") or 0))
    except InvalidOperation:
        q = Decimal(0)
    total = it.get("total_paise", 0)
    return int((Decimal(total) / q).quantize(Decimal(1), ROUND_HALF_UP)) if q else total


def render_simple_pdf(business: Business, contact: Contact, bill: Bill, created: datetime | None = None,
                      size: str = "a5", design=None) -> bytes:
    """Simple bill: item, qty, final price, amount, total. A GST bill keeps its invoice number and the shop's GSTIN
    and says how much GST the total includes. Every other part (columns, customer details, tax split, words,
    payment lines, UPI QR, terms, signature, footer) follows the shop's bill design."""
    d = _look(business, design)
    pdf = _ScaledPDF(format="A4" if size == "a4" else "A5")
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    pdf.k_f = d.scale  # this layout was made for A5: same font on both pages, widths spread to the page
    pdf.k_w = (pdf.w - pdf.l_margin - pdf.r_margin) / 128
    units = 128
    _head(pdf, business, bill, d, units, gst_doc=False)
    _cancelled_mark(pdf, bill)
    pdf.ln(3)
    when = to_ist(created or bill.created_at).strftime("%d %b %Y, %I:%M %p")
    _ink(pdf, d)
    pdf.set_font("Helvetica", "B", 11)
    title = "QUOTATION" if _quote(bill) else d.title or ("INVOICE" if bill.invoice_no else "BILL")
    pdf.cell(units, 6, _latin(title), new_x="LMARGIN", new_y="NEXT")
    _ink(pdf, d, False)
    pdf.set_font("Helvetica", "", 10)
    no = (f"Quotation no. {_quote(bill)}" if _quote(bill)
          else f"Invoice no. {bill.invoice_no}" if bill.invoice_no else f"Bill no. {bill.number}")
    pdf.cell(units, 6, _latin(f"{no}    {when}"), new_x="LMARGIN", new_y="NEXT")
    buyer = _buyer_lines(contact, bill, d, gst_doc=False)
    for n, line in enumerate(buyer):
        pdf.multi_cell(units, 5.5, _latin(f"To: {line}" if n == 0 else line), new_x="LMARGIN", new_y="NEXT")
    if bill.place_of_supply and d.on("place_supply"):
        pos = bill.place_of_supply
        pdf.cell(units, 5.5, _latin(f"Place of supply: {gst.STATES.get(pos, '')} ({pos})"), new_x="LMARGIN",
                 new_y="NEXT")
    pdf.ln(3)
    detail = d.on("discount") or d.on("gst_rate")  # basic rate + discount + GST % -> amount incl. GST
    cols = [("#", 7, "L")] if d.on("serial") else []
    cols.append(("Item", 0, "L"))
    if d.on("hsn"):
        cols.append(("HSN", 15, "L"))
    cols.append(("Qty", 18, "R"))
    if d.on("rate"):
        cols.append(("Rate" if detail else "Price", 21, "R"))
    if d.on("discount"):
        cols.append(("Disc.", 17, "R"))
    if d.on("gst_rate"):
        cols.append(("GST", 11, "R"))
    cols.append(("Amount", 23, "R"))
    item_w = units - sum(w for _, w, _ in cols)
    cols = [(h, item_w if h == "Item" else w, a) for h, w, a in cols]
    chars = max(int(item_w / 1.9 / d.scale), 8)
    _ink(pdf, d)
    pdf.set_font("Helvetica", "B", 10)
    for head, w, align in cols:
        pdf.cell(w, 7, head, border="B", align=align)
    pdf.ln()
    _ink(pdf, d, False)
    pdf.set_font("Helvetica", "", 10)
    for n, it in enumerate(bill.items, 1):
        qty = f"{it['qty']} {it.get('unit') or ''}".strip() if d.on("unit") else str(it["qty"])
        vals = {"#": str(n), "Item": _latin(it["name"])[:chars], "HSN": it.get("hsn") or "", "Qty": qty,
                "Rate": _rs(it.get("price_paise", 0)), "Price": _rs(final_unit(it)),
                "Disc.": _rs(it["discount_paise"]) if it.get("discount_paise") else "",
                "GST": _bp(it.get("gst_bp", 0)) if it.get("gst_bp") else "", "Amount": _rs(it["total_paise"])}
        for head, w, align in cols:
            pdf.cell(w, 7, vals[head], align=align)
        pdf.ln()
    label_w = units - cols[-1][1]
    pdf.set_font("Helvetica", "", 9)
    if d.on("tax_split") and (bill.cgst_paise or bill.sgst_paise or bill.igst_paise):
        rows = [("Taxable value", bill.taxable_paise or 0)]
        rows += [("IGST", bill.igst_paise)] if bill.igst_paise else [("CGST", bill.cgst_paise),
                                                                     ("SGST", bill.sgst_paise)]
        for label, amount in rows:
            pdf.cell(label_w, 6, label, align="R")
            pdf.cell(cols[-1][1], 6, _rs(amount), align="R", new_x="LMARGIN", new_y="NEXT")
    if bill.round_off_paise and d.on("round_off"):
        pdf.cell(label_w, 6, "Round off", align="R")
        pdf.cell(cols[-1][1], 6, _rs(bill.round_off_paise), align="R", new_x="LMARGIN", new_y="NEXT")
    _ink(pdf, d)
    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(label_w, 9, "Total", border="T", align="R")
    pdf.cell(cols[-1][1], 9, _rs(bill.total_paise), border="T", align="R")
    _ink(pdf, d, False)
    pdf.ln(10)
    pdf.set_font("Helvetica", "", 9)
    if d.on("words"):
        pdf.multi_cell(units, 5, _latin(gst.amount_in_words(bill.total_paise)), new_x="LMARGIN", new_y="NEXT")
    tax = bill.cgst_paise + bill.sgst_paise + bill.igst_paise
    if tax and d.on("gst_note") and not d.on("tax_split"):
        pdf.cell(units, 5, _latin(f"Prices include GST {_rs(tax)}"), new_x="LMARGIN", new_y="NEXT")
    _end(pdf, business, bill, d, False, units)
    return bytes(pdf.output())


def _cancelled_mark(pdf: FPDF, bill: Bill) -> None:
    if bill.cancelled_at is None:
        return
    pdf.set_text_color(200, 0, 0)
    pdf.set_font("Helvetica", "B", 12)
    when = to_ist(bill.cancelled_at).strftime("%d-%m-%Y")
    pdf.cell(0, 7, f"CANCELLED on {when}", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0)
    pdf.set_font("Helvetica", "", 9)


def render_credit_note(business: Business, contact: Contact, bill: Bill, cn) -> bytes:
    """Credit note (GST section 34 / Rule 53 fields): number + date, the original invoice, buyer, lines, taxable
    value, CGST/SGST or IGST, total in figures and words. On a plain bill it is a return note without tax."""
    buyer = bill.buyer or {}
    taxed = bool(cn.cgst_paise or cn.sgst_paise or cn.igst_paise) or bill.doc_kind == "tax_invoice"
    pdf = _PDF(format="A4")
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, "CREDIT NOTE" if bill.invoice_no else "RETURN NOTE", align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 7, _latin(business.legal_name or business.name or ""), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    for line in (business.address or business.city, f"GSTIN: {business.gstin}" if business.gstin else ""):
        if line:
            pdf.cell(0, 5, _latin(line), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.cell(95, 5, _latin(f"Credit note no: {cn.number}"))
    pdf.cell(0, 5, f"Date: {to_ist(cn.created_at).strftime('%d-%m-%Y')}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, _latin(f"Against: {bill.invoice_no or f'Bill #{bill.number}'} dated "
                          f"{to_ist(bill.created_at).strftime('%d-%m-%Y')}"), new_x="LMARGIN", new_y="NEXT")
    if cn.reason:
        pdf.cell(0, 5, _latin(f"Reason: {cn.reason}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    for line in (buyer.get("company") or "", buyer.get("name") or contact.name,
                 f"GSTIN: {buyer['gstin']}" if buyer.get("gstin") else ""):
        if line:
            pdf.cell(0, 5, _latin(line), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    cols = (("Item", 70, "L"), ("HSN", 18, "L"), ("Qty", 18, "R"), ("Rate", 22, "R"), ("Value", 25, "R"),
            ("GST", 12, "R"), ("Tax", 20, "R"))
    pdf.set_font("Helvetica", "B", 8)
    for head, w, align in cols:
        pdf.cell(w, 6, head, border="B", align=align)
    pdf.ln()
    pdf.set_font("Helvetica", "", 8)
    for it in cn.lines:
        tax = it.get("cgst_paise", 0) + it.get("sgst_paise", 0) + it.get("igst_paise", 0)
        row = (_latin(it["name"])[:44], it.get("hsn") or "", f"{it['qty']} {it.get('unit') or ''}".strip(),
               _rs(it["price_paise"]), _rs(it["taxable_paise"]), _bp(it.get("gst_bp", 0)) if taxed else "",
               _rs(tax) if taxed else "")
        for (_, w, align), v in zip(cols, row, strict=True):
            pdf.cell(w, 6, v, align=align)
        pdf.ln()
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 9)
    rows = [("Value", cn.taxable_paise)]
    if taxed:
        rows += ([("CGST", cn.cgst_paise), ("SGST", cn.sgst_paise)] if not cn.igst_paise else [("IGST", cn.igst_paise)])
    if cn.round_off_paise:
        rows.append(("Round off", cn.round_off_paise))
    for lab, amount in rows:
        pdf.cell(150, 5, lab, align="R")
        pdf.cell(30, 5, _rs(amount), align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(150, 7, "Total", border="T", align="R")
    pdf.cell(30, 7, _rs(cn.total_paise), border="T", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.multi_cell(0, 5, _latin(gst.amount_in_words(cn.total_paise)), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.cell(0, 5, "Refunded" if cn.refund else "Adjusted against what you owe", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(6)
    pdf.cell(0, 5, _latin(f"For {business.legal_name or business.name or ''}"), align="R", new_x="LMARGIN",
             new_y="NEXT")
    pdf.ln(8)
    pdf.cell(0, 5, "Authorised signatory", align="R", new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def _bp(bp: int) -> str:
    return f"{bp / 100:g}%"


def render_gst_pdf(business: Business, contact: Contact, bill: Bill, created: datetime | None = None,
                   size: str = "a4", design=None) -> bytes:
    """Tax invoice (Rule 46 fields): supplier + buyer GSTIN and state, place of supply, invoice no/date, HSN,
    taxable value, rate, CGST/SGST or IGST, discount, round-off, total in figures and words, HSN summary.
    size a4 | a5: the A4 layout scaled to the page (column widths are millimetres of a 180 mm wide A4 body).
    The design adds the shop's logo, tagline, colours, contact, customer phone, payment lines, UPI QR, terms,
    signature image and closing line; the fields the law needs are always printed."""
    d = _look(business, design)
    intra = bill.igst_paise == 0
    supply = bill.doc_kind == "bill_of_supply"  # composition dealer: no GST on the bill (Rule 49)
    pdf = _ScaledPDF(format="A5" if size == "a5" else "A4")
    pdf.k_f *= d.scale
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    units = 180
    _ink(pdf, d)
    pdf.set_font("Helvetica", "B", 14)
    heading = "QUOTATION" if _quote(bill) else "BILL OF SUPPLY" if supply else "TAX INVOICE"
    pdf.cell(units, 8, heading, align="C", new_x="LMARGIN", new_y="NEXT")
    _ink(pdf, d, False)
    _cancelled_mark(pdf, bill)
    _head(pdf, business, bill, d, units, gst_doc=True)
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 9)
    when = to_ist(created or bill.created_at).strftime("%d-%m-%Y")
    pos = bill.place_of_supply or ""
    pdf.cell(95, 5, _latin(f"Quotation no: {_quote(bill)}" if _quote(bill) else f"Invoice no: {bill.invoice_no}"))
    pdf.cell(units - 95, 5, _latin(f"Date: {when}"), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(units, 5, _latin(f"Place of supply: {gst.STATES.get(pos, '')} ({pos})"), new_x="LMARGIN", new_y="NEXT")
    if _quote(bill):
        pass  # not a tax document: no reverse-charge / composition declaration
    elif supply:
        pdf.cell(units, 5, "Composition taxable person, not eligible to collect tax on supplies", new_x="LMARGIN",
                 new_y="NEXT")
    else:
        pdf.cell(units, 5, "Tax payable on reverse charge: No", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(units, 5, "Quotation for:" if _quote(bill) else "Bill to:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    for line in _buyer_lines(contact, bill, d, gst_doc=True):
        pdf.multi_cell(units, 5, _latin(line), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    cols = (("#", 7, "L"), ("Item", 52, "L"), ("HSN", 16, "L"), ("Qty", 15, "R"), ("Rate", 20, "R"),
            ("Disc.", 17, "R"), ("Taxable", 22, "R"), ("GST", 12, "R"), ("Tax", 19, "R"))
    if supply:
        cols = (("#", 7, "L"), ("Item", 75, "L"), ("HSN", 20, "L"), ("Qty", 20, "R"), ("Rate", 20, "R"),
                ("Disc.", 18, "R"), ("Amount", 22, "R"))
    _ink(pdf, d)
    pdf.set_font("Helvetica", "B", 8)
    for head, w, align in cols:
        pdf.cell(w, 6, head, border="B", align=align)
    pdf.ln()
    _ink(pdf, d, False)
    pdf.set_font("Helvetica", "", 8)
    chars = int((32 if pdf.k_w > 0.95 else 24) / d.scale)
    for n, it in enumerate(bill.items, 1):
        tax = it.get("cgst_paise", 0) + it.get("sgst_paise", 0) + it.get("igst_paise", 0)
        qty = f"{it['qty']} {it.get('unit') or ''}".strip()
        name = _latin(it["name"])[:chars]
        row = (str(n), name, it.get("hsn") or "", qty, _rs(it["price_paise"]),
               _rs(it.get("discount_paise", 0)) if it.get("discount_paise") else "", _rs(it["taxable_paise"]),
               _bp(it.get("gst_bp", 0)), _rs(tax))
        for (_, w, align), v in zip(cols, row[:len(cols)], strict=True):
            pdf.cell(w, 6, v, align=align)
        pdf.ln()
    pdf.ln(2)
    pdf.set_font("Helvetica", "", 9)
    rows = [("Value" if supply else "Taxable value", bill.taxable_paise or 0)]
    if bill.discount_paise:
        rows.insert(0, ("Discount given", bill.discount_paise))
    if not supply:
        rows += [("CGST", bill.cgst_paise), ("SGST", bill.sgst_paise)] if intra else [("IGST", bill.igst_paise)]
    if bill.round_off_paise:
        rows.append(("Round off", bill.round_off_paise))
    for label, amount in rows:
        pdf.cell(150, 5, label, align="R")
        pdf.cell(30, 5, _rs(amount), align="R", new_x="LMARGIN", new_y="NEXT")
    _ink(pdf, d)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(150, 7, "Total", border="T", align="R")
    pdf.cell(30, 7, _rs(bill.total_paise), border="T", align="R", new_x="LMARGIN", new_y="NEXT")
    _ink(pdf, d, False)
    pdf.set_font("Helvetica", "", 9)
    pdf.multi_cell(units, 5, _latin(gst.amount_in_words(bill.total_paise)), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    if not supply:
        pdf.set_font("Helvetica", "B", 8)
        hcols = (("HSN/SAC", 30), ("Rate", 20), ("Taxable", 35)) + (
            (("CGST", 30), ("SGST", 30)) if intra else (("IGST", 30),))
        for head, w in hcols:
            pdf.cell(w, 5, head, border="B", align="R" if head != "HSN/SAC" else "L")
        pdf.ln()
        pdf.set_font("Helvetica", "", 8)
        summary: dict[tuple[str, int], list[int]] = {}
        for it in bill.items:
            k = (it.get("hsn") or "-", it.get("gst_bp", 0))
            acc = summary.setdefault(k, [0, 0, 0, 0])
            for i, key in enumerate(("taxable_paise", "cgst_paise", "sgst_paise", "igst_paise")):
                acc[i] += it.get(key, 0)
        for (hsn, bp), (tx, c, s, i) in summary.items():
            vals = [hsn, _bp(bp), _rs(tx)] + ([_rs(c), _rs(s)] if intra else [_rs(i)])
            for (head, w), v in zip(hcols, vals, strict=True):
                pdf.cell(w, 5, v, align="R" if head != "HSN/SAC" else "L")
            pdf.ln()
    pdf.ln(4)
    _end(pdf, business, bill, d, True, units)
    return bytes(pdf.output())
