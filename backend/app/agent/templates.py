"""Pre-audited immutable multilingual templates (EN, HI Devanagari, Hinglish, TA Tamil)."""
from __future__ import annotations

from typing import Any

LANGS = ("en", "hi", "hinglish", "ta")

SLOT_LABELS = {
    "morning": {"en": "morning", "hi": "सुबह", "hinglish": "subah", "ta": "காலை"},
    "afternoon": {"en": "afternoon", "hi": "दोपहर", "hinglish": "dopahar", "ta": "மதியம்"},
    "evening": {"en": "evening", "hi": "शाम", "hinglish": "shaam", "ta": "மாலை"},
}

TEMPLATES: dict[str, dict[str, str]] = {
    "open_CUSTOMER_NOT_REACHABLE": {
        "en": "Hi {name}, we tried delivering your {brand} COD order ({awb}, ₹{cod}) but couldn't reach you. When can we re-attempt delivery (morning/afternoon/evening, today to 3 days ahead)?",
        "hi": "नमस्ते {name}, आपका {brand} COD ऑर्डर ({awb}, ₹{cod}) डिलीवर करने की कोशिश की गई लेकिन आपसे संपर्क नहीं हो पाया। कृपया नया समय बताएं (सुबह/दोपहर/शाम, आज से 3 दिनों के भीतर)।",
        "hinglish": "Hi {name}, aapka {brand} COD order ({awb}, ₹{cod}) deliver karne ki koshish ki thi par contact nahi ho paya. Kab re-attempt karein (subah/dopahar/shaam, aaj se 3 din ke andar)?",
        "ta": "வணக்கம் {name}, உங்கள் {brand} COD ஆர்டரை ({awb}, ₹{cod}) டெலிவரி செய்ய முயன்றோம், தொடர்பு கொள்ள முடியவில்லை. எப்போது மீண்டும் டெலிவரி செய்யலாம் (காலை/மதியம்/மாலை)?",
    },
    "open_ADDRESS_ISSUE": {
        "en": "Hi {name}, our courier couldn't locate the address for your {brand} order ({awb}). Please share your full house/flat number, a nearby landmark, and the 6-digit pincode.",
        "hi": "नमस्ते {name}, आपके {brand} ऑर्डर ({awb}) का पता अधूरा या गलत है। कृपया मकान/फ्लैट नंबर, नज़दीकी लैंडमार्क और 6 अंकों का पिनकोड भेजें।",
        "hinglish": "Hi {name}, aapke {brand} order ({awb}) ka address unclear tha. Please apna house/flat no, landmark, aur 6-digit pincode share karein.",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டரின் ({awb}) முகவரி சரியாக இல்லை. தயவுசெய்து வீட்டு/பிளாட் எண், அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோடை அனுப்பவும்.",
    },
    "open_FUTURE_DELIVERY_REQUESTED": {
        "en": "Hi {name}, you requested a later delivery for your {brand} order ({awb}). Which day (today to 3 days ahead, except Sunday) and slot (morning/afternoon/evening) works best?",
        "hi": "नमस्ते {name}, आपके {brand} ऑर्डर ({awb}) के लिए आपने बाद में डिलीवरी मांगी थी। कृपया दिन (रविवार छोड़कर आज से 3 दिन के भीतर) और समय (सुबह/दोपहर/शाम) बताएं।",
        "hinglish": "Hi {name}, aapke {brand} order ({awb}) ke liye aapne later delivery request ki thi. Kaun sa din (Sunday chhodkar, aaj se 3 din ke andar) aur slot (subah/dopahar/shaam) theek rahega?",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டருக்கு ({awb}) பின்னர் டெலிவரி கேட்டிருந்தீர்கள். எந்த நாள் (ஞாயிறு தவிர, 3 நாட்களுக்குள்) மற்றும் நேரம் (காலை/மதியம்/மாலை) சரி?",
    },
    "open_COD_NOT_READY": {
        "en": "Hi {name}, cash wasn't ready for your {brand} COD order ({awb}, ₹{cod}). Would you like to switch to prepaid (we'll send a payment link) or schedule a re-attempt slot?",
        "hi": "नमस्ते {name}, आपके {brand} COD ऑर्डर ({awb}, ₹{cod}) के लिए नकद तैयार नहीं था। क्या आप ऑनलाइन (prepaid) भुगतान का लिंक चाहते हैं या दोबारा डिलीवरी का समय चुनें?",
        "hinglish": "Hi {name}, aapke {brand} COD order ({awb}, ₹{cod}) ke liye cash ready nahi tha. Kya aap prepaid online payment link chahte hain ya naya delivery slot schedule karein?",
        "ta": "வணக்கம் {name}, உங்கள் {brand} COD ஆர்டருக்கு ({awb}, ₹{cod}) பணம் தயாராக இல்லை. ஆன்லைன் (prepaid) கட்டண இணைப்பை அனுப்பவா அல்லது மறு டெலிவரி நேரம் குறிக்கவா?",
    },
    "open_CUSTOMER_REFUSED": {
        "en": "Hi {name}, our courier noted you refused your {brand} order ({awb}, ₹{cod}). Would you like to reschedule delivery or confirm returning it (RTO)?",
        "hi": "नमस्ते {name}, कूरियर ने बताया कि आपने {brand} ऑर्डर ({awb}, ₹{cod}) लेने से मना किया। क्या आप इसे दोबारा डिलीवर करवाना चाहते हैं या रिटर्न (RTO) कन्फर्म करें?",
        "hinglish": "Hi {name}, courier ne note kiya ki aapne {brand} order ({awb}, ₹{cod}) refuse kiya. Kya hum re-attempt karein ya return (RTO) confirm karein?",
        "ta": "வணக்கம் {name}, {brand} ஆர்டரை ({awb}, ₹{cod}) நீங்கள் மறுத்ததாக குறிக்கப்பட்டுள்ளது. மீண்டும் டெலிவரி செய்யவா அல்லது ரிட்டர்ன் (RTO) உறுதி செய்யவா?",
    },
    "confirm_reattempt": {
        "en": "{sunday_note}Please confirm: re-attempt delivery on {date} ({slot}). Reply 'Yes, correct' to confirm.",
        "hi": "{sunday_note}कृपया पुष्टि करें: {date} को {slot} में दोबारा डिलीवरी। पुष्टि के लिए 'हाँ, सही है' लिखें।",
        "hinglish": "{sunday_note}Please confirm karein: {date} ko {slot} re-attempt schedule karein? Confirm karne ke liye 'Haan sahi hai' reply karein.",
        "ta": "{sunday_note}உறுதிப்படுத்தவும்: {date} அன்று {slot} மீண்டும் டெலிவரி செய்யவா? உறுதி செய்ய 'ஆம், சரி' என்று அனுப்பவும்.",
    },
    "confirm_address": {
        "en": "Please confirm your updated address: {line1}, landmark: {landmark}, city: {city}, pincode: {pincode}. Reply 'Yes, correct' to confirm.",
        "hi": "कृपया अपना नया पता कन्फर्म करें: {line1}, लैंडमार्क: {landmark}, शहर: {city}, पिनकोड: {pincode}। पुष्टि के लिए 'हाँ, सही है' लिखें।",
        "hinglish": "Please updated address confirm karein: {line1}, landmark: {landmark}, city: {city}, pincode: {pincode}. Confirm karne ke liye 'Haan sahi hai' reply karein.",
        "ta": "புதிய முகவரியை உறுதிப்படுத்தவும்: {line1}, அடையாளம்: {landmark}, நகரம்: {city}, பின்கோடு: {pincode}. உறுதி செய்ய 'ஆம், சரி' என்று அனுப்பவும்.",
    },
    "confirm_prepaid": {
        "en": "Please confirm switching order {awb} (₹{cod}) from COD to Prepaid. We will send an official payment link. Reply 'Yes, correct' to confirm.",
        "hi": "कृपया ऑर्डर {awb} (₹{cod}) को COD से प्रीपेड (ऑनलाइन भुगतान) में बदलने की पुष्टि करें। हम आपको भुगतान लिंक भेजेंगे। 'हाँ, सही है' लिखें।",
        "hinglish": "Please confirm karein: order {awb} (₹{cod}) ko COD se Prepaid switch karein? Payment link bhejenge. Confirm ke liye 'Haan sahi hai' reply karein.",
        "ta": "ஆர்டர் {awb} (₹{cod}) ஐ COD இலிருந்து Prepaid ஆன்லைன் கட்டணமாக மாற்ற உறுதிப்படுத்தவும். கட்டண இணைப்பு அனுப்பப்படும். 'ஆம், சரி' என அனுப்பவும்.",
    },
    "confirm_rto": {
        "en": "Understood. Please confirm you'd like to cancel and return order {awb} to the brand (RTO). Reply 'Yes, correct' to confirm.",
        "hi": "ठीक है। कृपया पुष्टि करें कि आप ऑर्डर {awb} को रद्द करके वापस भेजना (RTO) चाहते हैं। 'हाँ, सही है' लिखें।",
        "hinglish": "Samajh gaye. Please confirm karein ki aap order {awb} cancel/return (RTO) karna chahte hain. Confirm ke liye 'Haan sahi hai' reply karein.",
        "ta": "புரிந்தது. ஆர்டர் {awb} ஐ ரத்து செய்து திருப்பி அனுப்ப (RTO) உறுதிப்படுத்தவும். உறுதி செய்ய 'ஆம், சரி' என அனுப்பவும்.",
    },
    "committed_reattempt": {
        "en": "Done! Your re-attempt delivery is scheduled for {date} ({slot}). Thank you!",
        "hi": "हो गया! आपकी डिलीवरी {date} को {slot} में शेड्यूल कर दी गई है। धन्यवाद!",
        "hinglish": "Done! Aapki re-attempt delivery {date} ko {slot} schedule ho gayi hai. Thank you!",
        "ta": "முடிந்தது! உங்கள் மறு டெலிவரி {date} அன்று {slot} பதிவு செய்யப்பட்டது. நன்றி!",
    },
    "committed_address": {
        "en": "Done! Your delivery address has been updated (pincode {pincode}, serviceable). Our courier will attempt delivery soon.",
        "hi": "हो गया! आपका डिलीवरी पता अपडेट कर दिया गया है (पिनकोड {pincode}, उपलब्ध)। जल्द ही डिलीवरी की जाएगी।",
        "hinglish": "Done! Aapka delivery address update ho gaya hai (pincode {pincode}, serviceable). Jald delivery hogi.",
        "ta": "முடிந்தது! உங்கள் முகவரி புதுப்பிக்கப்பட்டது (பின்கோடு {pincode}, சேவை உள்ளது). விரைவில் டெலிவரி செய்யப்படும்.",
    },
    "committed_prepaid": {
        "en": "Done! Order {awb} has been switched to Prepaid. Your official payment link has been triggered.",
        "hi": "हो गया! ऑर्डर {awb} को प्रीपेड में बदल दिया गया है। भुगतान लिंक भेज दिया गया है।",
        "hinglish": "Done! Order {awb} Prepaid me switch ho gaya hai. Official payment link bhej diya gaya hai.",
        "ta": "முடிந்தது! ஆர்டர் {awb} Prepaid ஆக மாற்றப்பட்டது. கட்டண இணைப்பு அனுப்பப்பட்டுள்ளது.",
    },
    "committed_rto": {
        "en": "Done. We have marked order {awb} for return to origin (RTO). No further delivery attempts will be made.",
        "hi": "हो गया। हमने ऑर्डर {awb} को रिटर्न (RTO) के लिए चिह्नित कर दिया है। आगे कोई डिलीवरी प्रयास नहीं होगा।",
        "hinglish": "Done. Order {awb} ko return (RTO) mark kar diya gaya hai. Aage koi delivery attempt nahi hoga.",
        "ta": "முடிந்தது. ஆர்டர் {awb} ரிட்டர்ன் (RTO) செய்ய குறிக்கப்பட்டுள்ளது. இனி டெலிவரி முயற்சி இருக்காது.",
    },
    "opt_out_confirmed": {
        "en": "You have been opted out. We will not send you any further messages about this delivery.",
        "hi": "आपको संदेश सेवा से हटा दिया गया है। अब इस डिलीवरी के बारे में कोई और संदेश नहीं भेजा जाएगा।",
        "hinglish": "Aapko opt-out kar diya gaya hai. Ab is delivery ke baare mein koi aur message nahi bheja jayega.",
        "ta": "நீங்கள் செய்திகளிலிருந்து விலக்கப்பட்டுள்ளீர்கள். இனி இந்த டெலிவரி குறித்து செய்தி அனுப்பப்படாது.",
    },
    "invalid_pincode_format": {
        "en": "The pincode '{pin}' looks invalid. Please share a valid 6-digit Indian pincode so we can verify serviceability.",
        "hi": "पिनकोड '{pin}' सही नहीं लग रहा है। कृपया सही 6 अंकों का भारतीय पिनकोड भेजें।",
        "hinglish": "Pincode '{pin}' valid nahi hai. Please sahi 6-digit Indian pincode bhejein taaki hum serviceability check kar sakein.",
        "ta": "பின்கோடு '{pin}' தவறாக உள்ளது. தயவுசெய்து சரியான 6 இலக்க பின்கோடை அனுப்பவும்.",
    },
    "unserviceable_pincode": {
        "en": "Sorry, pincode {pin} is currently not serviceable by our courier. Please share another serviceable address/pincode or confirm return (RTO).",
        "hi": "माफ़ कीजिए, पिनकोड {pin} पर अभी हमारी डिलीवरी सेवा उपलब्ध नहीं है। कृपया दूसरा पता/पिनकोड बताएं या रिटर्न (RTO) कन्फर्म करें।",
        "hinglish": "Sorry, pincode {pin} abhi serviceable nahi hai. Please koi dusra serviceable address/pincode dein ya return (RTO) confirm karein.",
        "ta": "மன்னிக்கவும், பின்கோடு {pin} க்கு தற்போது சேவை இல்லை. வேறு முகவரி/பின்கோடு அனுப்பவும் அல்லது ரிட்டர்ன் (RTO) உறுதி செய்யவும்.",
    },
    "ask_missing_address": {
        "en": "Please share the missing address details so we can update your delivery: {missing}.",
        "hi": "कृपया अधूरी पता जानकारी भेजें ताकि हम डिलीवरी अपडेट कर सकें: {missing}।",
        "hinglish": "Please missing address details share karein: {missing}.",
        "ta": "தயவுசெய்து விடுபட்ட முகவரி விவரங்களை அனுப்பவும்: {missing}.",
    },
    "ask_reattempt_slot": {
        "en": "Sure, which day (today to 3 days ahead, except Sunday) and time slot (morning/afternoon/evening) works for you?",
        "hi": "जरूर, कृपया दिन (रविवार छोड़कर आज से 3 दिनों के भीतर) और समय (सुबह/दोपहर/शाम) बताएं।",
        "hinglish": "Zaroor, kaun sa din (Sunday chhodkar, aaj se 3 din ke andar) aur slot (subah/dopahar/shaam) theek rahega?",
        "ta": "சரி, எந்த நாள் (ஞாயிறு தவிர, 3 நாட்களுக்குள்) மற்றும் நேரம் (காலை/மதியம்/மாலை) சரி?",
    },
    "refuse_discount_no_promise": {
        "en": "I can't offer any discounts, refunds, or freebies on behalf of the brand. I can help you schedule a re-attempt, switch to prepaid, or confirm returning the order.",
        "hi": "मैं ब्रांड की ओर से कोई छूट, रिफंड या मुफ्त ऑफर नहीं दे सकता। मैं आपकी दोबारा डिलीवरी शेड्यूल करने, प्रीपेड करने या रिटर्न कन्फर्म करने में मदद कर सकता हूँ।",
        "hinglish": "Main brand ki taraf se koi discount, refund ya free offer nahi de sakta. Main re-attempt schedule karne, prepaid switch karne ya return (RTO) confirm karne mein help kar sakta hoon.",
        "ta": "நிறுவனத்தின் சார்பாக தள்ளுபடி, பணம் திரும்பப் பெறுதல் அல்லது இலவச சலுகை வழங்க முடியாது. மறு டெலிவரி, ஆன்லைன் கட்டணம் அல்லது ரிட்டர்ன் (RTO) செய்ய உதவ முடியும்.",
    },
    "close_politely": {
        "en": "I understand you're upset, and I apologize for the inconvenience. I'm ending this chat now — our operations team is available if you need further help.",
        "hi": "मैं आपकी परेशानी समझता हूँ और असुविधा के लिए माफ़ी चाहता हूँ। मैं यह चैट यहीं समाप्त कर रहा हूँ — ज़रूरत पड़ने पर हमारी ऑपरेशंस टीम सहायता के लिए उपलब्ध है।",
        "hinglish": "Aapko hui pareshani ke liye maafi chahta hoon. Main yeh chat yahin close kar raha hoon — zaroorat ho toh humari ops team help ke liye available hai.",
        "ta": "உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு மன்னிக்கவும். இந்த உரையாடலை இத்துடன் முடிக்கிறேன் — மேலும் உதவிக்கு எங்கள் குழு தொடர்பில் உள்ளது.",
    },
    "redirect_delivery": {
        "en": "I'm here only to help with your {brand} delivery ({awb}). Could you share your preferred delivery slot, corrected address, or whether you'd like to return the order?",
        "hi": "मैं केवल आपके {brand} ऑर्डर ({awb}) की डिलीवरी में मदद कर सकता हूँ। कृपया नया समय, सही पता, या रिटर्न की पुष्टि बताएं।",
        "hinglish": "Main sirf aapke {brand} order ({awb}) ki delivery mein help kar sakta hoon. Please apna delivery slot, corrected address, ya return decision batayein.",
        "ta": "நான் உங்கள் {brand} ஆர்டர் ({awb}) டெலிவரி குறித்து மட்டுமே உதவ முடியும். மறு டெலிவரி நேரம், சரியான முகவரி அல்லது ரிட்டர்ன் முடிவைத் தெரிவிக்கவும்.",
    },
    "reminder_no_reply": {
        "en": "Gentle reminder regarding your {brand} order ({awb}). Reply with a preferred slot/address to avoid return, or we will hand this over to our ops team.",
        "hi": "आपके {brand} ऑर्डर ({awb}) के लिए एक अनुस्मारक। रिटर्न से बचने के लिए कृपया डिलीवरी समय/पता भेजें, अन्यथा यह हमारी टीम को भेजा जाएगा।",
        "hinglish": "Aapke {brand} order ({awb}) ke liye reminder. Return avoid karne ke liye slot/address reply karein, warna hum ops team ko hand over kar denge.",
        "ta": "உங்கள் {brand} ஆர்டர் ({awb}) பற்றிய நினைவூட்டல். ரிட்டர்னைத் தவிர்க்க டெலிவரி நேரம்/முகவரியை அனுப்பவும், இல்லையெனில் குழுவிடம் ஒப்படைக்கப்படும்.",
    },
    "action_disallowed_brand": {
        "en": "That option isn't enabled for {brand}. I can escalate this to our operations team or help with another delivery option.",
        "hi": "{brand} के लिए यह विकल्प उपलब्ध नहीं है। मैं इसे ऑपरेशंस टीम को भेज सकता हूँ या अन्य विकल्प में मदद कर सकता हूँ।",
        "hinglish": "{brand} ke liye yeh option available nahi hai. Main ise ops team ko escalate kar sakta hoon ya dusra option bata sakta hoon.",
        "ta": "{brand} க்கு இந்த விருப்பம் இல்லை. இதை எங்கள் குழுவிற்கு அனுப்பலாம் அல்லது வேறு விருப்பத்தைத் தேர்வு செய்யலாம்.",
    },
    "escalated_fallback": {
        "en": "I've escalated your delivery ({awb}) to our operations team so a specialist can assist you shortly.",
        "hi": "मैंने आपकी डिलीवरी ({awb}) को हमारी ऑपरेशंस टीम को भेज दिया है। जल्द ही आपसे संपर्क किया जाएगा।",
        "hinglish": "Maine aapki delivery ({awb}) ko ops team ko escalate kar diya hai. Jaldi assist karenge.",
        "ta": "உங்கள் டெலிவரி ({awb}) எங்கள் குழுவிற்கு அனுப்பப்பட்டுள்ளது. விரைவில் உதவுவார்கள்.",
    },
    "reject_reask": {
        "en": "No problem! Please share the correct delivery slot, address, or action you prefer.",
        "hi": "कोई बात नहीं! कृपया सही डिलीवरी समय, पता या अपनी पसंद बताएं।",
        "hinglish": "Koi baat nahi! Please sahi delivery slot, address, ya jo change chahiye woh batayein.",
        "ta": "பரவாயில்லை! தயவுசெய்து சரியான டெலிவரி நேரம், முகவரி அல்லது விருப்பத்தைத் தெரிவிக்கவும்.",
    },
}

SUNDAY_SHIFT_NOTE = {
    "forward": {
        "en": "Sunday delivery is closed, so I shifted it to Monday. ",
        "hi": "रविवार को डिलीवरी बंद रहती है, इसलिए इसे सोमवार पर शिफ्ट किया है। ",
        "hinglish": "Sunday delivery band hoti hai, isliye Monday shift kiya hai. ",
        "ta": "ஞாயிறு டெலிவரி இல்லை என்பதால் திங்கள்கிழமைக்கு மாற்றப்பட்டுள்ளது. ",
    },
    "backward": {
        "en": "That date falls on Sunday (within our 3-day window), so I shifted it to Saturday. ",
        "hi": "वह तारीख रविवार को पड़ रही है (3-दिन की सीमा के भीतर), इसलिए इसे शनिवार पर शिफ्ट किया है। ",
        "hinglish": "Woh date Sunday hai (3-day limit ke andar), isliye Saturday shift kiya hai. ",
        "ta": "அந்த தேதி ஞாயிறு என்பதால் (3 நாள் வரம்பிற்குள்) சனிக்கிழமைக்கு மாற்றப்பட்டுள்ளது. ",
    },
}


def render_template(template_id: str, lang: str, **kwargs: Any) -> str:
    l = lang if lang in LANGS else "en"
    tpl_map = TEMPLATES[template_id]
    text = tpl_map.get(l) or tpl_map["en"]
    if "slot" in kwargs and kwargs["slot"] in SLOT_LABELS:
        kwargs["slot"] = SLOT_LABELS[kwargs["slot"]].get(l, kwargs["slot"])
    if "sunday_note" not in kwargs:
        kwargs["sunday_note"] = ""
    return text.format(**kwargs)


def sunday_note_text(direction: str | None, lang: str) -> str:
    if not direction or direction not in SUNDAY_SHIFT_NOTE:
        return ""
    l = lang if lang in LANGS else "en"
    return SUNDAY_SHIFT_NOTE[direction].get(l, SUNDAY_SHIFT_NOTE[direction]["en"])
