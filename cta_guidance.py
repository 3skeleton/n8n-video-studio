"""Current acquisition-copy guidance for newly written Studio ads."""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path


VERSION = "connected-story-cta-v2"
PLAYBOOK = Path(__file__).parent / "references" / "cta-playbook.json"
LANGUAGES = ("Hindi", "Tamil", "Telugu", "Kannada", "Malayalam", "English")
# Spoken brand stems accept normal inflections such as ஹைமாவை. Separate the brand
# from the benefit check: saying “install Chat Street” does not demonstrate chat.
BRANDS = {
    "hima": ("हाईमा", "ஹைமா", "హైమా", "ಹೈಮಾ", "ഹൈമാ", "hima"),
    "yappr": ("यैपर|यैप्र|यापर", "யாப்|யாபர்", "యాప", "ಯಾಪ", "യാപ", "yappr"),
    "blr_connect": ("बीएलआरकनेक्ट|बीएलआरकनेक्ट्", "பிஎல்ஆர்கனெக்ட்", "బీఎల్ఆర్‌కనెక్ట్|బీఎల్ఆర్కనెక్ట్", "ಬಿಎಲ್ಆರ್ಕನೆಕ್ಟ್", "ബിഎൽആർകണക്റ്റ്", "blrconnect"),
    "mixmatch": ("मिक्समैच", "மிக்ஸ்மேட்ச்", "మిక్స్మ్యాచ్", "ಮಿಕ್ಸ್ಮ್ಯಾಚ್", "മിക്സ്മാച്ച്|മിക്സ്മാച്", "mixmatch"),
    "chat_street": ("चैटस्ट्रीट", "சாட்ஸ்ட்ரீட்|சாட்ஸ்டிரீட்", "చాట్స్ట్రీట్", "ಚಾಟ್ಸ್ಟ್ರೀಟ್", "ചാറ്റ്സ്ട്രീറ്റ്", "chatstreet"),
    "himitra": ("हाईमित्रा", "ஹாய்மித்ரா|ஹைமித்ரா", "హైమిత్ర", "ಹಾಯ್ಮಿತ್ರ|ಹೈಮಿತ್ರ", "ഹൈമിത്ര", "himitra"),
    "jyotara": ("ज्योतारा", "ஜோதாரா|ஜ்யோதாரா", "జ్యోతార", "ಜೋತಾರಾ|ಜ್ಯೋತಾರಾ", "ജ്യോതാര", "jyotara"),
}
# These are concepts, not fixed sentences. Writers can use natural inflections
# and different CTAs for different stories. Entries follow LANGUAGES above.
PAYOFF = {
    "hima": ("दोस्त|फ्रेंड|मित्र|साथी|भाषा|किसी|लोग|बात बाँट|बात सुन|सोशल लाइफ", "நண்ப|நட்ப|மொழி|தோழ|ஒருத்த|ஒருவர", "స్నేహ|భాష|తోడు|కొత్తవా|మిత్ర", "ಗೆಳೆ|ಗೆಳತಿ|ಸ್ನೇಹ|ಭಾಷೆ|ಹೊಸಬ|ಮಿತ್ರ", "കൂട്ടു|സുഹൃ|സൗഹൃദ|ഭാഷ|കൂട്ട്", "friend|circle|compan|someone|language|social life"),
    "yappr": ("पोस्ट|क्रिएटर|फ़ोटो|फोटो|वीडियो डाल|शेयर करने", "பதிவ|போஸ்ட்|போட்டவர|பகிர்ந்த", "పోస్ట్|పోస్టు|క్రియేట|పెట్టిన", "ಪೋಸ್ಟ್|ಹಾಕಿದ|ಕ್ರಿಯೇಟ", "പോസ്റ്റ|പങ്കിട്ട|പങ്കുവെച്ച|ക്രിയേറ്റ", "post|creator|shared|posted"),
    "blr_connect": ("बेंगलुरु|बेंगलूरु|बैंगलोर|बंगलोर|बंगलुरु|शहर|स्थानीय|इलाके|मोहल्ले", "பெங்களூ|பெங்களூ|உள்ளூர|ஊர|பகுதி", "బెంగళూ|స్థానిక|ఊరి", "ಬೆಂಗಳೂರು|ಇಲ್ಲಿನ|ಸ್ಥಳೀಯ|ಊರು", "ബെംഗളൂ|ബെംഗലൂ|ബാംഗ്ലൂ|നാട്ടുക|നഗര", "bengaluru|bangalore|local|neighbo|new city"),
    "mixmatch": ("लूडो|लुडो|बिंगो|खेल|खिलाड़ी|खिलाडि|बाज़ी|बाजी|गेम", "லூடோ|பிங்கோ|விளையா|ஆட்ட|ஆட", "లూడో|బింగో|ఆట|ఆడ", "ಲೂಡೋ|ಬಿಂಗೋ|ಆಟ|ಆಡು", "ലുഡോ|ലൂഡോ|ബിംഗോ|കളി|കളിക്ക", "ludo|bingo|player|game|playing|opponent|rematch"),
    "chat_street": ("आसपास|आस-पास|इलाके|पड़ोस|नज़दीक|नजदीक|मोहल्ल|करीब|पास के|दोस्त|दोस्ती|भाषा", "பகுதி|பக்க|அருக|நண்ப|நட்ப|மொழி", "చుట్టుపక్క|దగ్గర|ప్రాంత|స్నేహ|భాష", "ಸುತ್ತಮುತ್ತ|ಹತ್ತಿರ|ಗೆಳೆ|ಸ್ನೇಹ|ಭಾಷೆ", "ചുറ്റു|അടുത്ത|നാട്ട|കൂട്ടു|സൗഹൃദ|ഭാഷ", "nearby|near you|area|local|neighbo|friend|language"),
    "himitra": ("शौक|पसंद|दिलचस्पी|नए लोग|नये लोग|क्रिएटर|दोस्त|साथी", "பிடி|விருப்ப|ஆர்வ|புதுசா|நண்ப", "అభిరుచ|ఆసక్తి|ఇష్ట|స్నేహ", "ಆಸಕ್ತಿ|ಹವ್ಯಾಸ|ಇಷ್ಟ|ಗೆಳೆ", "ഇഷ്ട|താൽപര്യ|താല്പര്യ|ഹോബി|സുഹൃ", "hobby|hobbies|interest|friend|creator|new people"),
    "jyotara": ("कुंडली|कुण्डली|ज्योतिष|नक्षत्र|जन्मपत्री", "ஜோதிட|ஜாதக|நட்சத்திர", "జ్యోతిష|జాతక|నక్షత్ర", "ಜ್ಯೋತಿಷ|ಜಾತಕ|ನಕ್ಷತ್ರ", "ജ്യോതിഷ|ജാതക|നക്ഷത്ര", "astrologer|birth chart|kundli|kundali|nakshatra|natal chart"),
}
NEXT_STEP = (
    "बनाओ|बनाएँ|बनाएं|बनाइए|बनाइये|बना लो|बना लें|बनाना शुरू|बढ़ाओ|बढ़ाएँ|बढ़ाइए|जुड़|जोड़|मिलो|मिलें|मिलिए|ढूँढ|ढूंढ|खोज|पूछ|जानो|जानें|देख|खेल|घूम|सुनो|सुनाएँ|साझा कर|बाँट|बांट|कॉल कर|कॉल लग|फ़ोन कर|फोन कर|बात कर|बात शुरू|बातचीत|बतियाओ|बतियाएँ|गपशप कर|दोस्ती कर|चैट कर|चैट शुरू|मुफ़्त|मुफ्त|तय कर|आजमा",
    "பேச|கேளு|கேள்|சந்தி|கூப்பி|அழை|பாரு|பார்க்|கண்டுபிடி|நட்பா|பழக|ஆடு|ஆடி|விளையா|இலவச|சேர",
    "చేసుకో|పరిచయ|కలవ|కలుసు|స్నేహం చేయ|మాట్లాడ|అడగ|కాల్ చేయ|కాల్ చేసి|ఫోన్ చేయ|మొదలుపెట్ట|ఆడు|ఆడి|ఆడుత|చూడ|చూడు|ఎంచు|కనుక్కో|ఉచిత",
    "ಪರಿಚಯ|ಕೇಳಿ|ಕೇಳು|ಕರೆ ಮಾಡಿ|ಮಾತಾಡ|ಮಾತನಾ|ಬೆಳೆಸ|ಆಡಿ|ಆಡು|ನೋಡಿ|ನೋಡು|ಕಂಡು|ಸಂಪರ್ಕ|ಭೇಟಿ|ಉಚಿತ",
    "സംസാരി|കണ്ടെത്ത|കാണൂ|കാണാൻ|വിളി|ചോദി|പറയ|കളി|തുടങ്ങ|പരിചയ|സൗജന്യ",
    "make|build|meet|talk|call|chat|join|play|ask|connect|start|find|discover|explore|check|see|read|speak|share|grow|ring|improve|free first|first free",
)

# An offer of a free first chat has a narrower scope than free consultations.
# Keep the qualifier, the medium and the price together in the spoken copy.
FIRST_CHAT = (
    ("मुफ़्त|मुफ्त|फ्री|निःशुल्क|निशुल्क", "पहली|पहला|प्रथम", "चैट", "हर चैट|सभी चैट|सारी चैट|हर कॉल|सभी कॉल|सारी कॉल|हमेशा मुफ़्त|हर बार मुफ़्त",
     "डाउनलोड|इंस्टॉल|इन्स्टॉल|इंस्टाल|बात कर|चैट कर|चैट शुरू|चैट आज़मा|सवाल पूछ|कुंडली देख"),
    ("இலவச|ஃப்ரீ", "முதல்", "சாட்|சேட்|அரட்டை", "எல்லா|அனைத்து", "டவுன்லோட்|இன்ஸ்டால்|பதிவிறக்|பேச|கேளு|தொடங்கு"),
    ("ఉచిత|ఫ్రీ", "తొలి|మొదట", "చాట్", "అన్ని చాట్లు|ప్రతి చాట్|ప్రతి కాల్", "డౌన్‌లోడ్|ఇన్‌స్టాల్|మాట్లాడ|అడగ|ప్రారంభి|చాట్ చేయ"),
    ("ಉಚಿತ|ಫ್ರೀ", "ಮೊದಲ", "ಚಾಟ್", "ಎಲ್ಲಾ ಚಾಟ್|ಪ್ರತಿ ಚಾಟ್|ಪ್ರತಿ ಕರೆ", "ಡೌನ್‌ಲೋಡ್|ಇನ್‌ಸ್ಟಾಲ್|ಮಾತಾಡ|ಮಾತನಾ|ಕೇಳಿ|ಪ್ರಾರಂಭಿಸಿ|ಚಾಟ್ ಮಾಡಿ"),
    ("സൗജന്യ|ഫ്രീ", "ആദ്യ", "ചാറ്റ്", "എല്ലാ ചാറ്റും|എല്ലാ ചാറ്റുകളും|എല്ലാ കോളും", "ഡൗൺലോഡ്|ഇൻസ്റ്റാൾ|സംസാരി|ചോദി|തുടങ്ങ"),
    ("free", "first|initial", "chat", "always free|all chats|every chat|all calls|every call|unlimited free",
     "install|download|ask|start|speak|talk|try|chat with|message an"),
)


def compact(text):
    return "".join(c for c in unicodedata.normalize("NFC", text).casefold()
                   if c.isalnum() or unicodedata.category(c).startswith("M"))


@lru_cache(maxsize=1)
def playbook():
    return json.loads(PLAYBOOK.read_text(encoding="utf-8"))


def for_app(app_key, languages):
    entry = playbook().get(app_key)
    if entry is None:
        return {}
    requested = dict.fromkeys(language.strip().title() for language in languages)
    return {"version": VERSION, "app": app_key, "intent": entry["intent"],
            "examples": {language: entry["examples"][language] for language in requested}}


def owner_ctas(app_key, languages):
    if app_key == "hima" and "Hindi" in languages:
        return {"Hindi":for_app(app_key,["Hindi"])["examples"]["Hindi"][0]}
    return {}


def brand_mention(app_key, language, copy):
    index = LANGUAGES.index(language.strip().title())
    names = (compact(alias) for alias in BRANDS[app_key][index].split("|"))
    return next((name for name in names if name in copy), None)


def check(app_key, language, cta, *, required_by_language=None):
    expected = (required_by_language or {}).get(language)
    if expected and cta != expected:
        raise ValueError(f"Use the owner's full {language} CTA verbatim: {expected}")
    if app_key not in BRANDS:
        return
    index = LANGUAGES.index(language.strip().title())
    copy = compact(cta)
    match = brand_mention(app_key, language, copy)
    if not match:
        raise ValueError(f"Name the assigned app in its spoken {language} CTA.")
    remainder = copy.replace(match, "")
    def contains(terms):
        return any(compact(term) in remainder for term in terms.split("|"))
    if not contains(PAYOFF[app_key][index]) or not contains(NEXT_STEP[index]):
        raise ValueError(f"Finish the {language} CTA with what the viewer can do or gain in this app. Follow currentCtaGuidance.")
    if app_key == "jyotara":
        free, first, chat, wider_offer, invitation = FIRST_CHAT[index]
        prices = re.findall("|".join(re.escape(compact(term)) for term in free.split("|")), remainder)
        if prices:
            if len(prices) != 1 or not contains(first) or not contains(chat) or contains(wider_offer):
                raise ValueError("Jyotara's free offer applies specifically to the first astrologer chat.")
            if not contains(invitation):
                raise ValueError("Invite the viewer to install Jyotara or start the first chat with an astrologer.")
    words = unicodedata.normalize("NFC", cta).strip().rstrip("।॥.?!…, ").split()
    if not words or words[-1].casefold() in {"और", "या", "तो", "से", "को", "के", "अपना", "अपनी", "and", "or", "to", "your", "மற்றும்", "మరియు", "ಮತ್ತು", "ഒപ്പം"}:
        raise ValueError("Complete the final CTA clause before saving the script.")
