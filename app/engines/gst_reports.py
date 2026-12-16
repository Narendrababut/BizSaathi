"""GST return data from our own records (read-only, integer paise): sales and purchase registers, GSTR-1 tables,
GSTR-3B summary, and a composition (CMP-08) turnover summary. The owner or their CA files the returns: BizSaathi
never files anything with the government (CLAUDE.md approval rules), it only prepares the numbers.

GSTR-1 sections (regular dealers):
- b2b: invoices to a buyer with a GSTIN, rate-wise per invoice
- b2cl: no buyer GSTIN, inter-state, invoice value above Rs 1,00,000, per invoice
- b2cs: every other B2C invoice, summed by place of supply + rate (credit notes on them netted here)
- cdnr: credit notes against B2B invoices; cdnur: credit notes against B2CL invoices
- nil: 0% lines (inter/intra, to registered/unregistered)
- hsn_b2b / hsn_b2c: HSN summary (Table 12 is split B2B / B2C), net of credit notes
- docs: invoice and credit-note number ranges, totals, cancelled
Cancelled invoices are left out of every table except docs (they count there as cancelled).
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import IST, to_ist
from app.engines import gst
from app.models import Bill, Business, CreditNote, PurchaseBill, Supplier

B2CL_LIMIT = 10_000_000  # paise: Rs 1,00,000 (from 1 Aug 2024)
TAX_KEYS = ("taxable_paise", "igst_paise", "cgst_paise", "sgst_paise")


def month_range(month: str) -> tuple[date, date]:
    """'2026-12' -> (1 Dec 2026, 1 Jan 2027). Raises ValueError for anything else."""
    y, m = month.split("-")
    start = date(int(y), int(m), 1)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


def _utc(d: date) -> datetime:
    return datetime.combine(d, time(0), IST)


def _zero() -> dict:
    return {k: 0 for k in TAX_KEYS}


def _add(acc: dict, src: dict, sign: int = 1) -> None:
    for k in TAX_KEYS:
        acc[k] += sign * src.get(k, 0)


def _rates(lines: list[dict]) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for ln in lines:
        _add(out.setdefault(ln.get("gst_bp", 0), _zero()), ln)
    return out


@dataclass
class Period:
    business: Business
    start: date
    end: date
    bills: list[Bill] = field(default_factory=list)
    notes: list[tuple[CreditNote, Bill]] = field(default_factory=list)
    purchases: list[tuple[PurchaseBill, Supplier]] = field(default_factory=list)


def load(session: Session, business: Business, start: date, end: date) -> Period:
    p = Period(business, start, end)
    p.bills = list(session.scalars(select(Bill).where(
        Bill.business_id == business.id, Bill.created_at >= _utc(start), Bill.created_at < _utc(end))
        .order_by(Bill.id)))
    for cn in session.scalars(select(CreditNote).where(
            CreditNote.business_id == business.id, CreditNote.created_at >= _utc(start),
            CreditNote.created_at < _utc(end)).order_by(CreditNote.id)):
        p.notes.append((cn, session.get(Bill, cn.bill_id)))
    for pb in session.scalars(select(PurchaseBill).where(
            PurchaseBill.business_id == business.id, PurchaseBill.doc_date >= start, PurchaseBill.doc_date < end,
            PurchaseBill.cancelled_at.is_(None)).order_by(PurchaseBill.doc_date, PurchaseBill.id)):
        p.purchases.append((pb, session.get(Supplier, pb.supplier_id)))
    return p


def _gstin(bill: Bill) -> str | None:
    return (bill.buyer or {}).get("gstin")


def _section(business: Business, bill: Bill) -> str:
    if _gstin(bill):
        return "b2b"
    if (bill.place_of_supply or business.state_code) != business.state_code and bill.total_paise > B2CL_LIMIT:
        return "b2cl"
    return "b2cs"


def _day(dt: datetime) -> str:
    return to_ist(dt).strftime("%d-%m-%Y")


def gstr1(p: Period) -> dict:
    b = p.business
    out: dict = {"b2b": [], "b2cl": [], "b2cs": {}, "cdnr": [], "cdnur": [], "nil": {}, "hsn_b2b": {},
                 "hsn_b2c": {}, "docs": []}
    issued = [x for x in p.bills if x.invoice_no and x.doc_kind != "bill_of_supply"]

    def hsn(section: str, lines: list[dict], sign: int) -> None:
        table = out["hsn_b2b" if section == "b2b" else "hsn_b2c"]
        for ln in lines:
            # one row per HSN + unit (UQC) + rate: gas sold per kg and per cylinder are two rows, never added up
            key = f"{ln.get('hsn') or '-'}|{(ln.get('unit') or '').lower()}|{ln.get('gst_bp', 0)}"
            row = table.setdefault(key, {"hsn": ln.get("hsn") or "", "unit": ln.get("unit") or "",
                                         "gst_bp": ln.get("gst_bp", 0), "qty": 0.0} | _zero())
            row["qty"] = round(row["qty"] + sign * float(ln.get("qty") or 0), 3)
            _add(row, ln, sign)

    def nil(bill: Bill, lines: list[dict], sign: int) -> None:
        inter = (bill.place_of_supply or b.state_code) != b.state_code
        key = ("inter" if inter else "intra") + ("_reg" if _gstin(bill) else "_unreg")
        out["nil"][key] = out["nil"].get(key, 0) + sign * sum(ln["taxable_paise"] for ln in lines)

    for bill in issued:
        if bill.cancelled_at is not None:
            continue
        section = _section(b, bill)
        taxed_lines = [ln for ln in bill.items if ln.get("gst_bp", 0)]
        zero_lines = [ln for ln in bill.items if not ln.get("gst_bp", 0)]
        if section in ("b2b", "b2cl"):
            for rate, sums in sorted(_rates(taxed_lines).items()):
                row = {"invoice_no": bill.invoice_no, "date": _day(bill.created_at), "value_paise": bill.total_paise,
                       "pos": bill.place_of_supply, "gst_bp": rate} | sums
                if section == "b2b":
                    row |= {"gstin": _gstin(bill), "name": (bill.buyer or {}).get("company")
                            or (bill.buyer or {}).get("name") or "", "reverse_charge": "N"}
                out[section].append(row)
        else:
            for rate, sums in _rates(taxed_lines).items():
                key = f"{bill.place_of_supply or b.state_code}|{rate}"
                _add(out["b2cs"].setdefault(key, {"pos": bill.place_of_supply or b.state_code, "gst_bp": rate}
                                            | _zero()), sums)
        if zero_lines:  # nil-rated lines go to Table 8 (to registered and unregistered buyers), as in GSTR-3B 3.1(c)
            nil(bill, zero_lines, 1)
        hsn(section, bill.items, 1)
    for cn, bill in p.notes:
        if not bill.invoice_no or bill.doc_kind == "bill_of_supply":
            continue
        section = _section(b, bill)
        if section == "b2cs":
            for rate, sums in _rates([ln for ln in cn.lines if ln.get("gst_bp", 0)]).items():
                key = f"{bill.place_of_supply or b.state_code}|{rate}"
                _add(out["b2cs"].setdefault(key, {"pos": bill.place_of_supply or b.state_code, "gst_bp": rate}
                                            | _zero()), sums, -1)
            zero = [ln for ln in cn.lines if not ln.get("gst_bp", 0)]
            if zero:
                nil(bill, zero, -1)
        else:
            zero = [ln for ln in cn.lines if not ln.get("gst_bp", 0)]
            if zero:
                nil(bill, zero, -1)
            for rate, sums in sorted(_rates([ln for ln in cn.lines if ln.get("gst_bp", 0)]).items()):
                row = {"note_no": cn.number, "date": _day(cn.created_at), "invoice_no": bill.invoice_no,
                       "invoice_date": _day(bill.created_at), "value_paise": cn.total_paise,
                       "pos": bill.place_of_supply, "gst_bp": rate} | sums
                if section == "b2b":
                    row |= {"gstin": _gstin(bill), "name": (bill.buyer or {}).get("company")
                            or (bill.buyer or {}).get("name") or ""}
                    out["cdnr"].append(row)
                else:
                    out["cdnur"].append(row | {"type": "B2CL"})
        hsn(section, cn.lines, -1)
    if issued:
        nums = [x.invoice_no for x in issued]
        out["docs"].append({"kind": "Invoices for outward supply", "from": nums[0], "to": nums[-1],
                            "total": len(nums), "cancelled": sum(1 for x in issued if x.cancelled_at)})
    if p.notes:
        nums = [cn.number for cn, _ in p.notes]
        out["docs"].append({"kind": "Credit notes", "from": nums[0], "to": nums[-1], "total": len(nums),
                            "cancelled": 0})
    out["b2cs"] = list(out["b2cs"].values())
    out["hsn_b2b"] = list(out["hsn_b2b"].values())
    out["hsn_b2c"] = list(out["hsn_b2c"].values())
    return out


def gstr3b(p: Period) -> dict:
    """3.1(a) taxable outward supplies, 3.1(c) nil-rated, 4(A)(5) input credit, 4(D) not claimed, and the
    difference per tax head (before the set-off order the portal applies: a guide, the CA checks)."""
    outward, nil_rated = _zero(), 0
    for bill in p.bills:
        if not bill.invoice_no or bill.doc_kind == "bill_of_supply" or bill.cancelled_at is not None:
            continue
        for ln in bill.items:
            if ln.get("gst_bp", 0):
                _add(outward, ln)
            else:
                nil_rated += ln["taxable_paise"]
    for cn, bill in p.notes:
        if not bill.invoice_no or bill.doc_kind == "bill_of_supply":
            continue
        for ln in cn.lines:
            if ln.get("gst_bp", 0):
                _add(outward, ln, -1)
            else:
                nil_rated -= ln["taxable_paise"]
    itc, blocked = _zero(), _zero()
    for pb, _ in p.purchases:
        sign = 1 if pb.kind == "purchase" else -1
        _add(itc if pb.itc else blocked, {"taxable_paise": pb.taxable_paise, "igst_paise": pb.igst_paise,
                                          "cgst_paise": pb.cgst_paise, "sgst_paise": pb.sgst_paise}, sign)
    net = {k: outward[k] - itc[k] for k in ("igst_paise", "cgst_paise", "sgst_paise")}
    cash, left = setoff(outward, itc)
    return {"outward": outward, "nil_rated_paise": nil_rated, "itc": itc, "itc_not_claimed": blocked, "net": net,
            "cash": cash, "credit_left": left}


HEADS = ("igst_paise", "cgst_paise", "sgst_paise")


def setoff(outward: dict, itc: dict) -> tuple[dict, dict]:
    """GST to pay in cash per head after using input credit in the order the law sets (section 49, rule 88A):
    IGST credit first (IGST, then CGST, then SGST), then CGST credit (CGST, then IGST), then SGST credit (SGST,
    then IGST); CGST credit never pays SGST or the other way round. A negative credit for the month (supplier credit
    notes larger than purchases) is added to what is payable. Returns (cash payable, credit carried forward)."""
    due = {k: max(outward.get(k, 0), 0) + max(-itc.get(k, 0), 0) for k in HEADS}
    have = {k: max(itc.get(k, 0), 0) for k in HEADS}
    order = {"igst_paise": ("igst_paise", "cgst_paise", "sgst_paise"), "cgst_paise": ("cgst_paise", "igst_paise"),
             "sgst_paise": ("sgst_paise", "igst_paise")}
    for credit in HEADS:
        for head in order[credit]:
            use = min(have[credit], due[head])
            have[credit] -= use
            due[head] -= use
    return due, have


def composition(p: Period) -> dict:
    """Composition dealer: turnover from bills of supply less credit notes (for CMP-08), and purchases."""
    turnover = sum(x.total_paise for x in p.bills if x.cancelled_at is None)
    turnover -= sum(cn.total_paise for cn, _ in p.notes)
    inward = sum((1 if pb.kind == "purchase" else -1) * pb.total_paise for pb, _ in p.purchases)
    return {"turnover_paise": turnover, "inward_paise": inward}


def sales_register(p: Period) -> list[dict]:
    rows = []
    for bill in p.bills:
        rows.append({"date": _day(bill.created_at), "number": bill.invoice_no or f"#{bill.number}",
                     "kind": bill.doc_kind or ("tax_invoice" if bill.invoice_no else "bill"),
                     "buyer": (bill.buyer or {}).get("company") or (bill.buyer or {}).get("name") or "",
                     "gstin": _gstin(bill) or "", "pos": bill.place_of_supply or "",
                     "taxable_paise": bill.taxable_paise if bill.taxable_paise is not None else bill.total_paise,
                     "igst_paise": bill.igst_paise, "cgst_paise": bill.cgst_paise, "sgst_paise": bill.sgst_paise,
                     "total_paise": bill.total_paise, "status": "cancelled" if bill.cancelled_at else
                     ("paid" if bill.paid else "due")})
    for cn, bill in p.notes:
        rows.append({"date": _day(cn.created_at), "number": cn.number, "kind": "credit_note",
                     "buyer": (bill.buyer or {}).get("company") or (bill.buyer or {}).get("name") or "",
                     "gstin": _gstin(bill) or "", "pos": bill.place_of_supply or "",
                     "taxable_paise": -cn.taxable_paise, "igst_paise": -cn.igst_paise, "cgst_paise": -cn.cgst_paise,
                     "sgst_paise": -cn.sgst_paise, "total_paise": -cn.total_paise,
                     "status": f"against {bill.invoice_no or bill.number}"})
    return rows


def purchase_register(p: Period) -> list[dict]:
    rows = []
    for pb, s in p.purchases:
        sign = 1 if pb.kind == "purchase" else -1
        rows.append({"date": pb.doc_date.strftime("%d-%m-%Y"), "number": pb.doc_no,
                     "kind": "purchase" if pb.kind == "purchase" else "supplier_credit_note", "supplier": s.name,
                     "gstin": s.gstin or "", "taxable_paise": sign * pb.taxable_paise,
                     "igst_paise": sign * pb.igst_paise, "cgst_paise": sign * pb.cgst_paise,
                     "sgst_paise": sign * pb.sgst_paise, "total_paise": sign * pb.total_paise,
                     "itc": "yes" if pb.itc else "no"})
    return rows


def totals(sales: list[dict], bought: list[dict]) -> dict:
    """The month in one line each: bills (cancelled left out), credit notes, net sales; purchases net of supplier
    credit notes. Every figure is the sum of register rows, so it matches the invoices one by one."""
    keys = TAX_KEYS + ("total_paise",)

    def add(rows: list[dict]) -> dict:
        return {k: sum(r[k] for r in rows) for k in keys} | {"count": len(rows)}

    bills = [r for r in sales if r["kind"] != "credit_note" and r["status"] != "cancelled"]
    notes = [r for r in sales if r["kind"] == "credit_note"]
    return {"bills": add(bills), "credit_notes": add(notes), "net_sales": add(bills + notes),
            "cancelled": sum(1 for r in sales if r["status"] == "cancelled"), "purchases": add(bought)}


def report(session: Session, business: Business, month: str) -> dict:
    start, end = month_range(month)
    p = load(session, business, start, end)
    scheme = gst.scheme_of(business)
    out = {"business": business.legal_name or business.name, "gstin": business.gstin, "scheme": scheme,
           "period": month, "sales_register": sales_register(p), "purchase_register": purchase_register(p)}
    out["totals"] = totals(out["sales_register"], out["purchase_register"])
    if scheme == "regular":
        out["gstr1"], out["gstr3b"] = gstr1(p), gstr3b(p)
    elif scheme == "composition":
        out["composition"] = composition(p)
    return out


# ---------------- downloads ----------------

def _rs(paise: int) -> float:
    return round(paise / 100, 2)


def _cells(row: dict) -> dict:
    out = {}
    for k, v in row.items():
        if k.endswith("_paise"):
            out[k.removesuffix("_paise") + " (Rs)"] = _rs(v)
        elif k == "gst_bp":
            out["rate %"] = v / 100
        else:
            out[k] = v
    return out


def to_json(rep: dict) -> str:
    return json.dumps(rep, indent=1, ensure_ascii=False)


def to_xlsx(rep: dict) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.append(["Business", rep["business"]])
    ws.append(["GSTIN", rep["gstin"] or "Not registered"])
    ws.append(["Scheme", rep["scheme"]])
    ws.append(["Period", rep["period"]])
    ws.append(["Prepared by BizSaathi from your bills. Check with your CA before filing."])
    sheets: list[tuple[str, list[dict]]] = []
    tot = rep.get("totals")
    if tot:
        ws.append([])
        ws.append(["Month totals", "Count", "Taxable (Rs)", "IGST (Rs)", "CGST (Rs)", "SGST (Rs)", "Total (Rs)"])
        for label, key in (("Bills (not cancelled)", "bills"), ("Credit notes", "credit_notes"),
                           ("Net sales", "net_sales"), ("Purchases (net of supplier credit notes)", "purchases")):
            d = tot[key]
            ws.append([label, d["count"]] + [_rs(d[k]) for k in TAX_KEYS + ("total_paise",)])
        ws.append(["Cancelled bills", tot["cancelled"]])
    if "gstr3b" in rep:
        g = rep["gstr3b"]
        ws.append([])
        ws.append(["GSTR-3B", "Taxable (Rs)", "IGST (Rs)", "CGST (Rs)", "SGST (Rs)"])
        for label, d in (("3.1(a) Outward taxable supplies", g["outward"]), ("4(A)(5) Input tax credit", g["itc"]),
                         ("4(D) GST on purchases not claimed", g["itc_not_claimed"])):
            ws.append([label] + [_rs(d[k]) for k in TAX_KEYS])
        ws.append(["3.1(c) Nil rated (Rs)", _rs(g["nil_rated_paise"])])
        ws.append(["Output less input (Rs)", "", _rs(g["net"]["igst_paise"]), _rs(g["net"]["cgst_paise"]),
                   _rs(g["net"]["sgst_paise"])])
        ws.append(["To pay in cash after set-off (Rs)", "", _rs(g["cash"]["igst_paise"]), _rs(g["cash"]["cgst_paise"]),
                   _rs(g["cash"]["sgst_paise"])])
        ws.append(["Input credit carried forward (Rs)", "", _rs(g["credit_left"]["igst_paise"]),
                   _rs(g["credit_left"]["cgst_paise"]), _rs(g["credit_left"]["sgst_paise"])])
        r1 = rep["gstr1"]
        sheets += [("B2B", r1["b2b"]), ("B2CL", r1["b2cl"]), ("B2CS", r1["b2cs"]), ("CDNR", r1["cdnr"]),
                   ("CDNUR", r1["cdnur"]), ("HSN B2B", r1["hsn_b2b"]), ("HSN B2C", r1["hsn_b2c"]),
                   ("Docs", r1["docs"]), ("Nil", [{"type": k, "value_paise": v} for k, v in r1["nil"].items()])]
    if "composition" in rep:
        ws.append([])
        ws.append(["Composition turnover (Rs)", _rs(rep["composition"]["turnover_paise"])])
        ws.append(["Purchases (Rs)", _rs(rep["composition"]["inward_paise"])])
    sheets += [("Sales register", rep["sales_register"]), ("Purchase register", rep["purchase_register"])]
    for title, rows in sheets:
        sh = wb.create_sheet(title)
        cells = [_cells(r) for r in rows]
        if not cells:
            sh.append(["Nothing in this period"])
            continue
        heads = list(cells[0])
        sh.append(heads)
        for c in cells:
            sh.append([c.get(h) for h in heads])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
