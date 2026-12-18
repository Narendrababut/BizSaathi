"""Pictures for items. When a purchase brings in an item that has no picture, we look one up on the web from the
item's name (and brand), download it and keep a small JPEG copy as the item's picture (Item.photo_id). The owner
sees it on the item page and the sales bill, and can take their own photo or ask for the next picture instead.

Search: Brave Image Search when BRAVE_SEARCH_KEY is set (shop products), else Openverse (free, no key, openly
licensed photos; fewer product shots, so the owner's own photo is often better), then Wikimedia Commons when the first
gives nothing. Long names find nothing on the free ones (every word must match), so we try shorter forms of the name
too (queries_for: without sizes like "18W" / "1200mm", then the last words). No AI is used.

Downloads are guarded: https only, the host must resolve to public addresses (no internal network), no redirects,
at most MAX_BYTES, and the bytes must open as a JPEG/PNG/WEBP image; we re-encode them (media.clean_photo), so only
our own JPEG is ever stored or served. Runs from the scheduler (job kind `item_images`) right after a purchase is
saved, so saving the bill never waits on the web."""

from __future__ import annotations

import ipaddress
import logging
import secrets
import socket
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Business, Item, MediaAsset, utcnow

log = logging.getLogger(__name__)

MAX_BYTES = 4 * 1024 * 1024
SIDE = 600  # stored picture, longest side in px
TIMEOUT = 6.0
TRIES = 4  # candidates tried per item before giving up
MAX_PER_JOB = 30
JOB_KIND = "item_images"


@dataclass
class Candidate:
    url: str
    title: str = ""


class Search(Protocol):
    def __call__(self, query: str, n: int) -> list[Candidate]: ...


def query_for(item: Item) -> str:
    """What we search for: brand + name (+ category when the name is short, e.g. "Anchor 6A switch")."""
    words = [item.brand or "", item.name]
    if len(item.name.split()) < 3 and item.category:
        words.append(item.category)
    seen, out = set(), []
    for w in " ".join(words).split():
        if w.lower() not in seen:
            seen.add(w.lower())
            out.append(w)
    return " ".join(out)[:120]


def _plain_words(text: str) -> list[str]:
    """Words without digits (sizes, models: "18W", "1200mm", "R22") and without stray marks."""
    out = []
    for w in text.replace("/", " ").replace("-", " ").split():
        w = w.strip(".,()[]{}+*&#:;'\"")
        if w and not any(ch.isdigit() for ch in w) and len(w) > 1:
            out.append(w)
    return out


def queries_for(item: Item) -> list[str]:
    """What we search for, best first: brand + name (query_for), then shorter forms that free searches can match."""
    full = query_for(item)
    name = _plain_words(item.name)
    brand = _plain_words(item.brand or "")
    tries = [full, " ".join(brand + name), " ".join(name)]
    if len(name) > 2:
        tries.append(" ".join(name[:3]))  # "Polycab Pedestal Fan Mini" -> "Polycab Pedestal Fan"
        tries.append(" ".join(name[-2:]))
    if item.category and len(name) < 2:
        tries.append(" ".join(name + _plain_words(item.category)))
    seen, out = set(), []
    for q in tries:
        q = " ".join(q.split())[:120]
        if len(q) >= 3 and q.lower() not in seen:
            seen.add(q.lower())
            out.append(q)
    return out


def _agent() -> str:
    return f"BizSaathi/1.0 ({get_settings().public_base_url}; item pictures)"


def brave_search(key: str):
    def search(query: str, n: int) -> list[Candidate]:
        r = httpx.get("https://api.search.brave.com/res/v1/images/search",
                      params={"q": query, "count": min(max(n, 1), 20), "safesearch": "strict", "country": "in"},
                      headers={"X-Subscription-Token": key, "Accept": "application/json"}, timeout=TIMEOUT)
        r.raise_for_status()
        out = []
        for x in r.json().get("results", []):
            url = (x.get("properties") or {}).get("url") or (x.get("thumbnail") or {}).get("src")
            if url:
                out.append(Candidate(url, str(x.get("title") or "")[:120]))
        return out[:n]
    return search


def openverse_search(query: str, n: int) -> list[Candidate]:
    """Openverse's own small copy (`thumbnail`, always https and a few hundred KB) first: the original `url` is often
    http, huge or behind a redirect, which download() refuses."""
    r = httpx.get("https://api.openverse.org/v1/images/",
                  params={"q": query, "page_size": min(max(n, 1), 20), "mature": "false"},
                  headers={"Accept": "application/json", "User-Agent": _agent()}, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for x in r.json().get("results", []):
        url = x.get("thumbnail") or x.get("url")
        if url:
            out.append(Candidate(url, str(x.get("title") or "")[:120]))
    return out[:n]


def commons_search(query: str, n: int) -> list[Candidate]:
    """Wikimedia Commons files (free, no key), as 600 px copies on upload.wikimedia.org."""
    r = httpx.get("https://commons.wikimedia.org/w/api.php",
                  params={"action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
                          "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": min(max(n, 1), 20),
                          "prop": "imageinfo", "iiprop": "url", "iiurlwidth": SIDE},
                  headers={"Accept": "application/json", "User-Agent": _agent()}, timeout=TIMEOUT)
    r.raise_for_status()
    pages = sorted(((r.json().get("query") or {}).get("pages") or {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for p in pages:
        info = (p.get("imageinfo") or [{}])[0]
        url = info.get("thumburl") or info.get("url")
        if url:
            out.append(Candidate(url, str(p.get("title") or "")[:120]))
    return out[:n]


def chain(*searches: Search) -> Search:
    """Each search in turn until one gives pictures; raises only when every one of them failed."""
    def search(query: str, n: int) -> list[Candidate]:
        errors = 0
        for one in searches:
            try:
                found = one(query, n)
            except (httpx.HTTPError, ValueError, KeyError) as e:
                log.info("picture search %s failed: %s", getattr(one, "__name__", "?"), type(e).__name__)
                errors += 1
                continue
            if found:
                return found
        if errors == len(searches):
            raise httpx.HTTPError("every picture search failed")
        return []
    return search


def get_search() -> Search | None:
    s = get_settings()
    if not s.item_images_enabled:
        return None
    first = brave_search(s.brave_search_key) if s.brave_search_key else openverse_search
    return chain(first, commons_search)


def _public_host(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            return False
    return bool(infos)


def download(url: str) -> bytes | None:
    """The picture at url as our own JPEG, or None (not https, private address, too big, not an image...)."""
    from app.promote import media

    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or not _public_host(parts.hostname):
        return None
    try:
        with httpx.stream("GET", url, timeout=TIMEOUT, follow_redirects=False,
                          headers={"User-Agent": "BizSaathi/1.0 (item pictures)"}) as r:
            if r.status_code != 200:
                return None
            data = b""
            for chunk in r.iter_bytes():
                data += chunk
                if len(data) > MAX_BYTES:
                    return None
    except httpx.HTTPError:
        return None
    return media.clean_photo(data, max_bytes=MAX_BYTES, side=SIDE)


def keep(db: Session, item: Item, data: bytes, src: str, now: datetime | None = None) -> MediaAsset:
    """data (a cleaned JPEG) becomes the item's picture; src owner | web."""
    a = MediaAsset(business_id=item.business_id, token=secrets.token_urlsafe(24), kind="photo", mime="image/jpeg",
                   data=data, created_at=now or utcnow())
    db.add(a)
    db.flush()
    item.photo_id, item.photo_src = a.id, src
    return a


def candidates(item: Item, search: Search, n: int) -> tuple[list[Candidate], bool]:
    """Up to n pictures for the item over its queries (queries_for), each address once. -> (pictures, every search
    call failed: the search couldn't be reached, as opposed to nothing found)."""
    out: list[Candidate] = []
    seen: set[str] = set()
    calls = errors = 0
    for q in queries_for(item):
        calls += 1
        try:
            found = search(q, n)
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.info("picture search failed for item %s: %s", item.id, type(e).__name__)
            errors += 1
            if not out:  # the first try couldn't reach the search: the shorter names won't either
                break
            continue
        for c in found:
            if c.url not in seen:
                seen.add(c.url)
                out.append(c)
        if len(out) >= n:
            break
    return out[:n], calls > 0 and errors == calls


def look(db: Session, item: Item, search: Search | None = None, skip: int = 0, fetch=download,
         now: datetime | None = None) -> str:
    """Look up a picture for the item and keep the first one that downloads, starting at candidate `skip` (the
    owner's "another picture" asks for the next one). -> found | none (nothing more for this name) | failed (the
    search couldn't be reached) | off."""
    search = search if search is not None else get_search()
    if search is None:
        return "off"
    found, failed = candidates(item, search, skip + TRIES)
    if failed:
        return "failed"
    for c in found[skip:skip + TRIES]:
        data = fetch(c.url)
        if data:
            keep(db, item, data, "web", now)
            return "found"
    if not item.photo_id:
        item.photo_src = "none"
    return "none"


def find_for(db: Session, item: Item, search: Search | None = None, skip: int = 0, fetch=download,
             now: datetime | None = None) -> bool:
    """look() -> found."""
    return look(db, item, search, skip, fetch, now) == "found"


def needing(db: Session, business: Business, item_ids: list[int]) -> list[Item]:
    """Those items (this business only) that have no picture and haven't been looked up yet."""
    if not item_ids:
        return []
    return list(db.scalars(select(Item).where(Item.business_id == business.id, Item.id.in_(item_ids[:MAX_PER_JOB]),
                                              Item.photo_id.is_(None), Item.photo_src.is_(None))))


def ask_later(db: Session, business: Business, item_ids: list[int], now: datetime) -> bool:
    """Queue a picture lookup for these items (scheduler job). -> queued."""
    if get_settings().item_images_enabled is False:
        return False
    todo = [i.id for i in needing(db, business, item_ids)]
    if not todo:
        return False
    from app.engines.schedule import schedule

    schedule(db, business, JOB_KIND, now, {"item_ids": todo})
    return True


def run_job(db: Session, business: Business, payload: dict, search: Search | None = None, fetch=download) -> int:
    """The scheduler's job: pictures for the items in the payload. -> pictures found."""
    n = 0
    for item in needing(db, business, [int(x) for x in payload.get("item_ids", []) if str(x).isdigit()]):
        n += find_for(db, item, search, fetch=fetch)
    db.flush()
    return n
