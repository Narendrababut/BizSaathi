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
