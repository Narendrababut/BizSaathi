"""Segment packs: which features each business type gets, and the help text that teaches them."""

from dataclasses import dataclass

from app.i18n import tr


@dataclass(frozen=True)
class Pack:
    key: str
    available: bool  # full pack launched? Others get the shared credit book + reminders meanwhile.

    def label(self, lang: str) -> str:
        return tr(f"seg_{self.key}", lang)


PACKS = {
    "retail": Pack("retail", True),
    "wholesale": Pack("wholesale", True),
    "real_estate": Pack("real_estate", False),
    "clinic": Pack("clinic", False),
}

# Draft translations: native-speaker review needed before launch. Command words stay in English letters.
HELP = {
    "en": (
        "*Credit book*\n"
        "• *Ramesh 500* — Ramesh took ₹500 on credit (add a note: _Ramesh 500 rice_)\n"
        "• *Ramesh paid 200* — Ramesh paid ₹200\n"
        "• *Ramesh* — Ramesh's account\n"
        "• *dues* — everyone who owes you\n"
        "• *overdue* — the 5 who have owed longest\n"
        "• *undo* — cancel your last entry\n"
        "\n*Customers*\n"
        "• *add Ramesh 9876543210* — save a number (only customers who agreed to get WhatsApp reminders). "
        "You can also share a contact card here.\n"
        "• *limit Ramesh 5000* — set a credit limit\n"
        "\n*Reminders and payments*\n"
        "• *upi yourname@okaxis* — your UPI ID for payment links\n"
        "• *remind Ramesh* — send a reminder with a UPI link now (or _remind Ramesh tomorrow 10am_)\n"
        "• *Ramesh will pay on 20 dec* — track a promise; I'll follow up that day\n"
        "• *remind me tomorrow 10am call supplier* — a reminder for you\n"
        "\n*Bills*\n"
        "• *bill Ramesh: rice 2x60, oil 180* — PDF bill, added to Ramesh's credit (end with *paid* if already paid)\n"
        "\n• *summary* — today's totals (also sent every evening at 8 pm)\n"
        "• *language hindi* / *tamil* / *telugu* / *english* — change my language\n"
        "\n🎤 You can also send voice notes, and ask me any question about BizSaathi."
    ),
    "hi": (
        "*उधार खाता*\n"
        "• *रमेश 500* — रमेश ने ₹500 उधार लिया (नोट जोड़ें: _रमेश 500 चावल_)\n"
        "• *रमेश जमा 200* — रमेश ने ₹200 जमा किए\n"
        "• *रमेश* — रमेश का हिसाब\n"
        "• *dues* या *बकाया* — सबका बकाया\n"
        "• *overdue* — सबसे पुराने 5 बकायेदार\n"
        "• *undo* — आख़िरी एंट्री रद्द करें\n"
        "\n*ग्राहक*\n"
        "• *add रमेश 9876543210* — नंबर सेव करें (सिर्फ़ उन ग्राहकों का जिन्होंने WhatsApp रिमाइंडर के लिए हाँ कहा है)। "
        "आप यहाँ कॉन्टैक्ट कार्ड भी शेयर कर सकते हैं।\n"
        "• *limit रमेश 5000* — उधार सीमा तय करें\n"
        "\n*रिमाइंडर और भुगतान*\n"
        "• *upi yourname@okaxis* — पेमेंट लिंक के लिए आपका UPI ID\n"
        "• *remind रमेश* — अभी UPI लिंक के साथ रिमाइंडर भेजें (या _remind रमेश kal 10am_)\n"
        "• *रमेश will pay on 20 dec* — वादा दर्ज करें; उस दिन मैं याद दिलाऊँगा\n"
        "• *remind me kal 10am supplier ko call* — आपके लिए रिमाइंडर\n"
        "\n*बिल*\n"
        "• *bill रमेश: chawal 2x60, tel 180* — PDF बिल, रमेश के उधार में जुड़ेगा (भुगतान हो गया हो तो आख़िर में *paid* लिखें)\n"
        "\n• *summary* — आज का हिसाब (हर शाम 8 बजे भी आता है)\n"
        "• *language english* / *tamil* / *telugu* — भाषा बदलें\n"
        "\n🎤 आप वॉइस नोट भी भेज सकते हैं, और BizSaathi के बारे में कुछ भी पूछ सकते हैं।"
    ),
    "ta": (
        "*கடன் கணக்கு*\n"
        "• *ரமேஷ் 500* — ரமேஷ் ₹500 கடன் வாங்கினார் (குறிப்பு சேர்க்க: _ரமேஷ் 500 அரிசி_)\n"
        "• *ரமேஷ் வரவு 200* — ரமேஷ் ₹200 செலுத்தினார்\n"
        "• *ரமேஷ்* — ரமேஷின் கணக்கு\n"
        "• *dues* அல்லது *நிலுவை* — அனைவரின் நிலுவை\n"
        "• *overdue* — மிகப் பழைய 5 நிலுவைகள்\n"
        "• *undo* — கடைசி பதிவை ரத்து செய்\n"
        "\n*வாடிக்கையாளர்கள்*\n"
        "• *add ரமேஷ் 9876543210* — எண்ணைச் சேமி (WhatsApp நினைவூட்டலுக்கு ஒப்புக்கொண்டவர்கள் மட்டும்). "
        "இங்கே தொடர்பு அட்டையையும் பகிரலாம்.\n"
        "• *limit ரமேஷ் 5000* — கடன் வரம்பு அமை\n"
        "\n*நினைவூட்டல்களும் கட்டணமும்*\n"
        "• *upi yourname@okaxis* — கட்டண இணைப்புக்கான உங்கள் UPI ID\n"
        "• *remind ரமேஷ்* — UPI இணைப்புடன் இப்போதே நினைவூட்டு (அல்லது _remind ரமேஷ் tomorrow 10am_)\n"
        "• *ரமேஷ் will pay on 20 dec* — வாக்குறுதியைப் பதிவு செய்; அன்று நினைவூட்டுவேன்\n"
        "• *remind me tomorrow 10am supplier call* — உங்களுக்கான நினைவூட்டல்\n"
        "\n*பில்*\n"
        "• *bill ரமேஷ்: arisi 2x60, ennai 180* — PDF பில், ரமேஷின் கடனில் சேரும் (செலுத்தியிருந்தால் இறுதியில் *paid*)\n"
        "\n• *summary* — இன்றைய கணக்கு (தினமும் இரவு 8 மணிக்கும் வரும்)\n"
        "• *language english* / *hindi* / *telugu* — மொழியை மாற்று\n"
        "\n🎤 குரல் பதிவுகளும் அனுப்பலாம், BizSaathi பற்றி எதையும் கேட்கலாம்."
    ),
    "te": (
        "*అప్పుల ఖాతా*\n"
        "• *రమేష్ 500* — రమేష్ ₹500 అప్పు తీసుకున్నారు (నోట్ జోడించడానికి: _రమేష్ 500 బియ్యం_)\n"
        "• *రమేష్ చెల్లించారు 200* — రమేష్ ₹200 చెల్లించారు\n"
        "• *రమేష్* — రమేష్ ఖాతా\n"
        "• *dues* లేదా *బాకీ* — అందరి బాకీలు\n"
        "• *overdue* — అత్యంత పాత 5 బాకీలు\n"
        "• *undo* — చివరి ఎంట్రీ రద్దు\n"
        "\n*కస్టమర్లు*\n"
        "• *add రమేష్ 9876543210* — నంబర్ సేవ్ (WhatsApp రిమైండర్లకు అంగీకరించిన వారివి మాత్రమే). "
        "ఇక్కడ కాంటాక్ట్ కార్డ్ కూడా షేర్ చేయవచ్చు.\n"
        "• *limit రమేష్ 5000* — అప్పు పరిమితి\n"
        "\n*రిమైండర్లు, చెల్లింపులు*\n"
        "• *upi yourname@okaxis* — చెల్లింపు లింక్‌ల కోసం మీ UPI ID\n"
        "• *remind రమేష్* — UPI లింక్‌తో ఇప్పుడే రిమైండర్ (లేదా _remind రమేష్ tomorrow 10am_)\n"
        "• *రమేష్ will pay on 20 dec* — వాగ్దానం నమోదు; ఆ రోజు గుర్తు చేస్తాను\n"
        "• *remind me tomorrow 10am supplier call* — మీ కోసం రిమైండర్\n"
        "\n*బిల్లులు*\n"
        "• *bill రమేష్: biyyam 2x60, nune 180* — PDF బిల్, రమేష్ అప్పులో చేరుతుంది (చెల్లించి ఉంటే చివర *paid*)\n"
        "\n• *summary* — ఈరోజు లెక్క (ప్రతి రాత్రి 8 గంటలకు కూడా వస్తుంది)\n"
        "• *language english* / *hindi* / *tamil* — భాష మార్చండి\n"
        "\n🎤 వాయిస్ నోట్లు కూడా పంపవచ్చు, BizSaathi గురించి ఏదైనా అడగవచ్చు."
    ),
}


def help_text(segment: str | None, lang: str) -> str:
    extra = tr("help_wholesale", lang) if segment == "wholesale" else ""
    return (HELP.get(lang) or HELP["en"]) + extra + tr("help_leads", lang)


TYPE_WORDS = {
    "retail": ("1", "retail", "shop", "store", "kirana", "dukan", "dukaan", "दुकान", "किराना", "கடை", "షాప్", "దుకాణం"),
    "wholesale": ("2", "wholesale", "wholesaler", "distributor", "trader", "होलसेल", "மொத்த", "హోల్‌సేల్"),
    "real_estate": ("3", "real estate", "realestate", "property", "broker", "agent", "प्रॉपर्टी", "ரியல்", "రియల్"),
    "clinic": ("4", "clinic", "hospital", "doctor", "nursing home", "क्लिनिक", "अस्पताल", "மருத்துவமனை",
               "கிளினிக்", "క్లినిక్", "ఆసుపత్రి"),  # not "medical": medical shops are retail
}


def match_type(text: str) -> str | None:
    t = text.lower().strip()
    if t.startswith("seg:") and t[4:] in PACKS:
        return t[4:]
    for key, words in TYPE_WORDS.items():
        if t in words or any(w in t for w in words if len(w) > 2):
            return key
    return None
