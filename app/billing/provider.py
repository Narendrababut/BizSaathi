"""Billing providers. Razorpay: subscriptions (UPI Autopay mandate) for plans, payment links for top-ups.
Without keys a dry-run provider hands out fake links, so the simulator and tests never charge anyone."""

import hashlib
import hmac
import itertools
from typing import NamedTuple, Protocol

import httpx

from app.config import Settings, get_settings

API = "https://api.razorpay.com/v1"
TOTAL_COUNT = {"monthly": 120, "yearly": 10}  # Razorpay needs a number of billing cycles; 10 years


class BillingError(Exception):
    pass


class Checkout(NamedTuple):
    ref: str  # provider's id: sub_... or plink_...
    url: str  # page where the owner approves the UPI mandate / pays


class BillingProvider(Protocol):
    name: str

    def create_subscription(self, business_id: int, plan: str, period: str) -> Checkout: ...

    def create_topup(self, business_id: int, amount_paise: int, units: int) -> Checkout: ...

    def verify_webhook(self, raw_body: bytes, signature: str | None) -> bool: ...


def sign(raw_body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()


class RazorpayProvider:
    name = "razorpay"

    def __init__(self, settings: Settings | None = None, http: httpx.Client | None = None):
        self.s = settings or get_settings()
        self.http = http or httpx.Client(timeout=20, auth=(self.s.razorpay_key_id, self.s.razorpay_key_secret))
        self.plan_ids = dict(kv.split("=", 1) for kv in self.s.razorpay_plans.split(",") if "=" in kv)

    def _post(self, path: str, body: dict) -> dict:
        try:
            r = self.http.post(f"{API}{path}", json=body)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPError as e:
            raise BillingError(f"razorpay {path}: {e}") from e

    def create_subscription(self, business_id: int, plan: str, period: str) -> Checkout:
        plan_id = self.plan_ids.get(f"{plan}_{period}")
        if not plan_id:
            raise BillingError(f"no Razorpay plan id for {plan}_{period} in RAZORPAY_PLANS")
        d = self._post("/subscriptions", {
            "plan_id": plan_id, "total_count": TOTAL_COUNT[period], "customer_notify": 1,
            "notes": {"business_id": str(business_id), "plan": plan, "period": period}})
        return Checkout(d["id"], d["short_url"])

    def create_topup(self, business_id: int, amount_paise: int, units: int) -> Checkout:
        d = self._post("/payment_links", {
            "amount": amount_paise, "currency": "INR", "description": f"BizSaathi: {units} extra reminders",
            "notes": {"business_id": str(business_id), "kind": "topup", "units": str(units)}})
        return Checkout(d["id"], d["short_url"])

    def verify_webhook(self, raw_body: bytes, signature: str | None) -> bool:
        secret = self.s.razorpay_webhook_secret
        if not (secret and signature):
            return False
        return hmac.compare_digest(sign(raw_body, secret), signature)


class DryRunProvider:
    """Dev/simulator: links that go nowhere. Webhooks are refused (there is no secret)."""

    name = "dryrun"
    _n = itertools.count(1)

    def create_subscription(self, business_id: int, plan: str, period: str) -> Checkout:
        ref = f"dry_sub_{business_id}_{next(self._n)}"
        return Checkout(ref, f"https://example.invalid/subscribe/{ref}")

    def create_topup(self, business_id: int, amount_paise: int, units: int) -> Checkout:
        ref = f"dry_plink_{business_id}_{next(self._n)}"
        return Checkout(ref, f"https://example.invalid/pay/{ref}")

    def verify_webhook(self, raw_body: bytes, signature: str | None) -> bool:
        return False


def get_provider() -> BillingProvider:
    s = get_settings()
    return RazorpayProvider(s) if s.razorpay_key_id and s.razorpay_key_secret else DryRunProvider()
