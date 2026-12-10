"""One-tap sign-up: the owner taps a wa.me link, answers 3 questions, and the account is ready."""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.bot.outbox import Outbox
from app.bot.packs import PACKS, match_type
from app.models import Business

TRIAL = timedelta(days=14)
JOIN_WORDS = ("join", "register", "signup", "sign up", "my business", "my shop")


def wants_to_join(text: str) -> bool:
    t = text.lower().strip()
    return any(w in t for w in JOIN_WORDS)


def _ask_type(ob: Outbox, wa_id: str, business_id: int, again: bool = False) -> None:
    body = ("Please pick one of these:" if again else
            "Namaste! 🙏 I'm *BizSaathi*, your business assistant on WhatsApp.\n\n"
            "I keep your credit book (udhaar), send payment reminders with UPI links, make bills and "
            "remind you of what's due — all right here in WhatsApp.\n\n"
            "Let's set you up in under 2 minutes. *What kind of business do you run?*")
    ob.menu(wa_id, body, "Business type", [
        ("seg:retail", "Retail shop", "Kirana, medical, clothes, hardware…"),
        ("seg:wholesale", "Wholesaler", "Distributor or trader selling to shops"),
        ("seg:real_estate", "Real-estate agent", "Property broker or agent"),
        ("seg:clinic", "Clinic / hospital", "Clinic, nursing home, small hospital"),
    ], business_id)


def start(session: Session, ob: Outbox, wa_id: str) -> None:
    business = Business(owner_wa_id=wa_id, onboarding_step="type")
    session.add(business)
    session.flush()
    _ask_type(ob, wa_id, business.id)


def handle(session: Session, ob: Outbox, business: Business, inbound, now: datetime) -> None:
    wa_id, text = business.owner_wa_id, (inbound.reply_id or inbound.text or "").strip()
    step = business.onboarding_step
    if step == "type":
        seg = match_type(text)
        if not seg:
            _ask_type(ob, wa_id, business.id, again=True)
            return
        business.segment, business.onboarding_step = seg, "name"
        ob.text(wa_id, f"Great — {PACKS[seg].label.lower()}. *What's your business name?*", business.id)
    elif step == "name":
        name = " ".join(inbound.text.split())
        if not 2 <= len(name) <= 80:
            ob.text(wa_id, "Please type your business name (for example: *Sri Lakshmi Stores*).", business.id)
            return
        business.name, business.onboarding_step = name, "city"
        ob.text(wa_id, f"*{name}* 👍  Which *city or town* are you in?", business.id)
    elif step == "city":
        city = " ".join(inbound.text.split())
        if not 2 <= len(city) <= 60:
            ob.text(wa_id, "Please type your city or town.", business.id)
            return
        business.city, business.onboarding_step = city.title(), "done"
        business.trial_ends_at = now + TRIAL
        _welcome(ob, business)


def _welcome(ob: Outbox, business: Business) -> None:
    pack = PACKS[business.segment]
    msg = (f"🎉 *{business.name}* is ready! Your 14-day free trial has started.\n\n"
           "Try it now — send:\n*Ramesh 500*\n(that records ₹500 credit for Ramesh)\n\n"
           "Then set your UPI ID so customers can pay you from reminders:\n*upi yourname@okaxis*\n\n"
           "Only add customers who agreed to get WhatsApp messages from your business.\n"
           "Send *help* any time to see everything I can do.")
    if not pack.available:
        msg += (f"\n\nFull features for {pack.label.lower()}s are coming soon. Until then you can use the "
                "credit book, reminders and bills.")
    ob.text(business.owner_wa_id, msg, business.id)
