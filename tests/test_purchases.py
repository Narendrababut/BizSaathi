"""Purchase bills from suppliers: reading the multi-row ERP layout, telling a purchase from a sale by our own GSTIN,
the purchase / debit-note / payment vouchers, round-off vs printed total, duplicates, cancel, and the web flow.
All documents are made up (tests/supplier_doc.py)."""

from datetime import date

import pytest
import supplier_doc as sd
from conftest import NOW
from sqlalchemy import select
from test_bill_photo import upload
from test_bill_photo import web_ai as web_ai  # noqa: F401 - fixture
from test_web import OTHER, OWNER, STAFF, biz, csrf_of, login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.ai import bill_photo
from app.engines import books, doc_reader, gst, purchases
from app.engines.purchases import PurchaseError, PurchaseIn
from app.models import Business, PurchaseBill, Supplier, Voucher


def _shop(db, wa="919000000021", gstin=sd.BUYER_GSTIN, on=True):
    b = Business(owner_wa_id=wa, name=sd.BUYER, onboarding_step="done", gstin=gstin, state_code="33")
    db.add(b)
    db.flush()
    if on:
        books.enable(db, b, at=NOW)
    return b


def _lines():
    return [gst.LineIn(n, str(q), r, hsn, "NOS", 1800, ("amt", d)) for n, hsn, q, r, _, d in sd.ITEMS]


def _invoice(**kw):
    base = dict(kind="purchase", supplier_name=sd.SELLER, doc_no="AC26INV0042", doc_date=date(2026, 11, 30),
                lines=_lines(), supplier_gstin=sd.SELLER_GSTIN, written_paise=sd.INVOICE_TOTAL)
    return PurchaseIn(**(base | kw))


def _bal(db, b, key):
    return books.balance(db, books.system(db, b, key))


# ---------------- reading ----------------

def test_reader_reads_multi_row_invoice_across_pages():
    raw = doc_reader.read(sd.text_invoice(), "text", sd.BUYER_GSTIN, "", sd.BUYER)
    assert raw["kind"] == "purchase"
    assert raw["party"]["company"] == sd.SELLER and raw["party"]["gstin"] == sd.SELLER_GSTIN
    assert (raw["doc_no"], raw["doc_date"]) == ("AC26INV0042", "2026-11-30")
    assert [i["name"] for i in raw["items"]] == [n for n, *_ in sd.ITEMS]  # item 3 is on page 2
    first = raw["items"][0]
    assert (first["qty"], first["rate"], first["discount"], first["gst_rate"], first["hsn"], first["unit"]) == \
        ("5.00", "1200.00", "600.00", "18", "74111000", "NOS")
    d = bill_photo.to_draft(raw)
    assert d.written_paise == sd.INVOICE_TOTAL and not d.skipped


def test_reader_reads_credit_note_with_original_invoice():
    raw = doc_reader.read(sd.text_credit_note(), "text", sd.BUYER_GSTIN, "", sd.BUYER)
    assert raw["kind"] == "purchase_return"
    assert (raw["doc_no"], raw["ref_no"], raw["total"]) == ("AC26CRN0007", "AC26INV0042", "826.00")
    assert [(i["name"], i["qty"]) for i in raw["items"]] == [("Wall Bracket 40kg Steel", "2.00")]


def test_document_from_someone_else_is_not_our_purchase():
    raw = doc_reader.read(sd.text_invoice(), "text", "33AABCZ9999K1ZC", "", "Another Shop")
    assert raw["kind"] != "purchase"


def test_pdf_of_the_invoice_reads_the_same():
    content = bill_photo.prepare(sd.pdf(sd.text_invoice()), "invoice.pdf")
    d, how = bill_photo.read(content, sd.BUYER, sd.BUYER_GSTIN, "", None, lambda: False)
    assert how == "free" and d.kind == "purchase" and len(d.items) == 3 and d.doc_no == "AC26INV0042"


# ---------------- engine ----------------

def test_purchase_voucher_input_gst_and_supplier_owed(db):
    b = _shop(db)
    pb = purchases.record(db, b, _invoice(), at=NOW)
    assert (pb.taxable_paise, pb.cgst_paise, pb.sgst_paise, pb.igst_paise) == (sd.INVOICE_TAXABLE, 157770, 157770, 0)
    assert pb.total_paise == sd.INVOICE_TOTAL == pb.taxable_paise + pb.cgst_paise + pb.sgst_paise
    s = db.get(Supplier, pb.supplier_id)
    assert purchases.owed(db, s) == sd.INVOICE_TOTAL
    assert _bal(db, b, "purchase") == sd.INVOICE_TAXABLE and _bal(db, b, "cgst_in") == 157770
    v = db.get(Voucher, pb.voucher_id)
    assert v.vtype == "purchase" and v.on == date(2026, 11, 30) and v.number.startswith("PUR/26-27/")
    assert books.trial_balance(db, b).balanced


def test_printed_total_within_a_rupee_is_round_off_else_flagged(db):
    b = _shop(db)
    w = purchases.work_out(b, sd.SELLER_GSTIN, _lines(), sd.INVOICE_TOTAL + 60)
    assert (w.totals.round_off, w.totals.total, w.mismatch) == (60, sd.INVOICE_TOTAL + 60, 0)
    far = purchases.work_out(b, sd.SELLER_GSTIN, _lines(), sd.INVOICE_TOTAL + 50000)
    assert far.mismatch == 50000 - far.totals.round_off and far.totals.total == sd.INVOICE_TOTAL + far.totals.round_off
    none = purchases.work_out(b, sd.SELLER_GSTIN, _lines())
    assert none.totals.total % 100 == 0  # nothing printed: rounded to the rupee


def test_supplier_in_another_state_is_igst(db):
    b = _shop(db)
    pb = purchases.record(db, b, _invoice(supplier_gstin=sd.SELLER_GSTIN_OTHER_STATE, written_paise=None), at=NOW)
    assert pb.cgst_paise == pb.sgst_paise == 0 and pb.igst_paise == 315540
    assert _bal(db, b, "igst_in") == 315540


def test_duplicates_books_off_and_future_dates_are_refused(db):
    b = _shop(db)
    purchases.record(db, b, _invoice(), at=NOW)
    for p, code in ((_invoice(), "duplicate"), (_invoice(doc_no=""), "doc_no_needed"),
                    (_invoice(doc_no="X1", doc_date=date(2026, 12, 25)), "future_date"),
                    (_invoice(doc_no="X2", supplier_gstin="33AAPFU0939F1Z3"), "bad_gstin"),
                    (_invoice(doc_no="X3", lines=[]), "no_lines")):
        with pytest.raises(PurchaseError) as e:
            purchases.record(db, b, p, at=NOW)
        assert e.value.code == code
    off = _shop(db, wa="919000000022", on=False)
    with pytest.raises(PurchaseError) as e:
        purchases.record(db, off, _invoice(), at=NOW)
    assert e.value.code == "books_off"


def test_credit_note_payment_and_cancel(db):
    b = _shop(db)
    pb = purchases.record(db, b, _invoice(), at=NOW)
    s = db.get(Supplier, pb.supplier_id)
    note = purchases.record(db, b, _invoice(kind="return", doc_no="AC26CRN0007", ref_no="AC26INV0042",
                                            doc_date=date(2026, 12, 8), written_paise=82600,
                                            lines=[gst.LineIn("Wall Bracket 40kg Steel", "2", 35000, "73089090",
                                                              "NOS", 1800)]), at=NOW)
    assert db.get(Voucher, note.voucher_id).vtype == "debit_note" and note.total_paise == 82600
    assert purchases.owed(db, s) == sd.INVOICE_TOTAL - 82600
    purchases.pay(db, b, s, 1000000, "bank", at=NOW)
    assert purchases.owed(db, s) == sd.INVOICE_TOTAL - 82600 - 1000000
    assert _bal(db, b, "bank") == -1000000
    purchases.cancel(db, b, pb, at=NOW)
    assert purchases.owed(db, s) == -82600 - 1000000  # supplier now owes us
    with pytest.raises(PurchaseError):
        purchases.cancel(db, b, pb, at=NOW)
    again = purchases.record(db, b, _invoice(), at=NOW)  # the corrected bill can be entered again
    assert again.doc_no == "AC26INV0042" and books.trial_balance(db, b).balanced


def test_same_supplier_found_by_gstin_and_other_shops_are_separate(db):
    b, other = _shop(db), _shop(db, wa="919000000023")
    first = purchases.record(db, b, _invoice(), at=NOW)
    second = purchases.record(db, b, _invoice(doc_no="AC26INV0050", supplier_name="Acme Cooling"), at=NOW)
    assert first.supplier_id == second.supplier_id
    theirs = purchases.record(db, other, _invoice(), at=NOW)
    assert theirs.supplier_id != first.supplier_id
    with pytest.raises(PurchaseError):
        purchases.get_supplier(db, other, first.supplier_id)
    with pytest.raises(PurchaseError):
        purchases.get_bill(db, other, first.id)


# ---------------- web ----------------

def _web_shop(db):
    b = biz(db)
    b.gstin, b.state_code = sd.BUYER_GSTIN, "33"
    books.start_for_new_shop(db, b, NOW)
    db.commit()
    return b


def _upload(web, data, path="/app/purchases/upload"):
    return web.post(path, data={"csrf": page_csrf(web, "/app/bills/photo")},
                    files={"photo": ("invoice.pdf", data, "application/pdf")})


def _form_of(html):
    """The purchase form's fields as the browser would send them."""
    import re

    data = dict(re.findall(r'name="([a-z_0-9]+)"[^>]*value="([^"]*)"', html))
    data["kind"] = re.search(r'<option value="(\w+)" selected', html).group(1)
    data["confirm_prices"] = "1"  # the owner confirms the sale prices (asked first: test_bill_entry)
    return data


def test_web_upload_fills_purchase_form_then_save(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    assert "/app/purchases" in web.get("/app/more").text
    r = _upload(web, sd.pdf(sd.text_invoice()))
    assert r.status_code == 200 and "Check every line" in r.text
    assert f'value="{sd.SELLER}"' in r.text and 'value="AC26INV0042"' in r.text and 'value="2026-11-30"' in r.text
    assert 'value="Gas Can R134 400g"' in r.text and 'value="600.00"' in r.text
    assert db.scalar(select(PurchaseBill)) is None  # the form only
    r = web.post("/app/purchases", data=_form_of(r.text))
    assert "Saved in the books" in r.text and "₹20,685.40" in r.text
    db.expire_all()
    pb = db.scalar(select(PurchaseBill))
    assert pb.total_paise == sd.INVOICE_TOTAL and pb.actor == "owner"
    s = db.get(Supplier, pb.supplier_id)
    page = web.get(f"/app/suppliers/{s.id}").text
    assert sd.SELLER in page and "₹20,685.40" in page
    assert sd.SELLER in web.get("/app/suppliers").text
    # same bill again: refused, nothing doubled
    r = web.post("/app/purchases", data=_form_of(_upload(web, sd.pdf(sd.text_invoice())).text))
    assert "already in your books" in r.text
    db.expire_all()
    assert len(db.scalars(select(PurchaseBill)).all()) == 1
    assert b.id == pb.business_id


def test_web_credit_note_from_the_bill_upload_page(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    r = _upload(web, sd.pdf(sd.text_credit_note()), path="/app/bills/photo")
    assert "Supplier credit note" in r.text and 'value="AC26INV0042"' in r.text
    web.post("/app/purchases", data=_form_of(r.text))
    db.expire_all()
    pb = db.scalar(select(PurchaseBill))
    assert pb.kind == "return" and pb.total_paise == 82600


def test_web_printed_total_far_off_needs_a_tick(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    form = _form_of(_upload(web, sd.pdf(sd.text_invoice())).text) | {"written": "25000"}
    r = web.post("/app/purchases", data=form)
    assert "add up to" in r.text and 'name="accept_diff"' in r.text
    assert db.scalar(select(PurchaseBill)) is None
    web.post("/app/purchases", data=form | {"accept_diff": "1", "csrf": csrf_of(r.text)})
    db.expire_all()
    pb = db.scalar(select(PurchaseBill))
    assert pb.total_paise == sd.INVOICE_TOTAL - 40 and pb.written_paise == 2500000  # ours, rounded to the rupee


def test_web_pay_supplier_and_cancel(web, fake_wa, db):
    b = _web_shop(db)
    pb = purchases.record(db, b, _invoice(), at=NOW)
    db.commit()
    login(web, fake_wa, OWNER)
    r = web.post(f"/app/suppliers/{pb.supplier_id}/pay",
                 data={"csrf": page_csrf(web), "amount": "5000", "via": "cash"})
    assert "₹5,000 paid" in r.text
    db.expire_all()
    assert purchases.owed(db, db.get(Supplier, pb.supplier_id)) == sd.INVOICE_TOTAL - 500000
    r = web.post(f"/app/purchases/{pb.id}/cancel", data={"csrf": page_csrf(web)})
    assert "Purchase deleted" in r.text
    db.expire_all()
    assert purchases.owed(db, db.get(Supplier, pb.supplier_id)) == -500000
    # supplier ledgers can't be picked in manual vouchers
    assert sd.SELLER not in web.get("/app/books/voucher/new?vtype=journal").text


def test_web_purchases_are_owner_only_and_per_shop(web, fake_wa, db):
    b = _web_shop(db)
    pb = purchases.record(db, b, _invoice(), at=NOW)
    db.commit()
    login(web, fake_wa, OTHER)
    assert sd.SELLER not in web.get("/app/suppliers").text
    assert "AC26INV0042" not in web.get(f"/app/purchases/{pb.id}", follow_redirects=True).text
    login(web, fake_wa, OWNER)
    web.post("/app/staff", data={"csrf": page_csrf(web, "/app/staff"), "phone": STAFF[2:], "name": "Ravi"})
    login(web, fake_wa, STAFF)
    assert web.get("/app/purchases").status_code == 403
    r = _upload(web, sd.pdf(sd.text_invoice()), path="/app/bills/photo")
    assert "Only the shop owner can enter purchases" in r.text


def test_web_ai_read_supplier_photo_goes_to_purchase_form(web_ai, fake_wa, db):
    _web_shop(db)
    login(web_ai, fake_wa, OWNER)
    web_ai.ai.answer = {"kind": "purchase", "party": {"name": "", "company": "Bosch Distributors", "phone": "",
                                                      "email": "", "gstin": "", "address": ""},
                        "items": [{"name": "Drill", "hsn": "", "qty": "2", "unit": "", "rate": "1000",
                                   "discount": "", "gst_rate": "18"}],
                        "total": "2,360", "paid": False, "doc_no": "B-77", "doc_date": "2026-12-01", "ref_no": ""}
    r = upload(web_ai)
    assert 'value="Bosch Distributors"' in r.text and 'value="B-77"' in r.text and 'value="2360"' in r.text
