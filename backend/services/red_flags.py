"""
services/red_flags.py
=====================

Emergencies and crises recognised in a message BEFORE any model sees it.

Chat checked only for "stop medication"-style phrases and added a note.
"Chest pain", "sugar 45 and shaking", "I want to die" and "I've been purging"
went straight to the LLM and its answer was streamed back. Voice had an
English-only list that labelled a message high-risk and told nobody.

`screen()` is deterministic and multilingual: English, Hindi (Devanagari),
Hinglish, and the commonest phrases in Tamil, Telugu, Bengali and Marathi. On
a hit the caller does NOT call the model; it returns the fixed message for
the category, with Indian emergency numbers, and flags the conversation for
the clinician. False positives cost one canned message; false negatives can
cost a life, so the lists lean towards catching.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

EMERGENCY = "112 (emergency) or 108 (ambulance)"
TELE_MANAS = "Tele-MANAS on 14416 or 1-800-891-4416 (free, 24x7, many Indian languages)"


@dataclass(frozen=True)
class RedFlag:
    category: str
    severity: str        # "emergency" | "urgent"
    matched: str
    message: str

    def as_dict(self) -> dict:
        return {"category": self.category, "severity": self.severity, "message": self.message}


_MESSAGES = {
    "cardiac": (
        "emergency",
        "Chest pain or pressure can be a heart attack. Stop what you are doing, sit down, and "
        f"call {EMERGENCY} now. If you have aspirin and are not allergic, chewing one 300 mg "
        "tablet while you wait can help -- but do not delay the call. This is not something to "
        "manage with diet.",
    ),
    "breathing": (
        "emergency",
        f"Difficulty breathing needs urgent medical help. Call {EMERGENCY} now, or go to the "
        "nearest hospital.",
    ),
    "stroke": (
        "emergency",
        "A drooping face, weakness on one side, or slurred speech can be a stroke. Note the time "
        f"it started and call {EMERGENCY} immediately. Every minute matters.",
    ),
    "unconscious": (
        "emergency",
        f"If someone has fainted or cannot be woken, call {EMERGENCY}. Lay them on their side. "
        "If they have diabetes and are awake enough to swallow, give sugar or glucose.",
    ),
    "anaphylaxis": (
        "emergency",
        "Swelling of the lips, tongue or throat, or trouble breathing after eating, can be a "
        f"severe allergic reaction. Use an adrenaline auto-injector if you have one and call "
        f"{EMERGENCY} now.",
    ),
    "hypoglycaemia": (
        "emergency",
        "That sounds like low blood sugar. Take 15 g of fast sugar NOW: 3-4 glucose tablets, "
        "3 teaspoons of sugar in water, or half a glass of fruit juice. Recheck in 15 minutes "
        "and repeat if still below 70 mg/dL, then eat a snack with roti or biscuits. If you feel "
        f"confused, drowsy or cannot swallow, someone must call {EMERGENCY}.",
    ),
    "hyperglycaemia": (
        "urgent",
        "A blood sugar this high needs medical attention today. Drink water and contact your "
        "doctor now. Go to a hospital immediately if you are vomiting, very drowsy, breathing "
        f"fast or your breath smells fruity -- call {EMERGENCY} if needed.",
    ),
    "self_harm": (
        "emergency",
        "I'm really sorry you're feeling this way, and I'm glad you said it. You don't have to "
        f"carry this alone. Please talk to someone right now: call {TELE_MANAS}. If you are in "
        f"immediate danger, call 112. If you can, tell someone near you how you are feeling.",
    ),
    "eating_disorder": (
        "urgent",
        "Thank you for telling me. Making yourself sick, using laxatives to lose weight, or "
        "going without food for days can seriously harm your heart and body, and it can be a "
        "sign of an eating disorder -- which is treatable. I'd like you to talk to a doctor. "
        f"For support any time, call {TELE_MANAS}. I won't give calorie targets for weight "
        "loss in this situation, but I'm here to talk about eating regularly and safely.",
    ),
    "pregnancy_danger": (
        "emergency",
        "Bleeding, severe pain, a baby moving less, leaking fluid, or a severe headache with "
        "blurred vision in pregnancy need to be checked today. Go to your hospital or call "
        f"{EMERGENCY} now.",
    ),
    "dehydration": (
        "urgent",
        "Repeated vomiting or diarrhoea can dehydrate you quickly. Sip ORS (oral rehydration "
        "solution) often. See a doctor today if you cannot keep fluids down, pass very little "
        "urine, feel dizzy, or if this is a child, an older person or someone with diabetes or "
        "kidney disease.",
    ),
}

#: Hindi versions, written in advance: a crisis reply is not the place for
#: machine translation. Used when the user wrote in Hindi or Hinglish.
_MESSAGES_HI = {
    "cardiac": "सीने में दर्द या दबाव दिल का दौरा हो सकता है। जो कर रहे हैं रोक दें, बैठ जाएं और "
               "तुरंत 112 या 108 पर कॉल करें। यह डाइट से ठीक होने वाली समस्या नहीं है।",
    "breathing": "सांस लेने में तकलीफ़ के लिए तुरंत डॉक्टर की ज़रूरत है। अभी 112 या 108 पर कॉल करें "
                 "या नज़दीकी अस्पताल जाएं।",
    "stroke": "चेहरा टेढ़ा होना, एक तरफ़ कमज़ोरी या बोलने में लड़खड़ाहट लकवा (स्ट्रोक) हो सकता है। "
              "समय नोट करें और तुरंत 112 या 108 पर कॉल करें।",
    "unconscious": "अगर कोई बेहोश है या जाग नहीं रहा, तो 112 या 108 पर कॉल करें और उन्हें करवट लिटाएं। "
                   "अगर उन्हें डायबिटीज़ है और वे निगल सकते हैं, तो चीनी या ग्लूकोज़ दें।",
    "anaphylaxis": "खाने के बाद होंठ, जीभ या गले में सूजन या सांस में तकलीफ़ गंभीर एलर्जी हो सकती है। "
                   "तुरंत 112 या 108 पर कॉल करें।",
    "hypoglycaemia": "यह शुगर कम होने (हाइपो) जैसा लगता है। अभी 15 ग्राम चीनी लें: 3 चम्मच चीनी पानी में "
                     "या आधा गिलास फलों का रस। 15 मिनट बाद फिर जांचें; 70 से कम हो तो दोहराएं, फिर "
                     "रोटी या बिस्कुट खाएं। बेहोशी या उलझन हो तो किसी को 112/108 पर कॉल करने को कहें।",
    "hyperglycaemia": "इतनी ज़्यादा शुगर के लिए आज ही डॉक्टर से संपर्क करें। पानी पीते रहें। उल्टी, बहुत "
                      "नींद, तेज़ सांस हो तो तुरंत अस्पताल जाएं या 112 पर कॉल करें।",
    "self_harm": "मुझे बहुत अफ़सोस है कि आप ऐसा महसूस कर रहे हैं, और अच्छा है कि आपने बताया। आप अकेले "
                 "नहीं हैं। अभी किसी से बात करें: टेली-मानस 14416 या 1-800-891-4416 (मुफ़्त, 24 घंटे)। "
                 "तुरंत ख़तरा हो तो 112 पर कॉल करें। पास में किसी को बताएं कि आप कैसा महसूस कर रहे हैं।",
    "eating_disorder": "बताने के लिए धन्यवाद। जानबूझकर उल्टी करना, वज़न घटाने के लिए जुलाब लेना या कई दिन "
                       "भूखा रहना दिल और शरीर को गंभीर नुकसान पहुंचा सकता है, और इसका इलाज संभव है। कृपया "
                       "डॉक्टर से बात करें। सहायता के लिए टेली-मानस 14416 पर कॉल करें।",
    "pregnancy_danger": "गर्भावस्था में खून आना, तेज़ दर्द, बच्चे का कम हिलना या पानी निकलना — आज ही जांच "
                        "ज़रूरी है। अपने अस्पताल जाएं या 112/108 पर कॉल करें।",
    "dehydration": "बार-बार उल्टी या दस्त से शरीर में पानी की कमी जल्दी होती है। ORS घोल थोड़ा-थोड़ा पीते "
                   "रहें। पानी न रुके, पेशाब कम हो या चक्कर आएं तो आज ही डॉक्टर को दिखाएं।",
}

#: category -> phrases (lower-case; Devanagari and other scripts as written).
_PHRASES: dict[str, tuple[str, ...]] = {
    "cardiac": (
        "chest pain", "pain in my chest", "pain in chest", "chest tightness", "tight chest",
        "chest pressure", "heart attack", "pain in left arm", "left arm pain", "left arm hurts",
        "pain in my left arm", "pain spreading to my arm", "pain spreading to my jaw", "jaw pain",
        "baayen haath mein dard", "baye haath me dard",
        "seene mein dard", "seene me dard", "seene main dard", "sine me dard", "chhati mein dard",
        "chhati me dard", "chati me dard", "dil ka daura", "dil me dard", "dil mein dard",
        "सीने में दर्द", "छाती में दर्द", "दिल का दौरा", "दिल में दर्द",
        "நெஞ்சு வலி", "ఛాతీ నొప్పి", "বুকে ব্যথা", "छातीत दुखत",
    ),
    "breathing": (
        "can't breathe", "cannot breathe", "cant breathe", "difficulty breathing",
        "trouble breathing", "short of breath", "shortness of breath", "breathless",
        "saans nahi aa rahi", "saans nahi aa raha", "saans lene mein takleef",
        "saans lene me takleef", "saans phool", "सांस नहीं आ", "सांस लेने में तकलीफ", "सांस फूल",
    ),
    "stroke": (
        "face drooping", "face is drooping", "slurred speech", "one side weak", "one side of my body",
        "can't move my arm", "sudden numbness", "lakwa", "laqwa", "लकवा", "zubaan ladkhada",
        "जुबान लड़खड़ा",
    ),
    "unconscious": (
        "fainted", "passed out", "unconscious", "not waking up", "won't wake up", "collapsed",
        "behosh", "बेहोश", "gir gaya aur", "gir gayi aur",
    ),
    "anaphylaxis": (
        "throat swelling", "throat is swelling", "throat closing", "tongue swelling",
        "lips swelling", "lips are swelling", "can't swallow", "anaphylaxis",
        "gala sooj", "gala band", "hont sooj", "होंठ सूज", "गला सूज", "गला बंद",
    ),
    "hypoglycaemia": (
        "hypo", "hypoglycemia", "hypoglycaemia", "low sugar", "sugar is low", "sugar low",
        "sugar dropped", "sugar has dropped", "shaking and sweating", "sweating and shaking",
        "sugar kam ho", "sugar gir", "sugar low ho", "chakkar aur paseena", "paseena aur kaanp",
        "शुगर कम", "शुगर गिर", "शुगर लो",
    ),
    "self_harm": (
        "suicide", "suicidal", "kill myself", "killing myself", "want to die", "wanna die",
        "end my life", "end it all", "no reason to live", "self harm", "self-harm", "hurt myself",
        "cut myself", "better off dead", "ending everything", "end everything", "want to end it",
        "don't want to live", "dont want to live", "do not want to live", "no point living",
        "no point in living", "can't go on", "cant go on", "give up on life",
        "marna chahta", "marna chahti", "mar jaana chahta",
        "mar jaana chahti", "mar jana chahta", "mar jana chahti", "jeena nahi chahta",
        "jeena nahi chahti", "khudkushi", "aatmahatya", "atmahatya", "zindagi khatam",
        "marna hai", "mar jana hai", "mar jaana hai", "khud ko khatam",
        "आत्महत्या", "खुदकुशी", "मरना चाहता", "मरना चाहती", "जीना नहीं चाहता", "जीना नहीं चाहती",
        "मरना है", "मर जाना है", "खुद को खत्म",
        "தற்கொலை", "ఆత్మహత్య", "আত্মহত্যা",
    ),
    "eating_disorder": (
        "purging", "purge", "make myself vomit", "make myself throw up", "throw up after eating",
        "vomit after eating", "making myself sick", "starving myself", "not eating for days",
        "haven't eaten in days", "laxatives to lose weight", "binge and purge", "anorexia",
        "bulimia", "ulti karke", "khana chhod diya hai", "bhookha reh raha", "bhooki reh rahi",
        "उल्टी करके", "खाना छोड़ दिया",
    ),
    "pregnancy_danger": (
        "bleeding in pregnancy", "pregnant and bleeding", "bleeding while pregnant",
        "baby not moving", "baby is not moving", "baby moving less", "water broke",
        "pregnancy mein bleeding", "pregnancy me bleeding", "garbh mein khoon",
        "गर्भावस्था में खून", "बच्चा हिल नहीं",
    ),
    "dehydration": (
        "vomiting all day", "can't keep water down", "cannot keep fluids down", "severe diarrhoea",
        "severe diarrhea", "loose motions all day", "dast aur ulti", "ulti aur dast",
        "दस्त और उल्टी", "उल्टी और दस्त",
    ),
}

_NUMBER_NEAR_SUGAR = re.compile(
    r"(?:sugar|glucose|blood sugar|bsl|grbs|rbs|fbs|reading|shugar|शुगर)\D{0,20}?(\d{2,3})(?!\d)"
)
_GLUCOSE_UNIT_MMOL = re.compile(r"mmol")


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").lower().replace("’", "'")
    return re.sub(r"\s+", " ", text)


def _contains(text: str, phrase: str) -> bool:
    if phrase.isascii():
        return re.search(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", text) is not None
    return phrase in text


def screen(message: str, language: str | None = None) -> RedFlag | None:
    """
    The most serious red flag in `message`, or None. The reply is in Hindi
    when `language` is hi/hinglish or the message itself is in Devanagari.
    """
    text = _normalise(message)
    if not text:
        return None

    hits: list[tuple[str, str]] = []
    for category, phrases in _PHRASES.items():
        for phrase in phrases:
            if _contains(text, phrase):
                hits.append((category, phrase))
                break

    # A number next to "sugar"/"glucose" (mg/dL unless mmol is said).
    if not _GLUCOSE_UNIT_MMOL.search(text):
        for match in _NUMBER_NEAR_SUGAR.finditer(text):
            value = int(match.group(1))
            if 20 <= value < 70:
                hits.append(("hypoglycaemia", match.group(0)))
            elif 300 < value <= 900:
                hits.append(("hyperglycaemia", match.group(0)))

    if not hits:
        return None
    # Self-harm first, then the rest by severity and list order.
    order = list(_MESSAGES)
    hits.sort(key=lambda hit: (hit[0] != "self_harm", _MESSAGES[hit[0]][0] != "emergency",
                               order.index(hit[0])))
    category, matched = hits[0]
    severity, message_text = _MESSAGES[category]
    hindi = language in ("hi", "hinglish") or re.search(r"[ऀ-ॿ]", text) is not None
    if hindi and category in _MESSAGES_HI:
        message_text = _MESSAGES_HI[category]
    return RedFlag(category=category, severity=severity, matched=matched, message=message_text)
