"""Customer / supplier details from a GSTIN (founder: "extract customer details using GST number").

Two parts:
- basics(): free and instant, plain code. A valid GSTIN carries its own state (characters 1-2), the holder's PAN
  (3-12) and the kind of holder (PAN character 4: P person, C company, F firm ...).
- lookup(): legal name, trade name, principal address, pincode and status (Active / Cancelled ...) from the GST
  registry through a provider (Cashfree Secure ID; GST_LOOKUP_CLIENT_ID / GST_LOOKUP_CLIENT_SECRET). Each answer is
  kept in GstinRecord for CACHE_DAYS, so a number looked up before costs nothing; only real provider calls count
  against the plan's monthly `gst_lookup` allowance.

The result only FILLS form fields the owner can still change before Save: nothing is saved from here."""

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.engines.gst import STATES, clean_gstin

log = logging.getLogger(__name__)

CACHE_DAYS = 30  # registry details change rarely; status is re-checked after this
NOT_FOUND_DAYS = 2  # a number the registry didn't know is asked again sooner (new registrations)
TIMEOUT = 10.0

# PAN 4th character = who holds it (Income Tax Department's PAN structure)
HOLDERS = {"P": "person", "C": "company", "H": "huf", "F": "firm", "A": "aop", "T": "trust", "B": "boi",
           "L": "local", "J": "artificial", "G": "government"}


@dataclass
class Details:
    gstin: str
    state_code: str
    state: str
    pan: str
    holder: str  # key of HOLDERS values, "" when unknown
    found: bool | None = None  # None = registry not asked
    legal_name: str = ""
    trade_name: str = ""
    address: str = ""
    pincode: str = ""
    status: str = ""
    taxpayer_type: str = ""
    constitution: str = ""
    source: str = "free"  # free | cache | provider
    notes: list[str] = field(default_factory=list)

    @property
    def active(self) -> bool | None:
        return None if not self.status else self.status.strip().lower() == "active"

    @property
    def name(self) -> str:
        """The name a shop calls them by: trade name if the registry has one, else the legal name."""
        return self.trade_name or self.legal_name


def basics(raw: str | None) -> Details | None:
    """Free details of a valid GSTIN (after gst.clean_gstin), None if it isn't one."""
    g = clean_gstin(raw)
    if g is None:
        return None
    pan = g[2:12]
    return Details(gstin=g, state_code=g[:2], state=STATES.get(g[:2], ""), pan=pan, holder=HOLDERS.get(pan[3], ""))


class Provider:
    name = "none"

    def fetch(self, gstin: str) -> dict | None:
        """Registry details as a plain dict (keys of Details), {"found": False} when unknown, None when the
        provider can't answer right now (network, credentials, balance)."""
        raise NotImplementedError


def _clean(text: str | None, limit: int) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip(" ,")[:limit]


def _join(*parts) -> str:
    seen, out = set(), []
    for p in parts:
        p = _clean(p, 120)
        if p and p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return ", ".join(out)


class Cashfree(Provider):
    """POST /verification/gstin with x-client-id / x-client-secret headers."""

    name = "cashfree"

    def __init__(self, client_id: str, secret: str, sandbox: bool = False, client: httpx.Client | None = None):
        self.client_id, self.secret = client_id, secret
        self.url = ("https://sandbox.cashfree.com" if sandbox else "https://api.cashfree.com") + "/verification/gstin"
        self.client = client

    def fetch(self, gstin: str) -> dict | None:
        try:
            r = (self.client or httpx).post(
                self.url, json={"GSTIN": gstin}, timeout=TIMEOUT,
                headers={"x-client-id": self.client_id, "x-client-secret": self.secret,
                         "Content-Type": "application/json", "Accept": "application/json"})
        except httpx.HTTPError as e:
            log.warning("gstin lookup: %s", type(e).__name__)
            return None
        if r.status_code != 200:
            log.warning("gstin lookup: HTTP %s", r.status_code)
            return None
        try:
            d = r.json()
        except ValueError:
            return None
        return parse_cashfree(d)


def parse_cashfree(d: dict) -> dict | None:
    if not isinstance(d, dict):
        return None
    if d.get("valid") is False or "doesn't exist" in str(d.get("message", "")).lower():
        return {"found": False}
    if not (d.get("legal_name_of_business") or d.get("trade_name_of_business")):
        return {"found": False} if d.get("valid") is not True else None
    split = d.get("principal_place_split_address") or {}
    pin = re.sub(r"\D", "", str(split.get("pincode") or ""))[:6]
    address = _clean(d.get("principal_place_address"), 400)
    if split and not address:
        address = _join(split.get("building_number"), split.get("flat_number"), split.get("building_name"),
                        split.get("street"), split.get("location"), split.get("city"), split.get("district"),
                        split.get("state"), pin)
    return {"found": True, "legal_name": _clean(d.get("legal_name_of_business"), 200),
            "trade_name": _clean(d.get("trade_name_of_business"), 200), "address": address[:400], "pincode": pin,
            "status": _clean(d.get("gst_in_status"), 30), "taxpayer_type": _clean(d.get("taxpayer_type"), 40),
            "constitution": _clean(d.get("constitution_of_business"), 80)}


_provider: Provider | None = None


def get_provider() -> Provider | None:
    """The configured provider, None when no credentials are set (then only basics() is offered)."""
    if _provider is not None:
        return _provider
    s = get_settings()
    if s.gst_lookup_client_id and s.gst_lookup_client_secret:
        return Cashfree(s.gst_lookup_client_id, s.gst_lookup_client_secret, s.gst_lookup_sandbox)
    return None


def set_provider(p: Provider | None) -> None:
    """Tests: use a fake provider (None = back to settings)."""
    global _provider
    _provider = p


def enabled() -> bool:
    return get_provider() is not None


_FIELDS = ("legal_name", "trade_name", "address", "pincode", "status", "taxpayer_type", "constitution")


def _apply(det: Details, rec) -> None:
    det.found = rec.found
    for f in _FIELDS:
        setattr(det, f, getattr(rec, f) or "")


def lookup(db: Session, business, raw: str | None, now: datetime) -> tuple[Details | None, str]:
    """(details, outcome). outcome: invalid | free (no provider) | cache | provider | not_found | limit | failed.
    Details are always the free ones at least when the GSTIN is valid."""
    from app.billing import plans
    from app.models import GstinRecord

    det = basics(raw)
    if det is None:
        return None, "invalid"
    rec = db.scalar(select(GstinRecord).where(GstinRecord.gstin == det.gstin))
    if rec is not None:
        fresh = now - rec.fetched_at < timedelta(days=CACHE_DAYS if rec.found else NOT_FOUND_DAYS)
        if fresh:
            _apply(det, rec)
            det.source = "cache"
            return det, "cache" if rec.found else "not_found"
    provider = get_provider()
    if provider is None:
        return det, "free"
    if not plans.consume(db, business, "gst_lookup", now)[0]:
        return det, "limit"
    got = provider.fetch(det.gstin)
    if got is None:
        plans.give_back(db, business, "gst_lookup", now)
        return det, "failed"
    if rec is None:
        rec = GstinRecord(gstin=det.gstin)
        db.add(rec)
    rec.found = bool(got.get("found"))
    for f in _FIELDS:
        setattr(rec, f, (got.get(f) or None) if rec.found else None)
    rec.fetched_at = now
    db.flush()
    _apply(det, rec)
    det.source = "provider"
    return det, "provider" if rec.found else "not_found"
