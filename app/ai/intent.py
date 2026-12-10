"""AI intent -> command. The model only copies what the owner said; amounts and dates are parsed and
validated here by the same deterministic code as typed commands. Anything invalid becomes None."""

from datetime import datetime
from typing import Any

from app.bot import commands as C
from app.dates import parse_when
from app.i18n import SUPPORTED, normalize_digits
from app.money import parse_amount


def _amount(v: str | None) -> int | None:
    return parse_amount(normalize_digits(v)) if v else None


def _when(v: str | None, now: datetime) -> datetime | None:
    return parse_when(v, now) if v else None


def to_cmd(intent: dict[str, Any], now: datetime) -> C.Cmd | None:
    a = intent.get("action")
    name = (intent.get("customer_name") or "").strip()
    note = (intent.get("note") or "").strip()
    if a in ("credit", "payment"):
        amt = _amount(intent.get("amount"))
        return C.Ledger(name, a, amt, note) if name and amt else None
    if a == "statement":
        return C.Statement(name) if name else None
    if a == "dues":
        return C.Dues()
    if a == "summary":
        return C.Summary()
    if a == "undo":
        return C.Undo()
    if a == "help":
        return C.Help()
    if a == "remind":
        if not name:
            return None
        when = _when(intent.get("when"), now) if intent.get("when") else None
        if intent.get("when") and when is None:
            return None
        return C.Remind(name, when)
    if a == "promise":
        when = _when(intent.get("when"), now)
        return C.Promise(name, when) if name and when else None
    if a == "add_contact":
        phone = intent.get("phone") or ""
        return C.AddContact(name, phone) if name and phone else None
    if a == "set_limit":
        amt = _amount(intent.get("amount"))
        return C.Limit(name, amt) if name and amt else None
    if a == "set_upi":
        vpa = (intent.get("vpa") or "").strip().lower()
        return C.SetUpi(vpa) if "@" in vpa and " " not in vpa else None
    if a == "owner_task":
        when, task = _when(intent.get("when"), now), (intent.get("task") or "").strip()
        return C.OwnerTask(when, task) if when and task else None
    if a == "set_language":
        lang = intent.get("language")
        return C.SetLanguage(lang) if lang in SUPPORTED else None
    if a == "leads":
        return C.Leads()
    if a == "show_pricelist":
        return C.PriceList()
    if a == "plan":
        return C.PlanInfo()
    if a == "add_lead":
        phone = intent.get("phone") or ""
        return C.AddLead(name, phone, note) if name and phone else None
    if a == "follow_lead":
        when = _when(intent.get("when"), now)
        return C.FollowLead(name, when) if name and when else None
    if a in ("lead_won", "lead_lost"):
        return C.CloseLead(name, a == "lead_won") if name else None
    if a in ("bill", "order"):
        items = []
        for it in intent.get("items") or []:
            price = _amount(it.get("price"))
            qty = normalize_digits(str(it.get("qty") or "1")).strip()
            try:
                ok = float(qty) > 0
            except ValueError:
                ok = False
            if not (price and ok and it.get("name")):
                return None
            items.append(C.BillItem(it["name"].strip(), qty, price))
        return C.Bill(name, items, bool(intent.get("paid")), order=a == "order") if name and items else None
    return None
