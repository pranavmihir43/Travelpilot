"""Multilingual Voice Language Catalog, Script Auto-Detection, and Female Persona Replies.

Provides honest capability metadata for 54 Indian and International languages,
deterministic Unicode + lexical language detection, multilingual city/number
normalization, and natural warm female assistant response templates.
"""

from __future__ import annotations

import re
from typing import Any

# Full catalog of 23 Indian + 31 International languages (54 total)
LANGUAGE_CATALOG: list[dict[str, Any]] = [
    # ==================== INDIAN LANGUAGES (23) ====================
    {"code": "en-IN", "name": "English (India)", "native": "English", "region": "india", "stt_browser": True, "cloud_tts_female": "en-IN-NeerjaNeural"},
    {"code": "hi-IN", "name": "Hindi", "native": "हिन्दी", "region": "india", "stt_browser": True, "cloud_tts_female": "hi-IN-SwaraNeural"},
    {"code": "kn-IN", "name": "Kannada", "native": "ಕನ್ನಡ", "region": "india", "stt_browser": True, "cloud_tts_female": "kn-IN-SapnaNeural"},
    {"code": "ta-IN", "name": "Tamil", "native": "தமிழ்", "region": "india", "stt_browser": True, "cloud_tts_female": "ta-IN-PallaviNeural"},
    {"code": "te-IN", "name": "Telugu", "native": "తెలుగు", "region": "india", "stt_browser": True, "cloud_tts_female": "te-IN-ShrutiNeural"},
    {"code": "ml-IN", "name": "Malayalam", "native": "മലയാളം", "region": "india", "stt_browser": True, "cloud_tts_female": "ml-IN-SobhanaNeural"},
    {"code": "bn-IN", "name": "Bengali", "native": "বাংলা", "region": "india", "stt_browser": True, "cloud_tts_female": "bn-IN-TanishaaNeural"},
    {"code": "mr-IN", "name": "Marathi", "native": "मराठी", "region": "india", "stt_browser": True, "cloud_tts_female": "mr-IN-AarohiNeural"},
    {"code": "gu-IN", "name": "Gujarati", "native": "ગુજરાતી", "region": "india", "stt_browser": True, "cloud_tts_female": "gu-IN-DhwaniNeural"},
    {"code": "pa-IN", "name": "Punjabi", "native": "ਪੰਜਾਬੀ", "region": "india", "stt_browser": True, "cloud_tts_female": "pa-IN-OjaswiniNeural"},
    {"code": "ur-IN", "name": "Urdu", "native": "اردو", "region": "india", "stt_browser": True, "cloud_tts_female": "ur-IN-GulNeural"},
    {"code": "or-IN", "name": "Odia", "native": "ଓଡ଼ିଆ", "region": "india", "stt_browser": False, "cloud_tts_female": "or-IN-SubhasiniNeural"},
    {"code": "as-IN", "name": "Assamese", "native": "অসমীয়া", "region": "india", "stt_browser": False, "cloud_tts_female": "as-IN-YashicaNeural"},
    {"code": "sa-IN", "name": "Sanskrit", "native": "संस्कृतम्", "region": "india", "stt_browser": False, "cloud_tts_female": None},
    {"code": "kok-IN", "name": "Konkani", "native": "कोंकणी", "region": "india", "stt_browser": False, "cloud_tts_female": None},
    {"code": "ks-IN", "name": "Kashmiri", "native": "कॉशुर / کٲشُر", "region": "india", "stt_browser": False, "cloud_tts_female": None},
    {"code": "ne-NP", "name": "Nepali", "native": "नेपाली", "region": "india", "stt_browser": True, "cloud_tts_female": "ne-NP-HemkalaNeural"},
    {"code": "mni-IN", "name": "Manipuri", "native": "ꯃꯩꯇꯩꯂꯣꯟ", "region": "india", "stt_browser": False, "cloud_tts_female": None},
    {"code": "sd-IN", "name": "Sindhi", "native": "سنڌي / सिन्धी", "region": "india", "stt_browser": False, "cloud_tts_female": None},
    {"code": "doi-IN", "name": "Dogri", "native": "डोगरी", "region": "india", "stt_browser": False, "cloud_tts_female": None},
    {"code": "sat-IN", "name": "Santali", "native": "ᱥᱟᱱᱛᱟᱲᱤ", "region": "india", "stt_browser": False, "cloud_tts_female": None},
    {"code": "mai-IN", "name": "Maithili", "native": "मैथिली", "region": "india", "stt_browser": False, "cloud_tts_female": None},
    {"code": "brx-IN", "name": "Bodo", "native": "बर'", "region": "india", "stt_browser": False, "cloud_tts_female": None},
    # ==================== INTERNATIONAL LANGUAGES (31) ====================
    {"code": "en-US", "name": "English (US)", "native": "English (US)", "region": "international", "stt_browser": True, "cloud_tts_female": "en-US-JennyNeural"},
    {"code": "es-ES", "name": "Spanish", "native": "Español", "region": "international", "stt_browser": True, "cloud_tts_female": "es-ES-ElviraNeural"},
    {"code": "fr-FR", "name": "French", "native": "Français", "region": "international", "stt_browser": True, "cloud_tts_female": "fr-FR-DeniseNeural"},
    {"code": "de-DE", "name": "German", "native": "Deutsch", "region": "international", "stt_browser": True, "cloud_tts_female": "de-DE-KatjaNeural"},
    {"code": "it-IT", "name": "Italian", "native": "Italiano", "region": "international", "stt_browser": True, "cloud_tts_female": "it-IT-ElsaNeural"},
    {"code": "pt-BR", "name": "Portuguese", "native": "Português", "region": "international", "stt_browser": True, "cloud_tts_female": "pt-BR-FranciscaNeural"},
    {"code": "nl-NL", "name": "Dutch", "native": "Nederlands", "region": "international", "stt_browser": True, "cloud_tts_female": "nl-NL-ColetteNeural"},
    {"code": "ru-RU", "name": "Russian", "native": "Русский", "region": "international", "stt_browser": True, "cloud_tts_female": "ru-RU-SvetlanaNeural"},
    {"code": "ar-SA", "name": "Arabic", "native": "العربية", "region": "international", "stt_browser": True, "cloud_tts_female": "ar-SA-ZariyahNeural"},
    {"code": "zh-CN", "name": "Chinese (Simplified)", "native": "简体中文", "region": "international", "stt_browser": True, "cloud_tts_female": "zh-CN-XiaoxiaoNeural"},
    {"code": "zh-TW", "name": "Chinese (Traditional)", "native": "繁體中文", "region": "international", "stt_browser": True, "cloud_tts_female": "zh-TW-HsiaoChenNeural"},
    {"code": "ja-JP", "name": "Japanese", "native": "日本語", "region": "international", "stt_browser": True, "cloud_tts_female": "ja-JP-NanamiNeural"},
    {"code": "ko-KR", "name": "Korean", "native": "한국어", "region": "international", "stt_browser": True, "cloud_tts_female": "ko-KR-SunHiNeural"},
    {"code": "th-TH", "name": "Thai", "native": "ไทย", "region": "international", "stt_browser": True, "cloud_tts_female": "th-TH-PremwadeeNeural"},
    {"code": "vi-VN", "name": "Vietnamese", "native": "Tiếng Việt", "region": "international", "stt_browser": True, "cloud_tts_female": "vi-VN-HoaiMyNeural"},
    {"code": "id-ID", "name": "Indonesian", "native": "Bahasa Indonesia", "region": "international", "stt_browser": True, "cloud_tts_female": "id-ID-GadisNeural"},
    {"code": "ms-MY", "name": "Malay", "native": "Bahasa Melayu", "region": "international", "stt_browser": True, "cloud_tts_female": "ms-MY-YasminNeural"},
    {"code": "tr-TR", "name": "Turkish", "native": "Türkçe", "region": "international", "stt_browser": True, "cloud_tts_female": "tr-TR-EmelNeural"},
    {"code": "el-GR", "name": "Greek", "native": "Ελληνικά", "region": "international", "stt_browser": True, "cloud_tts_female": "el-GR-AthinaNeural"},
    {"code": "he-IL", "name": "Hebrew", "native": "עברית", "region": "international", "stt_browser": True, "cloud_tts_female": "he-IL-HilaNeural"},
    {"code": "sv-SE", "name": "Swedish", "native": "Svenska", "region": "international", "stt_browser": True, "cloud_tts_female": "sv-SE-SofieNeural"},
    {"code": "nb-NO", "name": "Norwegian", "native": "Norsk", "region": "international", "stt_browser": True, "cloud_tts_female": "nb-NO-PernilleNeural"},
    {"code": "da-DK", "name": "Danish", "native": "Dansk", "region": "international", "stt_browser": True, "cloud_tts_female": "da-DK-ChristelNeural"},
    {"code": "fi-FI", "name": "Finnish", "native": "Suomi", "region": "international", "stt_browser": True, "cloud_tts_female": "fi-FI-NooraNeural"},
    {"code": "pl-PL", "name": "Polish", "native": "Polski", "region": "international", "stt_browser": True, "cloud_tts_female": "pl-PL-ZofiaNeural"},
    {"code": "uk-UA", "name": "Ukrainian", "native": "Українська", "region": "international", "stt_browser": True, "cloud_tts_female": "uk-UA-PolinaNeural"},
    {"code": "cs-CZ", "name": "Czech", "native": "Čeština", "region": "international", "stt_browser": True, "cloud_tts_female": "cs-CZ-VlastaNeural"},
    {"code": "ro-RO", "name": "Romanian", "native": "Română", "region": "international", "stt_browser": True, "cloud_tts_female": "ro-RO-AlinaNeural"},
    {"code": "hu-HU", "name": "Hungarian", "native": "Magyar", "region": "international", "stt_browser": True, "cloud_tts_female": "hu-HU-NoemiNeural"},
    {"code": "fa-IR", "name": "Persian", "native": "فارسی", "region": "international", "stt_browser": True, "cloud_tts_female": "fa-IR-DilaraNeural"},
    {"code": "sw-KE", "name": "Swahili", "native": "Kiswahili", "region": "international", "stt_browser": True, "cloud_tts_female": "sw-KE-ZuriNeural"},
]

LANGUAGE_BY_CODE: dict[str, dict[str, Any]] = {item["code"]: item for item in LANGUAGE_CATALOG}

# Canonical multilingual city aliases so non-English requests geocode & execute seamlessly
MULTILINGUAL_PLACE_ALIASES: dict[str, str] = {
    # Goa
    "गोवा": "Goa", "गूआ": "Goa", "ಗೋವಾ": "Goa", "கோவா": "Goa", "గోవా": "Goa",
    "ഗോവ": "Goa", "গোয়া": "Goa", "ゴア": "Goa", "고아": "Goa", "جوا": "Goa", "غوا": "Goa",
    # Coorg / Kodagu
    "कूर्ग": "Coorg", "कोडगु": "Coorg", "ಕೂರ್ಗ್": "Coorg", "ಕೊಡಗು": "Coorg",
    "கூர்க்": "Coorg", "கூர்г": "Coorg", "కూర్గ్": "Coorg", "കൊടക്": "Coorg",
    "কূর্গ": "Coorg", "クールグ": "Coorg", "쿠르그": "Coorg", "كورغ": "Coorg",
    # Bengaluru
    "बेंगलुरु": "Bengaluru", "बंगलौर": "Bengaluru", "ಬೆಂಗಳೂರು": "Bengaluru",
    "பெங்களூரு": "Bengaluru", "బెంగళూరు": "Bengaluru", "ബംഗളൂരു": "Bengaluru",
    "বেঙ্গালুরু": "Bengaluru", "バンガロール": "Bengaluru", "بنغالور": "Bengaluru",
    # Manali
    "मनाली": "Manali", "ಮನಾಲಿ": "Manali", "மணாலி": "Manali", "మనాలి": "Manali",
    "മണാലി": "Manali", "মানালি": "Manali", "マナリ": "Manali", "مانالي": "Manali",
    # Jaipur
    "जयपुर": "Jaipur", "ಜೈಪುರ": "Jaipur", "ஜெய்ப்பூர்": "Jaipur", "జైపూర్": "Jaipur",
    "ജയ്പൂർ": "Jaipur", "জয়পুর": "Jaipur", "ジャイプル": "Jaipur", "جايبور": "Jaipur",
    # Sikkim
    "सिक्किम": "Sikkim", "ಸಿಕ್ಕಿಂ": "Sikkim", "சிக்கிம்": "Sikkim", "సిక్కిం": "Sikkim",
    "സിക്കിം": "Sikkim", "সিকিম": "Sikkim", "シッキム": "Sikkim", "سيكيم": "Sikkim",
    # Mysuru
    "मैसूर": "Mysuru", "मैसूरु": "Mysuru", "ಮೈಸೂರು": "Mysuru", "மைசூர்": "Mysuru", "మైసూర్": "Mysuru",
    # Munnar
    "मुन्नार": "Munnar", "ಮುನ್ನಾರ್": "Munnar", "மூணாறு": "Munnar", "మున్నార్": "Munnar", "മൂന്നാർ": "Munnar",
    # International
    "थाईलैंड": "Thailand", "ಥೈಲ್ಯಾಂಡ್": "Thailand", "தாய்லாந்து": "Thailand", "థాయిలాండ్": "Thailand",
    "tailandia": "Thailand", "thaïlande": "Thailand", "タイ": "Thailand", "تايلاند": "Thailand",
    "बैंकॉक": "Bangkok", "பேன்்காக்": "Bangkok", "バンコク": "Bangkok", "بانكوك": "Bangkok",
    "पेरिस": "Paris", "ಪ್ಯಾರಿಸ್": "Paris", "பாரிஸ்": "Paris", "పారిస్": "Paris", "パリ": "Paris", "باريس": "Paris",
    "टोक्यो": "Tokyo", "ಟೋಕಿಯೋ": "Tokyo", "டோக்கியோ": "Tokyo", "టోక్యో": "Tokyo", "東京": "Tokyo", "طوكيو": "Tokyo",
    "दुबई": "Dubai", "ದುಬೈ": "Dubai", "துபாய்": "Dubai", "దుబాయ్": "Dubai", "ドバイ": "Dubai", "دبي": "Dubai",
    "सिंगापुर": "Singapore", "ಸಿಂಗಾಪುರ": "Singapore", "シンガポール": "Singapore", "سنغافورة": "Singapore",
    "बाली": "Bali", "ಬಾಲಿ": "Bali", "பாலி": "Bali", "బాలి": "Bali", "バリ": "Bali", "بالي": "Bali",
    "लंदन": "London", "ಲಂಡನ್": "London", "லண்டன்": "London", "లండన్": "London", "ロンドン": "London", "لندن": "London",
}

MULTILINGUAL_NUMBER_WORDS: dict[str, int] = {
    # Hindi / Marathi / Nepali / Sanskrit
    "एक": 1, "दो": 2, "दोन": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
    # Kannada
    "ಒಂದು": 1, "ಎರಡು": 2, "ಮೂರು": 3, "ನಾಲ್ಕು": 4, "ಐದು": 5, "ಆರು": 6, "ಏಳು": 7, "ಎಂಟು": 8, "ಒಂಬತ್ತು": 9, "ಹತ್ತು": 10,
    # Tamil
    "ஒன்று": 1, "ஒரு": 1, "இரண்டு": 2, "மூன்று": 3, "நான்கு": 4, "ஐந்து": 5, "ஆறு": 6, "ஏழு": 7,
    # Telugu
    "ఒక": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "ఆరు": 6, "ఏడు": 7,
    # Malayalam
    "ഒന്ന്": 1, "രണ്ട്": 2, "മൂന്ന്": 3, "നാല്": 4, "അഞ്ച്": 5,
    # Bengali
    "এক": 1, "দুই": 2, "তিন": 3, "চার": 4, "পাঁচ": 5, "সাত": 7,
    # Spanish / French / German / Portuguese / Italian
    "uno": 1, "una": 1, "un": 1, "une": 1, "dos": 2, "deux": 2, "due": 2, "zwei": 2, "dois": 2, "duas": 2,
    "tres": 3, "trois": 3, "tre": 3, "drei": 3, "três": 3, "cuatro": 4, "quatre": 4, "quattro": 4, "vier": 4, "quatro": 4,
    "cinco": 5, "cinq": 5, "cinque": 5, "fünf": 5, "seis": 6, "siete": 7, "sept": 7, "sieben": 7,
    # Japanese / Chinese / Korean / Arabic
    "三": 3, "四": 4, "五": 5, "二": 2, "一": 1, "ثلاثة": 3, "ثلاث": 3, "خمسة": 5, "أربعة": 4, "يومين": 2,
}


def detect_language_from_text(text: str, fallback_lang: str = "en-IN") -> str:
    """Detect BCP-47 language reliably from Unicode scripts and European/Asian lexicons."""
    s = (text or "").strip()
    if not s:
        return fallback_lang

    # Unicode script checks (ordered for highest specificity)
    if re.search(r"[\u0C80-\u0CFF]", s):
        return "kn-IN"
    if re.search(r"[\u0B80-\u0BFF]", s):
        return "ta-IN"
    if re.search(r"[\u0C00-\u0C7F]", s):
        return "te-IN"
    if re.search(r"[\u0D00-\u0D7F]", s):
        return "ml-IN"
    if re.search(r"[\u0A80-\u0AFF]", s):
        return "gu-IN"
    if re.search(r"[\u0A00-\u0A7F]", s):
        return "pa-IN"
    if re.search(r"[\u0B00-\u0B7F]", s):
        return "or-IN"
    if re.search(r"[\u1C50-\u1C7F]", s):
        return "sat-IN"
    if re.search(r"[\uABC0-\uABFF]", s):
        return "mni-IN"
    if re.search(r"[\u0980-\u09FF]", s):
        return "as-IN" if re.search(r"[ৰৱ]", s) else "bn-IN"
    if re.search(r"[\u0900-\u097F]", s):
        if re.search(r"(माझ्या|करायची|दिवसांची|आहे|मला|कुठे)", s):
            return "mr-IN"
        if re.search(r"(मलाई|यात्राको|गर्न|छु|कहाँ)", s):
            return "ne-NP"
        return "hi-IN"
    if re.search(r"[\u0600-\u06FF]", s):
        if re.search(r"[ٹڈڑںےھ]", s):
            return "ur-IN"
        if re.search(r"[پچژگ]", s):
            return "fa-IR"
        return "ar-SA"
    if re.search(r"[\u3040-\u30FF]", s):
        return "ja-JP"
    if re.search(r"[\uAC00-\uD7AF]", s):
        return "ko-KR"
    if re.search(r"[\u4E00-\u9FFF]", s):
        if re.search(r"[旅遊計畫預算天萬塊館]", s):
            return "zh-TW"
        return "zh-CN"
    if re.search(r"[\u0E00-\u0E7F]", s):
        return "th-TH"
    if re.search(r"[\u0590-\u05FF]", s):
        return "he-IL"
    if re.search(r"[\u0370-\u03FF]", s):
        return "el-GR"
    if re.search(r"[\u0400-\u04FF]", s):
        return "uk-UA" if re.search(r"[їєґіЇЄҐІ]", s) else "ru-RU"

    low = s.lower()
    if re.search(r"[¿¡ñ]|\b(viaje|planifica|días|dias|presupuesto|rupias|hoteles|restaurantes|barato|itinerario|quiero|hola)\b", low):
        return "es-ES"
    if re.search(r"[àâçéèêëîïôùûü]|\b(voyage|planifie|planifier|jours|itinéraire|budget|roupies|hôtels|bonjour|chercher)\b", low):
        return "fr-FR"
    if re.search(r"[äöüß]|\b(reise|planen|tage|günstig|unterkunft|sehenswürdigkeiten|kosten|hallo)\b", low):
        return "de-DE"
    if re.search(r"\b(viaggio|pianifica|giorni|alberghi|ristoranti|itinerario|ciao|quanto costa)\b", low):
        return "it-IT"
    if re.search(r"[ãõ]|\b(viagem|roteiro|orçamento|hotéis|olá|dias)\b", low):
        return "pt-BR"
    if re.search(r"[ğşışçöü]|\b(seyahat|gün|otel|bütçe|merhaba)\b", low):
        return "tr-TR"
    if re.search(r"[ăâđêôơưàáảãạ]|\b(du lịch|khách sạn|ngày|ngân sách|xin chào)\b", low):
        return "vi-VN"
    if re.search(r"\b(perjalanan|rencanakan|hari|hotel murah|anggaran|halo)\b", low):
        return "id-ID"
    if re.search(r"\b(safari|panga|hoteli|bajeti|siku|habari)\b", low):
        return "sw-KE"
    if re.search(r"\b(reis|dagen|goedkope|vluchten|begroting|hallo)\b", low):
        return "nl-NL"
    if re.search(r"[ąćęłńóśźż]|\b(podróż|dni|budżet|tanie hotele|cześć)\b", low):
        return "pl-PL"

    return fallback_lang if fallback_lang in LANGUAGE_BY_CODE else "en-IN"


def extract_multilingual_destination(text: str) -> str | None:
    """Resolve destination mentions in native scripts or multilingual phrases."""
    s = (text or "").strip()
    low = s.lower()
    for alias, canonical in MULTILINGUAL_PLACE_ALIASES.items():
        if alias.lower() in low or alias in s:
            return canonical
    # Check well-known Latin names regardless of surrounding language syntax
    for name in (
        "Bengaluru", "Bangalore", "Mysuru", "Mysore", "Coorg", "Kodagu", "Goa", "Jaipur",
        "Manali", "Sikkim", "Gangtok", "Munnar", "Kerala", "Ooty", "Udaipur", "Varanasi",
        "Rishikesh", "Ladakh", "Shimla", "Darjeeling", "Kochi", "Mumbai", "Delhi",
        "Thailand", "Bangkok", "Phuket", "Bali", "Paris", "Tokyo", "Dubai", "Singapore", "London",
    ):
        if re.search(rf"\b{re.escape(name.lower())}\b", low):
            return "Bengaluru" if name.lower() == "bangalore" else ("Coorg" if name.lower() == "kodagu" else name)
    return None


# Warm, natural female response templates grouped by language family
_REPLIES: dict[str, dict[str, str]] = {
    "hi": {
        "greeting": "नमस्ते{who}! मैं लया हूँ, आपकी AI ट्रैवल असिस्टेंट। मुझे अपना गंतव्य और बजट बताइए, मैं आपकी पूरी यात्रा प्लान कर दूँगी।",
        "draft_updated": "समझ गई — {dest}{days_note}। कृपया अपना कुल बजट रुपये में बताइए ताकि मैं यात्रा की व्यावहारिकता जांच सकूँ और सबसे अच्छे विकल्प चुन सकूँ।",
        "trip_planned": "मैंने आपके बजट के भीतर {days} दिन की {dest} यात्रा तैयार कर दी है। कुल अनुमानित खर्च {est} रुपये है। आपका पूरा प्लान और मैप अपडेट हो गया है।",
        "budget_rejected": "{dest} के लिए {budget} रुपये का बजट पर्याप्त नहीं है। न्यूनतम व्यावहारिक लागत {min_b} रुपये है।",
        "hotels_fetched": "मैंने {dest} में {count} सत्यापित होटल खोजे हैं{names_note}। आप स्क्रीन पर विवरण देख सकते हैं।",
        "restaurants_fetched": "मैंने {dest} में {count} रेस्तरां खोजे हैं{names_note}।",
        "attractions_fetched": "मैंने {dest} के पास {count} दर्शनीय स्थान खोजे हैं{names_note}।",
        "trip_cost": "{dest} यात्रा की कुल अनुमानित लागत {est} रुपये है, जबकि आपका बजट {avail} रुपये है।",
        "show_itinerary": "आपका {days} दिन का {dest} कार्यक्रम स्क्रीन पर दिखाया जा रहा है। {summary}",
        "day_regen": "मैंने आपकी यात्रा का दिन {day} अपडेट कर दिया है और नया रूट मैप पर दिखा दिया है।",
        "weather": "{dest} का मौसम: {summary}{temp_note}।",
        "route": "आपका रूट {orig} से {dest} तक लगभग {dist} किलोमीटर का है।",
        "booking_safety": "आपकी सुरक्षा के लिए, मैं आपकी स्पष्ट पुष्टि के बिना कोई भुगतान या बुकिंग नहीं करती। कृपया बुकिंग पैनल में विवरण जांचकर स्वयं अनुमति दें।",
        "stopped": "बोलना रोक दिया गया है।",
    },
    "kn": {
        "greeting": "ನಮಸ್ಕಾರ{who}! ನಾನು ಲಯಾ, ನಿಮ್ಮ AI ಪ್ರಯಾಣ ಸಹಾಯಕಿ. ನಿಮ್ಮ ಗಮ್ಯಸ್ಥಾನ ಮತ್ತು ಬಜೆಟ್ ತಿಳಿಸಿ, ನಾನು ಸಂಪೂರ್ಣ ಪ್ರವಾಸವನ್ನು ಯೋಜಿಸುತ್ತೇನೆ.",
        "draft_updated": "ಸರಿ — {dest}{days_note}. ದಯವಿಟ್ಟು ನಿಮ್ಮ ಒಟ್ಟು ಬಜೆಟ್ ಅನ್ನು ರೂಪಾಯಿಗಳಲ್ಲಿ ತಿಳಿಸಿ, ನಾನು ವೆಚ್ಚವನ್ನು ಪರಿಶೀಲಿಸಿ ಉತ್ತಮ ಆಯ್ಕೆಗಳನ್ನು ನೀಡುತ್ತೇನೆ.",
        "trip_planned": "ನಿಮ್ಮ ಬಜೆಟ್‌ನಲ್ಲಿ {days} ದಿನಗಳ {dest} ಪ್ರವಾಸ ಸಿದ್ಧವಾಗಿದೆ. ಅಂದಾಜು ಒಟ್ಟು ವೆಚ್ಚ {est} ರೂಪಾಯಿ. ನಿಮ್ಮ ಇಟಿನೆರರಿ ಮತ್ತು ಮ್ಯಾಪ್ ಅಪ್‌ಡೇಟ್ ಆಗಿದೆ.",
        "budget_rejected": "{dest} ಪ್ರವಾಸಕ್ಕೆ {budget} ರೂಪಾಯಿ ಬಜೆಟ್ ಸಾಕಾಗುವುದಿಲ್ಲ. ಕನಿಷ್ಠ ಅಂದಾಜು ವೆಚ್ಚ {min_b} ರೂಪಾಯಿ.",
        "hotels_fetched": "{dest} ನಲ್ಲಿ {count} ಹೋಟೆಲ್‌ಗಳು ಸಿಕ್ಕಿವೆ{names_note}. ವಿವರಗಳನ್ನು ಪರದೆಯ ಮೇಲೆ ನೋಡಿ.",
        "restaurants_fetched": "{dest} ನಲ್ಲಿ {count} ರೆಸ್ಟೋರೆಂಟ್‌ಗಳು ಸಿಕ್ಕಿವೆ{names_note}.",
        "attractions_fetched": "{dest} ಹತ್ತಿರ {count} ಪ್ರವಾಸಿ ತಾಣಗಳು ಸಿಕ್ಕಿವೆ{names_note}.",
        "trip_cost": "{dest} ಪ್ರವಾಸದ ಒಟ್ಟು ಅಂದಾಜು ವೆಚ್ಚ {est} ರೂಪಾಯಿ. ನಿಮ್ಮ ಬಜೆಟ್ {avail} ರೂಪಾಯಿ.",
        "show_itinerary": "{dest} ಗೆ ನಿಮ್ಮ {days} ದಿನಗಳ ಪ್ರವಾಸ ಪಟ್ಟಿ ಪರದೆಯ ಮೇಲೆ ತೋರಿಸಲಾಗುತ್ತಿದೆ.",
        "day_regen": "ನಿಮ್ಮ ಪ್ರವಾಸದ ದಿನ {day} ಅನ್ನು ನವೀಕರಿಸಲಾಗಿದೆ ಮತ್ತು ಮ್ಯಾಪ್ ಮಾರ್ಗವನ್ನು ಸರಿಪಡಿಸಲಾಗಿದೆ.",
        "weather": "{dest} ಹವಾಮಾನ: {summary}{temp_note}.",
        "route": "ನಿಮ್ಮ ಮಾರ್ಗವು {orig} ನಿಂದ {dest} ವರೆಗೆ ಸುಮಾರು {dist} ಕಿಲೋಮೀಟರ್ ಆಗಿದೆ.",
        "booking_safety": "ನಿಮ್ಮ ಸುರಕ್ಷತೆಗಾಗಿ, ನಿಮ್ಮ ಸ್ಪಷ್ಟ ಒಪ್ಪಿಗೆಯಿಲ್ಲದೆ ನಾನು ಯಾವುದೇ ಬುಕಿಂಗ್ ಅಥವಾ ಪಾವತಿ ಮಾಡುವುದಿಲ್ಲ. ದಯವಿಟ್ಟು ಬುಕಿಂಗ್ ಪ್ಯಾನೆಲ್‌ನಲ್ಲಿ ದೃಢೀಕರಿಸಿ.",
        "stopped": "ಮಾತು ನಿಲ್ಲಿಸಲಾಗಿದೆ.",
    },
    "ta": {
        "greeting": "வணக்கம்{who}! நான் லயா, உங்கள் AI பயண உதவியாளர். உங்கள் இடத்தையும் பட்ஜெட்டையும் சொல்லுங்கள், முழு பயணத்தையும் திட்டமிடுகிறேன்.",
        "draft_updated": "சரி — {dest}{days_note}. உங்கள் மொத்த பட்ஜெட்டை ரூபாயில் சொல்லுங்கள், சிறந்த ஹோட்டல் மற்றும் பயணத் திட்டத்தை தயார் செய்கிறேன்.",
        "trip_planned": "உங்கள் பட்ஜெட்டிற்குள் {days} நாள் {dest} பயணம் தயாராக உள்ளது. மொத்த மதிப்பீடு {est} ரூபாய். உங்கள் பயணத் திட்டமும் வரைபடமும் புதுப்பிக்கப்பட்டுள்ளன.",
        "budget_rejected": "{dest} பயணத்திற்கு {budget} ரூபாய் போதுமானதாக இல்லை. குறைந்தபட்ச செலவு {min_b} ரூபாய் ஆகும்.",
        "hotels_fetched": "{dest} பகுதியில் {count} ஹோட்டல்கள் கிடைத்துள்ளன{names_note}.",
        "restaurants_fetched": "{dest} பகுதியில் {count} உணவகங்கள் கிடைத்துள்ளன{names_note}.",
        "attractions_fetched": "{dest} அருகில் {count} சுற்றுலா இடங்கள் கிடைத்துள்ளன{names_note}.",
        "trip_cost": "{dest} பயணத்தின் மொத்த மதிப்பீட்டு செலவு {est} ரூபாய்; உங்கள் பட்ஜெட் {avail} ரூபாய்.",
        "show_itinerary": "உங்கள் {days} நாள் {dest} பயண அட்டவணை இப்போது திரையில் காட்டப்படுகிறது.",
        "day_regen": "பயணத்தின் {day}-வது நாள் திட்டம் புதுப்பிக்கப்பட்டது.",
        "weather": "{dest} வானிலை: {summary}{temp_note}.",
        "route": "உங்கள் வழித்தடம் {orig} முதல் {dest} வரை சுமார் {dist} கிலோமீட்டர்.",
        "booking_safety": "உங்கள் பாதுகாப்பிற்காக, உங்கள் நேரடி அனுமதியின்றி எந்த கட்டணமும் அல்லது முன்பதிவும் செய்யப்படாது.",
        "stopped": "பேசுவது நிறுத்தப்பட்டது.",
    },
    "te": {
        "greeting": "నమస్కారం{who}! నేను లయా, మీ AI ట్రావెల్ అసిస్టెంట్. మీరు వెళ్లాలనుకునే ప్రదేశం మరియు బడ్జెట్ చెబితే పూర్తి ట్రిప్ ప్లాన్ చేస్తాను.",
        "draft_updated": "సరే — {dest}{days_note}. దయచేసి మీ మొత్తం బడ్జెట్ రూపాయలలో చెప్పండి.",
        "trip_planned": "మీ బడ్జెట్‌లో {days} రోజుల {dest} ట్రిప్ సిద్ధమైంది. మొత్తం అంచనా ఖర్చు {est} రూపాయలు. మీ ప్లాన్ మరియు మ్యాప్ అప్‌డేట్ అయ్యాయి.",
        "budget_rejected": "{dest} ట్రిప్‌కు {budget} రూపాయల బడ్జెట్ సరిపోదు. కనీస అంచనా ఖర్చు {min_b} రూపాయలు.",
        "hotels_fetched": "{dest} లో {count} హోటళ్లు దొరికాయి{names_note}.",
        "restaurants_fetched": "{dest} లో {count} రెస్టారెంట్లు దొరికాయి{names_note}.",
        "attractions_fetched": "{dest} సమీపంలో {count} ప్రదేశాలు దొరికాయి{names_note}.",
        "trip_cost": "{dest} ట్రిప్ మొత్తం అంచనా ఖర్చు {est} రూపాయలు. మీ బడ్జెట్ {avail} రూపాయలు.",
        "show_itinerary": "మీ {days} రోజుల {dest} ట్రిప్ ప్రణాళికను చూపిస్తున్నాను.",
        "day_regen": "మీ ట్రిప్‌లో {day}వ రోజు ప్లాన్ అప్‌డేట్ చేయబడింది.",
        "weather": "{dest} వాతావరణం: {summary}{temp_note}.",
        "route": "మీ రూట్ {orig} నుండి {dest} వరకు సుమారు {dist} కిలోమీటర్లు.",
        "booking_safety": "మీ భద్రత కోసం, మీ స్పష్టమైన అనుమతి లేకుండా ఎలాంటి బుకింగ్ లేదా చెల్లింపు చేయను.",
        "stopped": "మాట్లాడటం ఆపబడింది.",
    },
    "es": {
        "greeting": "¡Hola{who}! Soy Laya, tu asistente femenina de viajes con IA. Dime tu destino y presupuesto y organizaré todo tu viaje.",
        "draft_updated": "Perfecto — {dest}{days_note}. ¿Cuál es tu presupuesto total aproximado para validar transporte, hotel y comidas?",
        "trip_planned": "He planificado tu viaje de {days} días a {dest} dentro de tu presupuesto. El costo total estimado es de {est} rupias y tu mapa ya está actualizado.",
        "budget_rejected": "Tu presupuesto de {budget} rupias no alcanza para {dest}. El mínimo realista estimado es {min_b} rupias.",
        "hotels_fetched": "Encontré {count} hoteles verificados en {dest}{names_note}.",
        "restaurants_fetched": "Encontré {count} restaurantes recomendados en {dest}{names_note}.",
        "attractions_fetched": "Descubrí {count} atracciones cerca de {dest}{names_note}.",
        "trip_cost": "El costo total estimado para {dest} es {est} rupias frente a tu presupuesto de {avail} rupias.",
        "show_itinerary": "Aquí tienes tu itinerario completo de {days} días en {dest}.",
        "day_regen": "He actualizado el Día {day} de tu itinerario y optimizado la ruta en el mapa.",
        "weather": "Pronóstico para {dest}: {summary}{temp_note}.",
        "route": "Tu ruta va de {orig} a {dest}, aproximadamente {dist} kilómetros.",
        "booking_safety": "Por tu seguridad, nunca confirmo reservas ni realizo pagos sin tu aprobación explícita en el panel de reservas.",
        "stopped": "Voz detenida.",
    },
    "fr": {
        "greeting": "Bonjour{who} ! Je suis Laya, votre assistante de voyage IA. Indiquez-moi votre destination et votre budget pour organiser votre séjour.",
        "draft_updated": "Très bien — {dest}{days_note}. Quel est votre budget total pour vérifier la faisabilité et sélectionner votre hôtel ?",
        "trip_planned": "J'ai planifié votre voyage de {days} jours à {dest} selon votre budget. Le coût total estimé est de {est} roupies et la carte est mise à jour.",
        "budget_rejected": "Votre budget de {budget} roupies est insuffisant pour {dest}. Le minimum réaliste est estimé à {min_b} roupies.",
        "hotels_fetched": "J'ai trouvé {count} hôtels vérifiés à {dest}{names_note}.",
        "restaurants_fetched": "J'ai trouvé {count} restaurants à {dest}{names_note}.",
        "attractions_fetched": "J'ai découvert {count} attractions autour de {dest}{names_note}.",
        "trip_cost": "Le coût total estimé pour {dest} est de {est} roupies sur un budget de {avail} roupies.",
        "show_itinerary": "Voici votre itinéraire complet de {days} jours pour {dest}.",
        "day_regen": "J'ai mis à jour le jour {day} de votre programme et actualisé l'itinéraire sur la carte.",
        "weather": "Météo à {dest} : {summary}{temp_note}.",
        "route": "Votre trajet de {orig} à {dest} couvre environ {dist} kilomètres.",
        "booking_safety": "Pour votre sécurité, aucune réservation ni paiement n'est effectué sans votre confirmation explicite.",
        "stopped": "Synthèse vocale arrêtée.",
    },
    "ja": {
        "greeting": "こんにちは{who}！私はAIトラベルアシスタントのラヤです。目的地とご予算を教えていただければ、最適な旅行プランを作成します。",
        "draft_updated": "承知しました。目的地は{dest}{days_note}ですね。交通と宿泊を計算するため、ご予算を教えてください。",
        "trip_planned": "{dest}への{days}日間の旅行をご予算内でプランニングしました。推定合計費用は{est}ルピーです。旅程と地図を更新しました。",
        "budget_rejected": "{budget}ルピーのご予算では{dest}旅行には不足しています。現実的な最低費用は{min_b}ルピーです。",
        "hotels_fetched": "{dest}で{count}件のホテルが見つかりました{names_note}。",
        "restaurants_fetched": "{dest}で{count}件のレストランが見つかりました{names_note}。",
        "attractions_fetched": "{dest}周辺で{count}件の観光スポットが見つかりました{names_note}。",
        "trip_cost": "{dest}旅行の推定合計費用は{est}ルピー（ご予算{avail}ルピー）です。",
        "show_itinerary": "{dest}への{days}日間の旅程を表示しています。",
        "day_regen": "旅程の{day}日目を更新し、地図ルートも調整しました。",
        "weather": "{dest}の天気：{summary}{temp_note}。",
        "route": "{orig}から{dest}までの移動距離は約{dist}キロメートルです。",
        "booking_safety": "安全のため、お客様の明示的な承認なしに自動予約や決済は行いません。予約パネルからご確認ください。",
        "stopped": "音声を停止しました。",
    },
    "ar": {
        "greeting": "مرحباً{who}! أنا لايا، مساعدتك الذكية للسفر. أخبريني بوجهتك وميزانيتك وسأخطط لكِ رحلة متكاملة.",
        "draft_updated": "حسناً — {dest}{days_note}. ما هي ميزانيتك الإجمالية حتى أتمكن من فحص التكاليف واختيار الفندق والمواصلات؟",
        "trip_planned": "لقد خططت رحلتك إلى {dest} لمدة {days} أيام ضمن ميزانيتك. التكلفة التقديرية الإجمالية هي {est} روبية وقد تم تحديث الخريطة والجدول.",
        "budget_rejected": "ميزانية {budget} روبية غير كافية لرحلة {dest}. الحد الأدنى الواقعي المقدر هو {min_b} روبية.",
        "hotels_fetched": "وجدت {count} فنادق في {dest}{names_note}.",
        "restaurants_fetched": "وجدت {count} مطاعم في {dest}{names_note}.",
        "attractions_fetched": "اكتشفت {count} معالم سياحية بالقرب من {dest}{names_note}.",
        "trip_cost": "التكلفة التقديرية الإجمالية لرحلة {dest} هي {est} روبية مقابل ميزانيتك {avail} روبية.",
        "show_itinerary": "إليك جدول رحلتك الكامل إلى {dest} لمدة {days} أيام.",
        "day_regen": "تم تحديث اليوم {day} من برنامج رحلتك وتحديث المسار على الخريطة.",
        "weather": "الطقس في {dest}: {summary}{temp_note}.",
        "route": "يمتد مسارك من {orig} إلى {dest} لمسافة تقارب {dist} كيلومتر.",
        "booking_safety": "لحمايتك، لا يتم تأكيد أي حجز أو خصم مالي دون موافقتك الصريحة في لوحة الحجز.",
        "stopped": "تم إيقاف الصوت.",
    },
}


def format_female_localized_reply(key: str, lang_code: str, **kwargs: Any) -> str | None:
    """Return a natural warm female reply template for the detected language if available."""
    base = str(lang_code or "en-IN").split("-")[0].lower()
    table = _REPLIES.get(base)
    if not table or key not in table:
        return None
    template = table[key]
    safe_kwargs = {k: ("" if v is None else v) for k, v in kwargs.items()}
    return template.format(**safe_kwargs)
