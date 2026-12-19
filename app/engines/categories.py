"""Item categories (the owner's own grouping: "Fans", "Wires"). A category is the text in Item.category; the owner can
also add one before any item is in it (Business.item_categories keeps those names). Case is ignored everywhere, so
"fans" and "Fans" are one category. Rename onto an existing name merges the two; remove leaves the items without a
category (they are never deleted)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import Business, Item

MAX_LEN = 60
MAX_SAVED = 200  # empty categories kept on the shop


class CategoryError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class Category:
    name: str
    items: int  # active items in it


def clean(name: str) -> str:
    return " ".join(str(name or "").split())[:MAX_LEN]


def _saved(business: Business) -> list[str]:
    return [c for c in (business.item_categories or []) if isinstance(c, str) and c]


def _counts(session: Session, business: Business) -> dict[str, int]:
    rows = session.execute(select(Item.category, func.count()).where(
        Item.business_id == business.id, Item.active.is_(True), Item.category.is_not(None), Item.category != "")
        .group_by(Item.category)).all()
    out: dict[str, int] = {}
    for name, n in rows:  # "Fans" and "fans" written on two items: one category, the first spelling kept
        key = next((k for k in out if k.lower() == name.lower()), name)
        out[key] = out.get(key, 0) + n
    return out


def all_of(session: Session, business: Business) -> list[Category]:
    """Every category A-Z with its item count, the empty ones the owner added too."""
    counts = _counts(session, business)
    for name in _saved(business):
        if not any(k.lower() == name.lower() for k in counts):
            counts[name] = 0
    return [Category(k, n) for k, n in sorted(counts.items(), key=lambda kv: kv[0].lower())]


def names(session: Session, business: Business) -> list[str]:
    return [c.name for c in all_of(session, business)]


def uncategorised(session: Session, business: Business) -> int:
    return session.scalar(select(func.count()).select_from(Item).where(
        Item.business_id == business.id, Item.active.is_(True),
        (Item.category.is_(None)) | (Item.category == ""))) or 0


def same(session: Session, business: Business, name: str) -> str:
    """A typed name: an existing category written another way is that one, else the name as typed."""
    name = clean(name)
    if not name:
        return ""
    return next((c for c in names(session, business) if c.lower() == name.lower()), name)


def add(session: Session, business: Business, name: str) -> str:
    name = clean(name)
    if not name:
        raise CategoryError("name_needed")
    if any(c.lower() == name.lower() for c in names(session, business)):
        raise CategoryError("exists")
    saved = _saved(business)
    if len(saved) >= MAX_SAVED:
        raise CategoryError("too_many")
    business.item_categories = saved + [name]  # a new list, so the JSON column is seen as changed
    return name


def rename(session: Session, business: Business, old: str, new: str) -> tuple[str, int]:
    """Every item in `old` moves to `new` (an existing category written another way = merge into it).
    Returns (the name used, items moved)."""
    old, new = clean(old), clean(new)
    if not new:
        raise CategoryError("name_needed")
    have = names(session, business)
    if not any(c.lower() == old.lower() for c in have):
        raise CategoryError("not_found")
    target = next((c for c in have if c.lower() == new.lower() and c.lower() != old.lower()), new)
    moved = session.execute(update(Item).where(
        Item.business_id == business.id, func.lower(Item.category) == old.lower()).values(category=target)
        .execution_options(synchronize_session="fetch")).rowcount or 0
    saved = [c for c in _saved(business) if c.lower() != old.lower()]
    if not moved and not any(c.lower() == target.lower() for c in saved):
        saved.append(target)  # an empty category renamed stays on the list under its new name
    business.item_categories = saved
    return target, moved


def remove(session: Session, business: Business, name: str) -> int:
    """The category goes; its items stay, without a category. Returns how many items that was."""
    name = clean(name)
    if not any(c.lower() == name.lower() for c in names(session, business)):
        raise CategoryError("not_found")
    n = session.execute(update(Item).where(
        Item.business_id == business.id, func.lower(Item.category) == name.lower()).values(category=None)
        .execution_options(synchronize_session="fetch")).rowcount or 0
    business.item_categories = [c for c in _saved(business) if c.lower() != name.lower()]
    return n
