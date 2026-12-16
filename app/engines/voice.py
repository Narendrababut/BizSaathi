"""Voice (or typed) commands for the web app: words -> what to do. Pure: no DB, no AI.

Four kinds of answer:
- page:    open a screen ("open bills", "बिल दिखाओ", "பில்கள்")
- search:  look for a customer or an item ("search Ramesh", "चीनी खोजो", "ரமேஷ் தேடு")
- where:   where an item is kept ("where is cement", "cement kahan hai", "சிமெண்ட் எங்கே") -> /app/find
- command: anything the WhatsApp parser understands (commands.parse), e.g. "Ramesh 500 udhaar".
           The web handler never saves from here: entries go to a confirm screen first (invariant 9).
Speech in Hindi/Tamil/Telugu comes in that script, so every word list has all four languages."""

import re
from dataclasses import dataclass
from datetime import datetime

from app.bot import commands as C
from app.i18n import normalize_digits

MAX_LEN = 500

# leading/trailing "open / show / go to" words, dropped before matching a page name
_OPEN = ("open", "show", "show me", "go to", "goto", "take me to", "display", "kholo", "khol", "dikhao", "dikha",
         "खोलो", "खोल", "दिखाओ", "दिखा", "दिखाइए", "खोलिए", "चलो", "திற", "திறக்கவும்", "காட்டு", "காட்டவும்",
         "போ", "తెరువు", "తెరవండి", "చూపించు", "చూపించండి", "వెళ్ళు")
_FILL = ("page", "screen", "list", "the", "my", "all", "पेज", "लिस्ट", "सब", "मेरे", "பக்கம்", "பட்டியல்", "எல்லா",
         "పేజీ", "జాబితా", "అన్ని", "please", "plz", "karo", "करो", "ko", "को", "pe", "par", "पर")

# page path -> spoken names (lower case). Owner-only pages still answer 403 to staff, as from the menu.
PAGES: dict[str, tuple[str, ...]] = {
    "/app": ("home", "dashboard", "main", "होम", "डैशबोर्ड", "मुख्य", "முகப்பு", "டாஷ்போர்டு", "హోమ్", "డాష్‌బోర్డ్"),
    "/app/customers": ("customers", "customer", "grahak", "ग्राहक", "कस्टमर", "வாடிக்கையாளர்கள்", "வாடிக்கையாளர்",
                       "கஸ்டமர்", "కస్టమర్లు", "కస్టమర్", "dues", "due", "who owes", "baki", "baaki", "udhaar",
                       "udhar", "khata", "bakaya", "बाकी", "बकाया", "उधार", "खाता", "பாக்கி", "கடன்", "బాకీ", "అప్పు"),
    "/app/customers/new": ("new customer", "add customer", "naya grahak", "नया ग्राहक", "ग्राहक जोड़ो",
                           "புதிய வாடிக்கையாளர்", "కొత్త కస్టమర్"),
    "/app/customers/scan": ("scan card", "visiting card", "card scan", "विजिटिंग कार्ड", "கார்டு", "విజిటింగ్ కార్డ్"),
    "/app/bills": ("bills", "bill list", "invoices", "बिल", "बिलों", "பில்கள்", "பில்", "బిల్లులు", "బిల్లు"),
    "/app/bills/new": ("new bill", "make bill", "create bill", "new invoice", "naya bill", "bill banao", "नया बिल",
                       "बिल बनाओ", "புதிய பில்", "பில் போடு", "కొత్త బిల్లు", "బిల్లు వేయి"),
    "/app/bills/photo": ("bill photo", "upload bill", "scan bill", "बिल फोटो", "बिल अपलोड", "பில் போட்டோ",
                         "బిల్లు ఫోటో"),
    "/app/items": ("items", "item", "stock", "products", "product", "goods", "saman", "maal", "सामान", "माल",
                   "स्टॉक", "आइटम", "பொருட்கள்", "பொருள்", "ஸ்டாக்", "சரக்கு", "వస్తువులు", "స్టాక్", "సరుకు"),
    "/app/purchases": ("purchases", "purchase", "purchase bills", "supplier bills", "kharid", "kharidari", "खरीद",
                       "ख़रीद", "खरीदारी", "கொள்முதல்", "வாங்கியது", "కొనుగోళ్లు", "కొనుగోలు"),
    "/app/purchases/upload": ("upload purchase", "purchase upload", "supplier bill upload", "खरीद बिल अपलोड"),
    "/app/suppliers": ("suppliers", "supplier", "vendors", "सप्लायर", "सप्लायरों", "சப்ளையர்கள்", "சப்ளையர்",
                       "సరఫరాదారులు"),
    "/app/leads": ("leads", "lead", "enquiries", "enquiry", "inquiries", "पूछताछ", "लीड", "விசாரணைகள்", "விசாரணை",
                   "லீட்", "విచారణలు", "లీడ్స్"),
    "/app/promote": ("promote", "promotion", "offers", "offer", "poster", "प्रचार", "ऑफर", "விளம்பரம்", "ஆஃபர்",
                     "ప్రచారం", "ఆఫర్"),
    "/app/pricelist": ("price list", "pricelist", "rate list", "ratelist", "रेट लिस्ट", "दाम",
                       "விலை பட்டியல்", "விலைப் பட்டியல்", "ధరల జాబితా", "ధరలు"),
    "/app/books": ("books", "accounts", "accounting", "khata bahi", "बही", "बहीखाता", "हिसाब किताब", "கணக்கு",
                   "கணக்குகள்", "లెక్కలు", "ఖాతాలు"),
    "/app/books/daybook": ("day book", "daybook", "रोजनामचा", "डे बुक", "நாள் புத்தகம்"),
    "/app/books/trial": ("trial balance", "ट्रायल बैलेंस", "டிரையல் பேலன்ஸ்"),
    "/app/plan": ("plan", "my plan", "usage", "subscription", "upgrade", "प्लान", "मेरा प्लान", "திட்டம்", "ప్లాన్"),
    "/app/settings": ("settings", "setting", "shop settings", "सेटिंग", "सेटिंग्स", "அமைப்புகள்", "செட்டிங்ஸ்",
                      "సెట్టింగ్స్"),
    "/app/staff": ("staff", "workers", "employees", "स्टाफ", "स्टाफ़", "பணியாளர்கள்", "ஸ்டாஃப்", "సిబ్బంది"),
    "/app/import": ("import", "move in", "tally import", "इम्पोर्ट", "இறக்குமதி", "దిగుమతి"),
    "/app/places": ("places", "where things are", "racks", "shelves", "locations", "rack list", "जगहें",
                    "सामान कहाँ रखा है", "रैक", "இடங்கள்", "ரேக்", "అలమారాలు", "స్థలాలు", "ర్యాక్"),
    "/app/gst": ("gst", "gst report", "gst reports", "gst page", "gstr", "gstr1", "gstr 1", "gstr-1",
                 "gstr 3b", "gstr3b", "जीएसटी", "जीएसटी रिपोर्ट", "ஜிஎஸ்டி", "ஜி.எஸ்.டி", "జీఎస్టీ"),
    "/app/stock": ("stock value", "stock report", "stock summary", "स्टॉक रिपोर्ट", "ஸ்டாக் மதிப்பு", "స్టాక్ విలువ"),
    "/app/wanted": ("wanted list", "wanted", "order list", "to order", "shortage", "shortage list", "low stock",
                    "मंगाना है", "कमी की लिस्ट", "தேவைப் பட்டியல்", "కావలసిన జాబితా"),
    "/app/card": ("card", "my card", "digital card", "business card", "shop card", "मेरा कार्ड",
                  "என் கார்டு", "నా కార్డ్"),
    "/app/more": ("more", "menu", "और", "மேலும்", "మరిన్ని"),
}
_PAGE_OF = {name: path for path, names in PAGES.items() for name in names}

# "search X" / "X khojo" / "X தேடு"; "item"/"stock" after the verb means the item list
_SEARCH_BEFORE = ("search for", "search", "find", "look for", "lookup", "look up", "khojo", "dhundho", "खोजो", "ढूंढो",
                  "ढूँढो", "खोजें", "தேடு", "தேடவும்", "కనుగొను", "వెతుకు", "వెతకండి")
_SEARCH_AFTER = ("search", "khojo", "dhundho", "dhoondho", "khoj", "खोजो", "ढूंढो", "ढूँढो", "खोजें", "खोज",
                 "தேடு", "தேடவும்", "எங்கே", "వెతుకు", "వెతకండి", "ఎక్కడ")
_ITEM_WORDS = ("item", "items", "stock", "product", "products", "saman", "maal", "सामान", "माल", "स्टॉक", "आइटम",
               "பொருள்", "பொருட்கள்", "ஸ்டாக்", "వస్తువు", "స్టాక్")
_CUSTOMER_WORDS = ("customer", "customers", "grahak", "ग्राहक", "வாடிக்கையாளர்", "కస్టమర్")


# "where is X" / "X kahan hai" / "X எங்கே இருக்கு" / "X ఎక్కడ ఉంది": where an item is kept (engines/places.py)
_WHERE_BEFORE = ("where is the", "where are the", "where is", "where are", "where's", "wheres", "where do we keep",
                 "where do i find", "where can i find", "where to find", "location of", "find location of")
_WHERE_AFTER = ("kahan rakha hai", "kaha rakha hai", "kahan rakhe hain", "kahan hai", "kaha hai", "kahan hain",
                "kaha hain", "kidhar hai", "kahan", "कहाँ रखा है", "कहां रखा है", "कहाँ रखे हैं", "कहां रखे हैं",
                "कहाँ है", "कहां है", "कहाँ हैं", "कहां हैं", "किधर है", "कहाँ", "कहां", "எங்கே இருக்கிறது",
                "எங்கே இருக்கு", "எங்க இருக்கு", "எங்கே வைத்திருக்கிறோம்", "எங்கே", "எங்க", "ఎక్కడ ఉంది",
                "ఎక్కడ ఉన్నాయి", "ఎక్కడ పెట్టాం", "ఎక్కడ")
_OF = ("ka", "ki", "ke", "का", "की", "के")


@dataclass
class Intent:
    kind: str  # page | search | where | command | empty
    path: str = ""  # page
    query: str = ""  # search
    target: str = ""  # search: "" (customer, then item) | customer | item
    cmd: C.Cmd | None = None  # command


def _clean(text: str) -> str:
    t = normalize_digits(text or "")[:MAX_LEN]
    t = re.sub(r"[?!।|]+", " ", t)
    t = re.sub(r"(\d)\s*(?:into|times|multiply|multiplied by|guna|गुणा|பெருக்கல்|ఇంటు)\s*(\d)", r"\1 x \2", t,
               flags=re.IGNORECASE)  # spoken "2 into 45" = 2 x 45
    return " ".join(t.split()).rstrip(".,; ")  # speech engines end sentences with "."; keep 12.50 and commas


_BILL_WORDS = ("bill", "order", "बिल", "ऑर्डर", "आर्डर", "பில்", "ஆர்டர்", "బిల్లు", "బిల్", "ఆర్డర్")


def bill_parts(t: str) -> tuple[str, list[str]] | None:
    """'bill Ramesh Kumar sugar 2 x 45' (no colon: nobody speaks one) -> ('bill', ['Ramesh', 'Kumar', 'sugar', ...]).
    The caller finds where the customer's name ends, because only the customer list knows."""
    words = t.split()
    if len(words) < 2 or ":" in t:
        return None
    first = words[0].lower()
    if first not in _BILL_WORDS:
        return None
    return ("order" if first in ("order", "ऑर्डर", "आर्डर", "ஆர்டர்", "ఆర్డర్") else "bill"), words[1:]


# "purchase from Sharma Traders cement 10 bags 380" / "शर्मा से 10 बैग सीमेंट खरीदा": a supplier bill to draft
_PURCHASE = re.compile(
    r"(?:^|\s)(?:purchase[ds]?|bought|buy from|kharid[aeiī]?|kharida|maal aaya|khareed[aei]?|खरीद[ाीे]?|ख़रीद[ाीे]?|"
    r"माल आया|வாங்கினேன்|வாங்கினோம்|வாங்கியது|கொள்முதல்|కొన్నాను|కొన్నాం|కొనుగోలు)(?=\s|$)", re.IGNORECASE)


def purchase_said(t: str) -> bool:
    """A purchase (from a supplier) with something bought: a purchase word and at least one more word."""
    return bool(_PURCHASE.search(t)) and len(t.split()) >= 3


def goods_said(t: str) -> bool:
    """Might be a bill the parser couldn't read ("Ramesh ko 2 cement bag diye"): worth an AI draft."""
    return any(ch.isdigit() for ch in t) and len(t.split()) >= 3


def _strip(t: str, words: tuple[str, ...], end: bool = False) -> str:
    """Drop one of `words` (whole words, longest first) from the start (or end) of t."""
    low = t.lower()
    for w in sorted(words, key=len, reverse=True):
        if not end and (low == w or low.startswith(w + " ")):
            return t[len(w):].strip()
        if end and (low == w or low.endswith(" " + w)):
            return t[:len(t) - len(w)].strip()
    return t


def _page(t: str) -> str | None:
    s = t
    for _ in range(3):  # "please open my bills page"
        s = _strip(_strip(s, _FILL), _OPEN)
        s = _strip(_strip(s, _FILL, end=True), _OPEN, end=True)
    return _PAGE_OF.get(s.lower())


def _search(t: str) -> Intent | None:
    q = _strip(t, _SEARCH_BEFORE)
    if q == t:
        q = _strip(t, _SEARCH_AFTER, end=True)
        if q == t:
            return None
    target = ""
    for words, kind in ((_ITEM_WORDS, "item"), (_CUSTOMER_WORDS, "customer")):
        q2 = _strip(_strip(q, words), words, end=True)
        if q2 != q:
            q, target = q2, kind
            break
    q = _strip(_strip(q, _FILL), _FILL, end=True)
    return Intent("search", query=q[:60], target=target) if q else None


def _where(t: str) -> Intent | None:
    q = _strip(t, _WHERE_BEFORE)
    if q == t:
        q = _strip(t, _WHERE_AFTER, end=True)
        if q == t:
            return None
    q = _strip(_strip(q, _OF, end=True), _FILL)
    q = _strip(_strip(q, _ITEM_WORDS, end=True), _FILL, end=True)
    return Intent("where", query=q[:60]) if q else None


# "Ramesh ka hisab" / "रमेश का खाता" / "ரமேஷ் கணக்கு" / "రమేష్ లెక్క" -> that customer's page
_STATEMENT = re.compile(
    r"(.+?)\s+(?:(?:ka|ki|ke|का|की|के)\s+)?(?:hisab|hisaab|khata|balance|account|statement|हिसाब|खाता|बैलेंस|"
    r"கணக்கு|பாக்கி|லெக்கா|లెక్క|ఖాతా|బాకీ)", re.IGNORECASE)


def understand(text: str, now: datetime) -> Intent:
    t = _clean(text)
    if not t:
        return Intent("empty")
    if path := _page(t):
        return Intent("page", path=path)
    if found := _where(t):
        return found
    if found := _search(t):
        return found
    if (m := _STATEMENT.fullmatch(t)) and not any(ch.isdigit() for ch in t):
        return Intent("command", cmd=C.Statement(m.group(1).strip()))
    return Intent("command", cmd=C.parse(t, now))
