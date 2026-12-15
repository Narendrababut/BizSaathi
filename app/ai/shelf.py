"""Photos of a rack/shelf (or frames of a short video the browser cut out), or one photo of a product -> the
product names the AI can read. The AI only COPIES labels and may point at a name from the owner's item list; our
code (engines/places.py) checks every match and the owner ticks what is saved. Runs on AI_DOC_MODEL (Haiku): one
cheap call per read, counted as one unit of the plan's monthly document-reading allowance (doc_ai)."""

import base64
import json
from typing import Any

MAX_IMAGES = 6
MAX_NAMES = 400  # item names sent with the photos so the AI can say which one it sees
MAX_SEEN = 60

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {"label": {"type": "string"}, "match": {"type": "string"}},
            "required": ["label", "match"], "additionalProperties": False}},
    },
    "required": ["items"],
    "additionalProperties": False,
}

SYSTEM = """You look at photos taken inside a small Indian shop or godown (hardware, tools, electrical, paints, \
grocery, general store). You list the PRODUCTS you can see, so the owner can record where each one is kept.
- One entry per different product. label = the product as printed on its box, tin, bag or tag (brand, product, \
size), copied exactly; if nothing is readable, a short plain description ("blue PVC pipes", "steel hinges").
- match = the exact name from the owner's item list that this product is, copied character for character, only \
when you are confident; otherwise an empty string. Never invent a name that is not in the list.
- Several photos are views of the SAME place: list each product once.
- Ignore people, prices, posters, the counter, the floor. Never guess what is inside closed unmarked boxes.
- At most 60 entries. If you see no products, return an empty list."""

FIND_SYSTEM = """You look at a photo of ONE product (in someone's hand, on a counter, or a picture a customer sent) \
in a small Indian shop. Say what it is, so the shop can find where it is kept.
- items: usually one entry; up to 3 if you can't tell which of a few it is.
- label = the product as printed on it (brand, product, size), copied exactly; else a short plain description.
- match = the exact name from the owner's item list that it is, copied character for character, only when you are \
confident; else an empty string. Never invent a name that is not in the list."""


def request(images: list[bytes], names: list[str], one_product: bool = False) -> dict:
    """Keyword arguments for ClaudeAI._create."""
    blocks: list[dict[str, Any]] = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.b64encode(data).decode()}} for data in images[:MAX_IMAGES]]
    listed = "\n".join(names[:MAX_NAMES]) or "(no items yet)"
    ask = ("Which product is this?" if one_product else
           f"These {len(blocks)} photos show one place in the shop. List the products." if len(blocks) > 1 else
           "This photo shows one place in the shop. List the products.")
    return {
        "max_tokens": 4000,
        "system": [{"type": "text", "text": FIND_SYSTEM if one_product else SYSTEM}],
        "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        "messages": [{"role": "user", "content": blocks + [
            {"type": "text", "text": f"The owner's item list:\n<items>\n{listed}\n</items>\n\n{ask}"}]}],
    }


def labels(raw: dict, names: list[str]) -> list[str]:
    """The AI's answer -> labels to match, best guess first: a `match` that really is one of the owner's item names
    replaces the label (so it matches for sure); anything else is matched by our own code."""
    known = {n.lower(): n for n in names}
    out: list[str] = []
    for entry in (raw.get("items") or [])[:MAX_SEEN]:
        if not isinstance(entry, dict):
            continue
        match = str(entry.get("match") or "").strip()
        label = " ".join(str(entry.get("label") or "").split())[:80]
        pick = known.get(match.lower()) or label
        if pick and pick not in out:
            out.append(pick)
    return out


def see(ai, images: list[bytes], names: list[str], meter=None, one_product: bool = False) -> list[str]:
    """Ask the AI (ClaudeAI) what it sees. Raises app.ai.claude.AIError when the call fails."""
    from app.ai.claude import AIError

    resp = ai._create(ai.doc_model, meter, **request(images, names, one_product))
    try:
        raw = json.loads(next(b.text for b in resp.content if b.type == "text"))
    except (StopIteration, ValueError) as e:
        raise AIError("unreadable answer") from e
    return labels(raw, names)
