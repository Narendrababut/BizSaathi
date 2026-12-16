"""Where stock is kept: places in the shop (rack, shelf, godown corner) and the items on each.

The owner (or staff) photographs or films a rack; the AI lists the products it can see (app/ai/shelf.py); our
code matches them to the item list here and the owner ticks which ones are really on that rack before anything is
saved (invariant 9). Afterwards "where is X?" (typed, spoken, or a photo of the product) answers from the saved
places alone: no AI is needed to find anything. Every query filters by business_id (invariant 2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines import matching
from app.models import Business, Item, ShopPlace
from app.translit import is_latin, sounds_like

MAX_PLACES = 200


class PlaceError(Exception):
    pass


def clean_name(raw: str) -> str:
    return " ".join((raw or "").split())[:60]


def places(db: Session, b: Business) -> list[ShopPlace]:
    return list(db.scalars(select(ShopPlace).where(ShopPlace.business_id == b.id).order_by(ShopPlace.name)))


def get(db: Session, b: Business, place_id: int) -> ShopPlace | None:
    p = db.get(ShopPlace, place_id)
    return p if p is not None and p.business_id == b.id else None


def add(db: Session, b: Business, name: str, note: str = "", photo_id: int | None = None,
        at: datetime | None = None) -> ShopPlace:
    name = clean_name(name)
    if not name:
        raise PlaceError("no_name")
    if db.scalar(select(ShopPlace).where(ShopPlace.business_id == b.id, ShopPlace.name == name)) is not None:
        raise PlaceError("exists")
    if len(places(db, b)) >= MAX_PLACES:
        raise PlaceError("too_many")
    p = ShopPlace(business_id=b.id, name=name, note=" ".join((note or "").split())[:200] or None, photo_id=photo_id)
    if at is not None:
        p.created_at = at
    db.add(p)
    db.flush()
    return p


def items_at(db: Session, b: Business, place: ShopPlace) -> list[Item]:
    return list(db.scalars(select(Item).where(Item.business_id == b.id, Item.place_id == place.id,
                                              Item.active.is_(True)).order_by(Item.name)))


def put(db: Session, b: Business, place: ShopPlace, item_ids: list[int]) -> list[Item]:
    """Mark these items as kept at `place` (an item is in one place: this moves it from wherever it was)."""
    if place.business_id != b.id:
        raise PlaceError("not_found")
    ids = {i for i in item_ids if isinstance(i, int)}
    if not ids:
        return []
    rows = list(db.scalars(select(Item).where(Item.business_id == b.id, Item.id.in_(ids), Item.active.is_(True))))
    for it in rows:
        it.place_id = place.id
    return rows


def take_off(db: Session, b: Business, place: ShopPlace, item_id: int) -> Item | None:
    it = db.get(Item, item_id)
    if it is None or it.business_id != b.id or it.place_id != place.id:
        return None
    it.place_id = None
    return it


def remove(db: Session, b: Business, place: ShopPlace) -> None:
    """Delete a place; its items become 'not placed' (the items themselves stay)."""
    for it in db.scalars(select(Item).where(Item.business_id == b.id, Item.place_id == place.id)):
        it.place_id = None
    db.delete(place)


# ---------------- what the camera saw -> the owner's items ----------------

@dataclass
class Seen:
    label: str  # what the AI read on the shelf/product ("Asian Paints Apex 20L")
    item: Item | None  # the owner's item it most likely is
    sure: bool  # same item by name (pre-ticked); False = close, the owner decides


def _norm(s: str) -> str:
    return " ".join(matching.key(s).split())


def match_seen(labels: list[str], items: list[Item]) -> list[Seen]:
    """Each label read from a photo -> the item it is, if any. The AI may also name the item from the list it was
    given (exact name): that counts as sure only if the name really is one of the owner's items."""
    by_name = {it.name.lower(): it for it in items}
    by_key = {}
    for it in items:
        by_key.setdefault(_norm(it.name), it)
    names = [it.name for it in items]
    out: list[Seen] = []
    used: set[int] = set()
    for raw in labels:
        label = " ".join(str(raw or "").split())[:80]
        if not label:
            continue
        it, sure = by_name.get(label.lower()) or by_key.get(_norm(label)), True
        if it is None:
            m = matching.similar(label, names)
            if m is not None:
                it, sure = by_name[m.name.lower()], m.same
        if it is None:  # "Apex 20L" on the tin, "Asian Paints Apex Exterior 20L" in the list: all words inside
            words = set(_norm(label).split())
            hits = [x for x in items if words and len(words) >= 2 and words <= set(_norm(x.name).split())]
            if len(hits) == 1:
                it, sure = hits[0], False
        if it is not None and it.id in used:
            continue
        if it is not None:
            used.add(it.id)
        out.append(Seen(label, it, sure if it is not None else False))
    return out


# ---------------- where is X? ----------------

@dataclass
class Found:
    item: Item
    place: ShopPlace | None


def find(db: Session, b: Business, query: str, limit: int = 20) -> list[Found]:
    """Items whose name contains the words asked for (any order; "61 kg" = "61kg"), else ones that sound like it
    (Hindi/Tamil/Telugu speech), each with where it is kept."""
    q = " ".join((query or "").split())[:60]
    if not q:
        return []
    from app.engines import item_search

    ranked = item_search.find(db, b.id, q.lower(), limit=max(limit, 20))  # short forms too: "stabilizer" ~ "Stblzr"
    if ranked:
        by_id = {it.id: it for it in db.scalars(select(Item).where(Item.business_id == b.id,
                                                                   Item.id.in_([h.id for h in ranked])))}
        hits = [by_id[h.id] for h in ranked if h.id in by_id]
        hits.sort(key=lambda it: it.place_id is None)  # kept somewhere first, best match first within
        spots = {p.id: p for p in places(db, b)}
        return [Found(it, spots.get(it.place_id)) for it in hits[:limit]]
    items = list(db.scalars(select(Item).where(Item.business_id == b.id, Item.active.is_(True))))
    words = _norm(q).split()
    hits = [it for it in items if q.lower() in it.name.lower()]
    if not hits and words:
        hits = [it for it in items if set(words) <= set(_norm(it.name).split())]
    if not hits:
        m = matching.similar(q, [it.name for it in items])
        hits = [it for it in items if m is not None and it.name == m.name]
    if not hits and not is_latin(q):
        names = sounds_like(q, [it.name for it in items], limit=3)
        hits = [it for it in items if it.name in names]
    hits.sort(key=lambda it: (it.place_id is None, it.name.lower()))
    spots = {p.id: p for p in places(db, b)}
    return [Found(it, spots.get(it.place_id)) for it in hits[:limit]]


def counts(db: Session, b: Business) -> dict[int, int]:
    """Items per place, and how many active items have no place yet (key 0)."""
    out: dict[int, int] = {}
    for (pid,) in db.execute(select(Item.place_id).where(Item.business_id == b.id, Item.active.is_(True))):
        out[pid or 0] = out.get(pid or 0, 0) + 1
    return out
