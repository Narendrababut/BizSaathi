"""Voice control: the 🎤 button in the header (app.js) sends what the owner said here; typing works too.
Nothing is saved from this page. Entries open a confirm screen whose Yes posts to the normal entry form; bills open
the normal New bill form filled in; everything else just opens a page (invariant 9: voice changes need a Yes).
Every lookup is scoped to v.business.id (invariant 2).
When our own parser can't read a spoken bill, or the owner speaks a purchase ("purchase from Sharma Traders cement
10 bags 380"), the AI (AI_DOC_MODEL, Haiku) copies the customer/supplier and lines into the same draft shape as a bill
photo; our code parses every number and takes missing rates from the item list. One `ai` unit of the plan."""

import re
from dataclasses import dataclass, field
from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import bill_photo
from app.billing import plans
from app.bot import commands as C
from app.db import get_session
from app.engines import credit, item_search, spoken, units, voice
from app.models import Contact, Item
from app.money import format_inr
from app.translit import is_latin, sounds_like
from app.web import lines
from app.web.assistant import get_agent_ai
from app.web.deps import Viewer, back, fail, get_now, render, shop_viewer
from app.web.pages import _bill_form, _items, _rupees, get_bill_ai, item_names, sales_form_from_draft, shop_post

router = APIRouter(prefix="/app", tags=["web-voice"])
SPEECH_LANG = {"en": "en-IN", "hi": "hi-IN", "ta": "ta-IN", "te": "te-IN"}


@router.get("/voice")
def voice_page(request: Request, v: Viewer = Depends(shop_viewer)):
    return render(request, "voice.html", v, tab="more", heard="")


@router.post("/voice")
def voice_do(request: Request, text: str = Form(""), v: Viewer = Depends(shop_post),
             db: Session = Depends(get_session), now: datetime = Depends(get_now), ai=Depends(get_bill_ai),
             agent=Depends(get_agent_ai)):
    page = _voice_page(request, text, v, db, now, ai, agent)
    if getattr(page, "not_understood", False) and agent is not None:  # our parser didn't get it: ask the assistant
        from app.web.assistant import answer_page

        return answer_page(request, v, db, now, agent, voice._clean(text))
    return page


@router.post("/voice/understand")
def voice_understand(text: str = Form(""), v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                     now: datetime = Depends(get_now), ai=Depends(get_bill_ai), agent=Depends(get_agent_ai)):
    """What the 🎤 panel shows before anything happens ("New bill for Ramesh: 2 × Cement bag"). Reads only: no AI
    call, nothing saved; the panel then posts the same words to /app/voice when the owner taps Yes (or by itself
    after a moment for opening a page, which changes nothing)."""
    p = plan(db, v, voice._clean(text), now, ai is not None, agent is not None)
    return JSONResponse(_describe(v, p))


# ---------------- what was said -> a plan (DB reads only, no AI, nothing saved) ----------------

# strong money words: with one of these "Ramesh 2 cement bag udhaar" is still a ledger entry; without, goods win
MONEY_WORDS = {"udhaar", "udhar", "credit", "baki", "baaki", "bakaya", "paid", "pay", "jama", "received", "payment",
               "chukaya", "उधार", "बाकी", "बाक़ी", "बकाया", "जमा", "भुगतान", "चुकाया", "चुकाए", "கடன்", "பாக்கி",
               "செலுத்தினார்", "கட்டினார்", "வரவு", "అప్పు", "బాకీ", "చెల్లించారు", "కట్టారు", "జమ"}
# "Ramesh ko ...", "for Ramesh", "రమేష్ కి": words that sit between a customer's name and the goods
_TO_WORDS = {"ko", "को", "ku", "ki", "kku", "ke", "liye", "ke liye", "के", "लिए", "for", "to", "க்கு", "கு", "కి",
             "కు", "ka", "का"}
_SUFFIX = re.compile(r"(?:ுக்கு|க்கு|కి|కు|ను)$")
_FIRM_WORDS = {"traders", "trader", "trading", "enterprises", "enterprise", "agency", "agencies", "stores", "store",
               "company", "co", "distributors", "distributor", "sons", "brothers", "bros", "mart", "suppliers",
               "industries", "ltd", "limited", "pvt", "corporation", "hardwares", "hardware", "ट्रेडर्स", "एंटरप्राइजेज",
               "एजेंसी", "स्टोर्स", "டிரேடர்ஸ்", "ஏஜென்சி", "ట్రేడర్స్", "ఏజెన్సీ"}
_FROM_WORDS = ("from", "se", "से", "நிடம்", "இடம்", "கிட்ட", "இடமிருந்து", "నుండి", "దగ్గర")


@dataclass
class Plan:
    kind: str  # empty | go | search | bill | purchase | ledger | customer | pick | command | ai | ask | unknown
    path: str = ""
    intent: voice.Intent | None = None
    cmd: C.Cmd | None = None
    contact: Contact | None = None
    picks: list = field(default_factory=list)
    name: str = ""  # customer / supplier as said when not in the list
    lines: list = field(default_factory=list)  # spoken.Line
    ai_kind: str = ""  # ai: "purchase" | "" (sales); also set on bill/purchase when the AI may read it better
    reason: str = "voice_didnt_get"


def _item_names(db: Session, v: Viewer) -> list[str]:
    return list(db.scalars(select(Item.name).where(Item.business_id == v.business.id, Item.active.is_(True))).all())


def _customer_at(db: Session, v: Viewer, words: list[str], names: list[str], start: bool = True):
    """A known customer's name at the start (or end) of the words -> (contact, words left). Never an item's name."""
    contacts = None
    for n in range(min(len(words), 4), 0, -1):
        part = words[:n] if start else words[-n:]
        said = " ".join(part).strip(",.")
        if not said or any(ch.isdigit() for ch in said) or spoken.match_item(part, names, fuzzy=False):
            continue
        res = credit.resolve_contact(db, v.business, said)
        c = res.contact if res.status == "found" else None
        if c is None and res.status == "ambiguous" and len(res.candidates or []) == 1 and \
                res.candidates[0].name.lower().startswith(said.lower() + " "):
            c = res.candidates[0]  # "Ramesh ko 5 mcb" with one Ramesh (Ramesh Kumar): only fills the bill form
        if c is None and not is_latin(said) and (base := _SUFFIX.sub("", said)) != said:  # "ரமேஷுக்கு" -> "ரமேஷ்"
            said = base
        if c is None and not is_latin(said):  # "रमेश" -> Ramesh: only when one name sounds like it
            contacts = contacts if contacts is not None else _customers(db, v)
            hits = sounds_like(said, [x.name for x in contacts], limit=2)
            if len(hits) == 1:
                c = next(x for x in contacts if x.name == hits[0])
        if c is not None:
            rest = words[n:] if start else words[:-n]
            while rest and (rest[0] if start else rest[-1]).lower().strip(",.") in _TO_WORDS:
                rest = rest[1:] if start else rest[:-1]
            return c, rest
    return None, words


def _goods(db, v, words: list[str], names: list[str]):
    """Customer (if said first or last) + the spoken goods."""
    c, rest = _customer_at(db, v, words, names)
    if c is None:
        c, rest = _customer_at(db, v, words, names, start=False)
    return c, spoken.parse(" ".join(rest), names)


def _new_name(words: list[str], names: list[str]) -> tuple[str, list[str]]:
    """A customer who isn't in the list yet, said with "ko" / "ke liye" / "for" / "க்கு"... -> (name, the goods
    words). "Mohan ko 5 mcb" -> ("Mohan", "5 mcb"); "2 fan for Mohan Kumar" -> ("Mohan Kumar", "2 fan").
    Never a name with digits or an item's name; ("", words) when no such name was said."""
    low = [w.lower().strip(",.") for w in words]

    def ok(part: list[str]) -> bool:
        said = " ".join(part).strip(",.")
        plain = [w.lower().strip(",.") for w in part]
        if not said or any(ch.isdigit() for ch in said) or any(w in spoken.NUM_WORDS or w in spoken.UNITS
                                                                for w in plain):
            return False
        return not spoken.match_item(part, names, fuzzy=False)

    for k in range(1, min(len(words), 4)):  # "Mohan ko ...", "Mohan Kumar ke liye ..."
        if low[k] in _TO_WORDS and ok(words[:k]):
            rest = words[k:]
            while rest and rest[0].lower().strip(",.") in _TO_WORDS:
                rest = rest[1:]
            return " ".join(words[:k]).strip(",."), rest
    for k in range(len(words) - 2, max(len(words) - 5, 0), -1):  # "... for Mohan Kumar"
        if low[k] in ("for", "to") and ok(words[k + 1:]):
            return " ".join(words[k + 1:]).strip(",."), words[:k]
    return "", words


def _small_goods(cmd: C.Ledger, words: list[str]) -> bool:
    """"Suresh 2 shampoo": a few pieces of something, not ₹2 of credit with a note. Only for an amount under
    ₹100 with words after it that aren't udhaar / paid / filler words ("Ramesh 50 liye" stays a ledger entry)."""
    if not cmd.note or cmd.amount is None or cmd.amount >= 100_00:
        return False
    after = [w.lower().strip(",.") for w in words[next((i for i, w in enumerate(words) if any(ch.isdigit()
                                                         for ch in w)), len(words)) + 1:]]
    skip = C.PAY_WORDS | C.CREDIT_WORDS | C.FILLER
    return any(w and w not in skip and not any(ch.isdigit() for ch in w) for w in after)


def _purchase_parts(heard: str, names: list[str]) -> tuple[str, spoken.Spoken]:
    """'purchase from Sharma Traders cement 10 bags 380' / 'शर्मा ट्रेडर्स से खरीदा सीमेंट 10 बैग 380'
    -> ('Sharma Traders', lines)."""
    words = voice._PURCHASE.sub(" ", heard).split()
    low = [w.lower() for w in words]
    supplier: list[str] = []
    if "from" in low:
        i = low.index("from")
        rest = words[:i]
        for w in words[i + 1:]:
            if len(supplier) >= 4 or any(ch.isdigit() for ch in w) or spoken.match_item([w], names, fuzzy=False) \
                    or w.lower() in spoken.NUM_WORDS:
                break
            supplier.append(w)
        firm = next((j for j, w in enumerate(supplier) if w.lower().strip(",.") in _FIRM_WORDS), None)
        if firm is not None:  # "Sharma Traders cement": the firm's name ends at "Traders"
            supplier = supplier[:firm + 1]
        elif len(supplier) > 1 and not any(not any(ch.isdigit() for ch in w) for w in words[i + 1 + len(supplier):]):
            supplier = supplier[:-1]  # "from Sharma cement 10 bags": the last word is the goods
        rest += words[i + 1 + len(supplier):]
    elif hit := next((j for j, w in enumerate(low) if w in _FROM_WORDS[1:]), None):
        supplier, rest = words[:hit][-4:], words[:hit][:-4] + words[hit + 1:]
    else:
        rest = words
    return " ".join(supplier).strip(",."), spoken.parse(" ".join(rest), names)


def plan(db: Session, v: Viewer, heard: str, now: datetime, ai_on: bool = False, agent_on: bool = False) -> Plan:
    intent = voice.understand(heard, now)
    if intent.kind == "empty":
        return Plan("empty")
    if intent.kind == "page":
        return Plan("go", path=intent.path)
    if intent.kind == "where":
        from urllib.parse import quote

        return Plan("go", path=f"/app/find?q={quote(intent.query)}", intent=intent)
    if intent.kind == "search":
        return Plan("search", intent=intent)
    names = _item_names(db, v)
    if voice.purchase_said(heard):
        supplier, sp = _purchase_parts(heard, names)
        if ai_on and not sp.known:
            return Plan("ai", ai_kind="purchase", name=supplier, lines=sp.lines)
        return Plan("purchase", name=supplier, lines=sp.lines) if sp.lines else Plan("unknown")
    words = heard.split()
    if parts := voice.bill_parts(heard):  # "bill Ramesh Kumar sugar 2 x 45"
        c, rest = _customer_at(db, v, parts[1], names)
        if c is None:  # no known name: the first word is the (new) customer, unless it is goods
            first = parts[1][:1]
            new = first and not spoken.match_item(first, names, fuzzy=False) and not any(
                ch.isdigit() for ch in first[0])
            name, rest = (first[0], parts[1][1:]) if new else ("", parts[1])
        else:
            name = ""
        sp = spoken.parse(" ".join(rest), names)
        if sp.lines and not sp.listed and ai_on:
            return Plan("ai", contact=c, name=name, lines=sp.lines)
        return Plan("bill", contact=c, name=name, lines=sp.lines)
    cmd = intent.cmd
    money = any(w.lower().strip(",.") in MONEY_WORDS for w in words)
    if (phone := _added_contact(heard, cmd)) is not None:  # "naya grahak Mohan 98765 43210", "Mohan 9876543210"
        return Plan("command", cmd=phone)
    if isinstance(cmd, C.Ledger) and not money:  # "cement 10 bags" / "Ramesh ko 2 cement bag": goods, not ₹
        c, sp = _goods(db, v, words, names)
        name = ""
        if c is None:
            name, rest = _new_name(words, names)
            if name:
                sp = spoken.parse(" ".join(rest), names)
        if sp.goods or (name and sp.lines) or (sp.lines and _small_goods(cmd, words)):
            return _bill_plan(c, sp, ai_on, name)
    if isinstance(cmd, C.Unknown):
        c, sp = _goods(db, v, words, names)
        name = ""
        if c is None:
            name, rest = _new_name(words, names)
            if name:
                sp = spoken.parse(" ".join(rest), names)
        if sp.lines and (sp.goods or sp.counted or name):
            return _bill_plan(c, sp, ai_on, name)
        if ai_on and voice.goods_said(heard):
            return Plan("ai", contact=c)
        return Plan("ask" if agent_on else "unknown")
    if isinstance(cmd, C.Statement) and not cmd.explicit:  # no digits: a name, an item, or several items
        c, picks = _find(db, v, cmd.name)
        if c is None and len(picks) == 1:
            c = picks[0]
        if c is not None:
            return Plan("customer", contact=c)
        if picks:
            return Plan("pick", picks=picks)
        sp = spoken.parse(heard, names)
        if len(sp.lines) > 1 and sp.goods:  # "cement sand paint"
            return _bill_plan(None, sp, ai_on)
        if len(sp.lines) == 1 and (sp.lines[0].item or sp.lines[0].maybe):  # "sugar": show it in the item list
            from urllib.parse import quote  # "stabilizer": the items that fit ("Stblzr 4KVA", "Stab 1KVA"...)

            return Plan("go", path=f"/app/items?q={quote(sp.lines[0].item or sp.lines[0].name)}")
        return Plan("ask" if agent_on else "unknown")
    if isinstance(cmd, C.Ledger):
        c, picks = _find(db, v, cmd.name)
        return Plan("ledger", cmd=cmd, contact=c, picks=picks, name=cmd.name)
    return Plan("command", cmd=cmd)


def _bill_plan(c, sp: spoken.Spoken, ai_on: bool, name: str = "") -> Plan:
    if ai_on and not sp.listed:  # names not in the item list: the AI writes them as the list does
        return Plan("ai", contact=c, name=name, lines=sp.lines)
    return Plan("bill", contact=c, name=name, lines=sp.lines)


_NEW_CUSTOMER = re.compile(r"^(?:naya\s+grahak|naye\s+grahak|new\s+customer|add\s+customer|customer|grahak|"
                           r"नया\s+ग्राहक|ग्राहक|புதிய\s+வாடிக்கையாளர்|కొత్త\s+కస్టమర్)\s+", re.IGNORECASE)


def _added_contact(heard: str, cmd) -> C.AddContact | None:
    """A name and a mobile number and nothing else ("Mohan 98765 43210", "naya grahak Mohan 9876543210"): add the
    customer. Never a quantity of 9876543210."""
    if isinstance(cmd, C.AddContact):
        return cmd
    m = C._PHONE_ANY.search(heard)
    if m is None:
        return None
    name = _NEW_CUSTOMER.sub("", (heard[:m.start()] + " " + heard[m.end():]).strip())
    name = " ".join(w for w in name.split() if w.lower().strip(",.") not in C.FILLER and w.lower() not in (
        "number", "no", "phone", "mobile", "नंबर", "नम्बर", "add", "save", "karo"))
    if not name or any(ch.isdigit() for ch in name) or len(name.split()) > 4:
        return None
    return C.AddContact(name, m.group(0))


MEASURES = {"kg", "g", "l", "ml", "m", "ft", "ton", "quintal"}


def _line_text(ln) -> str:
    said = getattr(ln, "said_unit", "") if getattr(ln, "said_unit", "") in MEASURES else ""
    unit = f" {ln.unit or said}" if ln.unit or said else ""  # "5 kg × Gas 40kg cylinder", not "10 bag × Cement bag"
    rate = f" @ ₹{ln.rate}" if ln.rate else ""
    return f"{ln.qty}{unit} × {ln.name}{rate}"


def _describe(v: Viewer, p: Plan) -> dict:
    """The plan in words for the 🎤 panel. auto = only opens a page (changes nothing), so it may go on by itself."""
    t = v.t
    out = {"kind": p.kind, "say": "", "lines": [_line_text(ln) for ln in p.lines], "auto": False, "ok": True}
    who = p.contact.name if p.contact is not None else (p.name or "")
    if p.kind == "empty":
        out.update(ok=False, say=t("voice_no_speech"))
    elif p.kind == "go":
        out.update(say=t("voice_u_open"), auto=True)
    elif p.kind == "search":
        out.update(say=t("voice_u_search", q=p.intent.query), auto=True)
    elif p.kind == "customer":
        out.update(say=t("voice_u_customer", name=p.contact.name), auto=True)
    elif p.kind == "pick":
        out.update(say=t("voice_pick"))
    elif p.kind == "bill":
        out.update(say=t("voice_u_bill", who=who or t("voice_u_nobody")))
    elif p.kind == "purchase":
        out.update(say=t("voice_u_purchase", who=p.name or "?"))
    elif p.kind == "ai":
        out.update(say=t("voice_u_ai_purchase" if p.ai_kind == "purchase" else "voice_u_ai_bill", who=who or "?"))
    elif p.kind == "ledger":
        name = p.contact.name if p.contact is not None else p.name
        key = "voice_confirm_payment" if p.cmd.kind == "payment" else "voice_confirm_credit"
        out.update(say=t(key, name=name, amount=format_inr(p.cmd.amount)))
    elif p.kind == "ask":
        out.update(say=t("voice_u_ask"))
    elif p.kind == "command" and isinstance(p.cmd, C.AddContact):
        out.update(say=t("voice_u_add", name=p.cmd.name, phone=p.cmd.phone))
    elif p.kind == "command":
        out.update(say=t("voice_u_do"))
    else:
        out.update(ok=False, say=t(p.reason))
    return out


# ---------------- doing it ----------------

def _voice_page(request, text: str, v, db, now: datetime, ai, agent=None):
    heard = voice._clean(text)
    p = plan(db, v, heard, now, ai is not None, agent is not None)
    if p.kind == "empty":
        return render(request, "voice.html", v, tab="more", heard="")
    if p.kind == "go":
        raise back(p.path)
    if p.kind == "search":
        return _search(request, v, db, p.intent, heard)
    if p.kind == "customer":
        raise _go(f"/app/customers/{p.contact.id}")
    if p.kind == "pick":
        return render(request, "voice_pick.html", v, tab="customers", heard=heard, picks=p.picks, entry=None)
    if p.kind == "ai":
        page = _ai_draft(request, v, db, ai, heard, now, p.ai_kind)
        if page is not None:
            return page
        if p.lines:  # the AI found nothing: what our own reader heard
            p.kind = p.ai_kind or "bill"
        else:
            return _not_understood(request, v, heard)
    if p.kind == "bill":
        return _goods_bill(request, v, db, p, heard, now)
    if p.kind == "purchase":
        return _goods_purchase(request, v, db, p, heard, now)
    if p.kind == "ledger":
        return _ledger(request, v, db, p.cmd, heard)
    if p.kind in ("ask", "unknown"):
        return _not_understood(request, v, heard, p.reason)
    return _command(request, v, db, p.cmd, heard)


def _rows(lines) -> list[dict]:
    return [{"name": ln.name, "qty": ln.qty, "rate": ln.rate, "hsn": "", "unit": ln.unit, "disc": "", "gst": ""}
            for ln in lines]


def _said_alt(said: str, conv) -> bool:
    """"gas 5 kg" for a cylinder sold per kg: the said unit is the item's second unit (spoken "l" = units "ltr")."""
    said = {"l": "ltr"}.get(said, said)
    return bool(said) and conv is not None and units.UNIT_WORDS.get(conv.unit, conv.unit) == said


def _goods_bill(request, v, db, p: Plan, heard: str, now: datetime):
    """The New bill form with what was said (nothing saved). Rates not said come from the item list."""
    rows = _rows(p.lines)
    items = _items(db, v)
    by_name = {i.name.lower(): i for i in items}
    for r, ln in zip(rows, p.lines, strict=True):
        if ln.item and _said_alt(getattr(ln, "said_unit", ""), units.of(by_name.get(ln.item.lower()))):
            r["sunit"] = units.ALT
    notes = [v.t("voice_check_bill", heard=heard)]
    notes += lines.draft_notes(*lines.fill_from_items(rows, items), v.t)
    return _bill_form(request, v, db, selected=p.contact.id if p.contact is not None else None,
                      new_name=p.name if p.contact is None else "", rows=rows, notes=notes, now=now)


def _goods_purchase(request, v, db, p: Plan, heard: str, now: datetime):
    if not v.is_owner:
        return _not_understood(request, v, heard, "pur_owner_only", name=p.name or "?")
    from app.money import parse_amount
    from app.web.purchases import purchase_form_from_draft

    details = {"name": "", "company": p.name, "phone": "", "email": "", "gstin": "", "address": ""}
    items = [{"name": ln.name, "qty": ln.qty, "price": (parse_amount(ln.rate) or 0) if ln.rate else 0, "hsn": "",
              "unit": ln.unit, "gst_bp": 0, "disc": ""} for ln in p.lines]
    d = bill_photo.Draft(kind="purchase", party=p.name, details=details, items=items)
    return purchase_form_from_draft(request, v, now, d, db, first_note=v.t("voice_check_bill", heard=heard))


def _ai_draft(request, v, db, ai, heard: str, now: datetime, want: str = ""):
    """What the owner said -> the New bill form or the purchase form, filled in (nothing saved). None when the AI is
    off or found no bill in it (the caller then answers as before)."""
    if ai is None:
        return None
    if want == "purchase" and not v.is_owner:
        return _not_understood(request, v, heard, "pur_owner_only", name="?")
    b = v.business
    allowed, _ = plans.consume(db, b, "ai", now)
    if not allowed:
        db.commit()
        return _not_understood(request, v, heard, "voice_ai_limit")
    try:
        hints = item_search.relevant(item_names(db, b), heard, bill_photo.MAX_HINTS)  # the ones said first
        raw = ai.read_bill(bill_photo.spoken(heard, hints), b.name or "", meter=plans.meter_for(db, b, now))
    except Exception:  # noqa: BLE001 - AI down or refused: same as not understood
        raw = None
    db.commit()  # keep the usage count and cost
    if not raw:
        return None
    d = bill_photo.to_draft(raw, rate_later=True)
    kind = "purchase" if want == "purchase" or d.kind in bill_photo.PURCHASE_KINDS else d.kind
    if not d.items or kind not in ("sales", "order", "goods", "purchase"):
        return None
    note = v.t("voice_check_bill", heard=heard)
    if kind == "purchase":
        if not v.is_owner:
            return _not_understood(request, v, heard, "pur_owner_only", name=d.party or "?")
        from app.web.purchases import purchase_form_from_draft

        d.kind = "purchase"
        return purchase_form_from_draft(request, v, now, d, db, first_note=note)
    d.kind = "sales"
    return sales_form_from_draft(request, v, db, now, d, first_note=note)


def _go(path: str):
    return back(path)


def _not_understood(request, v, heard, reason="voice_didnt_get", **kw):
    page = render(request, "voice.html", v, tab="more", heard=heard, error=v.t(reason, **kw))
    page.not_understood = reason in ("voice_didnt_get", "voice_no_customer", "voice_nothing_found")
    return page


def _search(request, v, db, intent: voice.Intent, heard: str):
    from urllib.parse import quote

    q = intent.query
    if intent.target != "item":
        names = [c.name for c in _customers(db, v)]
        hits = [n for n in names if q.lower() in n.lower()]
        if not hits and not is_latin(q):  # "रमेश खोजो" -> Ramesh
            hits = sounds_like(q, names, limit=1)
            q = hits[0] if hits else q
        if hits or intent.target == "customer":
            raise back(f"/app/customers?q={quote(q)}")
    items = db.scalars(select(Item.name).where(Item.business_id == v.business.id, Item.active.is_(True))).all()
    hits = [n for n in items if q.lower() in n.lower()]
    if not hits and not is_latin(q):
        hits = sounds_like(q, list(items), limit=1)
        q = hits[0] if hits else q
    if hits or intent.target == "item":
        raise back(f"/app/items?q={quote(q)}")
    return _not_understood(request, v, heard, "voice_nothing_found", q=intent.query)


def _customers(db: Session, v: Viewer) -> list[Contact]:
    return db.scalars(select(Contact).where(Contact.business_id == v.business.id)).all()


def _find(db: Session, v: Viewer, name: str) -> tuple[Contact | None, list[Contact]]:
    """(the customer, None) when sure; else (None, up to 3 candidates to pick from). Spoken Hindi/Tamil/Telugu
    names are matched to Latin-script names by sound, but only ever offered as a choice."""
    res = credit.resolve_contact(db, v.business, name)
    if res.status == "found":
        return res.contact, []
    picks = list(res.candidates or [])
    if len(picks) < 3:
        contacts = _customers(db, v)
        by_name = {c.name: c for c in contacts}
        for n in sounds_like(name, list(by_name)):
            if by_name[n] not in picks:
                picks.append(by_name[n])
    return None, picks[:3]


def _command(request, v, db, cmd: C.Cmd, heard: str):
    if isinstance(cmd, (C.Dues, C.Overdue)):
        raise _go("/app/customers")
    if isinstance(cmd, C.Summary):
        raise _go("/app")
    if isinstance(cmd, (C.PlanInfo, C.Upgrade, C.PayPlan, C.BuyTopup)):
        raise _go("/app/plan")
    if isinstance(cmd, C.Leads):
        raise _go("/app/leads")
    if isinstance(cmd, C.PriceList) and not cmd.text:
        raise _go("/app/pricelist")
    if isinstance(cmd, C.Help):
        return render(request, "voice.html", v, tab="more", heard=heard)
    if isinstance(cmd, C.AddContact):
        from app.engines.gst import STATES

        return render(request, "customer_new.html", v, tab="customers", states=STATES, nm=cmd.name,
                      phone=cmd.phone)
    if isinstance(cmd, C.Ledger):
        return _ledger(request, v, db, cmd, heard)
    if isinstance(cmd, C.Bill):
        return _bill(request, v, db, cmd, heard)
    if isinstance(cmd, (C.Statement, C.Remind, C.Promise, C.Limit)):
        if isinstance(cmd, C.Statement) and not cmd.explicit and not _customers(db, v):
            return _not_understood(request, v, heard)
        c, picks = _find(db, v, cmd.name)
        if c is None and len(picks) == 1:  # only opens a page: one likely customer is enough
            c = picks[0]
        if c is not None:
            raise _go(f"/app/customers/{c.id}")
        if picks:
            return render(request, "voice_pick.html", v, tab="customers", heard=heard, picks=picks, entry=None)
        if isinstance(cmd, C.Statement) and not cmd.explicit:
            return _not_understood(request, v, heard)
        return _not_understood(request, v, heard, "voice_no_customer", name=cmd.name)
    return _not_understood(request, v, heard)


def _ledger(request, v, db, cmd: C.Ledger, heard: str):
    entry = {"kind": cmd.kind, "amount": _rupees(cmd.amount), "note": cmd.note[:200], "shown": format_inr(cmd.amount)}
    c, picks = _find(db, v, cmd.name)
    if c is None and not picks:
        return render(request, "voice_pick.html", v, tab="customers", heard=heard, picks=[], entry=entry,
                      new_name=cmd.name)
    if c is None:
        return render(request, "voice_pick.html", v, tab="customers", heard=heard, picks=picks, entry=entry,
                      new_name=cmd.name)
    return render(request, "voice_confirm.html", v, tab="customers", heard=heard, c=c, entry=entry,
                  balance=credit.balance(db, c))


def _bill(request, v, db, cmd: C.Bill, heard: str):
    selected, new_name = None, ""
    c, picks = _find(db, v, cmd.name)
    if c is not None:
        selected = c.id
    elif len(picks) == 1:
        selected = picks[0].id
    else:
        new_name = cmd.name
    rows = [{"name": i.name, "qty": i.qty, "rate": _rupees(i.price), "hsn": i.hsn, "unit": i.unit, "disc": i.disc,
             "gst": f"{i.gst_bp / 100:g}" if i.gst_bp else ""} for i in cmd.items]
    notes = [v.t("voice_check_bill", heard=heard)]
    return _bill_form(request, v, db, selected=selected, new_name=new_name, rows=rows, paid=cmd.paid, notes=notes)


@router.post("/voice/pick/{contact_id:int}")
def voice_pick(request: Request, contact_id: int, kind: str = Form(""), amount: str = Form(""), note: str = Form(""),
               v: Viewer = Depends(shop_post), db: Session = Depends(get_session)):
    """The owner picked a customer from the list: show the same confirm screen (still nothing saved)."""
    from app.money import parse_amount

    c = db.get(Contact, contact_id)
    if c is None or c.business_id != v.business.id:
        raise fail("/app/voice", v.t("not_found"))
    paise = parse_amount(amount)
    if kind not in ("credit", "payment") or not paise:
        raise back(f"/app/customers/{c.id}")
    entry = {"kind": kind, "amount": _rupees(paise), "note": note[:200], "shown": format_inr(paise)}
    return render(request, "voice_confirm.html", v, tab="customers", heard="", c=c, entry=entry,
                  balance=credit.balance(db, c))

