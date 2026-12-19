"""Founder's growth agent: the road to the first GROWTH_GOAL paying shops (/admin/growth + Monday WhatsApp report).

- funnel(): shops signed up, trials running, paying shops vs the goal, sign-ups by source, top inviting shops
- prospects: the founder's list of shops to visit / call, with a stage and a next follow-up day
- drafts(): ready messages per stage in Tamil and English that the founder sends from their OWN phone (wa.me link).
  BizSaathi never messages a prospect itself: no consent yet (CLAUDE.md invariant 3, AGENT.md ethics rule 2)
- weekly_text() / send_weekly_growth(): Monday 9 am IST report to FOUNDER_WA_ID
English only for the founder; the drafts are in the prospect's language (ta/en). Drafts by Claude: review the Tamil.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import quote

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.billing import plans
from app.bot.outbox import Outbox
from app.config import get_settings
from app.dates import ist_today, to_ist
from app.founder import social
from app.models import AppState, Business, Prospect

STAGES = ("new", "contacted", "demo", "trial", "paying", "not_now")
STAGE_LABEL = {"new": "To contact", "contacted": "Contacted", "demo": "Demo done", "trial": "On trial",
               "paying": "Paying", "not_now": "Not now"}
PROSPECT_SOURCES = ("visit", "wholesaler", "referral", "whatsapp", "phone", "event", "other")
OPEN = ("new", "contacted", "demo", "trial")
REPORT_HOUR = 9  # Monday, IST
DRAFT_LANGS = ("ta", "en")

# One message per stage. {owner} {shop} {link} {days}. Sent by the founder from their own phone, one at a time.
DRAFTS: dict[str, dict[str, str]] = {
    "first": {
        "en": ("Hello {owner}! This is BizSaathi. It is a simple billing app on your phone for shops like {shop}: "
               "GST bills, udhaar book, stock, and payment reminders on WhatsApp, in Tamil or English. "
               "14 days free, no card needed. Start here: {link}"),
        "ta": ("வணக்கம் {owner}! நான் BizSaathi-யிலிருந்து பேசுகிறேன். {shop} போன்ற கடைகளுக்கான எளிய பில்லிங் ஆப்: "
               "GST பில், கடன் கணக்கு, ஸ்டாக், WhatsApp-ல் பணம் நினைவூட்டல், எல்லாம் தமிழில், உங்கள் போனிலேயே. "
               "14 நாள் இலவசம். இங்கே தொடங்குங்கள்: {link}"),
    },
    "followup": {
        "en": ("Hello {owner}, following up on BizSaathi. I can show you how it works in 10 minutes at {shop}. "
               "When is a good time? {link}"),
        "ta": ("வணக்கம் {owner}! BizSaathi பற்றி முன்பு அனுப்பியிருந்தேன். {shop}-லேயே 10 நிமிடத்தில் காட்டுகிறேன். "
               "எப்போது வசதி? {link}"),
    },
    "after_demo": {
        "en": ("Thank you for your time today, {owner}. Here is the link to start your free trial: {link} "
               "I will call in two days to see how it is going."),
        "ta": ("இன்று நேரம் ஒதுக்கியதற்கு நன்றி {owner}. இலவசமாகத் தொடங்க இந்த இணைப்பு: {link} "
               "இரண்டு நாளில் அழைத்து எப்படி இருக்கிறது என்று கேட்கிறேன்."),
    },
    "trial": {
        "en": ("Hello {owner}, how is BizSaathi going at {shop}? If anything is unclear, message me here. "
               "I am happy to make the first bills with you."),
        "ta": ("வணக்கம் {owner}! {shop}-ல் BizSaathi எப்படி இருக்கிறது? ஏதாவது சந்தேகம் இருந்தால் இங்கே மெசேஜ் "
               "செய்யுங்கள். முதல் பில்களை உங்களுடன் சேர்ந்து போட்டுத் தருகிறேன்."),
    },
    "ask_invite": {
        "en": ("Thank you for using BizSaathi, {owner}! Please share it with shop owners you know: when they start "
               "paying, you both get {days} free days. Your invite link is in the app under Menu > Invite a shop."),
        "ta": ("BizSaathi பயன்படுத்துவதற்கு நன்றி {owner}! உங்களுக்குத் தெரிந்த கடைக்காரர்களிடம் பகிருங்கள்: அவர்கள் "
               "பணம் செலுத்தத் தொடங்கியதும் உங்கள் இருவருக்கும் {days} நாள் இலவசம். உங்கள் அழைப்பு இணைப்பு ஆப்பில் "
               "மேலும் > கடையை அழை பக்கத்தில் உள்ளது."),
    },
}
STAGE_DRAFT = {"new": "first", "contacted": "followup", "demo": "after_demo", "trial": "trial",
               "paying": "ask_invite", "not_now": "followup"}


def landing_link(p: Prospect | None = None, source: str = "whatsapp") -> str:
    base = get_settings().public_base_url.rstrip("/")
    tag = f"&tag=p{p.id}" if p is not None and p.id else ""
    return f"{base}/?src={source}{tag}"


def draft(p: Prospect, key: str | None = None, lang: str | None = None) -> str:
    key = key or STAGE_DRAFT.get(p.stage, "first")
    lang = lang if lang in DRAFT_LANGS else (p.lang if p.lang in DRAFT_LANGS else "ta")
    owner = (p.owner_name or "").strip() or ("ஐயா" if lang == "ta" else "sir")
    return DRAFTS[key][lang].format(owner=owner, shop=p.name, link=landing_link(p),
                                    days=max(0, int(get_settings().referral_reward_days)))


def wa_link(p: Prospect, text: str) -> str | None:
    """wa.me link that opens the founder's own WhatsApp with the message typed in. None without a number."""
    return f"https://wa.me/{p.phone}?text={quote(text)}" if p.phone else None


# ---------------- prospects ----------------

def link_prospect(session: Session, b: Business) -> Prospect | None:
    """A new shop whose mobile (or landing-page tag p<id>) is on the prospect list: link it and move it to trial."""
    p = None
    tag = b.signup_tag or ""
    if tag.startswith("p") and tag[1:].isdigit():
        p = session.get(Prospect, int(tag[1:]))
        if p is not None and p.business_id not in (None, b.id):
            p = None
    if p is None:
        p = session.scalar(select(Prospect).where(Prospect.phone == b.owner_wa_id, Prospect.business_id.is_(None))
                           .order_by(Prospect.id))
    if p is None:
        return None
    p.business_id = b.id
    if p.stage in ("new", "contacted", "demo", "not_now"):
        p.stage = "trial"
    p.next_on = None
    return p


def mark_paying(session: Session, b: Business) -> None:
    for p in session.scalars(select(Prospect).where(Prospect.business_id == b.id, Prospect.stage != "paying")):
        p.stage, p.next_on = "paying", None


def due(session: Session, today: date) -> list[Prospect]:
    return list(session.scalars(select(Prospect).where(
        Prospect.stage.in_(OPEN), Prospect.next_on.is_not(None), Prospect.next_on <= today)
        .order_by(Prospect.next_on, Prospect.id)))


def stage_counts(session: Session) -> dict[str, int]:
    rows = dict(session.execute(select(Prospect.stage, func.count()).group_by(Prospect.stage)).all())
    return {s: rows.get(s, 0) for s in STAGES}


# ---------------- funnel ----------------

def _paying(b: Business, now: datetime) -> bool:
    return b.plan in plans.PAID and b.paid_until is not None and b.paid_until > now


@dataclass
class Funnel:
    goal: int
    shops: int = 0  # finished setup
    new_week: int = 0
    trials: int = 0
    trials_ending: int = 0  # within 7 days
    paying: int = 0
    by_source: list[tuple[str, int, int]] = field(default_factory=list)  # source, shops, paying
    week_sources: list[tuple[str, int]] = field(default_factory=list)
    inviters: list[tuple[Business, int, int]] = field(default_factory=list)  # shop, invited, invited paying

    @property
    def pct(self) -> int:
        return min(100, round(100 * self.paying / self.goal)) if self.goal else 0


def funnel(session: Session, now: datetime) -> Funnel:
    f = Funnel(goal=max(1, int(get_settings().growth_goal)))
    shops = session.scalars(select(Business).where(Business.onboarding_step == "done")).all()
    week = now - timedelta(days=7)
    src: dict[str, list[int]] = {}
    wk: dict[str, int] = {}
    invited: dict[int, list[int]] = {}
    for b in shops:
        f.shops += 1
        pay = _paying(b, now)
        f.paying += pay
        if b.plan == "trial" and b.trial_ends_at and b.trial_ends_at > now:
            f.trials += 1
            f.trials_ending += b.trial_ends_at <= now + timedelta(days=7)
        key = b.signup_source or "whatsapp_bot"
        row = src.setdefault(key, [0, 0])
        row[0] += 1
        row[1] += pay
        if b.created_at and b.created_at >= week:
            f.new_week += 1
            wk[key] = wk.get(key, 0) + 1
        if b.referred_by_id:
            r = invited.setdefault(b.referred_by_id, [0, 0])
            r[0] += 1
            r[1] += pay
    f.by_source = sorted(((k, v[0], v[1]) for k, v in src.items()), key=lambda x: (-x[2], -x[1], x[0]))
    f.week_sources = sorted(wk.items(), key=lambda x: (-x[1], x[0]))
    top = sorted(invited.items(), key=lambda x: (-x[1][1], -x[1][0]))[:10]
    by_id = {b.id: b for b in shops}
    f.inviters = [(by_id[i], n, p) for i, (n, p) in top if i in by_id]
    return f


# ---------------- Monday report ----------------

def weekly_text(session: Session, now: datetime, last_paying: int | None = None) -> str:
    f = funnel(session, now)
    today = ist_today(now)
    counts = stage_counts(session)
    due_now = due(session, today)
    change = "" if last_paying is None else f" ({f.paying - last_paying:+d} this week)"
    lines = [
        f"📈 *Growth week to {today.strftime('%d %b')}*",
        f"Paying shops: *{f.paying} of {f.goal}*{change} · {f.pct}% of the goal",
        f"New shops this week: {f.new_week}"
        + (f" ({', '.join(f'{k} {n}' for k, n in f.week_sources[:4])})" if f.week_sources else ""),
        f"Trials running: {f.trials} · ending in 7 days: {f.trials_ending} (call them before the trial ends)",
        "Prospects: " + " · ".join(f"{STAGE_LABEL[s]} {counts[s]}" for s in OPEN),
    ]
    if due_now:
        names = ", ".join(p.name for p in due_now[:6]) + (f" +{len(due_now) - 6}" if len(due_now) > 6 else "")
        lines.append(f"Follow up today: {names}")
    best = next((s for s in f.by_source if s[2] > 0), None)
    if best:
        lines.append(f"Best source so far: {best[0]} ({best[2]} paying of {best[1]})")
    if f.inviters:
        b, n, p = f.inviters[0]
        lines.append(f"Top inviting shop: {b.name or b.id} ({n} invited, {p} paying)")
    lines += social.weekly_lines(session, now)
    lines.append("Open /admin/growth for the list and ready messages, /admin/social for posts.")
    return "\n".join(lines)


def send_weekly_growth(session: Session, ob: Outbox, now: datetime) -> bool:
    founder = get_settings().founder_wa_id
    local = to_ist(now)
    if not founder or local.weekday() != 0 or local.hour < REPORT_HOUR:
        return False
    today = local.date().isoformat()
    state = session.get(AppState, "growth_week")
    on, _, last = (state.value if state else "").partition("|")
    if on == today:
        return False
    text = weekly_text(session, now, int(last) if last.isdigit() else None)
    value = f"{today}|{funnel(session, now).paying}"
    if state is None:
        session.add(AppState(key="growth_week", value=value))
    else:
        state.value = value
    session.commit()
    ob.notify(founder, text, None, "en")
    session.commit()
    return True
