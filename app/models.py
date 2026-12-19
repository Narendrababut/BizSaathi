from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    false,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator):
    """Stores naive UTC, always returns aware UTC (SQLite drops tz info; Postgres keeps it)."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime not allowed; use aware UTC")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _shop_ai_default() -> bool:
    from app.config import get_settings

    return bool(get_settings().ai_shop_default)


def shop_ai(business: "Business | None") -> bool:
    """AI features may run for this shop: the server has AI and the shop switched it on."""
    from app.config import get_settings

    return bool(business is not None and business.ai_on and get_settings().ai_enabled)


class Business(Base):
    """One customer account (tenant). The owner signs up from their own WhatsApp number."""

    __tablename__ = "businesses"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_wa_id: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)  # web login account
    name: Mapped[str | None] = mapped_column(String(120))
    city: Mapped[str | None] = mapped_column(String(80))
    segment: Mapped[str | None] = mapped_column(String(20))  # retail | wholesale | real_estate | clinic
    language: Mapped[str] = mapped_column(String(8), default="en")
    plan: Mapped[str] = mapped_column(String(12), default="trial")  # trial | basic | pro | clinic
    onboarding_step: Mapped[str] = mapped_column(String(12), default="type")  # type | name | city | done
    upi_vpa: Mapped[str | None] = mapped_column(String(80))
    trial_ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    paid_until: Mapped[datetime | None] = mapped_column(UTCDateTime)  # paid plans: end of the paid period
    last_nudge_on: Mapped[date | None] = mapped_column(Date)  # trial / renewal nudges, at most one a day
    paused: Mapped[bool] = mapped_column(default=False)  # founder kill switch: nothing goes to its customers
    paused_reason: Mapped[str | None] = mapped_column(String(200))
    code: Mapped[str | None] = mapped_column(String(8), unique=True)  # public shop code: "PRICE <code>"
    price_list: Mapped[str | None] = mapped_column(Text)  # wholesale: today's rates, broadcast on request
    price_list_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    pending: Mapped[dict | None] = mapped_column(JSON)  # command waiting for the owner to pick a customer
    last_summary_on: Mapped[date | None] = mapped_column(Date)
    # growth automations (owner switches them on in Settings)
    review_url: Mapped[str | None] = mapped_column(String(300))  # Google review link sent in thank-you messages
    auto_remind: Mapped[bool] = mapped_column(default=False, server_default=false())  # gentle -> firm -> call
    thanks_on: Mapped[bool] = mapped_column(default=False, server_default=false())  # thank-you + review request
    last_growth_on: Mapped[date | None] = mapped_column(Date)  # daily growth run (festivals, reminders, ...)
    last_weekly_on: Mapped[date | None] = mapped_column(Date)  # weekly "what worked" summary
    # GST (Settings). gst_scheme: unregistered | regular | composition (None = from the GSTIN: regular if set).
    # regular = tax invoices + input credit; composition = bills of supply, no GST charged or claimed;
    # unregistered = plain bills, GST paid on purchases is part of the cost (engines/gst.scheme_of)
    gst_scheme: Mapped[str | None] = mapped_column(String(12))
    prices_incl_gst: Mapped[bool] = mapped_column(default=False, server_default=false())  # MRP-style rates
    # The shop's own AI switch (Settings): assistant, AI reading of photos, camera/voice drafts, rack photos, offer
    # text, AI reading of WhatsApp messages. Only matters when the server has AI (AI_ENABLED). New shops start with
    # AI_SHOP_DEFAULT (off unless set); see shop_ai().
    ai_on: Mapped[bool] = mapped_column(default=lambda: _shop_ai_default(), server_default=false())
    legal_name: Mapped[str | None] = mapped_column(String(120))
    gstin: Mapped[str | None] = mapped_column(String(15))
    state_code: Mapped[str | None] = mapped_column(String(2))  # 33 = Tamil Nadu (from the GSTIN when set)
    address: Mapped[str | None] = mapped_column(String(300))
    invoice_prefix: Mapped[str | None] = mapped_column(String(5))  # INV -> INV/26-27/0001
    bank_details: Mapped[str | None] = mapped_column(String(200))  # printed on invoices
    receipt_width: Mapped[int] = mapped_column(Integer, default=58, server_default="58")  # thermal paper, mm (58|80)
    # default bill format for PDFs (WhatsApp / print): size 58 | 80 | a5 | a4, style simple | gst; None = automatic
    # (A4 tax invoice for GST bills, A5 simple bill otherwise). engines/bills.render_pdf
    bill_size: Mapped[str | None] = mapped_column(String(4))
    bill_style: Mapped[str | None] = mapped_column(String(6))
    bill_design: Mapped[dict | None] = mapped_column(JSON)  # how bills look (engines/bill_design.py); None = default
    # item categories the owner added on /app/items/categories before any item is in them (engines/categories.py);
    # categories that have items come from Item.category
    item_categories: Mapped[list | None] = mapped_column(JSON)
    books_from: Mapped[date | None] = mapped_column(Date)  # accounting switched on (engines/books.py); None = off
    # year-end closing (engines/yearend.py): nothing dated on or before this day can be added, changed or deleted
    books_closed_upto: Mapped[date | None] = mapped_column(Date)
    # digital visiting card (app/web/card.py): public page /card/{code}, off until the owner switches it on
    card_on: Mapped[bool] = mapped_column(default=False, server_default=false())
    card_phone: Mapped[str | None] = mapped_column(String(20))  # public call/WhatsApp number (91XXXXXXXXXX): follow-up
    card_order_phone: Mapped[str | None] = mapped_column(String(20))  # WhatsApp for orders; None = card_phone
    # each number: WhatsApp & calls (call button shown) or WhatsApp only
    card_phone_calls: Mapped[bool] = mapped_column(default=True, server_default=true())
    card_order_calls: Mapped[bool] = mapped_column(default=False, server_default=false())
    card_tagline: Mapped[str | None] = mapped_column(String(120))  # "Electricals & hardware since 1998"
    card_hours: Mapped[str | None] = mapped_column(String(80))  # "Mon-Sat 9 am - 8 pm"
    card_map_url: Mapped[str | None] = mapped_column(String(300))  # Google Maps link for directions
    # WhatsApp group / channel invite link shown after a visitor joins the offers list from the card
    card_group_link: Mapped[str | None] = mapped_column(String(300))
    # card look + extras (2026-12-18 round 2): colour theme (card.THEMES; None = green), "Pay by UPI" button from
    # upi_vpa when ticked, public email and website (https only)
    card_theme: Mapped[str | None] = mapped_column(String(12))
    card_pay: Mapped[bool] = mapped_column(default=False, server_default=false())
    card_email: Mapped[str | None] = mapped_column(String(254))
    card_website: Mapped[str | None] = mapped_column(String(300))
    # growth (engines/referrals.py): where the shop came from, the shop that invited it (/join/<code>), free days
    # earned from invites waiting for the next paid plan, and when this shop's own first payment rewarded its inviter
    signup_source: Mapped[str | None] = mapped_column(String(20))  # invite | standee | whatsapp | visit | ...
    signup_tag: Mapped[str | None] = mapped_column(String(30))  # e.g. which wholesaler's counter QR
    referred_by_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), index=True)
    bonus_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    referral_rewarded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    first_paid_at: Mapped[datetime | None] = mapped_column(UTCDateTime, index=True)  # first paid plan (partners)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Contact(Base):
    """A customer/retailer/patient of a business. Tenant-scoped by business_id."""

    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("business_id", "wa_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    wa_id: Mapped[str | None] = mapped_column(String(20), index=True)  # None until the owner adds a number
    name: Mapped[str] = mapped_column(String(120))
    language: Mapped[str] = mapped_column(String(8), default="en")
    credit_limit_paise: Mapped[int | None] = mapped_column(Integer)
    opted_in_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    opt_in_source: Mapped[str | None] = mapped_column(String(20))  # owner_attested|self|card|customer_request
    opted_out_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_reminded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # last payment reminder sent
    remind_level: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # auto: 0 gentle 1 firm 2 call
    last_thanked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_reorder_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # last "your usual order?" message
    # billing details (GST invoices, visiting cards, imports)
    company: Mapped[str | None] = mapped_column(String(120))
    gstin: Mapped[str | None] = mapped_column(String(15))
    state_code: Mapped[str | None] = mapped_column(String(2))
    address: Mapped[str | None] = mapped_column(String(300))
    email: Mapped[str | None] = mapped_column(String(254))
    # customer | supplier | both
    party_type: Mapped[str] = mapped_column(String(10), default="customer", server_default="customer")
    credit_days: Mapped[int | None] = mapped_column(Integer)  # payment terms
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    @property
    def can_message(self) -> bool:
        return bool(self.wa_id and self.opted_in_at and not self.opted_out_at)


class LedgerEntry(Base):
    """Credit book. Append-only: corrections are reversal rows, never edits or deletes.
    amount_paise > 0 means the customer owes more (credit given); < 0 means they paid."""

    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # credit | payment | return (credit note) | reversal
    amount_paise: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String(200))
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_entries.id"), unique=True)
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("bills.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class Bill(Base):
    __tablename__ = "bills"
    __table_args__ = (UniqueConstraint("business_id", "number"),
                      UniqueConstraint("business_id", "form_key", name="uq_bills_business_form_key"))

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"))
    number: Mapped[int] = mapped_column(Integer)
    items: Mapped[list] = mapped_column(JSON)  # [{"name", "qty", "price_paise", "total_paise", + GST fields}]
    total_paise: Mapped[int] = mapped_column(Integer)
    paid: Mapped[bool] = mapped_column(default=False)
    # GST tax invoice (None/0 on simple bills). Lines carry hsn, gst_bp, discount/taxable/cgst/sgst/igst paise.
    invoice_no: Mapped[str | None] = mapped_column(String(16))
    fy: Mapped[str | None] = mapped_column(String(7))  # 2026-27
    place_of_supply: Mapped[str | None] = mapped_column(String(2))
    buyer: Mapped[dict | None] = mapped_column(JSON)  # name, company, gstin, address, state_code at billing time
    discount_paise: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    taxable_paise: Mapped[int | None] = mapped_column(Integer)
    cgst_paise: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sgst_paise: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    igst_paise: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    round_off_paise: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # numbered GST document type: tax_invoice | bill_of_supply (composition); None = plain bill / older invoice
    doc_kind: Mapped[str | None] = mapped_column(String(16))
    paid_via: Mapped[str | None] = mapped_column(String(8))  # cash | upi | bank: how the money came at billing
    paid_now_paise: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # part-paid at billing
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)  # engines/returns.cancel_bill (or undo)
    cancel_reason: Mapped[str | None] = mapped_column(String(200))
    # one-time key of the New bill form it came from: the same form sent again (Back + Make bill, a retried request)
    # opens this bill instead of making a second one (virtual shopkeepers' run, 2026-12-19)
    form_key: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class CreditNote(Base):
    """Goods returned against a sales bill (GST section 34 credit note; on a plain bill a return note). Lines and
    totals are our own maths (engines/returns.py). Append-only: a credit note is never edited or deleted."""

    __tablename__ = "credit_notes"
    __table_args__ = (UniqueConstraint("business_id", "fy", "seq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"))
    fy: Mapped[str] = mapped_column(String(7))
    seq: Mapped[int] = mapped_column(Integer)
    number: Mapped[str] = mapped_column(String(16))  # CN/26-27/0001
    lines: Mapped[list] = mapped_column(JSON)  # same shape as Bill.items, plus "line" = index in the bill
    taxable_paise: Mapped[int] = mapped_column(Integer)
    cgst_paise: Mapped[int] = mapped_column(Integer, default=0)
    sgst_paise: Mapped[int] = mapped_column(Integer, default=0)
    igst_paise: Mapped[int] = mapped_column(Integer, default=0)
    round_off_paise: Mapped[int] = mapped_column(Integer, default=0)
    total_paise: Mapped[int] = mapped_column(Integer)
    refund: Mapped[bool] = mapped_column(default=False)  # True: money given back; False: less to pay (credit book)
    reason: Mapped[str | None] = mapped_column(String(200))
    voucher_id: Mapped[int | None] = mapped_column(ForeignKey("vouchers.id"))
    actor: Mapped[str] = mapped_column(String(40), default="owner")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Quote(Base):
    """Quotation / estimate (engines/quotes.py): prices offered to a customer before a sale. Nothing is posted: no
    voucher, stock or credit-book row until it is turned into a bill (bill_id). Lines and totals are worked out by
    engines/gst.py exactly as the bill would be; `form` keeps what was typed so the New bill form opens filled in."""

    __tablename__ = "quotes"
    __table_args__ = (UniqueConstraint("business_id", "fy", "seq"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"))
    fy: Mapped[str] = mapped_column(String(7))
    seq: Mapped[int] = mapped_column(Integer)
    number: Mapped[str] = mapped_column(String(16))  # QT/26-27/0001
    items: Mapped[list] = mapped_column(JSON)  # same shape as Bill.items
    form: Mapped[dict] = mapped_column(JSON)  # the typed form (web/pages._refill shape) for "Make bill"
    total_paise: Mapped[int] = mapped_column(Integer)
    discount_paise: Mapped[int] = mapped_column(Integer, default=0)
    taxable_paise: Mapped[int | None] = mapped_column(Integer)
    cgst_paise: Mapped[int] = mapped_column(Integer, default=0)
    sgst_paise: Mapped[int] = mapped_column(Integer, default=0)
    igst_paise: Mapped[int] = mapped_column(Integer, default=0)
    round_off_paise: Mapped[int] = mapped_column(Integer, default=0)
    buyer: Mapped[dict | None] = mapped_column(JSON)
    place_of_supply: Mapped[str | None] = mapped_column(String(2))
    doc_kind: Mapped[str | None] = mapped_column(String(16))  # tax_invoice | bill_of_supply | None, as the bill
    valid_until: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(8), default="open")  # open | billed | lost
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("bills.id"))
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    actor: Mapped[str] = mapped_column(String(40), default="owner")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Item(Base):
    """Product/service master: name, HSN/SAC, unit, GST rate (basis points), prices. Fills invoice lines."""

    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("business_id", "name"),
                      UniqueConstraint("business_id", "barcode", name="uq_items_business_barcode"))
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    hsn: Mapped[str | None] = mapped_column(String(8))
    unit: Mapped[str | None] = mapped_column(String(10))
    gst_bp: Mapped[int] = mapped_column(Integer, default=0)
    price_paise: Mapped[int | None] = mapped_column(Integer)  # sale rate before tax
    purchase_paise: Mapped[int | None] = mapped_column(Integer)
    mrp_paise: Mapped[int | None] = mapped_column(Integer)  # printed MRP (GST included), optional; caps suggestions
    category: Mapped[str | None] = mapped_column(String(60))  # owner's own grouping ("Fans", "Wires"), optional
    brand: Mapped[str | None] = mapped_column(String(60))
    # the code printed under the bars on the pack (EAN-13 / UPC / Code 128 ...), scanned with the phone camera or a
    # USB / Bluetooth scanner to find the item on a bill, purchase or stock count (engines/barcodes.py). One per item
    barcode: Mapped[str | None] = mapped_column(String(48))
    # final purchase rate per piece on the latest purchase bill (after discounts; with GST when it can't be claimed
    # back, cost_incl_gst): the cost price that margins are worked out on. Set by stock.on_purchase only
    cost_paise: Mapped[int | None] = mapped_column(Integer)
    cost_incl_gst: Mapped[bool] = mapped_column(default=False, server_default=false())
    opening_stock: Mapped[str | None] = mapped_column(String(20))  # qty as text (decimal), until stock books exist
    reorder_level: Mapped[str | None] = mapped_column(String(20))  # qty as text (decimal); low-stock alert below it
    place_id: Mapped[int | None] = mapped_column(ForeignKey("shop_places.id"), index=True)  # where it is kept
    # picture of the product (MediaAsset kind photo): the owner's own, or one found on the web from the item's name
    # when a purchase brought it in (engines/item_images.py). photo_src owner | web | none (looked, nothing found)
    photo_id: Mapped[int | None] = mapped_column(ForeignKey("media_assets.id"))
    photo_src: Mapped[str | None] = mapped_column(String(8))
    # a second selling unit (engines/units.py): bought per cylinder (unit), sold per kg too. alt_per = alt units in
    # one unit ("40"), alt_price_paise = sale price per alt unit (stored like price_paise)
    alt_unit: Mapped[str | None] = mapped_column(String(10))
    alt_per: Mapped[str | None] = mapped_column(String(20))
    alt_price_paise: Mapped[int | None] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ShopPlace(Base):
    """A place in the shop or godown where stock is kept ("Rack 3 top shelf", "Godown left wall"), with the photo
    the owner took of it. Items point here (Item.place_id) so anyone can ask "where is X?" (engines/places.py)."""

    __tablename__ = "shop_places"
    __table_args__ = (UniqueConstraint("business_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    note: Mapped[str | None] = mapped_column(String(200))  # how to get there: "behind the counter, left"
    photo_id: Mapped[int | None] = mapped_column(ForeignKey("media_assets.id"))
    # every picture of the place, first = photo_id: the photos taken, or the 6 frames cut from a video on the phone
    # (the video itself is never uploaded); None = only photo_id (places saved before 2026-12-18)
    photo_ids: Mapped[list | None] = mapped_column(JSON)
    from_video: Mapped[bool] = mapped_column(default=False, server_default=false())
    # the place's video itself, made small on the phone (<= 30 s, ~480 px, a few MB: app.js smallVideo); None = none
    video_id: Mapped[int | None] = mapped_column(ForeignKey("media_assets.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class StockMove(Base):
    """Stock in (+) / out (-) of an Item, only from documents: sale bills, credit notes, purchase bills and supplier
    credit notes (engines/stock.py). Opening stock is Item.opening_stock. Append-only: a cancelled document gets
    moves the other way (cancels_id). value_paise = cost of stock bought (purchases only), for weighted average."""

    __tablename__ = "stock_moves"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # sale | sale_return | purchase | purchase_return | count | adjust
    qty: Mapped[str] = mapped_column(String(20))  # signed decimal as text, like bill lines
    value_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("bills.id"))
    credit_note_id: Mapped[int | None] = mapped_column(ForeignKey("credit_notes.id"))
    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_bills.id"))
    count_id: Mapped[int | None] = mapped_column(ForeignKey("stock_counts.id"), index=True)
    cancels_id: Mapped[int | None] = mapped_column(ForeignKey("stock_moves.id"), unique=True)
    # which price batch the qty came into / went out of (None = opening stock or stock from before batches)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("stock_batches.id"), index=True)
    on: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class StockCount(Base):
    """A stock count: the owner counted what is really on the shelf and the stock was set to it. Each counted item
    whose system qty was different gets one StockMove (kind count, qty = counted - system, no value: the stock is
    then valued at the item's average cost like any other). lines = [{item_id, name, unit, was, counted}] as shown
    when saved. Undo = cancelled_at + the opposite moves (engines/stock.py)."""

    __tablename__ = "stock_counts"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    # count = set to what was counted; adjust = a stock adjustment (engines/stockadjust.py): so many pieces
    # damaged / expired / lost / given free / used in the shop / found, lines then also carry qty (signed) + value
    kind: Mapped[str] = mapped_column(String(10), default="count", server_default="count")
    reason: Mapped[str | None] = mapped_column(String(20))  # adjust only: stockadjust.REASONS key
    on: Mapped[date] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(200))
    lines: Mapped[list] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(40), default="owner")
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class StockBatch(Base):
    """Stock of one item bought at one purchase rate: every purchase at the same final rate per piece adds to the
    same batch, a different rate opens a new one. The quantity left is the sum of the StockMoves carrying the batch
    (engines/stock.py). sell_paise = the owner's sale price for this batch (stored like Item.price_paise); empty =
    the item's price. The sales bill picks a batch per line (oldest first when the owner doesn't pick)."""

    __tablename__ = "stock_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    cost_paise: Mapped[int] = mapped_column(Integer)  # final purchase rate per piece (as Item.cost_paise)
    cost_incl_gst: Mapped[bool] = mapped_column(default=False, server_default=false())
    sell_paise: Mapped[int | None] = mapped_column(Integer)
    sell_alt_paise: Mapped[int | None] = mapped_column(Integer)  # sale price per second unit (Item.alt_unit)
    first_on: Mapped[date] = mapped_column(Date)  # date of the first purchase into it (oldest is sold first)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PriceChange(Base):
    """A price adjustment (engines/repricing.py): many items' sale price or MRP changed at once (by %, by Rs, or to
    a margin on cost). lines = [{item_id, name, old, new, old_alt, new_alt, batches: [{id, old, new}]}] as saved;
    Undo puts the old prices back on items still at the new price (cancelled_at)."""

    __tablename__ = "price_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    field: Mapped[str] = mapped_column(String(8))  # sale | mrp
    how: Mapped[str] = mapped_column(String(12))  # up_pct | down_pct | up_amt | down_amt | margin
    value: Mapped[str] = mapped_column(String(20))  # the % or Rs typed, as text
    rounding: Mapped[int] = mapped_column(Integer, default=0)  # paise: 0 = none, 100 = Rs 1, 500, 1000
    which: Mapped[str | None] = mapped_column(String(200))  # the filter as words ("Category Fans, brand Havells")
    note: Mapped[str | None] = mapped_column(String(200))
    lines: Mapped[list] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(40), default="owner")
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class YearClose(Base):
    """A financial year closed (engines/yearend.py): its figures as they were when closed (summary JSON), and
    reopened_at when the owner opened it again. Business.books_closed_upto is the lock itself."""

    __tablename__ = "year_closes"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    fy: Mapped[str] = mapped_column(String(7))  # "2025-26"
    summary: Mapped[dict] = mapped_column(JSON)
    actor: Mapped[str] = mapped_column(String(40), default="owner")
    reopened_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class WantedItem(Base):
    """Wanted list: something a customer asked for that the shop didn't have (or the owner wants to order). Stays
    open until ordered, arrived (a purchase bill with the same item name marks it, engines/wanted.py), done
    (customer told) or dropped.
    asked_by/phone = who to tell when it arrives (typed at the counter; not consent to message them)."""

    __tablename__ = "wanted_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    qty: Mapped[str | None] = mapped_column(String(20))  # decimal as text; empty = not said
    asked_by: Mapped[str | None] = mapped_column(String(80))
    phone: Mapped[str | None] = mapped_column(String(15))
    note: Mapped[str | None] = mapped_column(String(200))
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"))
    status: Mapped[str] = mapped_column(String(10), default="open")  # open|ordered|arrived|done|dropped
    purchase_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_bills.id"))  # the bill it arrived on
    actor: Mapped[str] = mapped_column(String(40), default="owner")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class OrderList(Base):
    """An order list for a supplier (engines/orderlists.py): items to ask one supplier for, or a general list for any
    supplier (supplier_id and supplier_name both empty). supplier_name = a supplier typed that isn't in Suppliers yet.
    Several lists per supplier. lines = [{name, qty, unit, item_id, wanted_ids: [requests on the wanted list it
    covers], made: [WantedItem ids made when the list was marked ordered, so a purchase bill marks them arrived]}].
    status draft -> ordered (and back). Shares no money: quantities only."""

    __tablename__ = "order_lists"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"))
    supplier_name: Mapped[str | None] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(15))  # supplier's WhatsApp number for this list
    title: Mapped[str | None] = mapped_column(String(80))
    note: Mapped[str | None] = mapped_column(String(300))
    lines: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(10), default="draft")  # draft|ordered
    ordered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    actor: Mapped[str] = mapped_column(String(40), default="owner")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Account(Base):
    """A ledger in the chart of accounts (engines/books.py GROUPS). key = system ledger (cash, sales, cgst_out, ...);
    contact_id = the party ledger of a customer/supplier."""

    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("business_id", "name"), UniqueConstraint("business_id", "key"),
                      UniqueConstraint("business_id", "contact_id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    group: Mapped[str] = mapped_column(String(24))
    key: Mapped[str | None] = mapped_column(String(16))
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Voucher(Base):
    """Accounting voucher. Append-only: cancel = reversal voucher (reverses_id). Lines must balance (books.post)."""

    __tablename__ = "vouchers"
    __table_args__ = (UniqueConstraint("business_id", "vtype", "fy", "seq"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    vtype: Mapped[str] = mapped_column(String(12))  # sales | purchase | receipt | payment | contra | journal | ...
    fy: Mapped[str] = mapped_column(String(7))  # 2026-27
    seq: Mapped[int] = mapped_column(Integer)
    number: Mapped[str] = mapped_column(String(20))  # SAL/26-27/0001
    on: Mapped[date] = mapped_column(Date, index=True)  # voucher date (IST)
    narration: Mapped[str | None] = mapped_column(String(200))
    actor: Mapped[str] = mapped_column(String(40), default="owner")  # owner | staff:<id> | agent:<name> | system
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"), index=True)
    bill_id: Mapped[int | None] = mapped_column(ForeignKey("bills.id"), index=True)
    ledger_entry_id: Mapped[int | None] = mapped_column(ForeignKey("ledger_entries.id"), index=True)
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("vouchers.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class VoucherLine(Base):
    """amount_paise > 0 = debit, < 0 = credit."""

    __tablename__ = "voucher_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    voucher_id: Mapped[int] = mapped_column(ForeignKey("vouchers.id"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)


class Supplier(Base):
    """A business the shop buys from. Kept apart from Contact (customers get reminders/offers; suppliers never do).
    account_id = its ledger under Sundry Creditors (credit balance = what the shop owes)."""

    __tablename__ = "suppliers"
    __table_args__ = (UniqueConstraint("business_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    gstin: Mapped[str | None] = mapped_column(String(15), index=True)
    state_code: Mapped[str | None] = mapped_column(String(2))
    address: Mapped[str | None] = mapped_column(String(300))
    phone: Mapped[str | None] = mapped_column(String(15))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    # Where this supplier's PDFs put each column, learned when the owner saves a bill (engines/doc_layout.py)
    layout: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SupplierItem(Base):
    """What the owner calls a supplier's product: the supplier's code (or its description when it prints no code)
    -> the owner's own item name, HSN, unit, GST rate. Learned on every saved purchase; fills the next bill."""

    __tablename__ = "supplier_items"
    __table_args__ = (UniqueConstraint("supplier_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    key: Mapped[str] = mapped_column(String(130))  # "c:<code>" or "n:<description, lower case>"
    code: Mapped[str | None] = mapped_column(String(40))
    vendor_name: Mapped[str | None] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(80))
    hsn: Mapped[str | None] = mapped_column(String(8))
    unit: Mapped[str | None] = mapped_column(String(10))
    gst_bp: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ReadDoc(Base):
    """Text of a supplier document just read, kept until the owner saves the purchase so BizSaathi can learn the
    supplier's layout from the corrected lines. Deleted on save; anything older than 2 days is purged by the tick."""

    __tablename__ = "read_docs"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class PurchaseBill(Base):
    """A supplier's invoice (kind=purchase) or credit note (kind=return) entered into the books. Amounts are our own
    maths (engines/purchases.py); written_paise = the total printed on the document. Append-only: cancel = the
    voucher is reversed and cancelled_at set."""

    __tablename__ = "purchase_bills"
    __table_args__ = (UniqueConstraint("business_id", "supplier_id", "kind", "doc_no"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # purchase | return
    doc_no: Mapped[str] = mapped_column(String(40))
    doc_date: Mapped[date] = mapped_column(Date)
    ref_no: Mapped[str | None] = mapped_column(String(40))  # credit note: original invoice no.
    lines: Mapped[list] = mapped_column(JSON)  # gst.compute() lines
    taxable_paise: Mapped[int] = mapped_column(BigInteger)
    cgst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    sgst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    igst_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    round_off_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    total_paise: Mapped[int] = mapped_column(BigInteger)
    written_paise: Mapped[int | None] = mapped_column(BigInteger)
    voucher_id: Mapped[int] = mapped_column(ForeignKey("vouchers.id"))
    # input GST taken as credit (Input CGST/SGST/IGST ledgers). False = the tax is part of the purchase cost:
    # the shop isn't a regular GST dealer, or the supplier has no GSTIN
    itc: Mapped[bool] = mapped_column(default=True, server_default=true())
    actor: Mapped[str] = mapped_column(String(40), default="owner")
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    cancel_reason: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ImportBatch(Base):
    """An uploaded file from other billing software, parsed and waiting for the owner's OK (preview first)."""

    __tablename__ = "import_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    source: Mapped[str] = mapped_column(String(20))
    filename: Mapped[str | None] = mapped_column(String(120))
    data: Mapped[dict] = mapped_column(JSON)
    applied_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PayLink(Base):
    """Short link behind the 'Pay now' button: /pay/<token> opens the customer's UPI app."""

    __tablename__ = "pay_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"))
    amount_paise: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | claimed | confirmed | denied
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PaymentPromise(Base):
    __tablename__ = "payment_promises"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id"))
    due_at: Mapped[datetime] = mapped_column(UTCDateTime)
    balance_at_promise_paise: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | kept | broken | replaced
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ScheduledJob(Base):
    """Schedule engine. Claimed with a conditional UPDATE so two ticks never run the same job."""

    __tablename__ = "scheduled_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24))  # customer_reminder | promise_followup | owner_task
    run_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    # pending | running | done | failed | cancelled
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class MessageLog(Base):
    """Every inbound and outbound WhatsApp message. wa_message_id makes inbound handling idempotent."""

    __tablename__ = "message_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), index=True)
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    wa_message_id: Mapped[str | None] = mapped_column(String(128), unique=True)
    peer_wa_id: Mapped[str] = mapped_column(String(20), index=True)
    kind: Mapped[str] = mapped_column(String(20))  # text | audio | image | template | interactive | ...
    body: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="received")
    alerted: Mapped[bool] = mapped_column(default=False)  # owner told about a failed delivery
    category: Mapped[str | None] = mapped_column(String(12))  # outbound: marketing | utility | service (pricing)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class UsageCounter(Base):
    """Messages used per business per month (IST), by kind. extra = units bought on top of the plan."""

    __tablename__ = "usage_counters"
    __table_args__ = (UniqueConstraint("business_id", "month", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    month: Mapped[str] = mapped_column(String(7))  # 2026-12
    kind: Mapped[str] = mapped_column(String(12))  # reminder | broadcast
    count: Mapped[int] = mapped_column(Integer, default=0)
    extra: Mapped[int] = mapped_column(Integer, default=0)


class Lead(Base):
    """An enquiry that is not a customer yet. Converted leads point to the Contact they became."""

    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    wa_id: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual | pricelist | promo | referral | card
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)  # open | won | lost
    next_follow_up: Mapped[datetime | None] = mapped_column(UTCDateTime)
    contact_id: Mapped[int | None] = mapped_column(ForeignKey("contacts.id"))
    promotion_id: Mapped[int | None] = mapped_column(ForeignKey("promotions.id"), index=True)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    referred_by: Mapped[str | None] = mapped_column(String(20))  # wa_id of the customer who shared the offer
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Subscription(Base):
    """A plan subscription (UPI Autopay) or a one-time top-up, as created at the billing provider."""

    __tablename__ = "subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    provider: Mapped[str] = mapped_column(String(20))
    provider_ref: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(10))  # plan | topup
    plan: Mapped[str | None] = mapped_column(String(12))
    period: Mapped[str | None] = mapped_column(String(8))  # monthly | yearly
    units: Mapped[int] = mapped_column(Integer, default=0)  # top-up: extra units
    counter: Mapped[str] = mapped_column(String(10), default="reminder")  # top-up: reminder | broadcast
    amount_paise: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="created")  # created|active|halted|cancelled|paid
    url: Mapped[str] = mapped_column(String(300))
    current_end: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class BillingEvent(Base):
    """Provider webhook ids already handled (providers retry; handle each event once)."""

    __tablename__ = "billing_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(20))
    event_id: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("provider", "event_id"),)


class SupportTicket(Base):
    """Level 3-4 support: bugs for the founder to fix, refunds/complaints/billing for the founder to decide."""

    __tablename__ = "support_tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    # bug | refund | billing | complaint | human | feature | low_rating | other
    category: Mapped[str] = mapped_column(String(20))
    summary: Mapped[str] = mapped_column(String(300))
    details: Mapped[str | None] = mapped_column(Text)
    needs_founder: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | closed
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Approval(Base):
    """Decisions only the founder makes (refunds, discounts, partners). The bot never executes money moves."""

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("support_tickets.id"))
    kind: Mapped[str] = mapped_column(String(12))  # refund | discount | partner | other
    summary: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)  # open | approved | rejected
    note: Mapped[str | None] = mapped_column(String(300))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Prospect(Base):
    """A shop the founder wants to bring onto BizSaathi (founder's own sales list, /admin/growth). Not tenant data:
    no business_id scoping; business_id is set once the prospect's mobile signs up."""

    __tablename__ = "prospects"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))  # shop name
    owner_name: Mapped[str | None] = mapped_column(String(80))
    phone: Mapped[str | None] = mapped_column(String(20), index=True)  # 91XXXXXXXXXX
    area: Mapped[str | None] = mapped_column(String(80))  # street / town
    kind: Mapped[str | None] = mapped_column(String(40))  # hardware, electrical, kirana...
    source: Mapped[str] = mapped_column(String(20), default="visit")  # visit | wholesaler | referral | whatsapp | ...
    stage: Mapped[str] = mapped_column(String(12), default="new", index=True)  # founder.growth.STAGES
    lang: Mapped[str] = mapped_column(String(4), default="ta")  # language of the message drafts
    next_on: Mapped[date | None] = mapped_column(Date, index=True)  # next follow-up day (IST)
    note: Mapped[str | None] = mapped_column(String(500))
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Partner(Base):
    """A local agent / CA office / dealer who brings shops (founder/partners.py). Their link is
    /p/<code> = landing page with src=partner&tag=<code>; they earn commission_paise once per shop that pays.
    The founder pays them outside the app; PartnerPayout records what was paid."""

    __tablename__ = "partners"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str | None] = mapped_column(String(20))
    area: Mapped[str | None] = mapped_column(String(80))
    code: Mapped[str] = mapped_column(String(30), unique=True)  # lowercase letters/digits/dashes
    token: Mapped[str] = mapped_column(String(40), unique=True)  # secret for their own page /partner/<token>
    commission_paise: Mapped[int] = mapped_column(Integer, default=0)  # per shop, once, on its first payment
    active: Mapped[bool] = mapped_column(default=True, server_default=true())
    note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PartnerPayout(Base):
    """What the founder paid a partner for one month (IST, YYYY-MM): shops whose first payment fell in it."""

    __tablename__ = "partner_payouts"
    __table_args__ = (UniqueConstraint("partner_id", "month"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), index=True)
    month: Mapped[str] = mapped_column(String(7))
    shops: Mapped[int] = mapped_column(Integer)
    amount_paise: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String(200))
    paid_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AppState(Base):
    """Small key/value store for app-wide bookkeeping (e.g. date of the last founder brief)."""

    __tablename__ = "app_state"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(String(200))


class SupportInteraction(Base):
    """One question answered by the support agent, with the owner's rating."""

    __tablename__ = "support_interactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str | None] = mapped_column(Text)
    tools_used: Mapped[list] = mapped_column(JSON, default=list)
    rating: Mapped[str | None] = mapped_column(String(4))  # up | down
    ticket_id: Mapped[int | None] = mapped_column(ForeignKey("support_tickets.id"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


# ---------------- web app ----------------

class LoginCode(Base):
    """One-time 6-digit login code sent on WhatsApp. Only a keyed hash is stored."""

    __tablename__ = "login_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    wa_id: Mapped[str] = mapped_column(String(20), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(45), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(default=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class User(Base):
    """A person who logs in to the web app: by mobile or email + password, or Google. A business owner always has a
    verified mobile (it is the shop's WhatsApp identity, Business.owner_wa_id). Staff may be email-only."""

    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str | None] = mapped_column(String(80))
    mobile: Mapped[str | None] = mapped_column(String(20), unique=True)  # 91XXXXXXXXXX
    mobile_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    email: Mapped[str | None] = mapped_column(String(254), unique=True)  # lower case
    email_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    password_hash: Mapped[str | None] = mapped_column(String(200))  # scrypt$n$r$p$salt$hash
    google_sub: Mapped[str | None] = mapped_column(String(64), unique=True)
    language: Mapped[str] = mapped_column(String(8), default="en")
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class OtpCode(Base):
    """One-time 6-digit code sent by SMS or email. purpose: verify (sign-up / add mobile) | reset (password).
    Only a keyed hash is stored. target = 91XXXXXXXXXX or an email address."""

    __tablename__ = "otp_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    target: Mapped[str] = mapped_column(String(254), index=True)
    purpose: Mapped[str] = mapped_column(String(10))
    code_hash: Mapped[str] = mapped_column(String(64))
    ip: Mapped[str | None] = mapped_column(String(45), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(default=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class LoginFailure(Base):
    """Wrong password, for the per-IP limit (the per-account limit is User.failed_logins)."""

    __tablename__ = "login_failures"
    id: Mapped[int] = mapped_column(primary_key=True)
    ip: Mapped[str | None] = mapped_column(String(45), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class StaffUser(Base):
    """Someone the owner invited to the web app with limited rights."""

    __tablename__ = "staff_users"
    __table_args__ = (UniqueConstraint("business_id", "wa_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    wa_id: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(80))
    active: Mapped[bool] = mapped_column(default=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)  # linked on verified mobile
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class WebSession(Base):
    """Logged-in browser. role: owner | staff | founder. The cookie holds the token; we store its hash."""

    __tablename__ = "web_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    csrf: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(8))
    wa_id: Mapped[str] = mapped_column(String(20))
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), index=True)
    staff_id: Mapped[int | None] = mapped_column(ForeignKey("staff_users.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    revoked: Mapped[bool] = mapped_column(default=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AuditLog(Base):
    """Who did what in the web app (owner, staff, founder)."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id"), index=True)
    actor: Mapped[str] = mapped_column(String(40))  # owner | staff:<id> | founder
    action: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class PushSubscription(Base):
    """A phone (browser) that gets owner alerts as notifications. Tied to the login session that turned it on, so
    logging out (or logout on all phones) stops the alerts. endpoint = push-service URL the browser gave us."""

    __tablename__ = "push_subscriptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    web_session_id: Mapped[int] = mapped_column(ForeignKey("web_sessions.id"), index=True)
    endpoint: Mapped[str] = mapped_column(String(500), unique=True)
    p256dh: Mapped[str] = mapped_column(String(100))
    auth: Mapped[str] = mapped_column(String(40))
    failures: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class MediaAsset(Base):
    """Images/videos the owner uploads or we generate (posters, promo videos). token = unguessable public name,
    needed so Instagram/Facebook can fetch a poster; everything else is only served to the logged-in owner."""

    __tablename__ = "media_assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    token: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(12))  # photo | poster | video
    mime: Mapped[str] = mapped_column(String(40))
    data: Mapped[bytes] = mapped_column(LargeBinary)
    public: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Promotion(Base):
    """An offer the owner promotes. code: customers send "OFFER <code>" -> lead tagged with this promotion."""

    __tablename__ = "promotions"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    code: Mapped[str] = mapped_column(String(8), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(80))
    text: Mapped[str] = mapped_column(String(600))  # final text the owner approved
    language: Mapped[str] = mapped_column(String(8), default="en")
    photo_id: Mapped[int | None] = mapped_column(ForeignKey("media_assets.id"))
    poster_id: Mapped[int | None] = mapped_column(ForeignKey("media_assets.id"))
    story_id: Mapped[int | None] = mapped_column(ForeignKey("media_assets.id"))  # 9:16 poster
    video_id: Mapped[int | None] = mapped_column(ForeignKey("media_assets.id"))
    sent_count: Mapped[int] = mapped_column(Integer, default=0)
    posted: Mapped[list] = mapped_column(JSON, default=list)  # ["facebook", "instagram"]
    festival: Mapped[str | None] = mapped_column(String(24))  # drafted automatically for this festival (key:year)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)


class SocialAccount(Base):
    """Owner's connected Facebook Page / Instagram account. Token encrypted (app.web.crypto)."""

    __tablename__ = "social_accounts"
    __table_args__ = (UniqueConstraint("business_id", "network"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    business_id: Mapped[int] = mapped_column(ForeignKey("businesses.id"), index=True)
    network: Mapped[str] = mapped_column(String(12))  # facebook | instagram
    account_id: Mapped[str] = mapped_column(String(40))
    name: Mapped[str | None] = mapped_column(String(120))
    token_enc: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SocialPost(Base):
    """BizSaathi's OWN marketing post (founder's Facebook Page + Instagram), planned by app/founder/social.py.
    Not a shop's post: no business_id. token = unguessable public name for the image/video Meta fetches.
    status: draft (waiting for the founder) | approved | posting | posted | failed | skipped."""

    __tablename__ = "social_posts"
    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    theme: Mapped[str] = mapped_column(String(30), index=True)
    lang: Mapped[str] = mapped_column(String(4))
    kind: Mapped[str] = mapped_column(String(8))  # post | reel
    title: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(String(400))
    caption: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)  # when it goes out
    status: Mapped[str] = mapped_column(String(10), default="draft", index=True)
    image: Mapped[bytes | None] = mapped_column(LargeBinary)
    video: Mapped[bytes | None] = mapped_column(LargeBinary)
    results: Mapped[dict | None] = mapped_column(JSON)  # {network: {"id", "post_id", "container", "error"}}
    metrics: Mapped[dict | None] = mapped_column(JSON)  # {network: {"views", "reach", "likes", ...}}
    metrics_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    tries: Mapped[int] = mapped_column(default=0, server_default="0")
    posted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SocialStat(Base):
    """Followers of BizSaathi's own Page / Instagram account, once a day (app/founder/social.py)."""

    __tablename__ = "social_stats"
    __table_args__ = (UniqueConstraint("day", "network"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date)
    network: Mapped[str] = mapped_column(String(12))
    followers: Mapped[int] = mapped_column(Integer)


class GstinRecord(Base):
    """What the GST registry says about one GSTIN (engines/gst_lookup.py), kept so the same number is not paid for
    twice. Public registry data, not a shop's customer data: no business_id, never says which shop looked it up."""

    __tablename__ = "gstin_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    gstin: Mapped[str] = mapped_column(String(15), unique=True, index=True)
    found: Mapped[bool] = mapped_column(default=True)
    legal_name: Mapped[str | None] = mapped_column(String(200))
    trade_name: Mapped[str | None] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(String(400))
    pincode: Mapped[str | None] = mapped_column(String(10))
    status: Mapped[str | None] = mapped_column(String(30))  # Active | Cancelled | Suspended ...
    taxpayer_type: Mapped[str | None] = mapped_column(String(40))  # Regular | Composition ...
    constitution: Mapped[str | None] = mapped_column(String(80))  # Proprietorship | Private Limited Company ...
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
