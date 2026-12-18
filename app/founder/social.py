"""BizSaathi's own social posts (founder: "aim to improve the views and subscriptions", every day, not only Monday).

- plan(): fills the next PLAN_DAYS days with 1-3 posts a day (AppState social_per_day) at the best hours, Tamil
  first (2 of 3 posts), every second post a Reel (short video made from the story poster). Topic = THEMES, picked by
  what has worked: score = views + 10 x engagement + 500 x sign-ups the post brought; topics not tried yet go first,
  1 in 4 picks explores another topic, no topic twice in three posts. Festival greetings 1-3 days before.
- Drafts wait for the founder (/admin/social: edit, Approve week, Skip) unless AppState social_auto = "1"
  (plan as approved). social_paused = "1" stops all posting. Founder decision on the card: see CLAUDE.md State.
- publish_due(): approved posts whose time has come -> BizSaathi's own Facebook Page (META_PAGE_ID/TOKEN) and
  Instagram (META_IG_ID): photo, or video / Reel (Instagram containers are published once FINISHED, next tick).
- refresh(): views, reach, likes, comments, shares, saves per post (every 6 h for 30 days) + followers once a day.
- Sign-ups per post: Facebook captions carry /?src=facebook&tag=s<id>; Instagram links aren't clickable, so a
  sign-up from src=instagram counts for the last Instagram post in the 48 h before it.
Never: messages to people (posts are public, on our own accounts), paid ads, prices or claims we can't stand by
(ASCI): topics only describe what the app does. Texts are drafts by Claude: have a Tamil speaker check them.
"""

import logging
import random
import secrets
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.dates import IST, ist_today, to_ist
from app.engines import festivals
from app.models import AppState, Business, SocialPost, SocialStat
from app.promote import media, social

log = logging.getLogger(__name__)

PLAN_DAYS = 7
DEFAULT_HOURS = (9, 13, 19)  # IST, at :30
CANDIDATE_HOURS = (8, 9, 11, 13, 16, 18, 19, 20, 21)
MINUTE = 30
MAX_TRIES = 3
METRICS_EVERY = timedelta(hours=6)
METRICS_FOR = timedelta(days=30)
IG_WINDOW = timedelta(hours=48)
EXPLORE = 0.25
STATUSES = ("draft", "approved", "posting", "posted", "failed", "skipped")
NETWORKS = ("facebook", "instagram")
LINK = "{link}"  # in a caption: the sign-up link (Facebook) / "link in bio" (Instagram)

TAGS = {"en": "#BizSaathi #GSTBilling #SmallBusiness #ShopOwner #TamilNadu #MadeInIndia",
        "ta": "#BizSaathi #தமிழ் #கடை #பில்லிங் #GST #TamilNadu"}
CTA = {"en": "14 days free, no card needed. Start: {link}", "ta": "14 நாள் இலவசம், கார்டு தேவையில்லை. தொடங்க: {link}"}
IG_LINK = {"en": "link in our bio", "ta": "bio-வில் உள்ள இணைப்பு"}

# topic -> lang -> (poster title, poster text, caption). Only what the app really does (no "best"/"lowest" claims).
THEMES: dict[str, dict[str, tuple[str, str, str]]] = {
    "gst_bill": {
        "en": ("GST bill in 30 seconds", "Pick the customer, add items, tap Make bill. CGST, SGST or IGST worked out "
               "for you. Share the PDF on WhatsApp or print it.",
               "Still writing bills by hand? Make a proper GST bill on your phone in about 30 seconds and send it "
               "on WhatsApp."),
        "ta": ("30 வினாடியில் GST பில்", "வாடிக்கையாளரைத் தேர்வு செய்து, பொருட்களைச் சேர்த்து, பில் போடுங்கள். "
               "CGST, SGST, IGST தானாகக் கணக்கிடும். WhatsApp-ல் PDF அனுப்பலாம்.",
               "இன்னும் கையால் பில் எழுதுகிறீர்களா? உங்கள் போனிலேயே 30 வினாடியில் சரியான GST பில் போட்டு "
               "WhatsApp-ல் அனுப்புங்கள்."),
    },
    "udhaar": {
        "en": ("Your credit book, on your phone", "Every udhaar and every payment in one place, with the balance "
               "for each customer. No lost notebook pages.",
               "Who owes you how much? BizSaathi keeps your credit book for you, customer by customer."),
        "ta": ("கடன் கணக்கு, உங்கள் போனில்", "ஒவ்வொரு கடனும், ஒவ்வொரு வரவும் ஒரே இடத்தில். ஒவ்வொரு "
               "வாடிக்கையாளரின் பாக்கியும் தெரியும். நோட்டுப் புத்தகம் தொலையும் பயம் இல்லை.",
               "யார் எவ்வளவு தர வேண்டும்? உங்கள் கடன் கணக்கை BizSaathi பார்த்துக்கொள்ளும்."),
    },
    "reminder": {
        "en": ("Get paid faster", "Send a polite payment reminder on WhatsApp with a UPI pay link. Customers pay "
               "in one tap.",
               "Asking for money is awkward. Let BizSaathi send a polite WhatsApp reminder with a UPI link."),
        "ta": ("பணம் சீக்கிரம் வரும்", "WhatsApp-ல் UPI இணைப்புடன் மரியாதையான நினைவூட்டல் அனுப்புங்கள். "
               "ஒரே தட்டலில் பணம் செலுத்தலாம்.",
               "பாக்கி கேட்பது சங்கடமா? BizSaathi மரியாதையாக WhatsApp நினைவூட்டல் அனுப்பும்."),
    },
    "stock": {
        "en": ("Know your stock", "Every bill and purchase updates stock. See what is running low before a "
               "customer asks for it.",
               "Ran out of a fast-moving item again? BizSaathi shows low stock before it runs out."),
        "ta": ("ஸ்டாக் தெரியும்", "ஒவ்வொரு பில்லும் வாங்குதலும் ஸ்டாக்கைப் புதுப்பிக்கும். குறைவாக இருப்பது "
               "முன்கூட்டியே தெரியும்.",
               "அதிகம் விற்கும் பொருள் மீண்டும் தீர்ந்துவிட்டதா? குறையும் முன்பே BizSaathi சொல்லும்."),
    },
    "voice": {
        "en": ("Speak, and the bill is ready", "Say \"cement 10 bags for Ramesh\" in Tamil or English. The bill "
               "form fills itself; you check and save.",
               "Busy at the counter? Just speak. BizSaathi understands Tamil, English and Hinglish."),
        "ta": ("பேசினால் பில் தயார்", "\"ரமேஷுக்கு சிமெண்ட் 10 மூட்டை\" என்று சொல்லுங்கள். பில் தானாக "
               "நிரம்பும்; சரிபார்த்து சேமியுங்கள்.",
               "கவுண்டரில் பிஸியா? பேசினால் போதும். BizSaathi தமிழ் புரிந்துகொள்ளும்."),
    },
    "barcode": {
        "en": ("Scan and bill", "Scan the barcode with your phone camera or a scanner. No barcode? BizSaathi "
               "makes labels for your items.",
               "Billing a long list? Scan barcodes with your phone camera and finish faster."),
        "ta": ("ஸ்கேன் செய்து பில்", "போன் கேமரா அல்லது ஸ்கேனரால் பார்கோடு ஸ்கேன் செய்யுங்கள். பார்கோடு "
               "இல்லையா? லேபிள் அச்சிடலாம்.",
               "நீண்ட பட்டியலா? போன் கேமராவில் பார்கோடு ஸ்கேன் செய்து சீக்கிரம் முடியுங்கள்."),
    },
    "purchase_photo": {
        "en": ("Supplier bill? Just upload it", "Upload the supplier's PDF or photo. Items, GST and totals are "
               "read for you to check, then stock goes up.",
               "Typing supplier bills line by line? Upload the PDF and BizSaathi fills the purchase entry."),
        "ta": ("சப்ளையர் பில்? பதிவேற்றுங்கள்", "சப்ளையர் PDF அல்லது போட்டோவைப் பதிவேற்றுங்கள். பொருட்கள், "
               "GST, மொத்தம் நிரப்பப்படும்; சரிபார்த்தால் ஸ்டாக் கூடும்.",
               "சப்ளையர் பில்லை வரி வரியாக டைப் செய்கிறீர்களா? PDF பதிவேற்றினால் போதும்."),
    },
    "gst_reports": {
        "en": ("GST figures, every month", "GSTR-1 and GSTR-3B figures from your own bills and purchases, ready "
               "to share with your accountant as Excel.",
               "Month end rush? Your GST figures are ready from your bills. Share the Excel with your accountant."),
        "ta": ("ஒவ்வொரு மாதமும் GST கணக்கு", "உங்கள் பில்கள், வாங்குதல்களிலிருந்து GSTR-1, GSTR-3B எண்கள் "
               "தயார். ஆடிட்டருக்கு Excel-ஆக அனுப்பலாம்.",
               "மாத இறுதி அவசரமா? உங்கள் பில்களிலிருந்தே GST எண்கள் தயார்."),
    },
    "printer": {
        "en": ("Print on your Bluetooth printer", "58 mm or 80 mm receipt, A5 or A4 bill, from the same phone. "
               "Your logo and terms on every bill.",
               "Customers want a printed bill? Connect your small Bluetooth printer and print from your phone."),
        "ta": ("ப்ளூடூத் பிரிண்டரில் அச்சு", "58 mm, 80 mm ரசீது அல்லது A5, A4 பில், அதே போனிலிருந்து. "
               "ஒவ்வொரு பில்லிலும் உங்கள் லோகோ.",
               "அச்சிட்ட பில் வேண்டுமா? சிறிய ப்ளூடூத் பிரிண்டரை இணைத்து போனிலிருந்தே அச்சிடுங்கள்."),
    },
    "move_in": {
        "en": ("Bring your data with you", "Customers, dues and items from Excel, Tally, Vyapar or your phone "
               "contacts. No need to type everything again.",
               "Switching apps feels like work. Upload your Excel or Tally file and carry on."),
        "ta": ("பழைய கணக்கைக் கொண்டு வாருங்கள்", "Excel, Tally, Vyapar அல்லது போன் காண்டாக்ட்களிலிருந்து "
               "வாடிக்கையாளர்கள், பாக்கி, பொருட்கள். மீண்டும் டைப் செய்ய வேண்டாம்.",
               "ஆப் மாற்றுவது கஷ்டமா? Excel அல்லது Tally கோப்பைப் பதிவேற்றினால் போதும்."),
    },
    "invite": {
        "en": ("Invite a shop, both get a month free", "Share your invite link with another shop owner. When "
               "they start paying, you both get 30 days free.",
               "Know a shop owner who still uses a notebook? Invite them: you both get a month free."),
        "ta": ("கடையை அழைத்தால் இருவருக்கும் 1 மாதம் இலவசம்", "உங்கள் அழைப்பு இணைப்பை மற்றொரு கடைக்காரருக்கு "
               "அனுப்புங்கள். அவர்கள் பணம் செலுத்தத் தொடங்கியதும் இருவருக்கும் 30 நாள் இலவசம்.",
               "இன்னும் நோட்டில் கணக்கு எழுதும் கடைக்காரரைத் தெரியுமா? அழையுங்கள்: இருவருக்கும் 1 மாதம் இலவசம்."),
    },
    "free_trial": {
        "en": ("Try it free for 14 days", "GST bills, credit book, stock and WhatsApp reminders. In Tamil or "
               "English. No card needed.",
               "Try BizSaathi in your shop for 14 days. No card, no installation: it opens in your phone's browser."),
        "ta": ("14 நாள் இலவசமாகப் பாருங்கள்", "GST பில், கடன் கணக்கு, ஸ்டாக், WhatsApp நினைவூட்டல். தமிழில். "
               "கார்டு தேவையில்லை.",
               "உங்கள் கடையில் 14 நாள் BizSaathi-ஐப் பயன்படுத்திப் பாருங்கள். இன்ஸ்டால் தேவையில்லை."),
    },
    "tip_dues": {
        "en": ("Shop tip: collect dues weekly", "Pick one day a week to look at who owes you for more than 30 "
               "days. Small, regular reminders work better than one big one.",
               "A small habit that helps cash flow: one day a week, check dues older than 30 days."),
        "ta": ("கடை டிப்ஸ்: வாரம் ஒருமுறை வசூல்", "வாரத்தில் ஒரு நாள், 30 நாளுக்கு மேல் பாக்கி "
               "வைத்திருப்பவர்களைப் பாருங்கள். சிறு நினைவூட்டல்கள் நல்ல பலன் தரும்.",
               "கையில் பணம் சுழல ஒரு சிறு பழக்கம்: வாரம் ஒருமுறை பழைய பாக்கியைப் பாருங்கள்."),
    },
    "tip_margin": {
        "en": ("Shop tip: watch your margin", "When a supplier raises the price, check your selling price the same "
               "day. A few rupees a piece add up by month end.",
               "Supplier price went up? Check your selling price the same day: BizSaathi shows profit per piece."),
        "ta": ("கடை டிப்ஸ்: லாபத்தைக் கவனியுங்கள்", "சப்ளையர் விலை ஏறியதும் அன்றே விற்பனை விலையைப் "
               "பாருங்கள். ஒரு பொருளுக்கு சில ரூபாய், மாத முடிவில் பெரிய தொகை.",
               "சப்ளையர் விலை ஏறியதா? அன்றே விற்பனை விலையைப் பாருங்கள்: ஒரு பொருளுக்கான லாபம் BizSaathi-ல் தெரியும்."),
    },
}
FEST_NAMES = {
    "christmas": ("Merry Christmas", "கிறிஸ்துமஸ் வாழ்த்துகள்"), "newyear": ("Happy New Year", "புத்தாண்டு வாழ்த்துகள்"),
    "pongal": ("Happy Pongal", "பொங்கல் வாழ்த்துகள்"), "sankranti": ("Happy Sankranti", "சங்கராந்தி வாழ்த்துகள்"),
    "republic": ("Happy Republic Day", "குடியரசு தின வாழ்த்துகள்"), "eid": ("Eid Mubarak", "ரம்ஜான் வாழ்த்துகள்"),
    "holi": ("Happy Holi", "ஹோலி வாழ்த்துகள்"), "ugadi": ("Happy New Year", "புத்தாண்டு வாழ்த்துகள்"),
    "independence": ("Happy Independence Day", "சுதந்திர தின வாழ்த்துகள்"),
    "rakhi": ("Happy Raksha Bandhan", "ரக்ஷா பந்தன் வாழ்த்துகள்"),
    "ganesh": ("Happy Ganesh Chaturthi", "விநாயகர் சதுர்த்தி வாழ்த்துகள்"),
    "dussehra": ("Happy Dussehra", "ஆயுத பூஜை வாழ்த்துகள்"),
    "diwali": ("Happy Deepavali", "தீபாவளி வாழ்த்துகள்"),
}
FEST_BODY = {"en": "Wishing every shop owner and their family a happy festival and good business.",
             "ta": "எல்லா கடைக்காரர்களுக்கும் அவர்கள் குடும்பத்தினருக்கும் இனிய வாழ்த்துகள். வியாபாரம் செழிக்கட்டும்."}


# ---------------- settings (AppState) ----------------

def opt(session: Session, key: str, default: str = "") -> str:
    row = session.get(AppState, f"social_{key}")
    return row.value if row else default


def set_opt(session: Session, key: str, value: str) -> None:
    row = session.get(AppState, f"social_{key}")
    if row is None:
        session.add(AppState(key=f"social_{key}", value=value))
    else:
        row.value = value


def per_day(session: Session) -> int:
    v = opt(session, "per_day", "1")
    return int(v) if v in ("1", "2", "3") else 1


def auto(session: Session) -> bool:
    return opt(session, "auto") == "1"


def paused(session: Session) -> bool:
    return opt(session, "paused") == "1"


def channels() -> list[tuple[str, str]]:
    s = get_settings()
    if not s.meta_page_token:
        return []
    out = []
    if s.meta_page_id:
        out.append(("facebook", s.meta_page_id))
    if s.meta_ig_id:
        out.append(("instagram", s.meta_ig_id))
    return out


# ---------------- what worked ----------------

def landing_link(post: SocialPost, network: str = "facebook") -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/?src={network}&tag=s{post.id}"


def caption_for(post: SocialPost, network: str) -> str:
    link = IG_LINK.get(post.lang, IG_LINK["en"]) if network == "instagram" else landing_link(post, network)
    return post.caption.replace(LINK, link)


def engagement(post: SocialPost) -> tuple[int, int]:
    """(views, likes + comments + shares + saves) over all networks."""
    views = eng = 0
    for m in (post.metrics or {}).values():
        views += int(m.get("views") or 0)
        eng += sum(int(m.get(k) or 0) for k in ("likes", "comments", "shares", "saves"))
    return views, eng


def signups(session: Session, posts: list[SocialPost]) -> dict[int, tuple[int, int]]:
    """post id -> (shops that signed up from it, of those paying). See the module note for Instagram."""
    out = {p.id: [0, 0] for p in posts}
    if not posts:
        return {}
    shops = session.scalars(select(Business).where(Business.signup_source.in_(NETWORKS))).all()
    ig_posts = sorted((p for p in posts if p.posted_at and "instagram" in (p.results or {})),
                      key=lambda p: p.posted_at)
    for b in shops:
        pid = None
        tag = b.signup_tag or ""
        if tag.startswith("s") and tag[1:].isdigit():
            pid = int(tag[1:])
        elif b.signup_source == "instagram":
            before = [p for p in ig_posts if p.posted_at <= b.created_at <= p.posted_at + IG_WINDOW]
            pid = before[-1].id if before else None
        if pid in out:
            out[pid][0] += 1
            out[pid][1] += 1 if b.first_paid_at else 0
    return {k: (v[0], v[1]) for k, v in out.items()}


def score(views: int, eng: int, joined: int) -> float:
    return views + 10 * eng + 500 * joined


def theme_scores(session: Session) -> dict[str, tuple[int, float]]:
    """theme -> (posts measured, average score)."""
    posts = session.scalars(select(SocialPost).where(SocialPost.status == "posted",
                                                      SocialPost.metrics_at.is_not(None))).all()
    joined = signups(session, posts)
    acc: dict[str, list[float]] = {}
    for p in posts:
        v, e = engagement(p)
        acc.setdefault(p.theme, []).append(score(v, e, joined.get(p.id, (0, 0))[0]))
    return {t: (len(s), sum(s) / len(s)) for t, s in acc.items()}


def best_hours(session: Session, n: int) -> list[int]:
    """Hours (IST) with the most views on average, once an hour has 3+ measured posts; else the defaults."""
    posts = session.scalars(select(SocialPost).where(SocialPost.status == "posted",
                                                      SocialPost.metrics_at.is_not(None))).all()
    by: dict[int, list[int]] = {}
    for p in posts:
        by.setdefault(to_ist(p.at).hour, []).append(engagement(p)[0])
    ranked = sorted((h for h, v in by.items() if len(v) >= 3), key=lambda h: -sum(by[h]) / len(by[h]))
    out = ranked[:n]
    for h in DEFAULT_HOURS:
        if len(out) < n and h not in out:
            out.append(h)
    return sorted(out[:n])


def pick_theme(scores: dict[str, tuple[int, float]], recent: list[str], rng: random.Random) -> str:
    fresh = [t for t in THEMES if t not in recent[-3:]] or list(THEMES)
    never = [t for t in fresh if t not in recent]
    if never:
        return never[0]
    waiting = [t for t in fresh if t not in scores]  # used but no results yet: the one used longest ago
    if waiting and len(scores) < 3:
        return min(waiting, key=lambda t: max(i for i, r in enumerate(recent) if r == t))
    if rng.random() < EXPLORE:
        return rng.choice(fresh)
    return max(fresh, key=lambda t: scores[t][1])


# ---------------- planning ----------------

def _texts(theme: str, lang: str, fest: str | None) -> tuple[str, str, str]:
    if fest:
        en, ta = FEST_NAMES.get(fest, ("Happy festival", "இனிய வாழ்த்துகள்"))
        title = ta if lang == "ta" else en
        body = FEST_BODY[lang]
        return title, body, f"{title}! {body}\n\n{CTA[lang]}\n{TAGS[lang]}"
    title, body, cap = THEMES[theme][lang]
    return title, body, f"{cap}\n\n{CTA[lang]}\n{TAGS[lang]}"


def render_image(post: SocialPost) -> bytes:
    size = (1080, 1920) if post.kind == "reel" else (1080, 1080)
    footer = "BizSaathi · 14 நாள் இலவசம்" if post.lang == "ta" else "BizSaathi · 14 days free"
    return media.poster("BizSaathi", post.title, post.body, footer, size)


def make_post(session: Session, theme: str, lang: str, kind: str, at: datetime, now: datetime,
              fest: str | None = None) -> SocialPost:
    title, body, caption = _texts(theme, lang, fest)
    p = SocialPost(token=secrets.token_urlsafe(24), theme=f"festival:{fest}" if fest else theme, lang=lang,
                   kind=kind, title=title[:160], body=body[:400], caption=caption, at=at,
                   status="approved" if auto(session) else "draft", created_at=now)
    p.image = render_image(p)
    session.add(p)
    session.flush()
    return p


def plan(session: Session, now: datetime, rng: random.Random | None = None) -> int:
    """Fill the next PLAN_DAYS days up to per_day posts a day. Returns how many were made."""
    rng = rng or random.Random(int(now.timestamp()) // 3600)  # nosec B311 - picks a post topic, not a secret
    n = per_day(session)
    hours = best_hours(session, n)
    live = [p for p in session.scalars(select(SocialPost).where(SocialPost.status != "skipped")
                                       .order_by(SocialPost.at))]
    recent = [p.theme for p in live]
    scores = theme_scores(session)
    count = len(live)
    made = 0
    today = ist_today(now)
    for d in range(PLAN_DAYS):
        day = today + timedelta(days=d)
        taken = {to_ist(p.at).hour for p in live if to_ist(p.at).date() == day}
        fest = next((f for f in festivals.FESTIVALS if 1 <= (f.day - day).days <= 3 and f.key in FEST_NAMES
                     and (f.langs is None or "ta" in f.langs or "en" in f.langs)), None)
        fest_done = fest is not None and any(p.theme == f"festival:{fest.key}" for p in live)
        slots = [h for h in hours if h not in taken]
        if slots and count % 5 == 4:  # explore another hour now and then
            slots[-1] = rng.choice([h for h in CANDIDATE_HOURS if h not in taken] or slots)
        soon = now + timedelta(minutes=30)

        def _at(hour: int, day: date = day) -> datetime:
            return datetime.combine(day, time(hour, MINUTE), IST).astimezone(UTC)

        later = [h for h in CANDIDATE_HOURS if h not in taken and h not in slots and _at(h) > soon]
        slots = [h if _at(h) > soon else (later.pop(0) if later else None) for h in slots]  # today: a later hour
        for h in [h for h in slots if h is not None][: max(0, n - len(taken))]:
            at = _at(h)
            lang = "en" if count % 3 == 2 else "ta"
            kind = "reel" if count % 2 == 1 else "post"
            if fest and not fest_done:
                p = make_post(session, "festival", lang, "post", at, now, fest=fest.key)
                fest_done = True
            else:
                theme = pick_theme(scores, recent, rng)
                p = make_post(session, theme, lang, kind, at, now)
            live.append(p)
            recent.append(p.theme)
            taken.add(h)
            count += 1
            made += 1
    session.commit()
    return made


def replan(session: Session, now: datetime) -> int:
    """Throw away drafts not yet approved and plan again (after changing posts a day)."""
    for p in session.scalars(select(SocialPost).where(SocialPost.status == "draft", SocialPost.at > now)):
        p.status = "skipped"
    session.commit()
    return plan(session, now)


def approve_week(session: Session, now: datetime) -> int:
    rows = session.scalars(select(SocialPost).where(SocialPost.status == "draft", SocialPost.at > now,
                                                    SocialPost.at <= now + timedelta(days=PLAN_DAYS + 1))).all()
    for p in rows:
        p.status = "approved"
    session.commit()
    return len(rows)


# ---------------- posting ----------------

def media_url(post: SocialPost) -> str:
    ext = "mp4" if post.kind == "reel" and post.video else "png"
    return f"{get_settings().public_base_url.rstrip('/')}/s/{post.token}.{ext}"


def _step(post: SocialPost, network: str, account: str, token: str, client: httpx.Client | None) -> bool:
    """One network, one step. True when this network is done (posted or given up)."""
    res = dict((post.results or {}).get(network) or {})
    if res.get("id") or res.get("error"):
        return True
    caption = caption_for(post, network)
    url = media_url(post)
    video = post.kind == "reel" and bool(post.video)
    if network == "facebook":
        res.update(social.fb_video(account, token, url, caption, client) if video
                   else social.fb_photo(account, token, url, caption, client))
    else:
        if not res.get("container"):
            res["container"] = social.ig_container(account, token, caption, image_url="" if video else url,
                                                   video_url=url if video else "", client=client)
        status = social.ig_status(res["container"], token, client) if video else "FINISHED"
        if status in ("ERROR", "EXPIRED"):
            res["error"] = f"Instagram could not process the video ({status})"
        elif status == "FINISHED":
            res["id"] = social.ig_publish(account, res["container"], token, client)
    post.results = {**(post.results or {}), network: res}
    return bool(res.get("id") or res.get("error"))


def publish_due(session: Session, now: datetime, client: httpx.Client | None = None) -> int:
    """Send approved posts whose time has come. Returns how many finished posting."""
    chans = channels()
    if not chans or paused(session):
        return 0
    token = get_settings().meta_page_token
    done = 0
    rows = session.scalars(select(SocialPost).where(SocialPost.status.in_(("approved", "posting")),
                                                    SocialPost.at <= now).order_by(SocialPost.at).limit(5)).all()
    for post in rows:
        if post.kind == "reel" and not post.video:
            post.video = media.video(render_image(post))  # None without ffmpeg: posted as a photo then
            if post.video is None:
                post.kind = "post"
        post.status = "posting"
        try:
            finished = [_step(post, net, acct, token, client) for net, acct in chans]
        except social.SocialError as e:
            post.tries += 1
            log.warning("social post %s failed: %s", post.id, e)
            if post.tries >= MAX_TRIES:
                post.status = "failed"
                post.results = {**(post.results or {}), "error": str(e)[:300]}
            session.commit()
            continue
        if all(finished):
            ok = any((post.results or {}).get(n, {}).get("id") for n, _ in chans)
            post.status = "posted" if ok else "failed"
            post.posted_at = now
            done += 1
        session.commit()
    return done


def refresh(session: Session, now: datetime, client: httpx.Client | None = None) -> int:
    """Views/engagement for recent posts + today's follower counts. Returns posts updated."""
    chans = dict(channels())
    if not chans:
        return 0
    token = get_settings().meta_page_token
    n = 0
    rows = session.scalars(select(SocialPost).where(
        SocialPost.status == "posted", SocialPost.posted_at >= now - METRICS_FOR)).all()
    for p in rows:
        if p.metrics_at and now - p.metrics_at < METRICS_EVERY:
            continue
        m = dict(p.metrics or {})
        for net, res in (p.results or {}).items():
            if net not in chans or not isinstance(res, dict) or not res.get("id"):
                continue
            got = (social.fb_metrics(res.get("post_id") or res["id"], token, client) if net == "facebook"
                   else social.ig_metrics(res["id"], token, client))
            if got:
                m[net] = got
        p.metrics, p.metrics_at = m, now
        n += 1
    today = ist_today(now)
    for net, acct in chans.items():
        if session.scalar(select(SocialStat.id).where(SocialStat.day == today, SocialStat.network == net)):
            continue
        f = social.followers(acct, token, client)
        if f is not None:
            session.add(SocialStat(day=today, network=net, followers=f))
    session.commit()
    return n


def run(session: Session, now: datetime, client: httpx.Client | None = None) -> dict[str, int]:
    """From the tick: plan once a day, post what is due, read results. Never raises (the tick must go on)."""
    out = {"planned": 0, "posted": 0, "measured": 0}
    if not (channels() or opt(session, "on") == "1"):
        return out  # not started: the founder turns it on from /admin/social
    try:
        today = ist_today(now).isoformat()
        if opt(session, "planned_on") != today:
            out["planned"] = plan(session, now)
            set_opt(session, "planned_on", today)
            session.commit()
        out["posted"] = publish_due(session, now, client)
        out["measured"] = refresh(session, now, client)
    except Exception:  # noqa: BLE001 - social posting must never stop reminders and bills
        session.rollback()
        log.exception("social run failed")
    return out


# ---------------- summary for /admin/social and the Monday report ----------------

@dataclass
class Summary:
    connected: list[str] = field(default_factory=list)
    waiting: int = 0
    upcoming: int = 0
    week_posts: int = 0
    week_views: int = 0
    week_eng: int = 0
    week_joined: int = 0
    week_paying: int = 0
    followers: dict[str, tuple[int, int]] = field(default_factory=dict)  # network -> (now, change in 7 days)
    best: tuple[str, int] | None = None  # (title, views) best post of the week


def followers_now(session: Session, today: date) -> dict[str, tuple[int, int]]:
    out = {}
    for net in NETWORKS:
        rows = session.scalars(select(SocialStat).where(SocialStat.network == net)
                               .order_by(SocialStat.day.desc()).limit(40)).all()
        if not rows:
            continue
        old = next((r for r in rows if r.day <= today - timedelta(days=7)), rows[-1])
        out[net] = (rows[0].followers, rows[0].followers - old.followers)
    return out


def summary(session: Session, now: datetime) -> Summary:
    s = Summary(connected=[n for n, _ in channels()])
    s.waiting = session.scalar(select(func.count(SocialPost.id)).where(
        SocialPost.status == "draft", SocialPost.at > now)) or 0
    s.upcoming = session.scalar(select(func.count(SocialPost.id)).where(
        SocialPost.status == "approved", SocialPost.at > now)) or 0
    week = session.scalars(select(SocialPost).where(SocialPost.status == "posted",
                                                    SocialPost.posted_at >= now - timedelta(days=7))).all()
    joined = signups(session, week)
    s.week_posts = len(week)
    for p in week:
        v, e = engagement(p)
        s.week_views += v
        s.week_eng += e
        j, pay = joined.get(p.id, (0, 0))
        s.week_joined += j
        s.week_paying += pay
        if v and (s.best is None or v > s.best[1]):
            s.best = (p.title, v)
    s.followers = followers_now(session, ist_today(now))
    return s


def weekly_lines(session: Session, now: datetime) -> list[str]:
    s = summary(session, now)
    lines = [f"Social: {s.week_posts} posts this week · {s.week_views} views · {s.week_eng} likes/comments/shares"
             f" · {s.week_joined} shops signed up from posts"]
    if s.followers:
        lines.append("Followers: " + " · ".join(f"{n} {f} ({d:+d})" for n, (f, d) in s.followers.items()))
    if s.best:
        lines.append(f"Best post: {s.best[0]} ({s.best[1]} views)")
    if s.waiting:
        lines.append(f"Posts waiting for your OK: {s.waiting} (open /admin/social, tap Approve week)")
    if not s.connected:
        lines.append("Posts are planned but not sent: connect the Page (META_PAGE_ID / META_PAGE_TOKEN).")
    return lines
