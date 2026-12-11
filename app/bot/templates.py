"""Message templates submitted to Meta for approval (see TEMPLATES.md). Fixed, checked text only: these carry
money amounts, so they are never generated or translated by AI at send time.
Hindi/Tamil/Telugu bodies are DRAFTS - native-speaker review before submitting to Meta."""

import re
from dataclasses import dataclass, field

LANG_CODES = {"en": "en", "hi": "hi", "ta": "ta", "te": "te"}


@dataclass(frozen=True)
class Template:
    category: str  # UTILITY | MARKETING | AUTHENTICATION
    bodies: dict[str, str]  # language -> body with {{1}}..{{n}}
    buttons: dict[str, list[str]] = field(default_factory=dict)  # language -> button texts, for TEMPLATES.md
    header: str | None = None

    @property
    def params(self) -> int:
        return len(set(re.findall(r"\{\{(\d+)\}\}", self.bodies["en"])))

    def lang(self, lang: str) -> str:
        """The language actually used: the requested one if this template has it, else English."""
        return lang if lang in self.bodies else "en"

    def render(self, params: list[str], lang: str = "en") -> str:
        return re.sub(r"\{\{(\d+)\}\}", lambda m: params[int(m.group(1)) - 1], self.bodies[self.lang(lang)])


def lang_code(lang: str) -> str:
    return LANG_CODES.get(lang, "en")


TEMPLATES: dict[str, Template] = {
    "payment_reminder": Template(
        "UTILITY",
        {
            "en": "Namaste {{1}}, this is a reminder from {{2}}. Your pending balance is {{3}}. "
                  "Tap Pay now to pay by UPI. Reply STOP to stop these reminders.",
            "hi": "नमस्ते {{1}}, यह {{2}} की ओर से याद दिलाना है। आपका बकाया {{3}} है। "
                  "UPI से भुगतान के लिए Pay now दबाएँ। ये रिमाइंडर बंद करने के लिए STOP भेजें।",
            "ta": "வணக்கம் {{1}}, இது {{2}} அனுப்பும் நினைவூட்டல். உங்கள் நிலுவைத் தொகை {{3}}. "
                  "UPI மூலம் செலுத்த Pay now அழுத்தவும். இந்த நினைவூட்டல்களை நிறுத்த STOP அனுப்பவும்.",
            "te": "నమస్తే {{1}}, ఇది {{2}} నుండి రిమైండర్. మీ బాకీ {{3}}. "
                  "UPI ద్వారా చెల్లించడానికి Pay now నొక్కండి. ఈ రిమైండర్లు ఆపడానికి STOP పంపండి.",
        },
        buttons={
            "en": ["URL 'Pay now' -> https://<domain>/pay/{{1}}", "Quick reply 'I have paid'",
                   "Quick reply 'Will pay later'"],
            "hi": ["URL 'Pay now' -> https://<domain>/pay/{{1}}", "Quick reply 'मैंने भुगतान कर दिया'",
                   "Quick reply 'बाद में दूँगा'"],
            "ta": ["URL 'Pay now' -> https://<domain>/pay/{{1}}", "Quick reply 'செலுத்திவிட்டேன்'",
                   "Quick reply 'பிறகு செலுத்துவேன்'"],
            "te": ["URL 'Pay now' -> https://<domain>/pay/{{1}}", "Quick reply 'చెల్లించాను'",
                   "Quick reply 'తర్వాత చెల్లిస్తాను'"],
        },
    ),
    "bill_document": Template(
        "UTILITY",
        {
            "en": "Namaste {{1}}, here is your bill no. {{2}} from {{3}} for {{4}}. Reply STOP to stop bills on WhatsApp.",
            "hi": "नमस्ते {{1}}, {{3}} का आपका बिल नं. {{2}}, रकम {{4}}। WhatsApp पर बिल बंद करने के लिए STOP भेजें।",
            "ta": "வணக்கம் {{1}}, {{3}} வழங்கும் உங்கள் பில் எண் {{2}}, தொகை {{4}}. "
                  "WhatsApp-இல் பில்களை நிறுத்த STOP அனுப்பவும்.",
            "te": "నమస్తే {{1}}, {{3}} నుండి మీ బిల్ నం. {{2}}, మొత్తం {{4}}. WhatsAppలో బిల్లులు ఆపడానికి STOP పంపండి.",
        },
        header="DOCUMENT",
    ),
    "owner_alert": Template(
        "UTILITY",
        {
            "en": "BizSaathi update for your business: {{1}}. Reply here to see more.",
            "hi": "आपके बिज़नेस के लिए BizSaathi अपडेट: {{1}}। ज़्यादा जानने के लिए यहाँ जवाब दें।",
            "ta": "உங்கள் வணிகத்துக்கான BizSaathi தகவல்: {{1}}. மேலும் அறிய இங்கே பதில் அனுப்பவும்.",
            "te": "మీ వ్యాపారం కోసం BizSaathi అప్‌డేట్: {{1}}. మరింత తెలుసుకోవడానికి ఇక్కడ రిప్లై ఇవ్వండి.",
        },
    ),
    "price_list": Template(
        "MARKETING",
        {
            "en": "Today's price list from {{1}}: {{2}}. Reply STOP to stop these messages.",
            "hi": "आज की रेट लिस्ट, {{1}} की ओर से: {{2}}। ये मैसेज बंद करने के लिए STOP भेजें।",
            "ta": "இன்றைய விலைப் பட்டியல், {{1}} வழங்குவது: {{2}}. இந்தச் செய்திகளை நிறுத்த STOP அனுப்பவும்.",
            "te": "ఈరోజు ధరల లిస్ట్, {{1}} నుండి: {{2}}. ఈ మెసేజ్‌లు ఆపడానికి STOP పంపండి.",
        },
    ),
    # Login code for the web app. Meta shows its own fixed text for AUTHENTICATION templates (code + "do not
    # share" + copy-code button); this body is what we submit and log.
    "login_code": Template(
        "AUTHENTICATION",
        {
            "en": "Your BizSaathi login code is {{1}}. Do not share this code with anyone.",
            "hi": "आपका BizSaathi लॉगिन कोड {{1}} है। यह कोड किसी को न बताएँ।",
            "ta": "உங்கள் BizSaathi உள்நுழைவுக் குறியீடு {{1}}. இதை யாருடனும் பகிர வேண்டாம்.",
            "te": "మీ BizSaathi లాగిన్ కోడ్ {{1}}. ఈ కోడ్‌ను ఎవరితోనూ పంచుకోవద్దు.",
        },
        buttons={lang: ["Copy code (OTP button)"] for lang in ("en", "hi", "ta", "te")},
    ),
    # Offer from a shop to customers who agreed to get offers. Image header = the poster.
    "promo_offer": Template(
        "MARKETING",
        {
            "en": "Hello! {{1}} has a new offer for you: {{2}} To ask about it, reply OFFER {{3}}. "
                  "Reply STOP to stop offers.",
            "hi": "नमस्ते! {{1}} की ओर से आपके लिए नया ऑफ़र: {{2}} पूछने के लिए OFFER {{3}} भेजें। "
                  "ऑफ़र बंद करने के लिए STOP भेजें।",
            "ta": "வணக்கம்! {{1}} உங்களுக்கான புதிய சலுகை: {{2}} விசாரிக்க OFFER {{3}} அனுப்பவும். "
                  "சலுகைகளை நிறுத்த STOP அனுப்பவும்.",
            "te": "నమస్తే! {{1}} నుండి మీ కోసం కొత్త ఆఫర్: {{2}} అడగడానికి OFFER {{3}} పంపండి. "
                  "ఆఫర్లు ఆపడానికి STOP పంపండి.",
        },
        header="IMAGE (the offer poster)",
    ),
    # Second automatic reminder (auto_remind), sent 7 days after the gentle one if nothing was paid.
    "payment_reminder_firm": Template(
        "UTILITY",
        {
            "en": "Namaste {{1}}, your balance of {{3}} with {{2}} is still pending. Please pay today using Pay now, "
                  "or reply to tell us when you will pay. Reply STOP to stop these reminders.",
            "hi": "नमस्ते {{1}}, {{2}} का आपका बकाया {{3}} अभी बाकी है। कृपया आज Pay now से भुगतान करें, "
                  "या जवाब देकर बताएँ कि कब देंगे। ये रिमाइंडर बंद करने के लिए STOP भेजें।",
            "ta": "வணக்கம் {{1}}, {{2}}-இல் உங்கள் நிலுவைத் தொகை {{3}} இன்னும் செலுத்தப்படவில்லை. இன்றே Pay now மூலம் "
                  "செலுத்தவும், அல்லது எப்போது செலுத்துவீர்கள் என்று பதில் அனுப்பவும். நிறுத்த STOP அனுப்பவும்.",
            "te": "నమస్తే {{1}}, {{2}}లో మీ బాకీ {{3}} ఇంకా పెండింగ్‌లో ఉంది. దయచేసి ఈరోజే Pay now ద్వారా చెల్లించండి, "
                  "లేదా ఎప్పుడు చెల్లిస్తారో రిప్లై ఇవ్వండి. ఈ రిమైండర్లు ఆపడానికి STOP పంపండి.",
        },
        buttons={
            "en": ["URL 'Pay now' -> https://<domain>/pay/{{1}}", "Quick reply 'I have paid'",
                   "Quick reply 'Will pay later'"],
            "hi": ["URL 'Pay now' -> https://<domain>/pay/{{1}}", "Quick reply 'मैंने भुगतान कर दिया'",
                   "Quick reply 'बाद में दूँगा'"],
            "ta": ["URL 'Pay now' -> https://<domain>/pay/{{1}}", "Quick reply 'செலுத்திவிட்டேன்'",
                   "Quick reply 'பிறகு செலுத்துவேன்'"],
            "te": ["URL 'Pay now' -> https://<domain>/pay/{{1}}", "Quick reply 'చెల్లించాను'",
                   "Quick reply 'తర్వాత చెల్లిస్తాను'"],
        },
    ),
    # Regular customer due for their usual purchase (owner taps Send in the web app).
    "reorder_nudge": Template(
        "MARKETING",
        {
            "en": "Namaste {{1}}! It is about time for your usual order from {{2}}. Reply here and we will keep it "
                  "ready for you. Reply STOP to stop these messages.",
            "hi": "नमस्ते {{1}}! {{2}} से आपके रेगुलर सामान का समय हो गया है। यहाँ जवाब दें, हम आपके लिए तैयार रखेंगे। "
                  "ये मैसेज बंद करने के लिए STOP भेजें।",
            "ta": "வணக்கம் {{1}}! {{2}}-இல் உங்கள் வழக்கமான ஆர்டருக்கான நேரம் வந்துவிட்டது. இங்கே பதில் அனுப்புங்கள், "
                  "உங்களுக்காகத் தயாராக வைப்போம். இந்தச் செய்திகளை நிறுத்த STOP அனுப்பவும்.",
            "te": "నమస్తే {{1}}! {{2}} నుండి మీ రెగ్యులర్ ఆర్డర్ సమయం వచ్చింది. ఇక్కడ రిప్లై ఇవ్వండి, మీ కోసం సిద్ధంగా "
                  "ఉంచుతాం. ఈ మెసేజ్‌లు ఆపడానికి STOP పంపండి.",
        },
    ),
    # After a payment, at most once in 30 days per customer, only if the owner switched it on and set a review link.
    "thanks_review": Template(
        "MARKETING",
        {
            "en": "Thank you {{1}} for your payment to {{2}}! If you like our service, please leave us a review: {{3}} "
                  "Reply STOP to stop these messages.",
            "hi": "धन्यवाद {{1}}, {{2}} को भुगतान करने के लिए! हमारी सेवा पसंद आई हो तो कृपया रिव्यू दें: {{3}} "
                  "ये मैसेज बंद करने के लिए STOP भेजें।",
            "ta": "நன்றி {{1}}, {{2}}-க்கு பணம் செலுத்தியதற்கு! எங்கள் சேவை பிடித்திருந்தால் ஒரு மதிப்பாய்வு "
                  "தாருங்கள்: {{3}} இந்தச் செய்திகளை நிறுத்த STOP அனுப்பவும்.",
            "te": "ధన్యవాదాలు {{1}}, {{2}}కి చెల్లించినందుకు! మా సేవ నచ్చితే దయచేసి రివ్యూ ఇవ్వండి: {{3}} "
                  "ఈ మెసేజ్‌లు ఆపడానికి STOP పంపండి.",
        },
    ),

}
