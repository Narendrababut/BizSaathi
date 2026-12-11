# WhatsApp message templates to submit to Meta

Generated from `app/bot/templates.py` by `python -m app.scripts.templates_md`; edit the code, not this file.
Submit each template once per language in WhatsApp Manager → Message templates, with the same name.
Variable order must match exactly. Replace `<domain>` with the production URL.

**Hindi, Tamil and Telugu texts are drafts: have a native speaker check them before submitting.**
If Meta rejects `owner_alert` (almost all variable), split it into specific templates and update
`Outbox.notify`.


## payment_reminder (Utility)
Sample values: `Ramesh`, `Sri Lakshmi Stores`, `₹1,250`

**English** (`en`)
> Namaste {{1}}, this is a reminder from {{2}}. Your pending balance is {{3}}. Tap Pay now to pay by UPI. Reply STOP to stop these reminders.

- Button: URL 'Pay now' -> https://<domain>/pay/{{1}}
- Button: Quick reply 'I have paid'
- Button: Quick reply 'Will pay later'

**हिंदी** (`hi`)
> नमस्ते {{1}}, यह {{2}} की ओर से याद दिलाना है। आपका बकाया {{3}} है। UPI से भुगतान के लिए Pay now दबाएँ। ये रिमाइंडर बंद करने के लिए STOP भेजें।

- Button: URL 'Pay now' -> https://<domain>/pay/{{1}}
- Button: Quick reply 'मैंने भुगतान कर दिया'
- Button: Quick reply 'बाद में दूँगा'

**தமிழ்** (`ta`)
> வணக்கம் {{1}}, இது {{2}} அனுப்பும் நினைவூட்டல். உங்கள் நிலுவைத் தொகை {{3}}. UPI மூலம் செலுத்த Pay now அழுத்தவும். இந்த நினைவூட்டல்களை நிறுத்த STOP அனுப்பவும்.

- Button: URL 'Pay now' -> https://<domain>/pay/{{1}}
- Button: Quick reply 'செலுத்திவிட்டேன்'
- Button: Quick reply 'பிறகு செலுத்துவேன்'

**తెలుగు** (`te`)
> నమస్తే {{1}}, ఇది {{2}} నుండి రిమైండర్. మీ బాకీ {{3}}. UPI ద్వారా చెల్లించడానికి Pay now నొక్కండి. ఈ రిమైండర్లు ఆపడానికి STOP పంపండి.

- Button: URL 'Pay now' -> https://<domain>/pay/{{1}}
- Button: Quick reply 'చెల్లించాను'
- Button: Quick reply 'తర్వాత చెల్లిస్తాను'


## bill_document (Utility)
Header: Document
Sample values: `Ramesh`, `12`, `Sri Lakshmi Stores`, `₹300`

**English** (`en`)
> Namaste {{1}}, here is your bill no. {{2}} from {{3}} for {{4}}. Reply STOP to stop bills on WhatsApp.

**हिंदी** (`hi`)
> नमस्ते {{1}}, {{3}} का आपका बिल नं. {{2}}, रकम {{4}}। WhatsApp पर बिल बंद करने के लिए STOP भेजें।

**தமிழ்** (`ta`)
> வணக்கம் {{1}}, {{3}} வழங்கும் உங்கள் பில் எண் {{2}}, தொகை {{4}}. WhatsApp-இல் பில்களை நிறுத்த STOP அனுப்பவும்.

**తెలుగు** (`te`)
> నమస్తే {{1}}, {{3}} నుండి మీ బిల్ నం. {{2}}, మొత్తం {{4}}. WhatsAppలో బిల్లులు ఆపడానికి STOP పంపండి.


## owner_alert (Utility)
Sample values: `Ramesh promised to pay ₹500 by 13 Dec.`

**English** (`en`)
> BizSaathi update for your business: {{1}}. Reply here to see more.

**हिंदी** (`hi`)
> आपके बिज़नेस के लिए BizSaathi अपडेट: {{1}}। ज़्यादा जानने के लिए यहाँ जवाब दें।

**தமிழ்** (`ta`)
> உங்கள் வணிகத்துக்கான BizSaathi தகவல்: {{1}}. மேலும் அறிய இங்கே பதில் அனுப்பவும்.

**తెలుగు** (`te`)
> మీ వ్యాపారం కోసం BizSaathi అప్‌డేట్: {{1}}. మరింత తెలుసుకోవడానికి ఇక్కడ రిప్లై ఇవ్వండి.


## price_list (Marketing)
Sample values: `Balaji Agencies`, `Rice 25kg ₹1,150 · Sugar 50kg ₹2,100`

**English** (`en`)
> Today's price list from {{1}}: {{2}}. Reply STOP to stop these messages.

**हिंदी** (`hi`)
> आज की रेट लिस्ट, {{1}} की ओर से: {{2}}। ये मैसेज बंद करने के लिए STOP भेजें।

**தமிழ்** (`ta`)
> இன்றைய விலைப் பட்டியல், {{1}} வழங்குவது: {{2}}. இந்தச் செய்திகளை நிறுத்த STOP அனுப்பவும்.

**తెలుగు** (`te`)
> ఈరోజు ధరల లిస్ట్, {{1}} నుండి: {{2}}. ఈ మెసేజ్‌లు ఆపడానికి STOP పంపండి.


## login_code (Authentication)
Sample values: `482913`

**English** (`en`)
> Your BizSaathi login code is {{1}}. Do not share this code with anyone.

- Button: Copy code (OTP button)

**हिंदी** (`hi`)
> आपका BizSaathi लॉगिन कोड {{1}} है। यह कोड किसी को न बताएँ।

- Button: Copy code (OTP button)

**தமிழ்** (`ta`)
> உங்கள் BizSaathi உள்நுழைவுக் குறியீடு {{1}}. இதை யாருடனும் பகிர வேண்டாம்.

- Button: Copy code (OTP button)

**తెలుగు** (`te`)
> మీ BizSaathi లాగిన్ కోడ్ {{1}}. ఈ కోడ్‌ను ఎవరితోనూ పంచుకోవద్దు.

- Button: Copy code (OTP button)


## promo_offer (Marketing)
Header: Image (The Offer Poster)
Sample values: `Sri Lakshmi Stores`, `Diwali sweets 10% off till Sunday.`, `123456`

**English** (`en`)
> Hello! {{1}} has a new offer for you: {{2}} To ask about it, reply OFFER {{3}}. Reply STOP to stop offers.

**हिंदी** (`hi`)
> नमस्ते! {{1}} की ओर से आपके लिए नया ऑफ़र: {{2}} पूछने के लिए OFFER {{3}} भेजें। ऑफ़र बंद करने के लिए STOP भेजें।

**தமிழ்** (`ta`)
> வணக்கம்! {{1}} உங்களுக்கான புதிய சலுகை: {{2}} விசாரிக்க OFFER {{3}} அனுப்பவும். சலுகைகளை நிறுத்த STOP அனுப்பவும்.

**తెలుగు** (`te`)
> నమస్తే! {{1}} నుండి మీ కోసం కొత్త ఆఫర్: {{2}} అడగడానికి OFFER {{3}} పంపండి. ఆఫర్లు ఆపడానికి STOP పంపండి.


## payment_reminder_firm (Utility)
Sample values: `Ramesh`, `Sri Lakshmi Stores`, `₹1,250`

**English** (`en`)
> Namaste {{1}}, your balance of {{3}} with {{2}} is still pending. Please pay today using Pay now, or reply to tell us when you will pay. Reply STOP to stop these reminders.

- Button: URL 'Pay now' -> https://<domain>/pay/{{1}}
- Button: Quick reply 'I have paid'
- Button: Quick reply 'Will pay later'

**हिंदी** (`hi`)
> नमस्ते {{1}}, {{2}} का आपका बकाया {{3}} अभी बाकी है। कृपया आज Pay now से भुगतान करें, या जवाब देकर बताएँ कि कब देंगे। ये रिमाइंडर बंद करने के लिए STOP भेजें।

- Button: URL 'Pay now' -> https://<domain>/pay/{{1}}
- Button: Quick reply 'मैंने भुगतान कर दिया'
- Button: Quick reply 'बाद में दूँगा'

**தமிழ்** (`ta`)
> வணக்கம் {{1}}, {{2}}-இல் உங்கள் நிலுவைத் தொகை {{3}} இன்னும் செலுத்தப்படவில்லை. இன்றே Pay now மூலம் செலுத்தவும், அல்லது எப்போது செலுத்துவீர்கள் என்று பதில் அனுப்பவும். நிறுத்த STOP அனுப்பவும்.

- Button: URL 'Pay now' -> https://<domain>/pay/{{1}}
- Button: Quick reply 'செலுத்திவிட்டேன்'
- Button: Quick reply 'பிறகு செலுத்துவேன்'

**తెలుగు** (`te`)
> నమస్తే {{1}}, {{2}}లో మీ బాకీ {{3}} ఇంకా పెండింగ్‌లో ఉంది. దయచేసి ఈరోజే Pay now ద్వారా చెల్లించండి, లేదా ఎప్పుడు చెల్లిస్తారో రిప్లై ఇవ్వండి. ఈ రిమైండర్లు ఆపడానికి STOP పంపండి.

- Button: URL 'Pay now' -> https://<domain>/pay/{{1}}
- Button: Quick reply 'చెల్లించాను'
- Button: Quick reply 'తర్వాత చెల్లిస్తాను'


## reorder_nudge (Marketing)
Sample values: `Ramesh`, `Sri Lakshmi Stores`

**English** (`en`)
> Namaste {{1}}! It is about time for your usual order from {{2}}. Reply here and we will keep it ready for you. Reply STOP to stop these messages.

**हिंदी** (`hi`)
> नमस्ते {{1}}! {{2}} से आपके रेगुलर सामान का समय हो गया है। यहाँ जवाब दें, हम आपके लिए तैयार रखेंगे। ये मैसेज बंद करने के लिए STOP भेजें।

**தமிழ்** (`ta`)
> வணக்கம் {{1}}! {{2}}-இல் உங்கள் வழக்கமான ஆர்டருக்கான நேரம் வந்துவிட்டது. இங்கே பதில் அனுப்புங்கள், உங்களுக்காகத் தயாராக வைப்போம். இந்தச் செய்திகளை நிறுத்த STOP அனுப்பவும்.

**తెలుగు** (`te`)
> నమస్తే {{1}}! {{2}} నుండి మీ రెగ్యులర్ ఆర్డర్ సమయం వచ్చింది. ఇక్కడ రిప్లై ఇవ్వండి, మీ కోసం సిద్ధంగా ఉంచుతాం. ఈ మెసేజ్‌లు ఆపడానికి STOP పంపండి.


## thanks_review (Marketing)
Sample values: `Ramesh`, `Sri Lakshmi Stores`, `https://g.page/r/sri-lakshmi/review`

**English** (`en`)
> Thank you {{1}} for your payment to {{2}}! If you like our service, please leave us a review: {{3}} Reply STOP to stop these messages.

**हिंदी** (`hi`)
> धन्यवाद {{1}}, {{2}} को भुगतान करने के लिए! हमारी सेवा पसंद आई हो तो कृपया रिव्यू दें: {{3}} ये मैसेज बंद करने के लिए STOP भेजें।

**தமிழ்** (`ta`)
> நன்றி {{1}}, {{2}}-க்கு பணம் செலுத்தியதற்கு! எங்கள் சேவை பிடித்திருந்தால் ஒரு மதிப்பாய்வு தாருங்கள்: {{3}} இந்தச் செய்திகளை நிறுத்த STOP அனுப்பவும்.

**తెలుగు** (`te`)
> ధన్యవాదాలు {{1}}, {{2}}కి చెల్లించినందుకు! మా సేవ నచ్చితే దయచేసి రివ్యూ ఇవ్వండి: {{3}} ఈ మెసేజ్‌లు ఆపడానికి STOP పంపండి.
