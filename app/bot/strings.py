"""Every fixed message the bot sends, in English, Hindi, Tamil and Telugu.

DRAFT translations written with Claude Code: they MUST be checked by a native speaker before launch
(see CLAUDE.md). Keep the {placeholders} and *bold* markers identical in every language. Command words
inside examples (help, dues, undo, remind, add, upi, bill) stay in English letters: the parser knows them.
"""

S: dict[str, dict[str, str]] = {
    # ---------------- generic ----------------
    "error": {
        "en": "Sorry, something went wrong on our side. Please try again in a minute.",
        "hi": "माफ़ कीजिए, हमारी तरफ़ से कुछ गड़बड़ हुई। कृपया एक मिनट बाद फिर कोशिश करें।",
        "ta": "மன்னிக்கவும், எங்கள் பக்கம் ஏதோ பிழை ஏற்பட்டது. ஒரு நிமிடம் கழித்து மீண்டும் முயற்சிக்கவும்.",
        "te": "క్షమించండి, మా వైపు ఏదో సమస్య వచ్చింది. ఒక నిమిషం తర్వాత మళ్ళీ ప్రయత్నించండి.",
    },
    "didnt_get": {
        "en": "Sorry, I didn't get that. Send *help* to see what I can do.",
        "hi": "माफ़ कीजिए, मैं समझ नहीं पाया। मैं क्या-क्या कर सकता हूँ, देखने के लिए *help* भेजें।",
        "ta": "மன்னிக்கவும், எனக்குப் புரியவில்லை. நான் என்ன செய்ய முடியும் என்று பார்க்க *help* அனுப்பவும்.",
        "te": "క్షమించండి, నాకు అర్థం కాలేదు. నేను ఏమి చేయగలనో చూడటానికి *help* పంపండి.",
    },
    "yes": {"en": "Yes", "hi": "हाँ", "ta": "ஆம்", "te": "అవును"},
    "no": {"en": "No", "hi": "नहीं", "ta": "இல்லை", "te": "కాదు"},

    # ---------------- customers ----------------
    "which_customer": {
        "en": "Which customer do you mean by *{name}*?",
        "hi": "*{name}* से आपका मतलब कौन-सा ग्राहक है?",
        "ta": "*{name}* என்றால் எந்த வாடிக்கையாளர்?",
        "te": "*{name}* అంటే ఏ కస్టమర్?",
    },
    "new_button": {"en": "New: {name}", "hi": "नया: {name}", "ta": "புதியவர்: {name}", "te": "కొత్త: {name}"},
    "no_such_customer": {
        "en": "I don't have a customer called *{name}*. Send *dues* to see your customers.",
        "hi": "*{name}* नाम का कोई ग्राहक नहीं मिला। अपने ग्राहक देखने के लिए *dues* भेजें।",
        "ta": "*{name}* என்ற வாடிக்கையாளர் இல்லை. உங்கள் வாடிக்கையாளர்களைப் பார்க்க *dues* அனுப்பவும்.",
        "te": "*{name}* అనే కస్టమర్ లేరు. మీ కస్టమర్లను చూడటానికి *dues* పంపండి.",
    },
    "new_contact_hint": {
        "en": "\n\n_New customer {name} added. To send them reminders: *add {first} 98XXXXXXXX*_",
        "hi": "\n\n_नया ग्राहक {name} जोड़ा गया। उन्हें रिमाइंडर भेजने के लिए: *add {first} 98XXXXXXXX*_",
        "ta": "\n\n_புதிய வாடிக்கையாளர் {name} சேர்க்கப்பட்டார். நினைவூட்டல் அனுப்ப: *add {first} 98XXXXXXXX*_",
        "te": "\n\n_కొత్త కస్టమర్ {name} చేర్చబడ్డారు. రిమైండర్ పంపడానికి: *add {first} 98XXXXXXXX*_",
    },
    "bad_phone": {
        "en": "*{phone}* doesn't look like an Indian mobile number. Please check and send again.",
        "hi": "*{phone}* भारतीय मोबाइल नंबर नहीं लगता। कृपया जाँच कर फिर भेजें।",
        "ta": "*{phone}* இந்திய மொபைல் எண் போல் இல்லை. சரிபார்த்து மீண்டும் அனுப்பவும்.",
        "te": "*{phone}* భారతీయ మొబైల్ నంబర్ లాగా లేదు. దయచేసి సరిచూసి మళ్ళీ పంపండి.",
    },
    "phone_taken": {
        "en": "That number is already saved for *{name}*.",
        "hi": "यह नंबर पहले से *{name}* के नाम पर सेव है।",
        "ta": "இந்த எண் ஏற்கனவே *{name}* பெயரில் சேமிக்கப்பட்டுள்ளது.",
        "te": "ఈ నంబర్ ఇప్పటికే *{name}* పేరుతో సేవ్ చేయబడింది.",
    },
    "contact_saved": {
        "en": "📇 Saved *{name}* — +{wa_id}.\nYou can now send reminders and bills: *remind {first}*",
        "hi": "📇 *{name}* सेव हो गया — +{wa_id}।\nअब आप रिमाइंडर और बिल भेज सकते हैं: *remind {first}*",
        "ta": "📇 *{name}* சேமிக்கப்பட்டது — +{wa_id}.\nஇப்போது நினைவூட்டல்களும் பில்களும் அனுப்பலாம்: *remind {first}*",
        "te": "📇 *{name}* సేవ్ అయింది — +{wa_id}.\nఇప్పుడు రిమైండర్లు, బిల్లులు పంపవచ్చు: *remind {first}*",
    },
    "contact_updated": {
        "en": "📇 Updated *{name}* — +{wa_id}.\nYou can now send reminders and bills: *remind {first}*",
        "hi": "📇 *{name}* का नंबर अपडेट हुआ — +{wa_id}।\nअब आप रिमाइंडर और बिल भेज सकते हैं: *remind {first}*",
        "ta": "📇 *{name}* புதுப்பிக்கப்பட்டது — +{wa_id}.\nஇப்போது நினைவூட்டல்களும் பில்களும் அனுப்பலாம்: *remind {first}*",
        "te": "📇 *{name}* అప్‌డేట్ అయింది — +{wa_id}.\nఇప్పుడు రిమైండర్లు, బిల్లులు పంపవచ్చు: *remind {first}*",
    },
    "cards_saved": {"en": "📇 Saved: {names}.", "hi": "📇 सेव किए: {names}।", "ta": "📇 சேமிக்கப்பட்டது: {names}.",
                    "te": "📇 సేవ్ చేయబడింది: {names}."},
    "cards_none": {"en": "No new contacts saved.", "hi": "कोई नया संपर्क सेव नहीं हुआ।",
                   "ta": "புதிய தொடர்புகள் எதுவும் சேமிக்கப்படவில்லை.", "te": "కొత్త కాంటాక్ట్‌లు ఏవీ సేవ్ కాలేదు."},
    "cards_skipped": {
        "en": "\nSkipped (already saved or not a valid Indian mobile): {names}.",
        "hi": "\nछोड़ दिए (पहले से सेव या सही भारतीय मोबाइल नहीं): {names}।",
        "ta": "\nவிடப்பட்டவை (ஏற்கனவே சேமித்தவை அல்லது சரியான இந்திய மொபைல் இல்லை): {names}.",
        "te": "\nవదిలేసినవి (ఇప్పటికే సేవ్ అయినవి లేదా సరైన భారతీయ మొబైల్ కాదు): {names}.",
    },

    # ---------------- credit book ----------------
    "bad_date": {
        "en": "I couldn't understand the date. Try: *tomorrow 10am*, *20 dec*, *in 3 days*, *monday*.",
        "hi": "तारीख समझ नहीं आई। ऐसे लिखें: *kal 10am*, *20 dec*, *in 3 days*, *monday*।",
        "ta": "தேதி புரியவில்லை. இப்படி எழுதவும்: *tomorrow 10am*, *20 dec*, *in 3 days*, *monday*.",
        "te": "తేదీ అర్థం కాలేదు. ఇలా రాయండి: *tomorrow 10am*, *20 dec*, *in 3 days*, *monday*.",
    },
    "bad_amount": {
        "en": "I couldn't read that amount. Try: *Ramesh 500* or *Ramesh paid 1,250*.",
        "hi": "रकम समझ नहीं आई। ऐसे लिखें: *रमेश 500* या *रमेश जमा 1,250*।",
        "ta": "தொகை புரியவில்லை. இப்படி எழுதவும்: *ரமேஷ் 500* அல்லது *ரமேஷ் வரவு 1,250*.",
        "te": "మొత్తం అర్థం కాలేదు. ఇలా రాయండి: *రమేష్ 500* లేదా *రమేష్ చెల్లించారు 1,250*.",
    },
    "bad_item": {
        "en": "I couldn't read the item *{item}*. Write items like: *rice 2x60, oil 180*.",
        "hi": "आइटम *{item}* समझ नहीं आया। ऐसे लिखें: *chawal 2x60, tel 180*।",
        "ta": "*{item}* பொருள் புரியவில்லை. இப்படி எழுதவும்: *arisi 2x60, ennai 180*.",
        "te": "*{item}* వస్తువు అర్థం కాలేదు. ఇలా రాయండి: *biyyam 2x60, nune 180*.",
    },
    "credit_done": {
        "en": "✅ *{name}*: {amount} on credit{note}.",
        "hi": "✅ *{name}*: {amount} उधार{note}।",
        "ta": "✅ *{name}*: {amount} கடன்{note}.",
        "te": "✅ *{name}*: {amount} అప్పు{note}.",
    },
    "payment_done": {
        "en": "✅ *{name}* paid {amount}{note}.",
        "hi": "✅ *{name}* ने {amount} जमा किए{note}।",
        "ta": "✅ *{name}* {amount} செலுத்தினார்{note}.",
        "te": "✅ *{name}* {amount} చెల్లించారు{note}.",
    },
    "over_limit": {
        "en": "\n⚠️ Over the credit limit of {limit}.",
        "hi": "\n⚠️ उधार सीमा {limit} से ज़्यादा हो गया।",
        "ta": "\n⚠️ கடன் வரம்பு {limit} தாண்டிவிட்டது.",
        "te": "\n⚠️ అప్పు పరిమితి {limit} దాటింది.",
    },
    "bal_due": {"en": "Balance due: *{amount}*", "hi": "बकाया: *{amount}*", "ta": "நிலுவை: *{amount}*",
                "te": "బాకీ: *{amount}*"},
    "bal_advance": {"en": "Advance with you: *{amount}*", "hi": "आपके पास एडवांस: *{amount}*",
                    "ta": "உங்களிடம் முன்பணம்: *{amount}*", "te": "మీ దగ్గర అడ్వాన్స్: *{amount}*"},
    "bal_settled": {"en": "All settled ✔️", "hi": "पूरा हिसाब साफ़ ✔️", "ta": "முழுவதும் தீர்ந்தது ✔️",
                    "te": "మొత్తం సెటిల్ అయింది ✔️"},
    "stmt_limit": {"en": "Credit limit: {amount}", "hi": "उधार सीमा: {amount}", "ta": "கடன் வரம்பு: {amount}",
                   "te": "అప్పు పరిమితి: {amount}"},
    "stmt_last": {"en": "\nLast entries:", "hi": "\nपिछली एंट्री:", "ta": "\nகடைசி பதிவுகள்:", "te": "\nచివరి ఎంట్రీలు:"},
    "word_credit": {"en": "credit", "hi": "उधार", "ta": "கடன்", "te": "అప్పు"},
    "word_paid": {"en": "paid", "hi": "जमा", "ta": "வரவு", "te": "చెల్లింపు"},
    "stmt_oldest": {
        "en": "\nOldest unpaid since {date}", "hi": "\nसबसे पुराना बकाया {date} से",
        "ta": "\n{date} முதல் செலுத்தப்படாதது", "te": "\n{date} నుండి చెల్లించనిది",
    },
    "stmt_bucket": {"en": "\n• {bucket} days: {amount}", "hi": "\n• {bucket} दिन: {amount}",
                    "ta": "\n• {bucket} நாட்கள்: {amount}", "te": "\n• {bucket} రోజులు: {amount}"},
    "btn_send_reminder": {"en": "Send reminder", "hi": "रिमाइंडर भेजें", "ta": "நினைவூட்டு", "te": "రిమైండర్ పంపు"},
    "dues_none": {
        "en": "Nobody owes you anything right now. 🎉", "hi": "अभी किसी पर कोई बकाया नहीं है। 🎉",
        "ta": "இப்போது யாரும் உங்களுக்கு நிலுவை வைக்கவில்லை. 🎉", "te": "ప్రస్తుతం ఎవరూ మీకు బాకీ లేరు. 🎉",
    },
    "dues_header": {
        "en": "*Dues: {total}* from {count} customers\n",
        "hi": "*कुल बकाया: {total}* — {count} ग्राहक\n",
        "ta": "*மொத்த நிலுவை: {total}* — {count} வாடிக்கையாளர்கள்\n",
        "te": "*మొత్తం బాకీ: {total}* — {count} కస్టమర్లు\n",
    },
    "dues_more": {"en": "…and {n} more", "hi": "…और {n} ग्राहक", "ta": "…மேலும் {n} பேர்", "te": "…ఇంకా {n} మంది"},
    "dues_footer": {
        "en": "\nSend a name to see their account, or *remind <name>*.",
        "hi": "\nकिसी का हिसाब देखने के लिए उसका नाम भेजें, या *remind <नाम>*।",
        "ta": "\nகணக்கைப் பார்க்க பெயரை அனுப்பவும், அல்லது *remind <பெயர்>*.",
        "te": "\nఖాతా చూడటానికి పేరు పంపండి, లేదా *remind <పేరు>*.",
    },
    "overdue_none": {
        "en": "Nobody has owed you for more than {days} days. 👍",
        "hi": "किसी का भी बकाया {days} दिन से ज़्यादा पुराना नहीं है। 👍",
        "ta": "யாருடைய நிலுவையும் {days} நாட்களுக்கு மேல் பழையது இல்லை. 👍",
        "te": "ఎవరి బాకీ {days} రోజుల కంటే పాతది కాదు. 👍",
    },
    "overdue_header": {
        "en": "*Oldest dues* (over {days} days): {total} from {count} customers\n",
        "hi": "*सबसे पुराना बकाया* ({days} दिन से ज़्यादा): {total} — {count} ग्राहक\n",
        "ta": "*மிகப் பழைய நிலுவை* ({days} நாட்களுக்கு மேல்): {total} — {count} வாடிக்கையாளர்கள்\n",
        "te": "*అత్యంత పాత బాకీలు* ({days} రోజులకు పైగా): {total} — {count} కస్టమర్లు\n",
    },
    "overdue_footer": {
        "en": "\nSend *remind <name>* to ask for the money.",
        "hi": "\nपैसे माँगने के लिए *remind <नाम>* भेजें।",
        "ta": "\nபணம் கேட்க *remind <பெயர்>* அனுப்பவும்.",
        "te": "\nడబ్బు అడగడానికి *remind <పేరు>* పంపండి.",
    },
    "summary": {
        "en": "📊 *{shop} — {date}*\nGiven on credit today: {given}\nCollected today: {collected}\n"
              "Total dues: {dues} from {count} customers",
        "hi": "📊 *{shop} — {date}*\nआज उधार दिया: {given}\nआज वसूली: {collected}\nकुल बकाया: {dues} — {count} ग्राहक",
        "ta": "📊 *{shop} — {date}*\nஇன்று கடன் கொடுத்தது: {given}\nஇன்று வசூல்: {collected}\n"
              "மொத்த நிலுவை: {dues} — {count} வாடிக்கையாளர்கள்",
        "te": "📊 *{shop} — {date}*\nఈరోజు అప్పు ఇచ్చింది: {given}\nఈరోజు వసూలు: {collected}\n"
              "మొత్తం బాకీ: {dues} — {count} కస్టమర్లు",
    },
    "promises_due": {"en": "\n\nPromises due today:", "hi": "\n\nआज के वादे:", "ta": "\n\nஇன்றைய வாக்குறுதிகள்:",
                     "te": "\n\nఈరోజు వాగ్దానాలు:"},
    "promise_kept": {"en": "• {name}: paid ✔️", "hi": "• {name}: जमा किया ✔️", "ta": "• {name}: செலுத்தினார் ✔️",
                     "te": "• {name}: చెల్లించారు ✔️"},
    "promise_broken": {"en": "• {name}: still owes {amount} ✗", "hi": "• {name}: अभी भी {amount} बकाया ✗",
                       "ta": "• {name}: இன்னும் {amount} நிலுவை ✗", "te": "• {name}: ఇంకా {amount} బాకీ ✗"},
    "upi_saved": {
        "en": "✅ UPI ID saved: *{vpa}*\nPayment reminders will now include a *Pay now* button that opens the "
              "customer's UPI app. Money goes straight to you.",
        "hi": "✅ UPI ID सेव हुआ: *{vpa}*\nअब रिमाइंडर में *Pay now* बटन होगा जो ग्राहक का UPI ऐप खोलेगा। "
              "पैसा सीधे आपके खाते में आएगा।",
        "ta": "✅ UPI ID சேமிக்கப்பட்டது: *{vpa}*\nஇனி நினைவூட்டல்களில் *Pay now* பொத்தான் இருக்கும்; அது "
              "வாடிக்கையாளரின் UPI ஆப்பைத் திறக்கும். பணம் நேரடியாக உங்களுக்கு வரும்.",
        "te": "✅ UPI ID సేవ్ అయింది: *{vpa}*\nఇకపై రిమైండర్లలో *Pay now* బటన్ ఉంటుంది, అది కస్టమర్ UPI "
              "యాప్‌ను తెరుస్తుంది. డబ్బు నేరుగా మీకే వస్తుంది.",
    },
    "limit_set": {"en": "✅ Credit limit for *{name}*: {amount}.", "hi": "✅ *{name}* की उधार सीमा: {amount}।",
                  "ta": "✅ *{name}* கடன் வரம்பு: {amount}.", "te": "✅ *{name}* అప్పు పరిమితి: {amount}."},
    "limit_over": {"en": "\n⚠️ Already over the limit (owes {amount}).",
                   "hi": "\n⚠️ पहले से सीमा से ज़्यादा ({amount} बकाया)।",
                   "ta": "\n⚠️ ஏற்கனவே வரம்பைத் தாண்டிவிட்டது ({amount} நிலுவை).",
                   "te": "\n⚠️ ఇప్పటికే పరిమితి దాటింది ({amount} బాకీ)."},

    # ---------------- reminders and promises ----------------
    "remind_scheduled": {
        "en": "⏰ I'll remind *{name}* on {when}.", "hi": "⏰ मैं *{name}* को {when} को रिमाइंडर भेजूँगा।",
        "ta": "⏰ *{name}*-க்கு {when} அன்று நினைவூட்டுவேன்.", "te": "⏰ *{name}*కు {when}న రిమైండర్ పంపుతాను.",
    },
    "remind_sent": {
        "en": "📤 Reminder sent to *{name}* for {amount} with a UPI pay link.",
        "hi": "📤 *{name}* को {amount} का रिमाइंडर UPI लिंक के साथ भेज दिया।",
        "ta": "📤 *{name}*-க்கு {amount} நினைவூட்டல் UPI இணைப்புடன் அனுப்பப்பட்டது.",
        "te": "📤 *{name}*కు {amount} రిమైండర్ UPI లింక్‌తో పంపబడింది.",
    },
    "remind_late": {
        "en": "🌙 It's late, so I'll send *{name}*'s reminder at 9 am.",
        "hi": "🌙 अभी देर हो गई है, *{name}* को रिमाइंडर सुबह 9 बजे भेजूँगा।",
        "ta": "🌙 இப்போது தாமதமாகிவிட்டது; *{name}*-க்கு காலை 9 மணிக்கு நினைவூட்டல் அனுப்புவேன்.",
        "te": "🌙 ఇప్పుడు ఆలస్యం అయింది; *{name}*కు ఉదయం 9 గంటలకు రిమైండర్ పంపుతాను.",
    },
    "no_number": {
        "en": "I don't have {name}'s WhatsApp number. Send: *add {name} 98XXXXXXXX*",
        "hi": "मेरे पास {name} का WhatsApp नंबर नहीं है। भेजें: *add {name} 98XXXXXXXX*",
        "ta": "{name}-இன் WhatsApp எண் என்னிடம் இல்லை. அனுப்பவும்: *add {name} 98XXXXXXXX*",
        "te": "{name} WhatsApp నంబర్ నా దగ్గర లేదు. పంపండి: *add {name} 98XXXXXXXX*",
    },
    "opted_out": {
        "en": "{name} asked not to get WhatsApp reminders, so I can't send one.",
        "hi": "{name} ने WhatsApp रिमाइंडर बंद करवाए हैं, इसलिए मैं नहीं भेज सकता।",
        "ta": "{name} WhatsApp நினைவூட்டல்களை நிறுத்தச் சொன்னார், எனவே அனுப்ப முடியாது.",
        "te": "{name} WhatsApp రిమైండర్లు వద్దన్నారు, కాబట్టి పంపలేను.",
    },
    "no_consent": {
        "en": "{name} hasn't agreed to WhatsApp reminders yet.",
        "hi": "{name} ने अभी WhatsApp रिमाइंडर के लिए सहमति नहीं दी है।",
        "ta": "{name} இன்னும் WhatsApp நினைவூட்டல்களுக்கு ஒப்புதல் தரவில்லை.",
        "te": "{name} ఇంకా WhatsApp రిమైండర్లకు అంగీకరించలేదు.",
    },
    "no_upi": {
        "en": "Add your UPI ID first so customers can pay you: *upi yourname@okaxis*",
        "hi": "पहले अपना UPI ID जोड़ें ताकि ग्राहक आपको पैसे भेज सकें: *upi yourname@okaxis*",
        "ta": "வாடிக்கையாளர்கள் பணம் செலுத்த முதலில் உங்கள் UPI ID-ஐச் சேர்க்கவும்: *upi yourname@okaxis*",
        "te": "కస్టమర్లు మీకు చెల్లించడానికి ముందుగా మీ UPI ID జోడించండి: *upi yourname@okaxis*",
    },
    "no_dues": {"en": "{name} has nothing pending.", "hi": "{name} पर कोई बकाया नहीं है।",
                "ta": "{name}-க்கு நிலுவை எதுவும் இல்லை.", "te": "{name}కు బాకీ ఏమీ లేదు."},
    "promise_nothing": {
        "en": "*{name}* has nothing pending, so there's no promise to track.",
        "hi": "*{name}* पर कोई बकाया नहीं है, इसलिए वादा दर्ज करने की ज़रूरत नहीं।",
        "ta": "*{name}*-க்கு நிலுவை இல்லை, எனவே வாக்குறுதி பதிவு தேவையில்லை.",
        "te": "*{name}*కు బాకీ లేదు, కాబట్టి వాగ్దానం నమోదు అవసరం లేదు.",
    },
    "promise_noted": {
        "en": "📝 Noted: *{name}* will pay {amount} by {date}.",
        "hi": "📝 दर्ज किया: *{name}* {date} तक {amount} देंगे।",
        "ta": "📝 பதிவு செய்யப்பட்டது: *{name}* {date}-க்குள் {amount} செலுத்துவார்.",
        "te": "📝 నమోదు చేశాను: *{name}* {date} లోపు {amount} చెల్లిస్తారు.",
    },
    "promise_will_remind": {
        "en": " I'll send them a reminder that morning.", "hi": " उस दिन सुबह मैं उन्हें रिमाइंडर भेजूँगा।",
        "ta": " அன்று காலை அவருக்கு நினைவூட்டல் அனுப்புவேன்.", "te": " ఆ రోజు ఉదయం వారికి రిమైండర్ పంపుతాను.",
    },
    "task_set": {
        "en": "⏰ OK, I'll remind you on {when}: _{text}_", "hi": "⏰ ठीक है, मैं आपको {when} को याद दिलाऊँगा: _{text}_",
        "ta": "⏰ சரி, {when} அன்று உங்களுக்கு நினைவூட்டுவேன்: _{text}_",
        "te": "⏰ సరే, {when}న మీకు గుర్తు చేస్తాను: _{text}_",
    },
    "task_due": {"en": "⏰ Reminder: {text}", "hi": "⏰ याद दिलाना: {text}", "ta": "⏰ நினைவூட்டல்: {text}",
                 "te": "⏰ గుర్తు: {text}"},

    # ---------------- bills ----------------
    "bill_caption": {
        "en": "🧾 Bill {number} · {name} · {amount}\n{status}", "hi": "🧾 बिल {number} · {name} · {amount}\n{status}",
        "ta": "🧾 பில் {number} · {name} · {amount}\n{status}", "te": "🧾 బిల్ {number} · {name} · {amount}\n{status}",
    },
    "bill_paid": {"en": "Paid", "hi": "भुगतान हो गया", "ta": "செலுத்தப்பட்டது", "te": "చెల్లించబడింది"},
    "bill_added": {"en": "Added to credit. {balance}", "hi": "उधार में जोड़ा गया। {balance}",
                   "ta": "கடனில் சேர்க்கப்பட்டது. {balance}", "te": "అప్పులో చేర్చబడింది. {balance}"},
    "bill_sent": {"en": "📤 Bill sent to {name} on WhatsApp.", "hi": "📤 बिल {name} को WhatsApp पर भेज दिया।",
                  "ta": "📤 பில் {name}-க்கு WhatsApp-இல் அனுப்பப்பட்டது.",
                  "te": "📤 బిల్ {name}కు WhatsAppలో పంపబడింది."},

    # ---------------- undo, buttons, payments ----------------
    "undo_none": {"en": "Nothing to undo from the last 24 hours.", "hi": "पिछले 24 घंटों में रद्द करने को कुछ नहीं है।",
                  "ta": "கடந்த 24 மணி நேரத்தில் ரத்து செய்ய எதுவும் இல்லை.",
                  "te": "గత 24 గంటల్లో రద్దు చేయడానికి ఏమీ లేదు."},
    "undo_done": {"en": "↩️ Cancelled: *{name}* {amount} {kind}.", "hi": "↩️ रद्द किया: *{name}* {amount} {kind}।",
                  "ta": "↩️ ரத்து செய்யப்பட்டது: *{name}* {amount} {kind}.",
                  "te": "↩️ రద్దు చేయబడింది: *{name}* {amount} {kind}."},
    "choice_expired": {"en": "That choice has expired. Please send the command again.",
                       "hi": "यह विकल्प अब मान्य नहीं है। कृपया दोबारा भेजें।",
                       "ta": "இந்தத் தேர்வு காலாவதியானது. மீண்டும் அனுப்பவும்.",
                       "te": "ఈ ఎంపిక గడువు ముగిసింది. దయచేసి మళ్ళీ పంపండి."},
    "customer_not_found": {"en": "That customer wasn't found.", "hi": "वह ग्राहक नहीं मिला।",
                           "ta": "அந்த வாடிக்கையாளர் கிடைக்கவில்லை.", "te": "ఆ కస్టమర్ కనబడలేదు."},
    "payment_handled": {"en": "This payment was already handled.", "hi": "यह भुगतान पहले ही दर्ज हो चुका है।",
                        "ta": "இந்தக் கட்டணம் ஏற்கனவே கையாளப்பட்டது.", "te": "ఈ చెల్లింపు ఇప్పటికే నమోదైంది."},
    "payment_denied": {
        "en": "OK, not recorded. *{name}* still owes {amount}.", "hi": "ठीक है, दर्ज नहीं किया। *{name}* पर अभी भी {amount} बकाया है।",
        "ta": "சரி, பதிவு செய்யவில்லை. *{name}* இன்னும் {amount} நிலுவை.",
        "te": "సరే, నమోదు చేయలేదు. *{name}* ఇంకా {amount} బాకీ.",
    },
    "payment_settled": {
        "en": "*{name}*'s account is already settled, so I didn't record it again.",
        "hi": "*{name}* का हिसाब पहले से साफ़ है, इसलिए दोबारा दर्ज नहीं किया।",
        "ta": "*{name}* கணக்கு ஏற்கனவே தீர்ந்துவிட்டது, மீண்டும் பதிவு செய்யவில்லை.",
        "te": "*{name}* ఖాతా ఇప్పటికే సెటిల్ అయింది, మళ్ళీ నమోదు చేయలేదు.",
    },
    "payment_recorded": {
        "en": "✅ Recorded: *{name}* paid {amount}.", "hi": "✅ दर्ज किया: *{name}* ने {amount} जमा किए।",
        "ta": "✅ பதிவு: *{name}* {amount} செலுத்தினார்.", "te": "✅ నమోదు: *{name}* {amount} చెల్లించారు.",
    },
    "owner_payment_claim": {
        "en": "💰 *{name}* says they paid {amount}. Please check your UPI app.",
        "hi": "💰 *{name}* का कहना है कि उन्होंने {amount} भेज दिए। कृपया अपना UPI ऐप देखें।",
        "ta": "💰 *{name}* {amount} செலுத்தியதாகச் சொல்கிறார். உங்கள் UPI ஆப்பைச் சரிபார்க்கவும்.",
        "te": "💰 *{name}* {amount} చెల్లించానని చెబుతున్నారు. మీ UPI యాప్ చూడండి.",
    },
    "owner_claim_q": {"en": "\n\nDid you receive it?", "hi": "\n\nक्या पैसा मिल गया?", "ta": "\n\nபணம் வந்ததா?",
                      "te": "\n\nడబ్బు అందిందా?"},
    "owner_claim_howto": {
        "en": " If you got it, send: {name} paid {rupees}", "hi": " अगर मिल गया हो तो भेजें: {name} paid {rupees}",
        "ta": " பணம் வந்திருந்தால் அனுப்பவும்: {name} paid {rupees}",
        "te": " డబ్బు అందితే పంపండి: {name} paid {rupees}",
    },
    "btn_received": {"en": "Yes, received", "hi": "हाँ, मिल गया", "ta": "ஆம், வந்தது", "te": "అవును, అందింది"},
    "btn_not_received": {"en": "Not received", "hi": "नहीं मिला", "ta": "வரவில்லை", "te": "అందలేదు"},
    "owner_promise_note": {
        "en": "📝 {name} promised to pay {amount} by {date}.", "hi": "📝 {name} ने {date} तक {amount} देने का वादा किया।",
        "ta": "📝 {name} {date}-க்குள் {amount} செலுத்துவதாக வாக்களித்தார்.",
        "te": "📝 {name} {date} లోపు {amount} చెల్లిస్తానని మాట ఇచ్చారు.",
    },
    "delivery_failed": {
        "en": "⚠️ A message to *{name}* (+{wa_id}) could not be delivered. Their number may not be on WhatsApp — "
              "please check it.",
        "hi": "⚠️ *{name}* (+{wa_id}) को मैसेज नहीं पहुँच सका। शायद यह नंबर WhatsApp पर नहीं है — कृपया जाँचें।",
        "ta": "⚠️ *{name}* (+{wa_id})-க்கு செய்தி சேரவில்லை. அந்த எண் WhatsApp-இல் இல்லாமல் இருக்கலாம் — சரிபார்க்கவும்.",
        "te": "⚠️ *{name}* (+{wa_id})కు మెసేజ్ చేరలేదు. ఆ నంబర్ WhatsAppలో లేకపోవచ్చు — దయచేసి చూడండి.",
    },

    # ---------------- voice, AI confirmations, language ----------------
    "voice_heard": {"en": "🎤 I heard: _{text}_", "hi": "🎤 मैंने सुना: _{text}_", "ta": "🎤 நான் கேட்டது: _{text}_",
                    "te": "🎤 నేను విన్నది: _{text}_"},
    "voice_failed": {
        "en": "Sorry, I couldn't understand that voice note. Please speak clearly (under 30 seconds) or type it.",
        "hi": "माफ़ कीजिए, वॉइस नोट समझ नहीं आया। साफ़ बोलें (30 सेकंड से कम) या टाइप करें।",
        "ta": "மன்னிக்கவும், குரல் பதிவு புரியவில்லை. தெளிவாகப் பேசவும் (30 வினாடிக்குள்) அல்லது தட்டச்சு செய்யவும்.",
        "te": "క్షమించండి, వాయిస్ నోట్ అర్థం కాలేదు. స్పష్టంగా మాట్లాడండి (30 సెకన్ల లోపు) లేదా టైప్ చేయండి.",
    },
    "photo_soon": {
        "en": "Reading bill photos isn't switched on yet. For now, please type or send a voice note — for example *Ramesh 500*.",
        "hi": "बिल की फ़ोटो पढ़ना अभी चालू नहीं है। अभी टाइप करें या वॉइस नोट भेजें — जैसे *रमेश 500*।",
        "ta": "பில் புகைப்படம் படிப்பது இன்னும் இயக்கப்படவில்லை. இப்போது தட்டச்சு செய்யவும் அல்லது குரல் பதிவு அனுப்பவும் — எ.கா. *ரமேஷ் 500*.",
        "te": "బిల్ ఫోటోలు చదవడం ఇంకా ఆన్ కాలేదు. ఇప్పుడు టైప్ చేయండి లేదా వాయిస్ నోట్ పంపండి — ఉదా. *రమేష్ 500*.",
    },
    "desc_card": {
        "en": "Save customer *{name}*: {details}", "hi": "ग्राहक *{name}* सेव करें: {details}",
        "ta": "வாடிக்கையாளர் *{name}* சேமிக்கவா: {details}", "te": "కస్టమర్ *{name}* సేవ్ చేయాలా: {details}",
    },
    "card_saved": {
        "en": "✅ Saved *{name}*. Before sending them WhatsApp messages, ask them and tick consent on their customer page.",
        "hi": "✅ *{name}* सेव हो गया। उन्हें WhatsApp संदेश भेजने से पहले पूछें और ग्राहक पेज पर सहमति टिक करें।",
        "ta": "✅ *{name}* சேமிக்கப்பட்டது. WhatsApp செய்தி அனுப்பும் முன் அவர்களிடம் கேட்டு, வாடிக்கையாளர் பக்கத்தில் சம்மதத்தைக் குறிக்கவும்.",
        "te": "✅ *{name}* సేవ్ అయింది. వారికి WhatsApp సందేశాలు పంపే ముందు అడిగి, కస్టమర్ పేజీలో సమ్మతి టిక్ చేయండి.",
    },
    "card_updated": {
        "en": "✅ Updated *{name}*'s details.", "hi": "✅ *{name}* के विवरण अपडेट हो गए।",
        "ta": "✅ *{name}* விவரங்கள் புதுப்பிக்கப்பட்டன.", "te": "✅ *{name}* వివరాలు అప్‌డేట్ అయ్యాయి.",
    },
    "bill_photo_unreadable": {
        "en": "I couldn't read a bill in that photo. Please send it again with the whole bill flat, in good light, and not blurred.",
        "hi": "उस फ़ोटो में बिल पढ़ नहीं पाया। पूरा बिल सीधा, अच्छी रोशनी में और साफ़ रखकर फिर से भेजें।",
        "ta": "அந்தப் புகைப்படத்தில் பில்லைப் படிக்க முடியவில்லை. முழு பில்லையும் தட்டையாக, நல்ல வெளிச்சத்தில், மங்காமல் மீண்டும் அனுப்பவும்.",
        "te": "ఆ ఫోటోలో బిల్లు చదవలేకపోయాను. పూర్తి బిల్లును సమతలంగా, మంచి వెలుతురులో, మసకబారకుండా మళ్లీ పంపండి.",
    },
    "bill_photo_purchase_web": {
        "en": "This is a supplier's bill from {name}. To put it in your purchases and books, upload the same file in the BizSaathi app: {link}",
        "hi": "यह {name} का सप्लायर बिल है। इसे ख़रीद और खाते में डालने के लिए यही फ़ाइल BizSaathi ऐप में अपलोड करें: {link}",
        "ta": "இது {name} அனுப்பிய சப்ளையர் பில். கொள்முதல் மற்றும் கணக்கில் சேர்க்க, அதே கோப்பை BizSaathi ஆப்பில் பதிவேற்றவும்: {link}",
        "te": "ఇది {name} నుండి వచ్చిన సరఫరాదారు బిల్లు. కొనుగోళ్లు, లెక్కల్లో చేర్చడానికి అదే ఫైల్‌ను BizSaathi యాప్‌లో అప్‌లోడ్ చేయండి: {link}",
    },
    "bill_photo_sales_return": {
        "en": "This is a credit note to your customer. In the web app, open the bill under Sales → Past sales bills and use Return items. Nothing was saved.",
        "hi": "यह आपके ग्राहक के लिए क्रेडिट नोट है। वेब ऐप में सेल्स → पुराने बिल में वह बिल खोलें और 'सामान वापस' इस्तेमाल करें। कुछ सेव नहीं हुआ।",
        "ta": "இது உங்கள் வாடிக்கையாளருக்கான கிரெடிட் நோட். வெப் ஆப்பில் விற்பனை → பழைய பில்கள் இல் அந்த பில்லைத் திறந்து 'பொருள் திருப்பம்' பயன்படுத்தவும். எதுவும் சேமிக்கப்படவில்லை.",
        "te": "ఇది మీ కస్టమర్‌కు క్రెడిట్ నోట్. వెబ్ యాప్‌లో అమ్మకాలు → పాత బిల్లులు లో ఆ బిల్లు తెరిచి 'సరుకు వాపసు' వాడండి. ఏదీ సేవ్ కాలేదు.",
    },
    "bill_photo_no_name": {
        "en": "I read the bill but can't see the customer's name. Send the photo again and type the customer's name as the caption.",
        "hi": "बिल पढ़ लिया, पर ग्राहक का नाम नहीं दिखा। फ़ोटो फिर भेजें और कैप्शन में ग्राहक का नाम लिखें।",
        "ta": "பில்லைப் படித்தேன், ஆனால் வாடிக்கையாளர் பெயர் தெரியவில்லை. புகைப்படத்தை மீண்டும் அனுப்பி, தலைப்பில் வாடிக்கையாளர் பெயரை எழுதவும்.",
        "te": "బిల్లు చదివాను, కానీ కస్టమర్ పేరు కనిపించలేదు. ఫోటో మళ్లీ పంపి, క్యాప్షన్‌లో కస్టమర్ పేరు రాయండి.",
    },
    "bill_photo_total_diff": {
        "en": "⚠️ Total written on the photo: {written}. Total of the lines I read: {ours}. Check before you say Yes.",
        "hi": "⚠️ फ़ोटो पर लिखा कुल: {written}। मैंने जो लाइनें पढ़ीं उनका कुल: {ours}। हाँ कहने से पहले जाँचें।",
        "ta": "⚠️ புகைப்படத்தில் எழுதிய மொத்தம்: {written}. நான் படித்த வரிகளின் மொத்தம்: {ours}. ஆம் சொல்லும் முன் சரிபார்க்கவும்.",
        "te": "⚠️ ఫోటోపై రాసిన మొత్తం: {written}. నేను చదివిన లైన్ల మొత్తం: {ours}. అవును అనే ముందు చూడండి.",
    },
    "bill_photo_skipped": {
        "en": "⚠️ {n} line(s) couldn't be read and are not included.",
        "hi": "⚠️ {n} लाइन पढ़ी नहीं जा सकी और शामिल नहीं है।",
        "ta": "⚠️ {n} வரி(கள்) படிக்க முடியவில்லை, சேர்க்கப்படவில்லை.",
        "te": "⚠️ {n} లైన్(లు) చదవలేకపోయాను, చేర్చలేదు.",
    },
    "confirm_q": {"en": "Shall I do this?\n{what}", "hi": "क्या यह करूँ?\n{what}", "ta": "இதைச் செய்யட்டுமா?\n{what}",
                  "te": "ఇది చేయనా?\n{what}"},
    "confirm_cancelled": {"en": "OK, cancelled. Nothing was changed.", "hi": "ठीक है, रद्द किया। कुछ नहीं बदला।",
                          "ta": "சரி, ரத்து செய்யப்பட்டது. எதுவும் மாற்றப்படவில்லை.",
                          "te": "సరే, రద్దు చేశాను. ఏమీ మారలేదు."},
    "desc_credit": {"en": "• {name}: {amount} on credit{note}", "hi": "• {name}: {amount} उधार{note}",
                    "ta": "• {name}: {amount} கடன்{note}", "te": "• {name}: {amount} అప్పు{note}"},
    "desc_payment": {"en": "• {name} paid {amount}{note}", "hi": "• {name} ने {amount} जमा किए{note}",
                     "ta": "• {name} {amount} செலுத்தினார்{note}", "te": "• {name} {amount} చెల్లించారు{note}"},
    "desc_bill": {"en": "• Bill for {name}: {items} = {amount}{paid}", "hi": "• {name} का बिल: {items} = {amount}{paid}",
                  "ta": "• {name}-க்கான பில்: {items} = {amount}{paid}", "te": "• {name}కు బిల్: {items} = {amount}{paid}"},
    "desc_remind": {"en": "• Send {name} a payment reminder{when}", "hi": "• {name} को भुगतान रिमाइंडर भेजें{when}",
                    "ta": "• {name}-க்கு கட்டண நினைவூட்டல் அனுப்பு{when}", "te": "• {name}కు చెల్లింపు రిమైండర్ పంపు{when}"},
    "desc_promise": {"en": "• {name} will pay by {date}", "hi": "• {name} {date} तक देंगे",
                     "ta": "• {name} {date}-க்குள் செலுத்துவார்", "te": "• {name} {date} లోపు చెల్లిస్తారు"},
    "desc_limit": {"en": "• Credit limit for {name}: {amount}", "hi": "• {name} की उधार सीमा: {amount}",
                   "ta": "• {name} கடன் வரம்பு: {amount}", "te": "• {name} అప్పు పరిమితి: {amount}"},
    "desc_add": {"en": "• Save {name}: {phone}", "hi": "• {name} का नंबर सेव करें: {phone}",
                 "ta": "• {name} எண்ணைச் சேமி: {phone}", "te": "• {name} నంబర్ సేవ్ చేయి: {phone}"},
    "desc_upi": {"en": "• Set UPI ID: {vpa}", "hi": "• UPI ID: {vpa}", "ta": "• UPI ID: {vpa}", "te": "• UPI ID: {vpa}"},
    "desc_undo": {"en": "• Cancel your last entry", "hi": "• आख़िरी एंट्री रद्द करें", "ta": "• கடைசி பதிவை ரத்து செய்",
                  "te": "• చివరి ఎంట్రీ రద్దు చేయి"},
    "language_set": {"en": "✅ I'll reply in English from now on.", "hi": "✅ अब से मैं हिंदी में जवाब दूँगा।",
                     "ta": "✅ இனி தமிழில் பதில் சொல்வேன்.", "te": "✅ ఇకపై తెలుగులో సమాధానం ఇస్తాను."},
    "support_rate": {"en": "Did this help?", "hi": "क्या इससे मदद मिली?", "ta": "இது உதவியதா?", "te": "ఇది సహాయపడిందా?"},
    "btn_helpful": {"en": "👍 Yes", "hi": "👍 हाँ", "ta": "👍 ஆம்", "te": "👍 అవును"},
    "btn_not_helpful": {"en": "👎 No", "hi": "👎 नहीं", "ta": "👎 இல்லை", "te": "👎 లేదు"},
    "support_thanks": {"en": "Thanks for telling us! 🙏", "hi": "बताने के लिए धन्यवाद! 🙏", "ta": "தெரிவித்ததற்கு நன்றி! 🙏",
                       "te": "తెలియజేసినందుకు ధన్యవాదాలు! 🙏"},
    "support_sorry": {
        "en": "Sorry about that. I've passed this to our team and they'll get back to you.",
        "hi": "माफ़ कीजिए। मैंने यह हमारी टीम को भेज दिया है, वे आपसे संपर्क करेंगे।",
        "ta": "மன்னிக்கவும். இதை எங்கள் குழுவிடம் அனுப்பியுள்ளேன்; அவர்கள் உங்களைத் தொடர்புகொள்வார்கள்.",
        "te": "క్షమించండి. దీన్ని మా టీమ్‌కు పంపాను; వారు మిమ్మల్ని సంప్రదిస్తారు.",
    },
    "support_unavailable": {
        "en": "Sorry, I can't answer that right now. I've noted your question and our team will reply.",
        "hi": "माफ़ कीजिए, अभी इसका जवाब नहीं दे सकता। आपका सवाल दर्ज कर लिया है, हमारी टीम जवाब देगी।",
        "ta": "மன்னிக்கவும், இப்போது பதில் சொல்ல முடியவில்லை. உங்கள் கேள்வியைப் பதிவு செய்துள்ளேன்; எங்கள் குழு பதில் தரும்.",
        "te": "క్షమించండి, ఇప్పుడు దీనికి సమాధానం ఇవ్వలేను. మీ ప్రశ్న నమోదు చేశాను; మా టీమ్ సమాధానం ఇస్తుంది.",
    },

    # ---------------- onboarding ----------------
    "onb_welcome": {
        "en": "Namaste! 🙏 I'm *BizSaathi*, your business assistant on WhatsApp.\n\nI keep your credit book "
              "(udhaar), send payment reminders with UPI links, make bills and remind you of what's due — all "
              "right here in WhatsApp. You can type or send voice notes, in English, Hindi, Tamil or Telugu.\n\n"
              "Let's set you up in under 2 minutes. *What kind of business do you run?*",
        "hi": "नमस्ते! 🙏 मैं *BizSaathi* हूँ, WhatsApp पर आपका बिज़नेस सहायक।\n\nमैं आपका उधार खाता रखता हूँ, "
              "UPI लिंक के साथ भुगतान रिमाइंडर भेजता हूँ, बिल बनाता हूँ और ज़रूरी काम याद दिलाता हूँ — सब कुछ यहीं "
              "WhatsApp पर। आप टाइप करें या वॉइस नोट भेजें।\n\n2 मिनट में शुरू करते हैं। *आपका बिज़नेस किस तरह का है?*",
        "ta": "வணக்கம்! 🙏 நான் *BizSaathi*, WhatsApp-இல் உங்கள் வணிக உதவியாளர்.\n\nஉங்கள் கடன் கணக்கைப் "
              "பராமரிப்பேன், UPI இணைப்புடன் கட்டண நினைவூட்டல்கள் அனுப்புவேன், பில் தயாரிப்பேன், செய்ய வேண்டியவற்றை "
              "நினைவூட்டுவேன் — எல்லாமே இங்கே WhatsApp-இல். தட்டச்சு செய்யலாம் அல்லது குரல் பதிவு அனுப்பலாம்.\n\n"
              "2 நிமிடத்தில் தொடங்கலாம். *உங்கள் வணிகம் எந்த வகை?*",
        "te": "నమస్తే! 🙏 నేను *BizSaathi*, WhatsAppలో మీ వ్యాపార సహాయకుడిని.\n\nమీ అప్పుల ఖాతా నిర్వహిస్తాను, "
              "UPI లింక్‌తో చెల్లింపు రిమైండర్లు పంపుతాను, బిల్లులు తయారు చేస్తాను, చేయాల్సినవి గుర్తు చేస్తాను — "
              "అన్నీ ఇక్కడే WhatsAppలో. టైప్ చేయవచ్చు లేదా వాయిస్ నోట్ పంపవచ్చు.\n\n2 నిమిషాల్లో మొదలుపెడదాం. "
              "*మీ వ్యాపారం ఏ రకం?*",
    },
    "onb_pick_again": {"en": "Please pick one of these:", "hi": "कृपया इनमें से एक चुनें:",
                       "ta": "இவற்றில் ஒன்றைத் தேர்ந்தெடுக்கவும்:", "te": "దయచేసి వీటిలో ఒకటి ఎంచుకోండి:"},
    "onb_list_button": {"en": "Business type", "hi": "बिज़नेस का प्रकार", "ta": "வணிக வகை", "te": "వ్యాపార రకం"},
    "seg_retail": {"en": "Retail shop", "hi": "दुकान (रिटेल)", "ta": "சில்லறைக் கடை", "te": "రిటైల్ షాప్"},
    "seg_retail_d": {"en": "Kirana, medical, clothes, hardware…", "hi": "किराना, मेडिकल, कपड़े, हार्डवेयर…",
                     "ta": "மளிகை, மருந்து, துணி, ஹார்ட்வேர்…", "te": "కిరాణా, మెడికల్, బట్టలు, హార్డ్‌వేర్…"},
    "seg_wholesale": {"en": "Wholesaler", "hi": "होलसेलर", "ta": "மொத்த வியாபாரி", "te": "హోల్‌సేల్ వ్యాపారి"},
    "seg_wholesale_d": {"en": "Distributor or trader selling to shops", "hi": "दुकानों को माल बेचने वाले",
                        "ta": "கடைகளுக்கு விற்கும் விநியோகஸ்தர்", "te": "షాపులకు అమ్మే డిస్ట్రిబ్యూటర్"},
    "seg_real_estate": {"en": "Real-estate agent", "hi": "प्रॉपर्टी एजेंट", "ta": "ரியல் எஸ்டேட் முகவர்",
                        "te": "రియల్ ఎస్టేట్ ఏజెంట్"},
    "seg_real_estate_d": {"en": "Property broker or agent", "hi": "प्रॉपर्टी ब्रोकर", "ta": "சொத்து தரகர்",
                          "te": "ప్రాపర్టీ బ్రోకర్"},
    "seg_clinic": {"en": "Clinic / hospital", "hi": "क्लिनिक / अस्पताल", "ta": "கிளினிக் / மருத்துவமனை",
                   "te": "క్లినిక్ / ఆసుపత్రి"},
    "seg_clinic_d": {"en": "Clinic, nursing home, small hospital", "hi": "क्लिनिक, नर्सिंग होम, छोटा अस्पताल",
                     "ta": "கிளினிக், நர்சிங் ஹோம், சிறிய மருத்துவமனை", "te": "క్లినిక్, నర్సింగ్ హోమ్, చిన్న ఆసుపత్రి"},
    "onb_ask_name": {"en": "Great — {label}. *What's your business name?*", "hi": "बढ़िया — {label}। *आपके बिज़नेस का नाम क्या है?*",
                     "ta": "அருமை — {label}. *உங்கள் வணிகத்தின் பெயர் என்ன?*", "te": "బాగుంది — {label}. *మీ వ్యాపారం పేరు ఏమిటి?*"},
    "onb_bad_name": {"en": "Please type your business name (for example: *Sri Lakshmi Stores*).",
                     "hi": "कृपया अपने बिज़नेस का नाम लिखें (जैसे: *श्री लक्ष्मी स्टोर्स*)।",
                     "ta": "உங்கள் வணிகப் பெயரை எழுதவும் (எ.கா: *ஸ்ரீ லட்சுமி ஸ்டோர்ஸ்*).",
                     "te": "మీ వ్యాపారం పేరు రాయండి (ఉదా: *శ్రీ లక్ష్మి స్టోర్స్*)."},
    "onb_ask_city": {"en": "*{name}* 👍  Which *city or town* are you in?", "hi": "*{name}* 👍  आप किस *शहर या कस्बे* में हैं?",
                     "ta": "*{name}* 👍  நீங்கள் எந்த *நகரம் அல்லது ஊரில்* இருக்கிறீர்கள்?",
                     "te": "*{name}* 👍  మీరు ఏ *నగరం లేదా ఊరిలో* ఉన్నారు?"},
    "onb_bad_city": {"en": "Please type your city or town.", "hi": "कृपया अपना शहर या कस्बा लिखें।",
                     "ta": "உங்கள் நகரம் அல்லது ஊரை எழுதவும்.", "te": "దయచేసి మీ నగరం లేదా ఊరు రాయండి."},
    "onb_ready": {
        "en": "🎉 *{name}* is ready! Your 14-day free trial has started.\n\nTry it now — send:\n*Ramesh 500*\n"
              "(that records ₹500 credit for Ramesh)\n\nThen set your UPI ID so customers can pay you from "
              "reminders:\n*upi yourname@okaxis*\n\nOnly add customers who agreed to get WhatsApp messages from "
              "your business.\nSend *help* any time to see everything I can do.",
        "hi": "🎉 *{name}* तैयार है! आपका 14 दिन का फ़्री ट्रायल शुरू हो गया।\n\nअभी आज़माएँ — भेजें:\n*रमेश 500*\n"
              "(इससे रमेश के नाम ₹500 उधार दर्ज होगा)\n\nफिर अपना UPI ID जोड़ें ताकि ग्राहक रिमाइंडर से सीधे पैसे भेज "
              "सकें:\n*upi yourname@okaxis*\n\nसिर्फ़ उन्हीं ग्राहकों को जोड़ें जिन्होंने WhatsApp मैसेज के लिए हाँ कहा "
              "है।\nसब सुविधाएँ देखने के लिए कभी भी *help* भेजें।",
        "ta": "🎉 *{name}* தயார்! உங்கள் 14 நாள் இலவச சோதனை தொடங்கியது.\n\nஇப்போதே முயற்சிக்கவும் — அனுப்பவும்:\n"
              "*ரமேஷ் 500*\n(ரமேஷ் பெயரில் ₹500 கடன் பதிவாகும்)\n\nபிறகு உங்கள் UPI ID-ஐச் சேர்க்கவும், அப்போது "
              "வாடிக்கையாளர்கள் நினைவூட்டலில் இருந்தே பணம் செலுத்தலாம்:\n*upi yourname@okaxis*\n\nWhatsApp செய்திகளுக்கு "
              "ஒப்புக்கொண்ட வாடிக்கையாளர்களை மட்டும் சேர்க்கவும்.\nஎல்லா வசதிகளையும் பார்க்க எப்போது வேண்டுமானாலும் *help* அனுப்பவும்.",
        "te": "🎉 *{name}* సిద్ధం! మీ 14 రోజుల ఉచిత ట్రయల్ మొదలైంది.\n\nఇప్పుడే ప్రయత్నించండి — పంపండి:\n*రమేష్ 500*\n"
              "(రమేష్ పేరు మీద ₹500 అప్పు నమోదవుతుంది)\n\nతర్వాత మీ UPI ID జోడించండి, కస్టమర్లు రిమైండర్ నుండే "
              "చెల్లించవచ్చు:\n*upi yourname@okaxis*\n\nWhatsApp మెసేజ్‌లకు అంగీకరించిన కస్టమర్లను మాత్రమే జోడించండి.\n"
              "అన్ని సౌకర్యాలు చూడటానికి ఎప్పుడైనా *help* పంపండి.",
    },
    "onb_soon": {
        "en": "\n\nFull features for {label} are coming soon. Until then you can use the credit book, reminders and bills.",
        "hi": "\n\n{label} के लिए पूरी सुविधाएँ जल्द आ रही हैं। तब तक आप उधार खाता, रिमाइंडर और बिल इस्तेमाल कर सकते हैं।",
        "ta": "\n\n{label}-க்கான முழு வசதிகள் விரைவில் வரும். அதுவரை கடன் கணக்கு, நினைவூட்டல், பில் பயன்படுத்தலாம்.",
        "te": "\n\n{label}కు పూర్తి సౌకర్యాలు త్వరలో వస్తాయి. అప్పటివరకు అప్పుల ఖాతా, రిమైండర్లు, బిల్లులు వాడుకోవచ్చు.",
    },

    # ---------------- shop's customers ----------------
    "cust_expired": {"en": "Sorry, this link has expired.", "hi": "माफ़ कीजिए, यह लिंक अब मान्य नहीं है।",
                     "ta": "மன்னிக்கவும், இந்த இணைப்பு காலாவதியானது.", "te": "క్షమించండి, ఈ లింక్ గడువు ముగిసింది."},
    "cust_when_pay": {"en": "No problem. When will you pay?", "hi": "कोई बात नहीं। आप कब भुगतान करेंगे?",
                      "ta": "பரவாயில்லை. எப்போது செலுத்துவீர்கள்?", "te": "పర్వాలేదు. ఎప్పుడు చెల్లిస్తారు?"},
    "cust_choose_day": {"en": "Choose a day", "hi": "दिन चुनें", "ta": "நாளைத் தேர்வு செய்", "te": "రోజు ఎంచుకోండి"},
    "day_1": {"en": "Tomorrow", "hi": "कल", "ta": "நாளை", "te": "రేపు"},
    "day_3": {"en": "In 3 days", "hi": "3 दिन में", "ta": "3 நாட்களில்", "te": "3 రోజుల్లో"},
    "day_7": {"en": "In a week", "hi": "एक हफ़्ते में", "ta": "ஒரு வாரத்தில்", "te": "ఒక వారంలో"},
    "cust_stopped": {
        "en": "You won't get any more reminders or bills on WhatsApp from these shops. Reply *START REMINDERS* if "
              "you change your mind.",
        "hi": "अब आपको इन दुकानों से WhatsApp पर रिमाइंडर या बिल नहीं आएँगे। फिर से चाहें तो *START REMINDERS* भेजें।",
        "ta": "இனி இந்தக் கடைகளிலிருந்து WhatsApp-இல் நினைவூட்டல்களோ பில்களோ வராது. மனம் மாறினால் *START REMINDERS* அனுப்பவும்.",
        "te": "ఇకపై ఈ షాపుల నుండి WhatsAppలో రిమైండర్లు లేదా బిల్లులు రావు. మళ్ళీ కావాలంటే *START REMINDERS* పంపండి.",
    },
    "cust_resumed": {"en": "Done — you'll get reminders and bills on WhatsApp again.",
                     "hi": "हो गया — आपको फिर से WhatsApp पर रिमाइंडर और बिल मिलेंगे।",
                     "ta": "முடிந்தது — மீண்டும் WhatsApp-இல் நினைவூட்டல்களும் பில்களும் வரும்.",
                     "te": "అయింది — మళ్ళీ WhatsAppలో రిమైండర్లు, బిల్లులు వస్తాయి."},
    "cust_generic": {
        "en": "This number sends reminders and bills for {names}. For anything else, please contact the shop "
              "directly.\n\nReply *STOP* to stop these messages. Own a business? Reply *JOIN* to try BizSaathi free.",
        "hi": "यह नंबर {names} की ओर से रिमाइंडर और बिल भेजता है। किसी और बात के लिए कृपया सीधे दुकान से संपर्क करें।\n\n"
              "ये मैसेज बंद करने के लिए *STOP* भेजें। आपका अपना बिज़नेस है? BizSaathi फ़्री आज़माने के लिए *JOIN* भेजें।",
        "ta": "இந்த எண் {names} சார்பாக நினைவூட்டல்களும் பில்களும் அனுப்புகிறது. மற்ற விஷயங்களுக்கு நேரடியாகக் "
              "கடையைத் தொடர்புகொள்ளவும்.\n\nஇந்தச் செய்திகளை நிறுத்த *STOP* அனுப்பவும். சொந்த வணிகம் உள்ளதா? "
              "BizSaathi-ஐ இலவசமாக முயற்சிக்க *JOIN* அனுப்பவும்.",
        "te": "ఈ నంబర్ {names} తరఫున రిమైండర్లు, బిల్లులు పంపుతుంది. మిగతా విషయాలకు నేరుగా షాపును సంప్రదించండి.\n\n"
              "ఈ మెసేజ్‌లు ఆపడానికి *STOP* పంపండి. మీకు సొంత వ్యాపారం ఉందా? BizSaathi ఉచితంగా ప్రయత్నించడానికి *JOIN* పంపండి.",
    },
    "cust_thanks_paid": {
        "en": "Thank you! 🙏 We've told {shop}. They'll confirm once they see the payment.",
        "hi": "धन्यवाद! 🙏 हमने {shop} को बता दिया है। पैसा देखकर वे पुष्टि करेंगे।",
        "ta": "நன்றி! 🙏 {shop}-க்குத் தெரிவித்துவிட்டோம். பணம் வந்ததைப் பார்த்ததும் உறுதிசெய்வார்கள்.",
        "te": "ధన్యవాదాలు! 🙏 {shop}కు తెలియజేశాము. డబ్బు చూసిన తర్వాత వారు నిర్ధారిస్తారు.",
    },
    "cust_settled": {"en": "Your account is already settled. Thank you! 🙏", "hi": "आपका हिसाब पहले से साफ़ है। धन्यवाद! 🙏",
                     "ta": "உங்கள் கணக்கு ஏற்கனவே தீர்ந்துவிட்டது. நன்றி! 🙏", "te": "మీ ఖాతా ఇప్పటికే సెటిల్ అయింది. ధన్యవాదాలు! 🙏"},
    "cust_promise_noted": {"en": "Thank you, noted for {date}. 🙏", "hi": "धन्यवाद, {date} के लिए दर्ज कर लिया। 🙏",
                           "ta": "நன்றி, {date}-க்குப் பதிவு செய்யப்பட்டது. 🙏", "te": "ధన్యవాదాలు, {date}కు నమోదు చేశాను. 🙏"},

    # ---------------- plans and usage ----------------
    "limit_reached": {
        "en": "You've used all your reminders and bills for this month, so I didn't send it. Send *upgrade* for a bigger plan or *buy 100* for ₹50 more.",
        "hi": "इस महीने के सभी रिमाइंडर और बिल इस्तेमाल हो चुके हैं, इसलिए नहीं भेजा। बड़े प्लान के लिए *upgrade* या ₹50 में 100 और के लिए *buy 100* भेजें।",
        "ta": "இந்த மாதத்துக்கான நினைவூட்டல்கள்/பில்கள் முடிந்துவிட்டன, அதனால் அனுப்பவில்லை. பெரிய திட்டத்துக்கு *upgrade* அல்லது ₹50-க்கு மேலும் 100-க்கு *buy 100* அனுப்பவும்.",
        "te": "ఈ నెల రిమైండర్లు, బిల్లులు అయిపోయాయి, కాబట్టి పంపలేదు. పెద్ద ప్లాన్ కోసం *upgrade* లేదా ₹50కి మరో 100 కోసం *buy 100* పంపండి.",
    },
    "usage_80": {
        "en": "ℹ️ You've used {used} of {limit} reminders and bills this month.",
        "hi": "ℹ️ इस महीने आपने {limit} में से {used} रिमाइंडर और बिल इस्तेमाल किए हैं।",
        "ta": "ℹ️ இந்த மாதம் {limit}-இல் {used} நினைவூட்டல்கள்/பில்கள் பயன்படுத்தியுள்ளீர்கள்.",
        "te": "ℹ️ ఈ నెల {limit}లో {used} రిమైండర్లు, బిల్లులు వాడారు.",
    },
    "usage_full": {
        "en": "⚠️ That was the last of your {limit} reminders and bills this month. Send *upgrade* or *buy 100* (₹50) to keep sending.",
        "hi": "⚠️ इस महीने के {limit} रिमाइंडर और बिल पूरे हो गए। भेजते रहने के लिए *upgrade* या *buy 100* (₹50) भेजें।",
        "ta": "⚠️ இந்த மாதத்துக்கான {limit} நினைவூட்டல்கள்/பில்கள் முடிந்தன. தொடர *upgrade* அல்லது *buy 100* (₹50) அனுப்பவும்.",
        "te": "⚠️ ఈ నెల {limit} రిమైండర్లు, బిల్లులు పూర్తయ్యాయి. కొనసాగించడానికి *upgrade* లేదా *buy 100* (₹50) పంపండి.",
    },
    "plan_info": {
        "en": "*Your plan: {plan}*{trial}\nReminders and bills this month: {used} of {limit}\nPromotional broadcasts: {b_used} of {b_limit}",
        "hi": "*आपका प्लान: {plan}*{trial}\nइस महीने रिमाइंडर और बिल: {limit} में से {used}\nप्रमोशनल मैसेज: {b_limit} में से {b_used}",
        "ta": "*உங்கள் திட்டம்: {plan}*{trial}\nஇந்த மாத நினைவூட்டல்/பில்கள்: {limit}-இல் {used}\nவிளம்பரச் செய்திகள்: {b_limit}-இல் {b_used}",
        "te": "*మీ ప్లాన్: {plan}*{trial}\nఈ నెల రిమైండర్లు, బిల్లులు: {limit}లో {used}\nప్రమోషనల్ మెసేజ్‌లు: {b_limit}లో {b_used}",
    },
    "plan_trial_ends": {
        "en": " (free trial until {date})", "hi": " (फ़्री ट्रायल {date} तक)", "ta": " ({date} வரை இலவச சோதனை)",
        "te": " ({date} వరకు ఉచిత ట్రయల్)",
    },
    "plan_renews": {
        "en": " (paid until {date})", "hi": " ({date} तक भुगतान)", "ta": " ({date} வரை செலுத்தப்பட்டது)",
        "te": " ({date} వరకు చెల్లించారు)",
    },
    "plan_ended_tag": {
        "en": " (ended, send *upgrade*)", "hi": " (खत्म, *upgrade* भेजें)", "ta": " (முடிந்தது, *upgrade* அனுப்பவும்)",
        "te": " (ముగిసింది, *upgrade* పంపండి)",
    },
    "plan_expired": {
        "en": "Your plan has ended, so I didn't send it. Your records are safe. Send *upgrade* to continue.",
        "hi": "आपका प्लान खत्म हो गया है, इसलिए नहीं भेजा। आपका सारा हिसाब सुरक्षित है। जारी रखने के लिए *upgrade* भेजें।",
        "ta": "உங்கள் திட்டம் முடிந்துவிட்டது, அதனால் அனுப்பவில்லை. உங்கள் கணக்குகள் பாதுகாப்பாக உள்ளன. தொடர *upgrade* அனுப்பவும்.",
        "te": "మీ ప్లాన్ ముగిసింది, కాబట్టి పంపలేదు. మీ లెక్కలు సురక్షితంగా ఉన్నాయి. కొనసాగించడానికి *upgrade* పంపండి.",
    },
    "upgrade_body": {
        "en": "*Choose a plan* (UPI Autopay, cancel anytime)\n{lines}\nYearly = 2 months free.",
        "hi": "*प्लान चुनें* (UPI ऑटोपे, कभी भी बंद करें)\n{lines}\nसालाना = 2 महीने मुफ़्त।",
        "ta": "*திட்டத்தைத் தேர்ந்தெடுக்கவும்* (UPI ஆட்டோபே, எப்போது வேண்டுமானாலும் நிறுத்தலாம்)\n{lines}\nஆண்டுக்கு = 2 மாதம் இலவசம்.",
        "te": "*ప్లాన్ ఎంచుకోండి* (UPI ఆటోపే, ఎప్పుడైనా ఆపవచ్చు)\n{lines}\nఏడాది ప్లాన్ = 2 నెలలు ఉచితం.",
    },
    "line_pro": {
        "en": "• Pro: 300 reminders/bills + 50 offers a month", "hi": "• Pro: हर महीने 300 रिमाइंडर/बिल + 50 ऑफ़र मैसेज",
        "ta": "• Pro: மாதம் 300 நினைவூட்டல்/பில்கள் + 50 சலுகைச் செய்திகள்",
        "te": "• Pro: నెలకు 300 రిమైండర్లు/బిల్లులు + 50 ఆఫర్ మెసేజ్‌లు",
    },
    "line_basic": {
        "en": "• Basic: 150 reminders/bills a month", "hi": "• Basic: हर महीने 150 रिमाइंडर/बिल",
        "ta": "• Basic: மாதம் 150 நினைவூட்டல்/பில்கள்", "te": "• Basic: నెలకు 150 రిమైండర్లు/బిల్లులు",
    },
    "line_clinic": {
        "en": "• Clinic: 1,000 reminders a month", "hi": "• Clinic: हर महीने 1,000 रिमाइंडर",
        "ta": "• Clinic: மாதம் 1,000 நினைவூட்டல்கள்", "te": "• Clinic: నెలకు 1,000 రిమైండర్లు",
    },
    "per_year": {"en": "/yr", "hi": "/साल", "ta": "/ஆண்டு", "te": "/ఏడాది"},
    "per_month": {"en": "/mo", "hi": "/माह", "ta": "/மாதம்", "te": "/నెల"},
    "plan_checkout": {
        "en": "Open this link and approve UPI Autopay for *{plan}* ({price}):\n{url}\nYour plan starts as soon as the first payment goes through.",
        "hi": "यह लिंक खोलें और *{plan}* ({price}) के लिए UPI ऑटोपे मंज़ूर करें:\n{url}\nपहला भुगतान होते ही प्लान शुरू हो जाएगा।",
        "ta": "இந்த இணைப்பைத் திறந்து *{plan}* ({price}) க்கு UPI ஆட்டோபே அனுமதியுங்கள்:\n{url}\nமுதல் கட்டணம் சென்றவுடன் திட்டம் தொடங்கும்.",
        "te": "ఈ లింక్ తెరిచి *{plan}* ({price}) కోసం UPI ఆటోపే ఆమోదించండి:\n{url}\nమొదటి చెల్లింపు అవగానే ప్లాన్ మొదలవుతుంది.",
    },
    "plan_change": {
        "en": "You're on the *{plan}* plan. To change it, just tell me which plan you want and our team will switch it for you.",
        "hi": "आप *{plan}* प्लान पर हैं। बदलने के लिए बस बताइए कौन सा प्लान चाहिए, हमारी टीम बदल देगी।",
        "ta": "நீங்கள் *{plan}* திட்டத்தில் உள்ளீர்கள். மாற்ற, எந்தத் திட்டம் வேண்டும் என்று சொல்லுங்கள், எங்கள் குழு மாற்றும்.",
        "te": "మీరు *{plan}* ప్లాన్‌లో ఉన్నారు. మార్చడానికి ఏ ప్లాన్ కావాలో చెప్పండి, మా టీమ్ మారుస్తుంది.",
    },
    "topup_checkout": {
        "en": "Pay {price} for {units} extra reminders and bills this month:\n{url}",
        "hi": "इस महीने {units} और रिमाइंडर/बिल के लिए {price} भरें:\n{url}",
        "ta": "இந்த மாதம் கூடுதல் {units} நினைவூட்டல்/பில்களுக்கு {price} செலுத்தவும்:\n{url}",
        "te": "ఈ నెల అదనంగా {units} రిమైండర్లు/బిల్లుల కోసం {price} చెల్లించండి:\n{url}",
    },
    "billing_error": {
        "en": "Sorry, I couldn't make the payment link just now. Please try again in a few minutes.",
        "hi": "माफ़ कीजिए, अभी पेमेंट लिंक नहीं बन पाया। कुछ मिनट बाद फिर कोशिश करें।",
        "ta": "மன்னிக்கவும், இப்போது கட்டண இணைப்பை உருவாக்க முடியவில்லை. சில நிமிடங்களில் மீண்டும் முயலவும்.",
        "te": "క్షమించండి, ఇప్పుడు పేమెంట్ లింక్ తయారు కాలేదు. కొన్ని నిమిషాల్లో మళ్ళీ ప్రయత్నించండి.",
    },
    "plan_active": {
        "en": "✅ Thank you! Your *{plan}* plan is active until {date}.",
        "hi": "✅ धन्यवाद! आपका *{plan}* प्लान {date} तक चालू है।",
        "ta": "✅ நன்றி! உங்கள் *{plan}* திட்டம் {date} வரை செயலில் உள்ளது.",
        "te": "✅ ధన్యవాదాలు! మీ *{plan}* ప్లాన్ {date} వరకు యాక్టివ్‌గా ఉంది.",
    },
    "plan_payment_failed": {
        "en": "⚠️ Your plan's Autopay payment didn't go through. Please check your UPI app or bank balance. Send *upgrade* to set it up again.",
        "hi": "⚠️ आपके प्लान का ऑटोपे भुगतान नहीं हुआ। कृपया UPI ऐप या बैंक बैलेंस देखें। फिर से सेट करने के लिए *upgrade* भेजें।",
        "ta": "⚠️ உங்கள் திட்டத்தின் ஆட்டோபே கட்டணம் செல்லவில்லை. UPI செயலி அல்லது வங்கி இருப்பைப் பார்க்கவும். மீண்டும் அமைக்க *upgrade* அனுப்பவும்.",
        "te": "⚠️ మీ ప్లాన్ ఆటోపే చెల్లింపు జరగలేదు. UPI యాప్ లేదా బ్యాంక్ బ్యాలెన్స్ చూడండి. మళ్ళీ సెట్ చేయడానికి *upgrade* పంపండి.",
    },
    "topup_done": {
        "en": "✅ {units} extra reminders and bills added for this month.",
        "hi": "✅ इस महीने के लिए {units} और रिमाइंडर/बिल जोड़ दिए गए।",
        "ta": "✅ இந்த மாதத்துக்கு கூடுதல் {units} நினைவூட்டல்/பில்கள் சேர்க்கப்பட்டன.",
        "te": "✅ ఈ నెలకు అదనంగా {units} రిమైండర్లు/బిల్లులు జోడించబడ్డాయి.",
    },
    "trial_nudge": {
        "en": "⏳ Your free trial ends in {days} days ({date}). Keep reminders and bills going: {plan} yearly {y} (2 months free) or {m} a month. Send *upgrade*.",
        "hi": "⏳ आपका फ़्री ट्रायल {days} दिन में ({date}) खत्म होगा। रिमाइंडर और बिल जारी रखें: {plan} सालाना {y} (2 महीने मुफ़्त) या {m} महीना। *upgrade* भेजें।",
        "ta": "⏳ உங்கள் இலவச சோதனை {days} நாளில் ({date}) முடியும். நினைவூட்டல்/பில்கள் தொடர: {plan} ஆண்டுக்கு {y} (2 மாதம் இலவசம்) அல்லது மாதம் {m}. *upgrade* அனுப்பவும்.",
        "te": "⏳ మీ ఉచిత ట్రయల్ {days} రోజుల్లో ({date}) ముగుస్తుంది. రిమైండర్లు, బిల్లులు కొనసాగించండి: {plan} ఏడాదికి {y} (2 నెలలు ఉచితం) లేదా నెలకు {m}. *upgrade* పంపండి.",
    },
    "trial_last_day": {
        "en": "⏳ Your free trial ends today. Keep reminders and bills going: {plan} yearly {y} (2 months free) or {m} a month. Send *upgrade*.",
        "hi": "⏳ आपका फ़्री ट्रायल आज खत्म हो रहा है। रिमाइंडर और बिल जारी रखें: {plan} सालाना {y} (2 महीने मुफ़्त) या {m} महीना। *upgrade* भेजें।",
        "ta": "⏳ உங்கள் இலவச சோதனை இன்று முடிகிறது. தொடர: {plan} ஆண்டுக்கு {y} (2 மாதம் இலவசம்) அல்லது மாதம் {m}. *upgrade* அனுப்பவும்.",
        "te": "⏳ మీ ఉచిత ట్రయల్ ఈరోజు ముగుస్తుంది. కొనసాగించడానికి: {plan} ఏడాదికి {y} (2 నెలలు ఉచితం) లేదా నెలకు {m}. *upgrade* పంపండి.",
    },
    "grace_notice": {
        "en": "Your plan has ended. Everything keeps working until {date}. Send *upgrade* to continue without a break.",
        "hi": "आपका प्लान खत्म हो गया है। {date} तक सब चलता रहेगा। बिना रुकावट जारी रखने के लिए *upgrade* भेजें।",
        "ta": "உங்கள் திட்டம் முடிந்தது. {date} வரை எல்லாம் வேலை செய்யும். இடையூறின்றி தொடர *upgrade* அனுப்பவும்.",
        "te": "మీ ప్లాన్ ముగిసింది. {date} వరకు అన్నీ పనిచేస్తాయి. ఆగకుండా కొనసాగించడానికి *upgrade* పంపండి.",
    },
    "readonly_notice": {
        "en": "Your plan has ended. Your records are safe and you can still see dues and summaries, but reminders and bills to customers are paused. Send *upgrade* to restart.",
        "hi": "आपका प्लान खत्म हो गया है। आपका हिसाब सुरक्षित है और बकाया व सारांश देख सकते हैं, पर ग्राहकों को रिमाइंडर और बिल रुके हुए हैं। फिर शुरू करने के लिए *upgrade* भेजें।",
        "ta": "உங்கள் திட்டம் முடிந்தது. கணக்குகள் பாதுகாப்பாக உள்ளன, நிலுவை/சுருக்கம் பார்க்கலாம், ஆனால் வாடிக்கையாளர் நினைவூட்டல்/பில்கள் நிறுத்தப்பட்டுள்ளன. மீண்டும் தொடங்க *upgrade* அனுப்பவும்.",
        "te": "మీ ప్లాన్ ముగిసింది. మీ లెక్కలు సురక్షితం, బాకీలు, సారాంశాలు చూడవచ్చు, కానీ కస్టమర్లకు రిమైండర్లు, బిల్లులు ఆగిపోయాయి. మళ్ళీ మొదలుపెట్టడానికి *upgrade* పంపండి.",
    },
    # ---------------- founder decisions, sent to the owner ----------------
    "account_paused": {
        "en": "Sending to customers is paused on your account, so I didn't send it. Our team will contact you; reply here if you have questions.",
        "hi": "आपके अकाउंट पर ग्राहकों को मैसेज भेजना रोका गया है, इसलिए नहीं भेजा। हमारी टीम आपसे संपर्क करेगी; कोई सवाल हो तो यहीं लिखें।",
        "ta": "உங்கள் கணக்கில் வாடிக்கையாளர்களுக்கு அனுப்புவது நிறுத்தப்பட்டுள்ளது, அதனால் அனுப்பவில்லை. எங்கள் குழு தொடர்பு கொள்ளும்; கேள்விகள் இருந்தால் இங்கே எழுதவும்.",
        "te": "మీ ఖాతాలో కస్టమర్లకు పంపడం ఆపబడింది, కాబట్టి పంపలేదు. మా టీమ్ మిమ్మల్ని సంప్రదిస్తుంది; ప్రశ్నలుంటే ఇక్కడే రాయండి.",
    },
    "approval_approved": {
        "en": "✅ Good news: your {kind} request was approved by the BizSaathi team.{note}",
        "hi": "✅ खुशखबरी: आपका {kind} अनुरोध BizSaathi टीम ने मंज़ूर कर दिया।{note}",
        "ta": "✅ நல்ல செய்தி: உங்கள் {kind} கோரிக்கையை BizSaathi குழு ஏற்றுக்கொண்டது.{note}",
        "te": "✅ శుభవార్త: మీ {kind} అభ్యర్థనను BizSaathi టీమ్ ఆమోదించింది.{note}",
    },
    "approval_rejected": {
        "en": "About your {kind} request: the BizSaathi team couldn't approve it. Reason: {reason}",
        "hi": "आपके {kind} अनुरोध के बारे में: BizSaathi टीम इसे मंज़ूर नहीं कर पाई। कारण: {reason}",
        "ta": "உங்கள் {kind} கோரிக்கை பற்றி: BizSaathi குழுவால் ஏற்க முடியவில்லை. காரணம்: {reason}",
        "te": "మీ {kind} అభ్యర్థన గురించి: BizSaathi టీమ్ ఆమోదించలేకపోయింది. కారణం: {reason}",
    },
    "kind_refund": {"en": "refund", "hi": "रिफ़ंड", "ta": "பணத்திருப்பம்", "te": "రీఫండ్"},
    "kind_discount": {"en": "discount", "hi": "छूट", "ta": "தள்ளுபடி", "te": "డిస్కౌంట్"},
    "kind_partner": {"en": "partnership", "hi": "पार्टनरशिप", "ta": "கூட்டாண்மை", "te": "భాగస్వామ్యం"},
    "kind_other": {"en": "billing", "hi": "बिलिंग", "ta": "கட்டணம்", "te": "బిల్లింగ్"},
    "team_reply": {
        "en": "💬 BizSaathi team: {text}", "hi": "💬 BizSaathi टीम: {text}", "ta": "💬 BizSaathi குழு: {text}",
        "te": "💬 BizSaathi టీమ్: {text}",
    },
    # ---------------- wholesale pack ----------------
    "help_wholesale": {
        "en": "\n\n*Wholesale*\n• *order Ramesh Traders: rice 10x450, oil 5x1800* — order on credit + bill (held if over their credit limit)\n• *limit Ramesh Traders 50000* — set a credit limit\n• *pricelist: <your list>* — save today's price list; *pricelist* shows it\n• *send pricelist* — send it to customers who agreed to WhatsApp messages",
        "hi": "\n\n*होलसेल*\n• *order Ramesh Traders: rice 10x450, oil 5x1800* — उधार पर ऑर्डर + बिल (क्रेडिट लिमिट से ज़्यादा हो तो रुकेगा)\n• *limit Ramesh Traders 50000* — क्रेडिट लिमिट तय करें\n• *pricelist: <आपकी लिस्ट>* — आज की रेट लिस्ट सेव करें; *pricelist* से देखें\n• *send pricelist* — WhatsApp के लिए राज़ी ग्राहकों को भेजें",
        "ta": "\n\n*மொத்த வியாபாரம்*\n• *order Ramesh Traders: rice 10x450, oil 5x1800* — கடனில் ஆர்டர் + பில் (கடன் வரம்பைத் தாண்டினால் நிறுத்திவைக்கப்படும்)\n• *limit Ramesh Traders 50000* — கடன் வரம்பு அமைக்க\n• *pricelist: <உங்கள் பட்டியல்>* — இன்றைய விலைப் பட்டியலைச் சேமிக்க; *pricelist* காட்டும்\n• *send pricelist* — WhatsApp செய்திகளுக்கு ஒப்புக்கொண்ட வாடிக்கையாளர்களுக்கு அனுப்ப",
        "te": "\n\n*హోల్‌సేల్*\n• *order Ramesh Traders: rice 10x450, oil 5x1800* — అప్పుపై ఆర్డర్ + బిల్ (క్రెడిట్ లిమిట్ దాటితే ఆపబడుతుంది)\n• *limit Ramesh Traders 50000* — క్రెడిట్ లిమిట్ పెట్టండి\n• *pricelist: <మీ లిస్ట్>* — ఈరోజు ధరల లిస్ట్ సేవ్ చేయండి; *pricelist* చూపిస్తుంది\n• *send pricelist* — WhatsApp మెసేజ్‌లకు ఒప్పుకున్న కస్టమర్లకు పంపండి",
    },
    "order_hold": {
        "en": "⏸️ Order held: {name} would owe {after}, over their credit limit of {limit} (now owes {balance}). Approve this order?",
        "hi": "⏸️ ऑर्डर रोका गया: {name} पर {after} बकाया हो जाएगा, जो उनकी क्रेडिट लिमिट {limit} से ज़्यादा है (अभी {balance})। ऑर्डर मंज़ूर करें?",
        "ta": "⏸️ ஆர்டர் நிறுத்திவைக்கப்பட்டது: {name} நிலுவை {after} ஆகும், இது அவரது கடன் வரம்பு {limit}-ஐ விட அதிகம் (இப்போது {balance}). ஆர்டரை ஏற்கவா?",
        "te": "⏸️ ఆర్డర్ ఆపబడింది: {name} బాకీ {after} అవుతుంది, ఇది వారి క్రెడిట్ లిమిట్ {limit} కంటే ఎక్కువ (ఇప్పుడు {balance}). ఆర్డర్ ఆమోదించాలా?",
    },
    "approve_btn": {"en": "Approve order", "hi": "ऑर्डर मंज़ूर", "ta": "ஆர்டரை ஏற்கவும்", "te": "ఆర్డర్ ఆమోదించు"},
    "pricelist_saved": {
        "en": "✅ Price list saved. Send *send pricelist* to send it to your customers.",
        "hi": "✅ रेट लिस्ट सेव हो गई। ग्राहकों को भेजने के लिए *send pricelist* भेजें।",
        "ta": "✅ விலைப் பட்டியல் சேமிக்கப்பட்டது. வாடிக்கையாளர்களுக்கு அனுப்ப *send pricelist* அனுப்பவும்.",
        "te": "✅ ధరల లిస్ట్ సేవ్ అయింది. కస్టమర్లకు పంపడానికి *send pricelist* పంపండి.",
    },
    "pricelist_show": {
        "en": "*Your price list* (saved {date}):\n{text}\n\nSend *send pricelist* to send it to customers.",
        "hi": "*आपकी रेट लिस्ट* ({date} को सेव):\n{text}\n\nग्राहकों को भेजने के लिए *send pricelist* भेजें।",
        "ta": "*உங்கள் விலைப் பட்டியல்* ({date} சேமித்தது):\n{text}\n\nவாடிக்கையாளர்களுக்கு அனுப்ப *send pricelist* அனுப்பவும்.",
        "te": "*మీ ధరల లిస్ట్* ({date} సేవ్):\n{text}\n\nకస్టమర్లకు పంపడానికి *send pricelist* పంపండి.",
    },
    "pricelist_none": {
        "en": "No price list saved yet. Send it like this:\n*pricelist: Rice 25kg ₹1,150, Sugar 50kg ₹2,100*",
        "hi": "अभी कोई रेट लिस्ट सेव नहीं है। ऐसे भेजें:\n*pricelist: Rice 25kg ₹1,150, Sugar 50kg ₹2,100*",
        "ta": "இன்னும் விலைப் பட்டியல் சேமிக்கவில்லை. இப்படி அனுப்பவும்:\n*pricelist: Rice 25kg ₹1,150, Sugar 50kg ₹2,100*",
        "te": "ఇంకా ధరల లిస్ట్ సేవ్ కాలేదు. ఇలా పంపండి:\n*pricelist: Rice 25kg ₹1,150, Sugar 50kg ₹2,100*",
    },
    "broadcast_quiet": {
        "en": "Customers don't get promotional messages between 9 pm and 9 am. Please send *send pricelist* after 9 am.",
        "hi": "रात 9 से सुबह 9 बजे तक ग्राहकों को प्रमोशनल मैसेज नहीं जाते। सुबह 9 के बाद *send pricelist* भेजें।",
        "ta": "இரவு 9 முதல் காலை 9 வரை வாடிக்கையாளர்களுக்கு விளம்பரச் செய்திகள் அனுப்பப்படாது. காலை 9-க்குப் பிறகு *send pricelist* அனுப்பவும்.",
        "te": "రాత్రి 9 నుండి ఉదయం 9 వరకు కస్టమర్లకు ప్రమోషనల్ మెసేజ్‌లు వెళ్ళవు. ఉదయం 9 తర్వాత *send pricelist* పంపండి.",
    },
    "broadcast_no_customers": {
        "en": "None of your customers has agreed to WhatsApp messages yet. Save their numbers with *add <name> <phone>*.",
        "hi": "अभी किसी ग्राहक ने WhatsApp मैसेज के लिए हाँ नहीं कहा है। उनके नंबर *add <नाम> <फ़ोन>* से सेव करें।",
        "ta": "இன்னும் எந்த வாடிக்கையாளரும் WhatsApp செய்திகளுக்கு ஒப்புக்கொள்ளவில்லை. *add <பெயர்> <போன்>* மூலம் எண்களைச் சேமிக்கவும்.",
        "te": "ఇంకా ఏ కస్టమర్ WhatsApp మెసేజ్‌లకు ఒప్పుకోలేదు. *add <పేరు> <ఫోన్>* తో నంబర్లు సేవ్ చేయండి.",
    },
    "broadcast_not_in_plan": {
        "en": "Promotional messages are not in your plan. Send *buy offers* (100 for ₹100) or *upgrade* to Pro (50 a month).",
        "hi": "प्रमोशनल मैसेज आपके प्लान में नहीं हैं। *buy offers* (₹100 में 100) या Pro (महीने में 50) के लिए *upgrade* भेजें।",
        "ta": "விளம்பரச் செய்திகள் உங்கள் திட்டத்தில் இல்லை. *buy offers* (₹100-க்கு 100) அல்லது Pro-க்கு (மாதம் 50) மாற *upgrade* அனுப்பவும்.",
        "te": "ప్రమోషనల్ మెసేజ్‌లు మీ ప్లాన్‌లో లేవు. *buy offers* (₹100కి 100) లేదా Pro (నెలకు 50) కోసం *upgrade* పంపండి.",
    },
    "broadcast_limit": {
        "en": "You've used all {limit} promotional messages for this month. They reset on the 1st, or send *buy offers* for 100 more (₹100).",
        "hi": "इस महीने के सभी {limit} प्रमोशनल मैसेज इस्तेमाल हो गए। 1 तारीख को फिर मिलेंगे, या 100 और के लिए *buy offers* (₹100) भेजें।",
        "ta": "இந்த மாதத்துக்கான {limit} விளம்பரச் செய்திகளும் முடிந்தன. 1-ஆம் தேதி மீண்டும் கிடைக்கும், அல்லது மேலும் 100-க்கு *buy offers* (₹100) அனுப்பவும்.",
        "te": "ఈ నెల {limit} ప్రమోషనల్ మెసేజ్‌లు అయిపోయాయి. 1వ తేదీన మళ్ళీ వస్తాయి, లేదా మరో 100 కోసం *buy offers* (₹100) పంపండి.",
    },
    "broadcast_confirm": {
        "en": "Send your price list to {count} customers? This uses {count} of your {left} promotional messages left this month.",
        "hi": "रेट लिस्ट {count} ग्राहकों को भेजें? इससे इस महीने बचे {left} में से {count} प्रमोशनल मैसेज इस्तेमाल होंगे।",
        "ta": "விலைப் பட்டியலை {count} வாடிக்கையாளர்களுக்கு அனுப்பவா? இந்த மாதம் மீதமுள்ள {left}-இல் {count} விளம்பரச் செய்திகள் பயன்படும்.",
        "te": "ధరల లిస్ట్ {count} కస్టమర్లకు పంపాలా? ఈ నెల మిగిలిన {left}లో {count} ప్రమోషనల్ మెసేజ్‌లు వాడబడతాయి.",
    },
    "broadcast_partial": {
        "en": "\n(You have {total} customers on WhatsApp; only the {count} you messaged most recently will get it.)",
        "hi": "\n(WhatsApp पर आपके {total} ग्राहक हैं; सिर्फ़ हाल के {count} ग्राहकों को जाएगी।)",
        "ta": "\n(WhatsApp-இல் உங்களுக்கு {total} வாடிக்கையாளர்கள்; சமீபத்திய {count} பேருக்கு மட்டும் செல்லும்.)",
        "te": "\n(WhatsAppలో మీకు {total} కస్టమర్లు ఉన్నారు; ఇటీవలి {count} మందికి మాత్రమే వెళ్తుంది.)",
    },
    "broadcast_sent": {
        "en": "📣 Price list sent to {count} customers.", "hi": "📣 रेट लिस्ट {count} ग्राहकों को भेज दी।",
        "ta": "📣 விலைப் பட்டியல் {count} வாடிக்கையாளர்களுக்கு அனுப்பப்பட்டது.",
        "te": "📣 ధరల లిస్ట్ {count} కస్టమర్లకు పంపబడింది.",
    },
    # ---------------- leads ----------------
    "help_leads": {
        "en": "\n\n*Enquiries (leads)*\n• *lead Suresh 9876543210 wants 2BHK* — save an enquiry; I'll remind you tomorrow 10 am\n• *leads* — open enquiries · *follow Suresh friday 11am* — next follow-up\n• *won Suresh* — became a customer · *lost Suresh* — close it",
        "hi": "\n\n*पूछताछ (लीड)*\n• *lead Suresh 9876543210 wants 2BHK* — पूछताछ सेव करें; कल सुबह 10 बजे याद दिलाऊँगा\n• *leads* — खुली पूछताछ · *follow Suresh friday 11am* — अगला फ़ॉलो-अप\n• *won Suresh* — ग्राहक बन गए · *lost Suresh* — बंद करें",
        "ta": "\n\n*விசாரணைகள் (லீட்)*\n• *lead Suresh 9876543210 wants 2BHK* — விசாரணையைச் சேமிக்க; நாளை காலை 10 மணிக்கு நினைவூட்டுவேன்\n• *leads* — திறந்த விசாரணைகள் · *follow Suresh friday 11am* — அடுத்த தொடர்பு\n• *won Suresh* — வாடிக்கையாளர் ஆனார் · *lost Suresh* — மூட",
        "te": "\n\n*ఎంక్వైరీలు (లీడ్స్)*\n• *lead Suresh 9876543210 wants 2BHK* — ఎంక్వైరీ సేవ్ చేయండి; రేపు ఉదయం 10కి గుర్తు చేస్తాను\n• *leads* — ఓపెన్ ఎంక్వైరీలు · *follow Suresh friday 11am* — తదుపరి ఫాలో-అప్\n• *won Suresh* — కస్టమర్ అయ్యారు · *lost Suresh* — మూసివేయండి",
    },
    "lead_saved": {
        "en": "✅ Enquiry saved: {name}. I'll remind you to follow up {when}.",
        "hi": "✅ पूछताछ सेव: {name}। {when} फ़ॉलो-अप की याद दिलाऊँगा।",
        "ta": "✅ விசாரணை சேமிக்கப்பட்டது: {name}. {when} தொடர்புகொள்ள நினைவூட்டுவேன்.",
        "te": "✅ ఎంక్వైరీ సేవ్ అయింది: {name}. {when} ఫాలో-అప్ గుర్తు చేస్తాను.",
    },
    "lead_exists": {
        "en": "{name} is already an open enquiry. Send *follow {name} <when>* to set the next follow-up.",
        "hi": "{name} पहले से खुली पूछताछ है। अगला फ़ॉलो-अप तय करने के लिए *follow {name} <कब>* भेजें।",
        "ta": "{name} ஏற்கனவே திறந்த விசாரணை. அடுத்த தொடர்புக்கு *follow {name} <எப்போது>* அனுப்பவும்.",
        "te": "{name} ఇప్పటికే ఓపెన్ ఎంక్వైరీ. తదుపరి ఫాలో-అప్ కోసం *follow {name} <ఎప్పుడు>* పంపండి.",
    },
    "leads_none": {
        "en": "No open enquiries. Save one with *lead <name> <phone> <note>*.",
        "hi": "कोई खुली पूछताछ नहीं। *lead <नाम> <फ़ोन> <नोट>* से सेव करें।",
        "ta": "திறந்த விசாரணைகள் இல்லை. *lead <பெயர்> <போன்> <குறிப்பு>* மூலம் சேமிக்கவும்.",
        "te": "ఓపెన్ ఎంక్వైరీలు లేవు. *lead <పేరు> <ఫోన్> <నోట్>* తో సేవ్ చేయండి.",
    },
    "leads_header": {"en": "*Open enquiries ({count})*", "hi": "*खुली पूछताछ ({count})*",
                     "ta": "*திறந்த விசாரணைகள் ({count})*", "te": "*ఓపెన్ ఎంక్వైరీలు ({count})*"},
    "lead_next": {"en": " · next: {when}", "hi": " · अगला: {when}", "ta": " · அடுத்து: {when}", "te": " · తదుపరి: {when}"},
    "lead_follow_set": {
        "en": "⏰ I'll remind you to follow up with {name} {when}.",
        "hi": "⏰ {when} {name} से फ़ॉलो-अप की याद दिलाऊँगा।",
        "ta": "⏰ {when} {name}-ஐத் தொடர்புகொள்ள நினைவூட்டுவேன்.",
        "te": "⏰ {when} {name}తో ఫాలో-అప్ గుర్తు చేస్తాను.",
    },
    "lead_due": {
        "en": "📞 Follow up with {name} (+{phone}){note}. Then send *won {name}*, *lost {name}* or *follow {name} <when>*.",
        "hi": "📞 {name} (+{phone}) से फ़ॉलो-अप करें{note}। फिर *won {name}*, *lost {name}* या *follow {name} <कब>* भेजें।",
        "ta": "📞 {name} (+{phone}) உடன் தொடர்புகொள்ளவும்{note}. பிறகு *won {name}*, *lost {name}* அல்லது *follow {name} <எப்போது>* அனுப்பவும்.",
        "te": "📞 {name} (+{phone})తో ఫాలో-అప్ చేయండి{note}. తర్వాత *won {name}*, *lost {name}* లేదా *follow {name} <ఎప్పుడు>* పంపండి.",
    },
    "lead_won": {
        "en": "🎉 {name} is now a customer. Record sales as usual, e.g. *{name} 5000*.",
        "hi": "🎉 {name} अब ग्राहक हैं। हमेशा की तरह लिखें, जैसे *{name} 5000*।",
        "ta": "🎉 {name} இப்போது வாடிக்கையாளர். வழக்கம்போல் பதிவு செய்யவும், உ.தா. *{name} 5000*.",
        "te": "🎉 {name} ఇప్పుడు కస్టమర్. ఎప్పటిలాగే రాయండి, ఉదా. *{name} 5000*.",
    },
    "lead_lost": {
        "en": "Closed the enquiry from {name}. Follow-ups cancelled.",
        "hi": "{name} की पूछताछ बंद की। फ़ॉलो-अप रद्द।",
        "ta": "{name} விசாரணை மூடப்பட்டது. நினைவூட்டல்கள் ரத்து.",
        "te": "{name} ఎంక్వైరీ మూసివేయబడింది. ఫాలో-అప్‌లు రద్దు.",
    },
    "lead_not_found": {
        "en": "No open enquiry called {name}. Send *leads* to see them.",
        "hi": "{name} नाम की कोई खुली पूछताछ नहीं। देखने के लिए *leads* भेजें।",
        "ta": "{name} என்ற திறந்த விசாரணை இல்லை. பார்க்க *leads* அனுப்பவும்.",
        "te": "{name} పేరుతో ఓపెన్ ఎంక్వైరీ లేదు. చూడటానికి *leads* పంపండి.",
    },
    "lead_ambiguous": {
        "en": "More than one enquiry matches: {names}. Please use the full name.",
        "hi": "एक से ज़्यादा पूछताछ मिलीं: {names}। पूरा नाम लिखें।",
        "ta": "ஒன்றுக்கு மேற்பட்ட விசாரணைகள் பொருந்துகின்றன: {names}. முழுப் பெயரைப் பயன்படுத்தவும்.",
        "te": "ఒకటి కంటే ఎక్కువ ఎంక్వైరీలు సరిపోతున్నాయి: {names}. పూర్తి పేరు వాడండి.",
    },
    "ai_limit": {
        "en": "Sorry, I didn't understand that, and this month's smart-help limit is used up, so please use the plain commands. Send *help* to see them.",
        "hi": "माफ़ कीजिए, समझ नहीं पाया और इस महीने की स्मार्ट-मदद सीमा पूरी हो गई है, इसलिए सीधे कमांड इस्तेमाल करें। देखने के लिए *help* भेजें।",
        "ta": "மன்னிக்கவும், புரியவில்லை; இந்த மாத ஸ்மார்ட் உதவி வரம்பு முடிந்தது, எனவே நேரடி கட்டளைகளைப் பயன்படுத்தவும். பார்க்க *help* அனுப்பவும்.",
        "te": "క్షమించండి, అర్థం కాలేదు; ఈ నెల స్మార్ట్ సహాయ పరిమితి అయిపోయింది, కాబట్టి నేరుగా కమాండ్‌లు వాడండి. చూడటానికి *help* పంపండి.",
    },
    "voice_limit": {
        "en": "Voice notes are paused for the rest of this month on your account. Please type your message.",
        "hi": "इस महीने आपके अकाउंट पर वॉइस नोट रुके हुए हैं। कृपया मैसेज टाइप करें।",
        "ta": "இந்த மாதம் உங்கள் கணக்கில் குரல் செய்திகள் நிறுத்தப்பட்டுள்ளன. தயவுசெய்து தட்டச்சு செய்யவும்.",
        "te": "ఈ నెల మీ ఖాతాలో వాయిస్ నోట్లు ఆపబడ్డాయి. దయచేసి మెసేజ్ టైప్ చేయండి.",
    },
    "topup_checkout_offers": {
        "en": "Pay {price} for {units} extra promotional messages this month:\n{url}",
        "hi": "इस महीने {units} और प्रमोशनल मैसेज के लिए {price} भरें:\n{url}",
        "ta": "இந்த மாதம் கூடுதல் {units} விளம்பரச் செய்திகளுக்கு {price} செலுத்தவும்:\n{url}",
        "te": "ఈ నెల అదనంగా {units} ప్రమోషనల్ మెసేజ్‌ల కోసం {price} చెల్లించండి:\n{url}",
    },
    "topup_done_offers": {
        "en": "✅ {units} extra promotional messages added for this month.",
        "hi": "✅ इस महीने के लिए {units} और प्रमोशनल मैसेज जोड़ दिए गए।",
        "ta": "✅ இந்த மாதத்துக்கு கூடுதல் {units} விளம்பரச் செய்திகள் சேர்க்கப்பட்டன.",
        "te": "✅ ఈ నెలకు అదనంగా {units} ప్రమోషనల్ మెసేజ్‌లు జోడించబడ్డాయి.",
    },
    # ---------------- price list on request ----------------
    "pl_share": {
        "en": "📲 Retailers can get this list free any time: they send *PRICE {code}* to this WhatsApp number.{link}\nPrintable QR for your counter: {page}",
        "hi": "📲 रिटेलर यह लिस्ट कभी भी मुफ़्त पा सकते हैं: इस WhatsApp नंबर पर *PRICE {code}* भेजें।{link}\nकाउंटर के लिए प्रिंट करने वाला QR: {page}",
        "ta": "📲 சில்லறை வியாபாரிகள் இந்தப் பட்டியலை எப்போதும் இலவசமாகப் பெறலாம்: இந்த WhatsApp எண்ணுக்கு *PRICE {code}* அனுப்பவும்.{link}\nகவுண்டருக்கான அச்சிடக்கூடிய QR: {page}",
        "te": "📲 రిటైలర్లు ఈ లిస్ట్‌ను ఎప్పుడైనా ఉచితంగా పొందవచ్చు: ఈ WhatsApp నంబర్‌కు *PRICE {code}* పంపండి.{link}\nకౌంటర్ కోసం ప్రింట్ చేసే QR: {page}",
    },
    "pl_reply": {
        "en": "*{shop}: price list* ({date})\n{text}",
        "hi": "*{shop}: रेट लिस्ट* ({date})\n{text}",
        "ta": "*{shop}: விலைப் பட்டியல்* ({date})\n{text}",
        "te": "*{shop}: ధరల లిస్ట్* ({date})\n{text}",
    },
    "pl_none_customer": {
        "en": "{shop} hasn't shared a price list yet. Please contact the shop directly.",
        "hi": "{shop} ने अभी रेट लिस्ट नहीं डाली है। कृपया दुकान से सीधे संपर्क करें।",
        "ta": "{shop} இன்னும் விலைப் பட்டியலைப் பகிரவில்லை. கடையை நேரடியாகத் தொடர்புகொள்ளவும்.",
        "te": "{shop} ఇంకా ధరల లిస్ట్ పెట్టలేదు. దయచేసి షాప్‌ను నేరుగా సంప్రదించండి.",
    },
    "pl_unavailable": {
        "en": "{shop}'s price list isn't available right now. Please contact the shop directly.",
        "hi": "{shop} की रेट लिस्ट अभी उपलब्ध नहीं है। कृपया दुकान से सीधे संपर्क करें।",
        "ta": "{shop} விலைப் பட்டியல் இப்போது கிடைக்கவில்லை. கடையை நேரடியாகத் தொடர்புகொள்ளவும்.",
        "te": "{shop} ధరల లిస్ట్ ఇప్పుడు అందుబాటులో లేదు. దయచేసి షాప్‌ను నేరుగా సంప్రదించండి.",
    },
    "pl_subscribe_q": {
        "en": "Would you like {shop} to send you new price lists and offers on WhatsApp? You can reply STOP any time.",
        "hi": "क्या आप चाहते हैं कि {shop} आपको नई रेट लिस्ट और ऑफ़र WhatsApp पर भेजे? कभी भी STOP भेजकर बंद कर सकते हैं।",
        "ta": "{shop} புதிய விலைப் பட்டியல்கள் மற்றும் சலுகைகளை WhatsApp-இல் அனுப்ப வேண்டுமா? எப்போது வேண்டுமானாலும் STOP அனுப்பலாம்.",
        "te": "{shop} కొత్త ధరల లిస్ట్‌లు, ఆఫర్లు WhatsAppలో పంపాలా? ఎప్పుడైనా STOP పంపి ఆపవచ్చు.",
    },
    "pl_yes_btn": {"en": "Yes, send updates", "hi": "हाँ, भेजें", "ta": "ஆம், அனுப்பவும்", "te": "అవును, పంపండి"},
    "pl_no_btn": {"en": "No, thanks", "hi": "नहीं, धन्यवाद", "ta": "வேண்டாம், நன்றி", "te": "వద్దు, ధన్యవాదాలు"},
    "pl_subscribed": {
        "en": "✅ Done. You'll get {shop}'s price updates here. Send STOP any time to stop.",
        "hi": "✅ हो गया। {shop} की रेट अपडेट यहाँ मिलेंगी। बंद करने के लिए कभी भी STOP भेजें।",
        "ta": "✅ முடிந்தது. {shop} விலை புதுப்பிப்புகள் இங்கே வரும். நிறுத்த எப்போதும் STOP அனுப்பவும்.",
        "te": "✅ అయింది. {shop} ధరల అప్‌డేట్‌లు ఇక్కడ వస్తాయి. ఆపడానికి ఎప్పుడైనా STOP పంపండి.",
    },
    "pl_no_thanks": {
        "en": "OK, no updates. Send PRICE with the shop code whenever you want the latest list.",
        "hi": "ठीक है, कोई अपडेट नहीं। जब भी नई लिस्ट चाहिए, दुकान कोड के साथ PRICE भेजें।",
        "ta": "சரி, புதுப்பிப்புகள் இல்லை. சமீபத்திய பட்டியல் வேண்டும்போது கடைக் குறியீட்டுடன் PRICE அனுப்பவும்.",
        "te": "సరే, అప్‌డేట్‌లు లేవు. తాజా లిస్ట్ కావాలంటే షాప్ కోడ్‌తో PRICE పంపండి.",
    },
    "pl_new_lead": {
        "en": "🆕 {name} (+{phone}) asked for your price list. Saved as an enquiry: *leads* to see it.",
        "hi": "🆕 {name} (+{phone}) ने आपकी रेट लिस्ट माँगी। पूछताछ में सेव किया: देखने के लिए *leads* भेजें।",
        "ta": "🆕 {name} (+{phone}) உங்கள் விலைப் பட்டியலைக் கேட்டார். விசாரணையாகச் சேமிக்கப்பட்டது: பார்க்க *leads*.",
        "te": "🆕 {name} (+{phone}) మీ ధరల లిస్ట్ అడిగారు. ఎంక్వైరీగా సేవ్ చేశాను: చూడటానికి *leads*.",
    },
    "pl_lead_note": {"en": "asked for price list", "hi": "रेट लिस्ट माँगी", "ta": "விலைப் பட்டியல் கேட்டார்",
                     "te": "ధరల లిస్ట్ అడిగారు"},
    # ---- offers (Promote): customer sends OFFER <code> ----
    "offer_reply": {
        "en": "🎉 *{shop}*\n{text}\n\nThe shop will contact you soon.",
        "hi": "🎉 *{shop}*\n{text}\n\nदुकान जल्द आपसे संपर्क करेगी।",
        "ta": "🎉 *{shop}*\n{text}\n\nகடை விரைவில் உங்களைத் தொடர்புகொள்ளும்.",
        "te": "🎉 *{shop}*\n{text}\n\nషాప్ త్వరలో మిమ్మల్ని సంప్రదిస్తుంది.",
    },
    "offer_unavailable": {
        "en": "This offer from {shop} isn't available right now. Please contact the shop directly.",
        "hi": "{shop} का यह ऑफ़र अभी उपलब्ध नहीं है। कृपया दुकान से सीधे संपर्क करें।",
        "ta": "{shop} இந்தச் சலுகை இப்போது கிடைக்கவில்லை. கடையை நேரடியாகத் தொடர்புகொள்ளவும்.",
        "te": "{shop} ఈ ఆఫర్ ఇప్పుడు అందుబాటులో లేదు. దయచేసి షాప్‌ను నేరుగా సంప్రదించండి.",
    },
    "offer_new_lead": {
        "en": "🎯 New enquiry! {name} (+{phone}) asked about your offer \"{title}\". Call or message them today.",
        "hi": "🎯 नई पूछताछ! {name} (+{phone}) ने आपके ऑफ़र \"{title}\" के बारे में पूछा। आज ही संपर्क करें।",
        "ta": "🎯 புதிய விசாரணை! {name} (+{phone}) உங்கள் சலுகை \"{title}\" பற்றிக் கேட்டார். இன்றே தொடர்புகொள்ளுங்கள்.",
        "te": "🎯 కొత్త విచారణ! {name} (+{phone}) మీ ఆఫర్ \"{title}\" గురించి అడిగారు. ఈరోజే సంప్రదించండి.",
    },

    "web_login_alert": {
        "en": "🔐 New login to your BizSaathi web app ({who}). Not you? Open the app → Menu → Log out on all phones.",
        "hi": "🔐 आपके BizSaathi वेब ऐप में नया लॉगिन ({who})। आप नहीं थे? ऐप → मेनू → सभी फ़ोन से लॉग आउट।",
        "ta": "🔐 உங்கள் BizSaathi வெப் ஆப்பில் புதிய உள்நுழைவு ({who}). நீங்கள் இல்லையா? ஆப் → மெனு → எல்லா போன்களிலும் வெளியேறு.",
        "te": "🔐 మీ BizSaathi వెబ్ యాప్‌లో కొత్త లాగిన్ ({who}). మీరు కాదా? యాప్ → మెనూ → అన్ని ఫోన్లలో లాగ్ అవుట్.",
    },

    # ---------------- growth (app/bot/growth.py) ----------------
    "fest_christmas": {"en": "Christmas", "hi": "क्रिसमस", "ta": "கிறிஸ்துமஸ்", "te": "క్రిస్మస్"},
    "fest_newyear": {"en": "New Year", "hi": "नया साल", "ta": "புத்தாண்டு", "te": "కొత్త సంవత్సరం"},
    "fest_pongal": {"en": "Pongal", "hi": "पोंगल", "ta": "பொங்கல்", "te": "పొంగల్"},
    "fest_sankranti": {"en": "Sankranti", "hi": "मकर संक्रांति", "ta": "சங்கராந்தி", "te": "సంక్రాంతి"},
    "fest_republic": {"en": "Republic Day", "hi": "गणतंत्र दिवस", "ta": "குடியரசு தினம்", "te": "గణతంత్ర దినోత్సవం"},
    "fest_eid": {"en": "Eid", "hi": "ईद", "ta": "ரம்ஜான்", "te": "రంజాన్"},
    "fest_holi": {"en": "Holi", "hi": "होली", "ta": "ஹோலி", "te": "హోలీ"},
    "fest_ugadi": {"en": "Ugadi", "hi": "उगादी", "ta": "யுகாதி", "te": "ఉగాది"},
    "fest_independence": {"en": "Independence Day", "hi": "स्वतंत्रता दिवस", "ta": "சுதந்திர தினம்",
                          "te": "స్వాతంత్ర్య దినోత్సవం"},
    "fest_rakhi": {"en": "Raksha Bandhan", "hi": "रक्षाबंधन", "ta": "ரக்ஷா பந்தன்", "te": "రాఖీ పండుగ"},
    "fest_ganesh": {"en": "Ganesh Chaturthi", "hi": "गणेश चतुर्थी", "ta": "விநாயகர் சதுர்த்தி", "te": "వినాయక చవితి"},
    "fest_dussehra": {"en": "Dussehra", "hi": "दशहरा", "ta": "ஆயுத பூஜை", "te": "దసరా"},
    "fest_diwali": {"en": "Diwali", "hi": "दीवाली", "ta": "தீபாவளி", "te": "దీపావళి"},
    "fest_title": {"en": "{fest} offer", "hi": "{fest} ऑफ़र", "ta": "{fest} சலுகை", "te": "{fest} ఆఫర్"},
    "fest_text": {
        "en": "Celebrate {fest} with {shop}! Visit us this week for your festival shopping.",
        "hi": "{shop} के साथ {fest} मनाइए! त्योहार की ख़रीदारी के लिए इस हफ़्ते ज़रूर आइए।",
        "ta": "{shop} உடன் {fest} கொண்டாடுங்கள்! பண்டிகை ஷாப்பிங்கிற்கு இந்த வாரம் வாருங்கள்.",
        "te": "{shop}తో {fest} జరుపుకోండి! పండుగ షాపింగ్ కోసం ఈ వారం రండి.",
    },
    "fest_ready": {
        "en": "🪔 {fest} is on {date}. I've drafted a festival offer for you. Add your discount, make the poster and "
              "send it to your customers: {link}",
        "hi": "🪔 {fest} {date} को है। मैंने आपके लिए त्योहार का ऑफ़र तैयार किया है। अपनी छूट जोड़ें, पोस्टर बनाएँ और "
              "ग्राहकों को भेजें: {link}",
        "ta": "🪔 {fest} {date} அன்று. உங்களுக்காக ஒரு பண்டிகைச் சலுகையைத் தயார் செய்துள்ளேன். உங்கள் தள்ளுபடியைச் "
              "சேர்த்து, போஸ்டர் செய்து வாடிக்கையாளர்களுக்கு அனுப்புங்கள்: {link}",
        "te": "🪔 {fest} {date}న. మీ కోసం పండుగ ఆఫర్ సిద్ధం చేశాను. మీ డిస్కౌంట్ జోడించి, పోస్టర్ చేసి "
              "కస్టమర్లకు పంపండి: {link}",
    },
    "auto_call": {
        "en": "📞 {name} (+{phone}) still owes {amount} ({days} days) after 2 reminders. A phone call works best now.",
        "hi": "📞 {name} (+{phone}) पर 2 रिमाइंडर के बाद भी {amount} बकाया है ({days} दिन)। अब फ़ोन करना सबसे अच्छा है।",
        "ta": "📞 2 நினைவூட்டல்களுக்குப் பிறகும் {name} (+{phone}) {amount} நிலுவை ({days} நாட்கள்). இப்போது போன் "
              "செய்வதே சிறந்தது.",
        "te": "📞 2 రిమైండర్ల తర్వాత కూడా {name} (+{phone}) {amount} బాకీ ఉన్నారు ({days} రోజులు). ఇప్పుడు ఫోన్ "
              "చేయడం మంచిది.",
    },
    "reorder_alert": {
        "en": "🔁 {n} regular customer(s) usually buy around now: {names}. Send them a 'your usual order?' "
              "message from the app: {link}",
        "hi": "🔁 {n} रेगुलर ग्राहक आमतौर पर इन दिनों ख़रीदते हैं: {names}। ऐप से उन्हें 'आपका रेगुलर सामान?' "
              "मैसेज भेजें: {link}",
        "ta": "🔁 {n} வழக்கமான வாடிக்கையாளர்கள் பொதுவாக இந்த நேரத்தில் வாங்குவார்கள்: {names}. ஆப்பில் இருந்து "
              "'உங்கள் வழக்கமான ஆர்டர்?' செய்தி அனுப்புங்கள்: {link}",
        "te": "🔁 {n} రెగ్యులర్ కస్టమర్లు సాధారణంగా ఈ సమయంలో కొంటారు: {names}. యాప్ నుండి 'మీ రెగ్యులర్ ఆర్డర్?' "
              "మెసేజ్ పంపండి: {link}",
    },
    "lead_reply_nudge": {
        "en": "⏰ {name} (+{phone}) asked about your shop 2 hours ago. Have you replied? Quick replies win more "
              "customers. Then set a follow-up date or mark it won/lost in the app.",
        "hi": "⏰ {name} (+{phone}) ने 2 घंटे पहले आपकी दुकान के बारे में पूछा था। क्या आपने जवाब दिया? जल्दी जवाब "
              "देने से ज़्यादा ग्राहक बनते हैं। फिर ऐप में फ़ॉलो-अप तारीख़ रखें या won/lost करें।",
        "ta": "⏰ {name} (+{phone}) 2 மணி நேரத்துக்கு முன் உங்கள் கடையைப் பற்றிக் கேட்டார். பதில் அனுப்பினீர்களா? "
              "விரைவான பதில் அதிக வாடிக்கையாளர்களைத் தரும். பிறகு ஆப்பில் தேதி வைக்கவும் அல்லது won/lost செய்யவும்.",
        "te": "⏰ {name} (+{phone}) 2 గంటల క్రితం మీ షాప్ గురించి అడిగారు. రిప్లై ఇచ్చారా? త్వరగా రిప్లై ఇస్తే "
              "ఎక్కువ కస్టమర్లు వస్తారు. తర్వాత యాప్‌లో ఫాలో-అప్ తేదీ పెట్టండి లేదా won/lost చేయండి.",
    },
    "offer_share": {
        "en": "👫 Share this offer with friends: {link}",
        "hi": "👫 यह ऑफ़र दोस्तों के साथ शेयर करें: {link}",
        "ta": "👫 இந்தச் சலுகையை நண்பர்களுடன் பகிருங்கள்: {link}",
        "te": "👫 ఈ ఆఫర్‌ను స్నేహితులతో షేర్ చేయండి: {link}",
    },
    "offer_new_lead_ref": {
        "en": "🎯 New enquiry from a referral! {name} (+{phone}) asked about \"{title}\". {by} shared your offer "
              "with them. Contact them today, and maybe thank {by} too.",
        "hi": "🎯 रेफ़रल से नई पूछताछ! {name} (+{phone}) ने \"{title}\" के बारे में पूछा। {by} ने आपका ऑफ़र उन्हें "
              "भेजा था। आज ही संपर्क करें, और {by} को भी धन्यवाद कहें।",
        "ta": "🎯 பரிந்துரை மூலம் புதிய விசாரணை! {name} (+{phone}) \"{title}\" பற்றிக் கேட்டார். {by} உங்கள் "
              "சலுகையை அவருக்குப் பகிர்ந்தார். இன்றே தொடர்புகொள்ளுங்கள், {by}-க்கும் நன்றி சொல்லுங்கள்.",
        "te": "🎯 రెఫరల్ ద్వారా కొత్త విచారణ! {name} (+{phone}) \"{title}\" గురించి అడిగారు. {by} మీ ఆఫర్‌ను "
              "వారికి షేర్ చేశారు. ఈరోజే సంప్రదించండి, {by}కి కూడా ధన్యవాదాలు చెప్పండి.",
    },
    "wk_head": {"en": "📊 *Your week*", "hi": "📊 *आपका हफ़्ता*", "ta": "📊 *உங்கள் வாரம்*", "te": "📊 *మీ వారం*"},
    "wk_numbers": {
        "en": "Enquiries: {enquiries} · Became customers: {won} · New customers: {new} · Collected: {collected}",
        "hi": "पूछताछ: {enquiries} · ग्राहक बने: {won} · नए ग्राहक: {new} · वसूली: {collected}",
        "ta": "விசாரணைகள்: {enquiries} · வாடிக்கையாளர் ஆனவர்கள்: {won} · புதிய வாடிக்கையாளர்கள்: {new} · "
              "வசூல்: {collected}",
        "te": "విచారణలు: {enquiries} · కస్టమర్లు అయినవారు: {won} · కొత్త కస్టమర్లు: {new} · వసూలు: {collected}",
    },
    "wk_referrals": {
        "en": "👫 Friends sent by your customers: {n}",
        "hi": "👫 आपके ग्राहकों के भेजे दोस्त: {n}",
        "ta": "👫 உங்கள் வாடிக்கையாளர்கள் அனுப்பிய நண்பர்கள்: {n}",
        "te": "👫 మీ కస్టమర్లు పంపిన స్నేహితులు: {n}",
    },
    "wk_best": {
        "en": "🏆 Best offer: \"{title}\": {enquiries} enquiries, {won} became customers.",
        "hi": "🏆 सबसे अच्छा ऑफ़र: \"{title}\": {enquiries} पूछताछ, {won} ग्राहक बने।",
        "ta": "🏆 சிறந்த சலுகை: \"{title}\": {enquiries} விசாரணைகள், {won} வாடிக்கையாளர் ஆனார்கள்.",
        "te": "🏆 ఉత్తమ ఆఫర్: \"{title}\": {enquiries} విచారణలు, {won} కస్టమర్లు అయ్యారు.",
    },
    "wk_tip_winback": {
        "en": "💡 {n} customers haven't bought in 30 days. Send them an offer: Promote → 'Customers who stopped coming'.",
        "hi": "💡 {n} ग्राहकों ने 30 दिन से कुछ नहीं ख़रीदा। उन्हें ऑफ़र भेजें: प्रचार → 'जो ग्राहक आना बंद कर गए'।",
        "ta": "💡 {n} வாடிக்கையாளர்கள் 30 நாட்களாக வாங்கவில்லை. அவர்களுக்குச் சலுகை அனுப்புங்கள்: விளம்பரம் → "
              "'வருவதை நிறுத்திய வாடிக்கையாளர்கள்'.",
        "te": "💡 {n} కస్టమర్లు 30 రోజులుగా కొనలేదు. వారికి ఆఫర్ పంపండి: ప్రచారం → 'రావడం ఆపేసిన కస్టమర్లు'.",
    },
    "wk_tip_repeat": {
        "en": "💡 \"{title}\" worked. Send it again or make a similar offer this week.",
        "hi": "💡 \"{title}\" से फ़ायदा हुआ। इस हफ़्ते फिर भेजें या ऐसा ही ऑफ़र बनाएँ।",
        "ta": "💡 \"{title}\" பலன் தந்தது. இந்த வாரம் மீண்டும் அனுப்புங்கள் அல்லது இதுபோன்ற சலுகை செய்யுங்கள்.",
        "te": "💡 \"{title}\" పని చేసింది. ఈ వారం మళ్ళీ పంపండి లేదా ఇలాంటి ఆఫర్ చేయండి.",
    },
    "wk_tip_try": {
        "en": "💡 Try one offer this week: open Promote in the app, it takes 2 minutes.",
        "hi": "💡 इस हफ़्ते एक ऑफ़र आज़माएँ: ऐप में प्रचार खोलें, 2 मिनट लगते हैं।",
        "ta": "💡 இந்த வாரம் ஒரு சலுகையை முயற்சிக்கவும்: ஆப்பில் விளம்பரம் திறக்கவும், 2 நிமிடம் போதும்.",
        "te": "💡 ఈ వారం ఒక ఆఫర్ ప్రయత్నించండి: యాప్‌లో ప్రచారం తెరవండి, 2 నిమిషాలు చాలు.",
    },

    "photo_needs_ai": {
        "en": "I couldn't read this photo for free, and AI reading isn't switched on yet. Send a clearer photo of a printed bill, the Excel or PDF from your billing software (read free), or type the bill — for example *bill Ramesh: rice 2x60*.",
        "hi": "यह फ़ोटो मुफ़्त में नहीं पढ़ी जा सकी, और AI रीडिंग अभी चालू नहीं है। छपे बिल की साफ़ फ़ोटो, अपने बिलिंग सॉफ़्टवेयर का Excel या PDF भेजें (मुफ़्त पढ़ा जाता है), या बिल टाइप करें — जैसे *bill रमेश: चावल 2x60*।",
        "ta": "இந்தப் புகைப்படத்தை இலவசமாகப் படிக்க முடியவில்லை, AI வாசிப்பு இன்னும் இயக்கப்படவில்லை. அச்சிட்ட பில்லின் தெளிவான புகைப்படம், உங்கள் பில்லிங் மென்பொருளின் Excel அல்லது PDF-ஐ அனுப்பவும் (இலவசமாகப் படிக்கப்படும்), அல்லது பில்லைத் தட்டச்சு செய்யவும் — எ.கா. *bill ரமேஷ்: அரிசி 2x60*.",
        "te": "ఈ ఫోటోను ఉచితంగా చదవలేకపోయాను, AI రీడింగ్ ఇంకా ఆన్ కాలేదు. ముద్రించిన బిల్లు స్పష్టమైన ఫోటో, మీ బిల్లింగ్ సాఫ్ట్‌వేర్ Excel లేదా PDF పంపండి (ఉచితంగా చదవబడుతుంది), లేదా బిల్లు టైప్ చేయండి — ఉదా. *bill రమేష్: బియ్యం 2x60*.",
    },
    "doc_ai_limit": {
        "en": "This month's {n} AI photo reads are used up. Excel and PDF bills are still read free; or type the bill. Send *plan* to see your plan.",
        "hi": "इस महीने की {n} AI फ़ोटो रीडिंग पूरी हो गई। Excel और PDF बिल अब भी मुफ़्त पढ़े जाएँगे; या बिल टाइप करें। अपना प्लान देखने के लिए *plan* भेजें।",
        "ta": "இந்த மாதத்தின் {n} AI புகைப்பட வாசிப்புகள் முடிந்தன. Excel, PDF பில்கள் இன்னும் இலவசமாகப் படிக்கப்படும்; அல்லது பில்லைத் தட்டச்சு செய்யவும். உங்கள் திட்டத்தைப் பார்க்க *plan* அனுப்பவும்.",
        "te": "ఈ నెల {n} AI ఫోటో రీడింగ్‌లు అయిపోయాయి. Excel, PDF బిల్లులు ఇంకా ఉచితంగా చదవబడతాయి; లేదా బిల్లు టైప్ చేయండి. మీ ప్లాన్ చూడటానికి *plan* పంపండి.",
    },
    "card_new_member": {
        "en": "🎁 {name} (+{phone}) joined your offers list from your visiting card. Your next offer from Promote will reach them.",
        "hi": "🎁 {name} (+{phone}) आपके विज़िटिंग कार्ड से आपकी ऑफ़र लिस्ट में जुड़े। प्रमोट से आपका अगला ऑफ़र उन्हें मिलेगा।",
        "ta": "🎁 {name} (+{phone}) உங்கள் விசிட்டிங் கார்டு மூலம் சலுகைப் பட்டியலில் சேர்ந்தார். Promote-இலிருந்து உங்கள் அடுத்த சலுகை அவருக்குச் செல்லும்.",
        "te": "🎁 {name} (+{phone}) మీ విజిటింగ్ కార్డ్ నుండి మీ ఆఫర్ల జాబితాలో చేరారు. ప్రమోట్ నుండి మీ తర్వాతి ఆఫర్ వారికి చేరుతుంది.",
    },
    "card_new_lead": {
        "en": "📇 New enquiry from your visiting card! {name} (+{phone}) — {what}. Call or message them soon.",
        "hi": "📇 आपके विज़िटिंग कार्ड से नई पूछताछ! {name} (+{phone}) — {what}। जल्द कॉल या मैसेज करें।",
        "ta": "📇 உங்கள் விசிட்டிங் கார்டு மூலம் புதிய விசாரணை! {name} (+{phone}) — {what}. விரைவில் அழையுங்கள் அல்லது செய்தி அனுப்புங்கள்.",
        "te": "📇 మీ విజిటింగ్ కార్డ్ నుండి కొత్త విచారణ! {name} (+{phone}) — {what}. త్వరగా కాల్ లేదా మెసేజ్ చేయండి.",
    },
    "ref_reward_inviter": {
        "en": "🎁 {shop} joined BizSaathi with your invite and has paid for a plan. {days} free days are added to your plan. Thank you!",
        "hi": "🎁 {shop} आपके न्योते से BizSaathi से जुड़े और प्लान ले लिया। आपके प्लान में {days} दिन मुफ़्त जोड़ दिए गए हैं। धन्यवाद!",
        "ta": "🎁 உங்கள் அழைப்பின் மூலம் {shop} BizSaathi-ல் சேர்ந்து திட்டத்துக்குப் பணம் செலுத்தியுள்ளனர். உங்கள் திட்டத்தில் {days} நாள் இலவசமாகச் சேர்க்கப்பட்டது. நன்றி!",
        "te": "🎁 మీ ఆహ్వానంతో {shop} BizSaathi లో చేరి ప్లాన్ తీసుకున్నారు. మీ ప్లాన్‌కు {days} రోజులు ఉచితంగా జోడించాం. ధన్యవాదాలు!",
    },
    "ref_reward_joined": {
        "en": "🎁 You joined with a shop's invite, so {days} free days are added to your plan.",
        "hi": "🎁 आप एक दुकान के न्योते से जुड़े, इसलिए आपके प्लान में {days} दिन मुफ़्त जोड़ दिए गए हैं।",
        "ta": "🎁 ஒரு கடையின் அழைப்பின் மூலம் சேர்ந்ததால் உங்கள் திட்டத்தில் {days} நாள் இலவசமாகச் சேர்க்கப்பட்டது.",
        "te": "🎁 ఒక షాప్ ఆహ్వానంతో చేరినందుకు మీ ప్లాన్‌కు {days} రోజులు ఉచితంగా జోడించాం.",
    },
}
