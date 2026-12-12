"""Supplier bills in any layout: the supplier's product code on every line, more layouts read by the general readers
(no serial numbers, SAP-style 10/20/30), and BizSaathi learning each supplier's layout and product names from the
owner's corrections. All documents are made up (tests/supplier_doc.py)."""

from datetime import timedelta

import supplier_doc as sd
from conftest import NOW
from sqlalchemy import select
from test_purchases import _form_of, _upload, _web_shop
from test_web import OWNER, login
from test_web import web as web  # noqa: F401 - fixture

from app.ai import bill_photo
from app.engines import doc_layout, doc_reader, purchases
from app.models import Business, PurchaseBill, ReadDoc, Supplier, SupplierItem


def _rows(items):
    return [{"qty": str(q), "rate": f"{p / 100:.2f}", "name": d, "code": c, "hsn": h, "unit": "NOS",
             "disc": f"{pc}%", "gst": "18"} for c, d, h, q, p, pc in items]


# ---------------- general readers ----------------

def test_item_code_is_read_from_the_erp_layout():
    raw = doc_reader.read(sd.text_invoice(), "text", sd.BUYER_GSTIN, "", sd.BUYER)
    assert [i["code"] for i in raw["items"]] == ["017700SD00001", "027700SD00002", "037700SD00003"]
    d = bill_photo.to_draft(raw)
    assert d.items[0]["code"] == "017700SD00001" and d.items[0]["vname"] == "Copper Coil 9mm Soft"


TABLE_HEAD = "Material Code   Description of Goods        HSN        Qty    UOM     Rate      GST %     Amount"


def _table(serials: list[str]) -> str:
    rows = [("GB-101", "Steel Hinge 4in Heavy", "83021010", "24", "NOS", "65.00", "18", "1560.00"),
            ("GB-207", "Tower Bolt 6in Brass", "83024190", "10", "NOS", "120.00", "18", "1200.00")]
    body = []
    for s, (code, name, hsn, qty, unit, rate, g, amt) in zip(serials, rows, strict=True):
        body.append(f"{s:<4}{code:<12}{name:<28}{hsn:<11}{qty:>3}    {unit:<6}{rate:>8}{g:>8}{amt:>12}")
    return "\n".join(["GODWIN HARDWARE DISTRIBUTORS", f"GSTIN: {sd.SELLER_GSTIN}", "Invoice No: GB/1001",
                      "Date: 02-12-2026", "Bill To:", sd.BUYER, f"GSTIN: {sd.BUYER_GSTIN}", "",
                      "    " + TABLE_HEAD, *body, "", "Total" + " " * 80 + "3256.80"])


def test_rows_without_serial_numbers_and_sap_numbering_are_read():
    for serials in (["", ""], ["10", "20"], ["1", "2"]):
        raw = doc_reader.read(_table(serials), "text", sd.BUYER_GSTIN, "", sd.BUYER)
        assert raw["kind"] == "purchase", serials
        got = [(i["code"], i["name"], i["qty"], i["rate"], i["gst_rate"]) for i in raw["items"]]
        assert got == [("GB-101", "Steel Hinge 4in Heavy", "24", "65.00", "18"),
                       ("GB-207", "Tower Bolt 6in Brass", "10", "120.00", "18")], serials


def test_uploaded_as_supplier_bill_even_without_our_gstin():
    text, _ = sd.odd_invoice()
    assert doc_reader.read(text, "text", "", "", "Someone Else")["kind"] != "purchase"
    raw = doc_reader.read(text, "text", "", "", "Someone Else", purchase=True)
    assert raw["kind"] == "purchase" and raw["party"]["gstin"] == sd.ODD_GSTIN


def test_original_for_recipient_does_not_make_our_own_bill_a_purchase():
    text = "\n".join(["ORIGINAL FOR RECIPIENT", sd.BUYER, f"GSTIN: {sd.BUYER_GSTIN}", "Bill To: Kumar Stores",
                      "Item    Qty   Rate   Amount", "Cement bag   10   400   4000", "Total 4000"])
    assert doc_reader.read(text, "text", sd.BUYER_GSTIN, "", sd.BUYER)["kind"] == "sales"


# ---------------- learning a supplier's layout ----------------

def test_unknown_layout_comes_back_as_purchase_without_lines():
    text, total = sd.odd_invoice()
    raw = doc_reader.read(text, "text", sd.BUYER_GSTIN, "", sd.BUYER)
    assert raw["kind"] == "purchase" and raw["items"] == []
    assert raw["party"]["gstin"] == sd.ODD_GSTIN and raw["doc_no"] == "NL/26/0101"
    content = bill_photo.Content("text", text=text)
    d, how = bill_photo.read(content, sd.BUYER, sd.BUYER_GSTIN, "", None, lambda: False)
    assert how == "free" and d.kind == "purchase" and not d.items and d.text == text  # AI off: the owner types


def test_learned_layout_reads_the_next_bill_of_that_supplier():
    text, _ = sd.odd_invoice()
    layout = doc_layout.learn(text, _rows(sd.ODD_ITEMS_1))
    assert layout and layout["fields"]["name"]["dy"] == -1  # description sits on the row above the numbers
    text2, _ = sd.odd_invoice("NL/26/0144", "05-12-2026", sd.ODD_ITEMS_2)
    got = [(i["code"], i["name"], i["hsn"], i["qty"], i["rate"], i["discount"], i["gst_rate"])
           for i in doc_layout.apply(text2, layout)]
    assert got == [("NL-2208", "Pad Lock 50mm Brass Hardened", "83011000", "18", "430.00", "", "18"),
                   ("NL-7720", "Glass Door Handle 300mm Steel", "83024110", "6", "1200.00", "5%", "18")]
    raw = doc_reader.read(text2, "text", sd.BUYER_GSTIN, "", sd.BUYER,
                          layout_for=lambda g, n: layout if g == sd.ODD_GSTIN else None)
    assert raw["learned"] and len(raw["items"]) == 2


def test_learning_from_owners_own_names_still_finds_the_columns():
    """The owner typed their own item names (not the supplier's): the numbers and codes still place the columns."""
    text, _ = sd.odd_invoice()
    rows = [r | {"name": f"My item {n}"} for n, r in enumerate(_rows(sd.ODD_ITEMS_1))]
    layout = doc_layout.learn(text, rows)
    assert layout and "code" in layout["fields"] and layout["fields"]["name"]["dy"] == -1
    text2, _ = sd.odd_invoice("NL/26/0144", "05-12-2026", sd.ODD_ITEMS_2)
    assert [i["code"] for i in doc_layout.apply(text2, layout)] == ["NL-2208", "NL-7720"]


def test_lines_not_in_the_document_teach_nothing():
    text, _ = sd.odd_invoice()
    assert doc_layout.learn(text, [{"qty": "7", "rate": "999.99", "name": "Something else"}]) is None
    assert doc_layout.apply(text, None) == [] and doc_layout.apply(text, {"v": 99}) == []


# ---------------- web: first bill typed once, the next one read by itself ----------------

def test_web_first_bill_typed_once_next_bill_read_with_owner_names(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    text, total = sd.odd_invoice()
    r = _upload(web, sd.pdf(text))
    assert "Type the lines once" in r.text and f'value="{sd.ODD_GSTIN}"' in r.text and 'name="read_id"' in r.text
    form = _form_of(r.text)
    my_names = ["Mortise lock 65", "Padlock 50 brass", "Door closer 40kg"]
    for i, (code, _desc, hsn, qty, rate, pct) in enumerate(sd.ODD_ITEMS_1):
        form |= {f"code{i}": code, f"item{i}": my_names[i], f"hsn{i}": hsn, f"qty{i}": str(qty),
                 f"rate{i}": f"{rate / 100:.2f}", f"disc{i}": f"{pct}%", f"gst{i}": "18", f"unit{i}": "NOS"}
    form["written"] = f"{total / 100:.2f}"
    r = web.post("/app/purchases", data=form)
    assert "Saved in the books" in r.text and "learned this supplier" in r.text and "NL-4471" in r.text
    db.expire_all()
    s = db.scalar(select(Supplier).where(Supplier.gstin == sd.ODD_GSTIN))
    assert s.layout and db.scalar(select(ReadDoc)) is None  # text deleted once learned
    pb = db.scalar(select(PurchaseBill))
    assert pb.total_paise == total and [ln["code"] for ln in pb.lines] == ["NL-4471", "NL-2208", "NL-9013"]
    assert {k.code: k.name for k in db.scalars(select(SupplierItem))}["NL-2208"] == "Padlock 50 brass"

    text2, total2 = sd.odd_invoice("NL/26/0144", "05-12-2026", sd.ODD_ITEMS_2)
    r = _upload(web, sd.pdf(text2))
    assert "learned from your earlier bills" in r.text and "1 line(s) use your own item names" in r.text
    assert 'value="Padlock 50 brass"' in r.text and 'value="Glass Door Handle 300mm Steel"' in r.text
    assert 'value="NL-7720"' in r.text and 'value="1200"' in r.text
    r = web.post("/app/purchases", data=_form_of(r.text))
    assert "Saved in the books" in r.text
    db.expire_all()
    second = db.scalar(select(PurchaseBill).where(PurchaseBill.doc_no == "NL/26/0144"))
    assert second.total_paise == total2 and second.supplier_id == s.id and b.id == second.business_id


def test_kept_text_is_per_shop_and_purged(db):
    a = Business(owner_wa_id="919000000031", name="A", onboarding_step="done")
    other = Business(owner_wa_id="919000000032", name="B", onboarding_step="done")
    db.add_all([a, other])
    db.flush()
    rid = purchases.keep_text(db, a, "some text")
    assert purchases.take_text(db, other, rid) == "" and purchases.take_text(db, a, "x") == ""
    assert purchases.take_text(db, a, rid) == "some text" and purchases.take_text(db, a, rid) == ""
    db.get(ReadDoc, purchases.keep_text(db, a, "old")).created_at = NOW
    db.flush()
    assert purchases.purge_read_docs(db, NOW + timedelta(days=1)) == 0
    assert purchases.purge_read_docs(db, NOW + timedelta(days=3)) == 1
