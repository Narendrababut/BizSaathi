"""Bill photo -> draft bill. The AI only COPIES what is written (names, quantities, rates, the written total);
our code parses the numbers (money.py) and computes every total. The owner checks the draft and saves it.
kind: sales (the shop's own bill to a customer) | purchase (a supplier's bill to the shop) | unclear."""

import base64
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.money import line_total, parse_amount

MAX_LINES = 30

SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["sales", "purchase", "unclear", "not_a_bill"]},
        "party": {"type": "string"},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "qty": {"type": "string"}, "rate": {"type": "string"}},
            "required": ["name", "qty", "rate"], "additionalProperties": False}},
        "total": {"type": "string"},
        "paid": {"type": "boolean"},
    },
    "required": ["kind", "party", "items", "total", "paid"],
    "additionalProperties": False,
}

SYSTEM = """You read photos of bills for small Indian shops. You COPY, you never calculate.
- kind: "sales" if it is the shop's own bill to a customer (the shop's name "{shop}" is at the top, or it is a
  handwritten bill book page), "purchase" if it is another business's invoice to this shop, "unclear" if you can't
  tell, "not_a_bill" if the photo is not a bill.
- party: for sales the customer's name; for purchase the supplier's name. Empty if not written.
- items: one per line in the order written. name as written (English letters or the script used), qty and rate
  copied exactly as written (digits only, keep decimals; qty "1" if no quantity is written). rate is the price of ONE
  unit; if only a line amount is written and no rate, put the line amount in rate and qty "1". Skip tax, discount,
  total and round-off lines.
- total: the grand total exactly as written, digits only; empty if none.
- paid: true only if the bill clearly says paid / cash received; otherwise false.
- Never invent anything. If a number is unreadable, leave that line out."""


@dataclass
class Draft:
    kind: str
    party: str
    items: list[dict] = field(default_factory=list)  # {"name", "qty" (str), "price" (paise)}
    total_paise: int = 0  # computed by us
    written_paise: int | None = None  # as written on the photo
    paid: bool = False
    skipped: int = 0  # lines we couldn't read safely

    @property
    def total_differs(self) -> bool:
        return self.written_paise is not None and self.written_paise != self.total_paise


def _qty(raw: str) -> str | None:
    try:
        q = Decimal((raw or "1").strip().replace(",", ""))
    except InvalidOperation:
        return None
    return str(q.normalize()) if 0 < q <= 100000 else None


def to_draft(raw: dict) -> Draft:
    d = Draft(kind=str(raw.get("kind") or "unclear"), party=" ".join(str(raw.get("party") or "").split())[:80],
              paid=raw.get("paid") is True)
    for it in (raw.get("items") or [])[:MAX_LINES]:
        name = " ".join(str(it.get("name") or "").split())[:80]
        qty, price = _qty(str(it.get("qty") or "1")), parse_amount(str(it.get("rate") or ""))
        if not name or qty is None or not price:
            d.skipped += 1
            continue
        d.items.append({"name": name, "qty": qty, "price": price})
    d.total_paise = sum(line_total(i["qty"], i["price"]) for i in d.items)
    written = str(raw.get("total") or "").strip()
    d.written_paise = parse_amount(written) if written else None
    return d


def request(image_jpeg: bytes, shop: str) -> dict:
    """Keyword arguments for ClaudeAI._create (kept here so the prompt and schema live together)."""
    return {
        "max_tokens": 6000,
        "system": [{"type": "text", "text": SYSTEM.replace("{shop}", shop or "?")}],
        "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.b64encode(image_jpeg).decode()}},
            {"type": "text", "text": "Read this bill."}]}],
    }
