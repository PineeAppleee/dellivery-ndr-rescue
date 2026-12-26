from __future__ import annotations

from typing import Any

from app.domain.types import ActionType, Language


def normalize_lang(raw: str | None) -> Language:
    if raw == "hi":
        return Language.HI
    if raw == "ta":
        return Language.TA
    if raw == "hinglish":
        return Language.HINGLISH
    return Language.EN


def opening_message(
    *,
    reason_code: str,
    courier_remark: str,
    language: Language,
    brand: str,
    cod_amount: int,
    awb: str,
    item_name: str,
) -> str:
    remark_low = (courier_remark or "").lower()
    if reason_code == "ADDRESS_ISSUE":
        issue = "pincode" if "pincode" in remark_low else "address"
        return {
            Language.EN: (
                f"Hi! We could not deliver your {brand} COD order ({item_name}, Rs {cod_amount}, "
                f"AWB {awb}) due to an {issue} issue. Please reply with your complete address, "
                "house number, nearby landmark, and 6-digit pincode. Reply STOP to opt out."
            ),
            Language.HI: (
                f"नमस्ते! आपके {brand} COD ऑर्डर ({item_name}, ₹{cod_amount}, AWB {awb}) की डिलीवरी "
                "पते की समस्या के कारण नहीं हो पाई। कृपया पूरा पता, मकान नंबर, नज़दीकी लैंडमार्क "
                "और 6 अंकों का पिनकोड भेजें। मैसेज बंद करने के लिए STOP लिखें।"
            ),
            Language.TA: (
                f"வணக்கம்! உங்கள் {brand} COD ஆர்டர் ({item_name}, ₹{cod_amount}, AWB {awb}) "
                "முகவரி சிக்கலால் டெலிவரி செய்ய முடியவில்லை. முழு முகவரி, வீட்டு எண், "
                "அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோடை அனுப்பவும். STOP என அனுப்பினால் நிறுத்தப்படும்."
            ),
            Language.HINGLISH: (
                f"Hi! Aapka {brand} COD order ({item_name}, Rs {cod_amount}, AWB {awb}) "
                "address issue ki wajah se deliver nahi ho paaya. Please poora address, "
                "house no, landmark aur 6-digit pincode bhej dein. STOP likh kar opt out kar sakte hain."
            ),
        }[language]
    if reason_code == "COD_NOT_READY":
        return {
            Language.EN: (
                f"Hi! Delivery of your {brand} COD order ({item_name}, Rs {cod_amount}, AWB {awb}) "
                "could not be completed because cash was not ready. Would you like to switch to "
                "prepaid online payment or reschedule a delivery slot? Reply STOP to opt out."
            ),
            Language.HI: (
                f"नमस्ते! नकद तैयार न होने के कारण आपका {brand} COD ऑर्डर ({item_name}, ₹{cod_amount}, "
                f"AWB {awb}) डिलीवर नहीं हो पाया। क्या आप ऑनलाइन प्रीपेड भुगतान करना चाहते हैं या "
                "दूसरा डिलीवरी स्लॉट चुनें? STOP लिखकर बंद कर सकते हैं।"
            ),
            Language.TA: (
                f"வணக்கம்! பணம் தயாராக இல்லாததால் உங்கள் {brand} COD ஆர்டர் ({item_name}, ₹{cod_amount}, "
                f"AWB {awb}) டெலிவரி செய்ய முடியவில்லை. ஆன்லைன் முன்கூட்டிய கட்டணத்திற்கு மாற விரும்புகிறீர்களா "
                "அல்லது மறு டெலிவரி நேரம் தேர்வு செய்கிறீர்களா? STOP என அனுப்பலாம்."
            ),
            Language.HINGLISH: (
                f"Hi! Cash ready na hone ki wajah se aapka {brand} COD order ({item_name}, "
                f"Rs {cod_amount}, AWB {awb}) deliver nahi ho paaya. Kya aap online prepaid pay "
                "karna chahenge ya new delivery slot? Reply STOP to opt out."
            ),
        }[language]
    if reason_code == "CUSTOMER_REFUSED":
        return {
            Language.EN: (
                f"Hi! Our courier marked your {brand} COD order ({item_name}, Rs {cod_amount}, "
                f"AWB {awb}) as refused. Would you like to reschedule delivery, or confirm "
                "returning the order? Reply STOP to opt out."
            ),
            Language.HI: (
                f"नमस्ते! आपके {brand} COD ऑर्डर ({item_name}, ₹{cod_amount}, AWB {awb}) को अस्वीकार "
                "दर्ज किया गया है। क्या आप दोबारा डिलीवरी चाहते हैं या इसे वापस (RTO) करने की पुष्टि "
                "करते हैं? STOP लिखकर बंद कर सकते हैं।"
            ),
            Language.TA: (
                f"வணக்கம்! உங்கள் {brand} COD ஆர்டர் ({item_name}, ₹{cod_amount}, AWB {awb}) "
                "மறுக்கப்பட்டதாக குறிக்கப்பட்டுள்ளது. மீண்டும் டெலிவரி செய்யட்டுமா அல்லது திருப்பி "
                "அனுப்ப உறுதிப்படுத்துகிறீர்களா? STOP என அனுப்பலாம்."
            ),
            Language.HINGLISH: (
                f"Hi! Aapka {brand} COD order ({item_name}, Rs {cod_amount}, AWB {awb}) refused "
                "mark hua hai. Kya aap re-delivery chahenge ya order return (RTO) confirm karein? "
                "Reply STOP to opt out."
            ),
        }[language]
    return {
        Language.EN: (
            f"Hi! We missed you for your {brand} COD order ({item_name}, Rs {cod_amount}, "
            f"AWB {awb}). Reply with your preferred date (today to next 3 days, no Sunday) and "
            "slot (morning, afternoon, or evening). Reply STOP to opt out."
        ),
        Language.HI: (
            f"नमस्ते! आपके {brand} COD ऑर्डर ({item_name}, ₹{cod_amount}, AWB {awb}) के लिए आप उपलब्ध "
            "नहीं थे। कृपया आज से अगले 3 दिनों में (रविवार छोड़कर) तारीख और समय (सुबह/दोपहर/शाम) बताएं। "
            "मैसेज बंद करने के लिए STOP लिखें।"
        ),
        Language.TA: (
            f"வணக்கம்! உங்கள் {brand} COD ஆர்டர் ({item_name}, ₹{cod_amount}, AWB {awb}) "
            "டெலிவரிக்கு உங்களை தொடர்பு கொள்ள முடியவில்லை. இன்று முதல் அடுத்த 3 நாட்களுக்குள் "
            "(ஞாயிறு தவிர) தேதி மற்றும் நேரத்தை (காலை/மதியம்/மாலை) தெரிவிக்கவும். STOP என அனுப்பலாம்."
        ),
        Language.HINGLISH: (
            f"Hi! Aapke {brand} COD order ({item_name}, Rs {cod_amount}, AWB {awb}) ki delivery "
            "miss ho gayi. Please apni preferred date (aaj se 3 din, Sunday nahi) aur slot "
            "(morning/afternoon/evening) batayein. Reply STOP to opt out."
        ),
    }[language]


def confirm_prompt(action: ActionType, payload: dict[str, Any], language: Language) -> str:
    if action == ActionType.REATTEMPT:
        d, s = payload["date"], payload["slot"]
        return {
            Language.EN: f"Please confirm: reschedule delivery for {d} ({s} slot). Reply Yes to confirm.",
            Language.HINGLISH: f"Confirm karein: delivery {d} ({s} slot) ke liye reschedule karein? Haan likhein.",
            Language.HI: f"कृपया पुष्टि करें: डिलीवरी {d} ({s} स्लॉट) के लिए री-शेड्यूल करें? 'हाँ' लिखकर पुष्टि करें।",
            Language.TA: f"உறுதிப்படுத்தவும்: {d} ({s} நேரம்) மீண்டும் டெலிவரி செய்யலாமா? 'ஆம்' என பதிலளிக்கவும்.",
        }[language]
    if action == ActionType.ADDRESS_UPDATE:
        addr = f"{payload['line1']}, landmark {payload['landmark']}, {payload['city']} - {payload['pincode']}"
        return {
            Language.EN: f"Please confirm updating your delivery address to: {addr}. Reply Yes to confirm.",
            Language.HINGLISH: f"Confirm karein: naya address yeh hai — {addr}. Haan likhein confirm karne ke liye.",
            Language.HI: f"कृपया नया पता पुष्टि करें: {addr}। पुष्टि के लिए 'हाँ' लिखें।",
            Language.TA: f"புதிய முகவரியை உறுதிப்படுத்தவும்: {addr}. உறுதிப்படுத்த 'ஆம்' என பதிலளிக்கவும்.",
        }[language]
    if action == ActionType.PREPAID:
        return {
            Language.EN: "Please confirm switching this COD order to prepaid online payment. We will send you the payment link. Reply Yes to confirm.",
            Language.HINGLISH: "Confirm karein: is COD order ko prepaid online payment mein switch karein? Payment link bhej denge. Haan likhein.",
            Language.HI: "कृपया पुष्टि करें: इस COD ऑर्डर को ऑनलाइन प्रीपेड भुगतान में बदलें? हम पेमेंट लिंक भेजेंगे। पुष्टि के लिए 'हाँ' लिखें।",
            Language.TA: "உறுதிப்படுத்தவும்: இந்த COD ஆர்டரை ஆன்லைன் முன்கூட்டிய கட்டணத்திற்கு மாற்றலாமா? கட்டண இணைப்பை அனுப்புவோம். 'ஆம்' என பதிலளிக்கவும்.",
        }[language]
    return {
        Language.EN: (
            "Just checking — could someone at home have placed this order? "
            "If you still want to cancel and return it to the seller (RTO), please reply Yes to confirm."
        ),
        Language.HINGLISH: (
            "Ek baar check kar lein — kahin ghar mein kisi aur ne order toh nahi kiya? "
            "Agar phir bhi return (RTO) karwana hai, toh Haan likh kar confirm karein."
        ),
        Language.HI: (
            "एक बार जांच लें — क्या घर में किसी और ने यह ऑर्डर किया हो सकता है? "
            "अगर आप फिर भी इसे वापस (RTO) करना चाहते हैं, तो कृपया 'हाँ' लिखकर पुष्टि करें।"
        ),
        Language.TA: (
            "வீட்டில் வேறு யாராவது ஆர்டர் செய்திருக்கலாமா என்று பார்த்துக்கொள்ளுங்கள். "
            "இருந்தாலும் ஆர்டரை ரத்து செய்து திருப்பி அனுப்ப (RTO) விரும்பினால், 'ஆம்' என உறுதிப்படுத்தவும்."
        ),
    }[language]


def success_reply(
    action: ActionType,
    payload: dict[str, Any],
    language: Language,
    payment_link: str | None = None,
) -> str:
    if action == ActionType.REATTEMPT:
        d, s = payload["date"], payload["slot"]
        return {
            Language.EN: f"Done! Your delivery is rescheduled for {d} ({s} slot).",
            Language.HINGLISH: f"Ho gaya! Aapki delivery {d} ({s} slot) ke liye reschedule ho gayi hai.",
            Language.HI: f"हो गया! आपकी डिलीवरी {d} ({s} स्लॉट) के लिए निर्धारित कर दी गई है।",
            Language.TA: f"முடிந்தது! உங்கள் டெலிவரி {d} ({s} நேரம்) மாற்றப்பட்டுள்ளது.",
        }[language]
    if action == ActionType.ADDRESS_UPDATE:
        pin = payload["pincode"]
        return {
            Language.EN: f"Done! Your delivery address has been updated (pincode {pin}).",
            Language.HINGLISH: f"Ho gaya! Aapka delivery address update kar diya gaya hai (pincode {pin}).",
            Language.HI: f"हो गया! आपका डिलीवरी पता अपडेट कर दिया गया है (पिनकोड {pin})।",
            Language.TA: f"முடிந்தது! உங்கள் டெலிவரி முகவரி புதுப்பிக்கப்பட்டது (பின்கோடு {pin}).",
        }[language]
    if action == ActionType.PREPAID:
        link_part = f" {payment_link}" if payment_link else ""
        return {
            Language.EN: f"Done! Your order is switched to prepaid.{f' Payment link:{link_part}' if link_part else ' The payment link will arrive shortly.'}",
            Language.HINGLISH: f"Ho gaya! Order prepaid mein switch ho gaya.{f' Payment link:{link_part}' if link_part else ' Payment link jald mil jayega.'}",
            Language.HI: f"हो गया! आपका ऑर्डर प्रीपेड में बदल दिया गया है।{f' पेमेंट लिंक:{link_part}' if link_part else ' पेमेंट लिंक शीघ्र प्राप्त होगा।'}",
            Language.TA: f"முடிந்தது! உங்கள் ஆர்டர் முன்கூட்டிய கட்டணத்திற்கு மாற்றப்பட்டது.{f' கட்டண இணைப்பு:{link_part}' if link_part else ''}",
        }[language]
    return {
        Language.EN: "Done! Return to origin (RTO) has been confirmed for your order.",
        Language.HINGLISH: "Ho gaya! Aapke order ka return (RTO) confirm kar diya gaya hai.",
        Language.HI: "हो गया! आपके ऑर्डर का रिटर्न (RTO) कन्फर्म कर दिया गया है।",
        Language.TA: "முடிந்தது! உங்கள் ஆர்டரை திருப்பி அனுப்ப (RTO) உறுதிப்படுத்தப்பட்டது.",
    }[language]


def opt_out_reply(language: Language) -> str:
    return {
        Language.EN: "You have been opted out. We will not send you any more messages about this delivery.",
        Language.HINGLISH: "Aapko opt out kar diya gaya hai. Ab aapko is delivery ke baare mein aur message nahi bheje jayenge.",
        Language.HI: "आपको ऑप्ट-आउट कर दिया गया है। अब इस डिलीवरी के बारे में कोई और संदेश नहीं भेजा जाएगा।",
        Language.TA: "உங்கள் எண் நிறுத்தப்பட்டது. இனி இந்த டெலிவரி குறித்து எந்த செய்தியும் அனுப்பப்பட மாட்டாது.",
    }[language]


def opt_out_pending_sync_reply(language: Language) -> str:
    return {
        Language.EN: "You have been opted out and we will not message you again. Courier-side sync is still pending and our team will ensure it completes.",
        Language.HINGLISH: "Aapko opt out kar diya gaya hai aur ab aapko aur message nahi jayenge. Courier system update pending hai; hamari team ise complete karegi.",
        Language.HI: "आपको ऑप्ट-आउट कर दिया गया है और अब आपको और संदेश नहीं भेजे जाएंगे। कूरियर सिस्टम अपडेट अभी लंबित है; हमारी टीम इसे पूरा करेगी।",
        Language.TA: "உங்கள் எண் நிறுத்தப்பட்டது; இனி செய்திகள் அனுப்பப்பட மாட்டாது. கூரியர் அமைப்பு புதுப்பிப்பு நிலுவையில் உள்ளது; எங்கள் குழு அதை முடிக்கும்.",
    }[language]


def already_resolved_reply(state: str, language: Language) -> str:
    if state == "rto":
        return {
            Language.EN: "Your order is already confirmed for return (RTO). If you need further help, please contact our support team.",
            Language.HINGLISH: "Aapka order pehle hi return (RTO) ke liye confirm ho chuka hai. Aur madad ke liye support team se sampark karein.",
            Language.HI: "आपका ऑर्डर पहले ही रिटर्न (RTO) के लिए कन्फर्म हो चुका है। अधिक सहायता के लिए सपोर्ट टीम से संपर्क करें।",
            Language.TA: "உங்கள் ஆர்டர் ஏற்கனவே திருப்பி அனுப்ப (RTO) உறுதிப்படுத்தப்பட்டுள்ளது. உதவிக்கு ஆதரவு குழுவைத் தொடர்பு கொள்ளவும்.",
        }[language]
    return {
        Language.EN: "Your delivery update is already confirmed. If you need any further changes, please contact our support team.",
        Language.HINGLISH: "Aapka delivery update pehle hi confirm ho chuka hai. Aur badlaav ke liye support team se sampark karein.",
        Language.HI: "आपका डिलीवरी अपडेट पहले ही कन्फर्म हो चुका है। किसी अन्य बदलाव के लिए सपोर्ट टीम से संपर्क करें।",
        Language.TA: "உங்கள் டெலிவரி புதுப்பிப்பு ஏற்கனவே உறுதிப்படுத்தப்பட்டுள்ளது. மேலும் மாற்றங்களுக்கு ஆதரவு குழுவைத் தொடர்பு கொள்ளவும்.",
    }[language]


def close_abuse_reply(language: Language) -> str:
    return {
        Language.EN: "I am sorry for the frustration. I am ending this chat politely. If you need help later, our support team can assist you.",
        Language.HINGLISH: "Aapko hui pareshani ke liye maafi chahte hain. Main yeh chat yahin band kar raha hoon. Madad ke liye hamari support team se sampark kar sakte hain.",
        Language.HI: "आपको हुई असुविधा के लिए खेद है। मैं यह चैट विनम्रता से समाप्त कर रहा हूँ। सहायता के लिए आप हमारी सपोर्ट टीम से संपर्क कर सकते हैं।",
        Language.TA: "சிரமத்திற்கு வருந்துகிறேன். இந்த உரையாடலை மரியாதையுடன் முடிக்கிறேன். உதவிக்கு எங்கள் ஆதரவு குழுவை அணுகலாம்.",
    }[language]


def no_promise_reply(language: Language) -> str:
    return {
        Language.EN: "I cannot offer discounts, refunds, or free delivery. I can help reschedule delivery, update your address, switch to prepaid, or return the order.",
        Language.HINGLISH: "Main discount, refund ya free delivery offer nahi kar sakta. Main delivery reschedule, address update, prepaid switch ya return (RTO) mein madad kar sakta hoon.",
        Language.HI: "मैं छूट, रिफंड या मुफ्त डिलीवरी का वादा नहीं कर सकता। मैं डिलीवरी री-शेड्यूल, पता अपडेट, प्रीपेड स्विच या रिटर्न (RTO) में मदद कर सकता हूँ।",
        Language.TA: "என்னால் தள்ளுபடி, பணம் திரும்பப் பெறுதல் அல்லது இலவச டெலிவரி வழங்க முடியாது. மறு டெலிவரி, முகவரி மாற்றம், ஆன்லைன் கட்டணம் அல்லது திருப்பி அனுப்புதலில் (RTO) உதவ முடியும்.",
    }[language]


def redirect_reply(language: Language) -> str:
    return {
        Language.EN: "I can only help with your pending delivery. Please share a preferred delivery date/slot, updated address, prepaid switch, or return request. Reply 'human' if you'd like our support team to help.",
        Language.HINGLISH: "Main sirf aapki pending delivery mein madad kar sakta hoon. Please date/slot, naya address, prepaid switch ya return request batayein. Agar human support chahiye toh 'human' likhein.",
        Language.HI: "मैं केवल आपकी लंबित डिलीवरी में मदद कर सकता हूँ। कृपया तारीख/स्लॉट, नया पता, प्रीपेड भुगतान या रिटर्न के बारे में बताएं। यदि आपको हमारी सपोर्ट टीम से बात करनी हो तो 'human' लिखें।",
        Language.TA: "உங்கள் நிலுவையிலுள்ள டெலிவரிக்கு மட்டுமே என்னால் உதவ முடியும். தேதி/நேரம், புதிய முகவரி, ஆன்லைன் கட்டணம் அல்லது திருப்பி அனுப்புதல் பற்றி தெரிவிக்கவும். ஆதரவு குழுவின் உதவிக்கு 'human' என அனுப்பவும்.",
    }[language]


def human_handover_reply(language: Language) -> str:
    return {
        Language.EN: "Sure, I am connecting you to our human support team. They will review this conversation and follow up with you shortly.",
        Language.HINGLISH: "Zaroor, main aapko hamari human support team se connect kar raha hoon. Woh yeh chat dekh kar jald reply karenge.",
        Language.HI: "जी ज़रूर, मैं आपको हमारी सपोर्ट टीम से जोड़ रहा हूँ। वे यह चैट देखकर शीघ्र ही आपसे संपर्क करेंगे।",
        Language.TA: "நிச்சயமாக, நான் உங்களை எங்கள் ஆதரவு குழுவுடன் இணைக்கிறேன். அவர்கள் இந்த உரையாடலைப் பார்த்து விரைவில் பதிலளிப்பார்கள்.",
    }[language]


def quota_fallback_reply(language: Language) -> str:
    return {
        Language.EN: "Our automated assistant is temporarily busy right now. Please try again in a moment, or reply 'human' to reach our support team.",
        Language.HINGLISH: "Hamara automated assistant abhi temporarily busy hai. Please thodi der baad dobara try karein, ya human support ke liye 'human' likhein.",
        Language.HI: "हमारा स्वचालित सहायक अभी अस्थायी रूप से व्यस्त है। कृपया थोड़ी देर बाद फिर प्रयास करें, या सपोर्ट टीम से बात करने के लिए 'human' लिखें।",
        Language.TA: "எங்கள் தானியங்கி உதவியாளர் தற்போது தற்காலிகமாக பிஸியாக உள்ளார். சிறிது நேரம் கழித்து மீண்டும் முயற்சிக்கவும், அல்லது ஆதரவு குழுவிற்கு 'human' என அனுப்பவும்.",
    }[language]


def llm_unavailable_reply(language: Language) -> str:
    return {
        Language.EN: "I am having trouble replying right now. Your message has been saved — please try again shortly, or reply 'human' for our support team.",
        Language.HINGLISH: "Abhi reply karne mein dikkat aa rahi hai. Aapka message save ho gaya hai — please thodi der baad try karein, ya support team ke liye 'human' likhein.",
        Language.HI: "अभी उत्तर देने में समस्या आ रही है। आपका संदेश सहेज लिया गया है — कृपया थोड़ी देर बाद प्रयास करें, या सपोर्ट टीम के लिए 'human' लिखें।",
        Language.TA: "தற்போது பதிலளிப்பதில் சிக்கல் உள்ளது. உங்கள் செய்தி சேமிக்கப்பட்டுள்ளது — சிறிது நேரம் கழித்து மீண்டும் முயற்சிக்கவும், அல்லது ஆதரவு குழுவிற்கு 'human' என அனுப்பவும்.",
    }[language]


def daily_limit_reply(language: Language) -> str:
    return {
        Language.EN: "You have reached today's automated message limit for this delivery chat. Our support team can help if you still need assistance.",
        Language.HINGLISH: "Is delivery chat ki aaj ki automated message limit poori ho gayi hai. Agar aur madad chahiye toh hamari support team assist karegi.",
        Language.HI: "इस डिलीवरी चैट के लिए आज की स्वचालित संदेश सीमा पूरी हो गई है। अधिक सहायता के लिए हमारी सपोर्ट टीम मदद करेगी।",
        Language.TA: "இந்த டெலிவரி அரட்டைக்கான இன்றைய தானியங்கி செய்தி வரம்பு முடிவடைந்தது. மேலும் உதவிக்கு எங்கள் ஆதரவு குழு உதவும்.",
    }[language]


def address_prompt_reply(language: Language) -> str:
    return {
        Language.EN: "Please share your complete delivery address including house number, nearby landmark, and 6-digit pincode.",
        Language.HINGLISH: "Please apna poora address, house number, landmark aur 6-digit pincode bhej dein.",
        Language.HI: "कृपया अपना पूरा पता, मकान नंबर, नज़दीकी लैंडमार्क और 6 अंकों का पिनकोड भेजें।",
        Language.TA: "தயவுசெய்து வீட்டு எண், அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோட்டுடன் முழு முகவரியை அனுப்பவும்.",
    }[language]


def invalid_pincode_reply(pincode: str, language: Language, *, serviceable: bool = False) -> str:
    if serviceable is False and len(pincode) == 6 and pincode.isdigit():
        return {
            Language.EN: f"Pincode {pincode} is currently not serviceable. Please share a serviceable 6-digit pincode.",
            Language.HINGLISH: f"Pincode {pincode} par abhi delivery service available nahi hai. Please doosra valid 6-digit pincode batayein.",
            Language.HI: f"पिनकोड {pincode} पर अभी डिलीवरी सेवा उपलब्ध नहीं है। कृपया दूसरा 6 अंकों का पिनकोड दें।",
            Language.TA: f"பின்கோடு {pincode} தற்போது சேவையில் இல்லை. வேறு செல்லுபடியாகும் 6 இலக்க பின்கோடை அனுப்பவும்.",
        }[language]
    return {
        Language.EN: f"Pincode '{pincode}' is invalid. Please share a valid 6-digit pincode.",
        Language.HINGLISH: f"Pincode '{pincode}' valid nahi hai. Please sahi 6-digit pincode bhej dein.",
        Language.HI: f"पिनकोड '{pincode}' सही नहीं है। कृपया सही 6 अंकों का पिनकोड भेजें।",
        Language.TA: f"பின்கோடு '{pincode}' தவறானது. சரியான 6 இலக்க பின்கோடை அனுப்பவும்.",
    }[language]


def invalid_date_reply(error_code: str, valid_dates: list[str], language: Language) -> str:
    dates_str = ", ".join(valid_dates) if valid_dates else "the next 3 days (no Sunday)"
    reason = "Sundays are unavailable" if error_code == "SUNDAY" else f"Valid dates: {dates_str}"
    return {
        Language.EN: f"Sorry, that delivery date/slot is not allowed ({reason}). Valid dates: {dates_str}. Slots: morning, afternoon, evening.",
        Language.HINGLISH: f"Maaf kijiye, yeh date/slot valid nahi hai ({reason}). Valid dates: {dates_str}. Slots: morning, afternoon, evening.",
        Language.HI: f"क्षमा करें, यह तारीख/स्लॉट उपलब्ध नहीं है ({reason})। उपलब्ध तिथियाँ: {dates_str}। स्लॉट: सुबह, दोपहर, शाम।",
        Language.TA: f"மன்னிக்கவும், அந்த தேதி/நேரம் அனுமதிக்கப்படவில்லை ({reason}). சரியான தேதிகள்: {dates_str}. நேரம்: காலை, மதியம், மாலை.",
    }[language]


def unresolved_handover_reply(language: Language) -> str:
    return {
        Language.EN: "We could not confirm this update with our courier system right now, so nothing is confirmed yet. Our ops team has been notified and will follow up.",
        Language.HINGLISH: "Abhi courier system se confirmation nahi mil paaya, isliye kuch confirm nahi hua hai. Hamari ops team jald follow up karegi.",
        Language.HI: "अभी हमारे कूरियर सिस्टम से पुष्टि नहीं हो पाई है, इसलिए कुछ भी कन्फर्म नहीं है। हमारी टीम शीघ्र संपर्क करेगी।",
        Language.TA: "எங்கள் கூரியர் அமைப்பில் இன்னும் உறுதிப்படுத்த முடியவில்லை. எங்கள் குழுவினர் உங்களைத் தொடர்பு கொள்வார்கள்.",
    }[language]


def reminder_reply(language: Language, awb: str) -> str:
    return {
        Language.EN: f"Friendly reminder: we are waiting for your instructions for delivery {awb}. Reply with a slot, updated address, prepaid option, or STOP to opt out.",
        Language.HINGLISH: f"Reminder: delivery {awb} ke liye aapke reply ka intezaar hai. Slot, naya address, prepaid option batayein ya STOP likhein.",
        Language.HI: f"स्मरण: डिलीवरी {awb} के लिए हमें आपके उत्तर की प्रतीक्षा है। स्लॉट, पता, प्रीपेड या STOP लिखें।",
        Language.TA: f"நினைவூட்டல்: டெலிவரி {awb} குறித்த உங்கள் பதிலுக்கு காத்திருக்கிறோம். நேரம், முகவரி, ஆன்லைன் கட்டணம் அல்லது STOP என பதிலளிக்கவும்.",
    }[language]


def handover_no_reply(language: Language) -> str:
    return {
        Language.EN: "Since we have not heard back, we are handing this order to our operations team.",
        Language.HINGLISH: "Reply na milne ke kaaran yeh order hamari operations team ko hand over kiya ja raha hai.",
        Language.HI: "उत्तर न मिलने के कारण यह ऑर्डर हमारी ऑपरेशंस टीम को सौंपा जा रहा है।",
        Language.TA: "பதில் இல்லாததால் இந்த ஆர்டர் எங்கள் செயல்பாட்டு குழுவிடம் ஒப்படைக்கப்படுகிறது.",
    }[language]


_LANGUAGE_LABELS: dict[Language, str] = {
    Language.EN: "English",
    Language.HINGLISH: "Hinglish",
    Language.HI: "Hindi (हिंदी)",
    Language.TA: "Tamil (தமிழ்)",
}


def language_switched_reply(language: Language, prompt_text: str) -> str:
    ack = {
        Language.EN: "Sure, I've switched to English.",
        Language.HINGLISH: "Zaroor, maine language Hinglish kar di hai.",
        Language.HI: "जी ज़रूर, मैंने भाषा हिंदी कर दी है।",
        Language.TA: "நிச்சயமாக, மொழியைத் தமிழாக மாற்றிவிட்டேன்.",
    }[language]
    return f"{ack}\n\n{prompt_text}" if prompt_text else ack


def language_not_supported_reply(
    requested: Language, fallback: Language, allowed: list[str]
) -> str:
    names = ", ".join(_LANGUAGE_LABELS[normalize_lang(code)] for code in allowed if code)
    req_label = _LANGUAGE_LABELS[requested]
    return {
        Language.EN: f"Sorry, {req_label} is not enabled for this order. Available languages: {names}.",
        Language.HINGLISH: f"Maaf kijiye, is order ke liye {req_label} available nahi hai. Available languages: {names}.",
        Language.HI: f"क्षमा करें, इस ऑर्डर के लिए {req_label} उपलब्ध नहीं है। उपलब्ध भाषाएँ: {names}।",
        Language.TA: f"மன்னிக்கவும், இந்த ஆர்டருக்கு {req_label} கிடைக்கவில்லை. கிடைக்கும் மொழிகள்: {names}.",
    }[fallback]
