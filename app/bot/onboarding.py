"""One-tap sign-up: the owner taps a wa.me link, answers 3 questions, and the account is ready.
The language is taken from the script of their first message (or voice note) and can be changed later."""

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.bot.outbox import Outbox
from app.bot.packs import PACKS, match_type
from app.engines import books
from app.i18n import tr
from app.models import Business

TRIAL = timedelta(days=14)
JOIN_WORDS = ("join", "register", "signup", "sign up", "my business", "my shop")


def wants_to_join(text: str) -> bool:
    t = text.lower().strip()
    return any(w in t for w in JOIN_WORDS)


def _ask_type(ob: Outbox, business: Business, again: bool = False) -> None:
    lang = business.language
    body = tr("onb_pick_again" if again else "onb_welcome", lang)
    ob.menu(business.owner_wa_id, body, tr("onb_list_button", lang),
            [(f"seg:{k}", tr(f"seg_{k}", lang), tr(f"seg_{k}_d", lang)) for k in PACKS], business.id)


def start(session: Session, ob: Outbox, wa_id: str, lang: str = "en") -> None:
    business = Business(owner_wa_id=wa_id, onboarding_step="type", language=lang)
    session.add(business)
    session.flush()
    _ask_type(ob, business)


def handle(session: Session, ob: Outbox, business: Business, inbound, now: datetime) -> None:
    wa_id, lang = business.owner_wa_id, business.language
    text = (inbound.reply_id or inbound.text or "").strip()
    step = business.onboarding_step
    if step == "type":
        seg = match_type(text)
        if not seg:
            _ask_type(ob, business, again=True)
            return
        business.segment, business.onboarding_step = seg, "name"
        ob.text(wa_id, tr("onb_ask_name", lang, label=PACKS[seg].label(lang)), business.id)
    elif step == "name":
        name = " ".join(inbound.text.split())
        if inbound.reply_id or not 2 <= len(name) <= 80:
            ob.text(wa_id, tr("onb_bad_name", lang), business.id)
            return
        business.name, business.onboarding_step = name, "city"
        ob.text(wa_id, tr("onb_ask_city", lang, name=name), business.id)
    elif step == "city":
        city = " ".join(inbound.text.split())
        if inbound.reply_id or not 2 <= len(city) <= 60:
            ob.text(wa_id, tr("onb_bad_city", lang), business.id)
            return
        business.city, business.onboarding_step = city.title(), "done"
        business.trial_ends_at = now + TRIAL
        books.start_for_new_shop(session, business, now)
        pack = PACKS[business.segment]
        msg = tr("onb_ready", lang, name=business.name)
        if not pack.available:
            msg += tr("onb_soon", lang, label=pack.label(lang))
        ob.text(wa_id, msg, business.id)
