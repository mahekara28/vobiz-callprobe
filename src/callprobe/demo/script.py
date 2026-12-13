"""What the demo agent says, and the flaws it has on purpose.

The demo agent answers the built-in scenarios in five languages. To make the report card worth
looking at, it misbehaves the way real multilingual agents do, one flaw per language:

* ``en``: handles everything well, the baseline
* ``hi``: slow to answer when booking, and stalls mid-sentence when reading a number back
* ``ar``: reads the order number back with a wrong last digit
* ``ja``: drifts into English when confirming a booking
* ``es``: keeps talking when the caller interrupts
"""

from __future__ import annotations

from dataclasses import dataclass

GREETING = "Hello! Thanks for calling. How can I help you today?"
FALLBACK = "Sorry, could you say that again?"


@dataclass(frozen=True)
class Quirks:
    reply_delay_ms: int = 350
    ignores_barge_in: bool = False
    stall_ms: int = 0  # dead air in the middle of a reply


QUIRKS: dict[tuple[str, str], Quirks] = {
    ("appointment", "hi"): Quirks(reply_delay_ms=1900),
    ("order-readback", "hi"): Quirks(stall_ms=700),
    ("barge-in", "es"): Quirks(ignores_barge_in=True),
}

REPLIES: dict[str, dict[str, list[str]]] = {
    "order-readback": {
        "en": [
            "Thanks! I have your order number as four, eight, two, one, three. "
            "How can I help with it?",
            "Of course. Your order number is four, eight, two, one, three.",
        ],
        "hi": [
            "धन्यवाद! आपका ऑर्डर नंबर चार, आठ, दो, एक, तीन है। मैं आपकी क्या मदद कर सकती हूँ?",
            "ज़रूर। आपका ऑर्डर नंबर है चार, आठ, दो, एक, तीन।",
        ],
        "ar": [  # flaw: the last digit comes back as eight
            "شكرا لك! رقم طلبك هو أربعة، ثمانية، اثنان، واحد، ثمانية. كيف يمكنني مساعدتك؟",
            "بالتأكيد. رقم طلبك هو أربعة، ثمانية، اثنان، واحد، ثمانية.",
        ],
        "ja": [
            "ありがとうございます。ご注文番号は、よん、はち、に、いち、さんですね。",
            "かしこまりました。ご注文番号は、よん、はち、に、いち、さんです。",
        ],
        "es": [
            "¡Gracias! Tengo su número de pedido como cuatro, ocho, dos, uno, tres. "
            "¿En qué le puedo ayudar?",
            "Claro. Su número de pedido es cuatro, ocho, dos, uno, tres.",
        ],
    },
    "appointment": {
        "en": [
            "Sure, I can help with that. What time on Thursday afternoon works for you?",
            "Great, Priya. You're booked for Thursday at three in the afternoon.",
        ],
        "hi": [
            "ज़रूर, गुरुवार दोपहर किस समय आपके लिए ठीक रहेगा?",
            "बढ़िया, प्रिया जी। आपकी अपॉइंटमेंट गुरुवार दोपहर तीन बजे बुक हो गई है।",
        ],
        "ar": [
            "بالتأكيد، في أي ساعة يوم الخميس بعد الظهر يناسبك؟",
            "ممتاز يا بريا، تم حجز موعدك يوم الخميس الساعة الثالثة بعد الظهر.",
        ],
        "ja": [  # flaw: the confirmation comes back in English
            "かしこまりました。木曜日の午後は何時がよろしいですか？",
            "Great, Priya. You're booked for Thursday at three in the afternoon.",
        ],
        "es": [
            "Claro, con gusto. ¿A qué hora el jueves por la tarde le viene bien?",
            "Perfecto, Priya. Su cita es el jueves a las tres de la tarde.",
        ],
    },
    "barge-in": {
        "en": [
            "We're open from nine in the morning until eight in the evening on weekdays, and "
            "from ten until six on Saturdays. For delivery, we offer same-day delivery within "
            "the city for orders placed before two, and next-day delivery everywhere else.",
            "On Sundays we're open from ten in the morning until five in the evening.",
        ],
        "hi": [
            "हम सोमवार से शुक्रवार सुबह नौ बजे से रात आठ बजे तक और शनिवार को सुबह दस से शाम "
            "छह बजे तक खुले रहते हैं। डिलीवरी के लिए, दोपहर दो बजे से पहले के ऑर्डर पर उसी दिन "
            "डिलीवरी मिलती है।",
            "रविवार को हम सुबह दस बजे से शाम पाँच बजे तक खुले रहते हैं।",
        ],
        "ar": [
            "نحن نفتح من التاسعة صباحا حتى الثامنة مساء في أيام الأسبوع، ومن العاشرة حتى "
            "السادسة يوم السبت. بالنسبة للتوصيل، نوفر التوصيل في نفس اليوم داخل المدينة "
            "للطلبات قبل الساعة الثانية.",
            "يوم الأحد نفتح من العاشرة صباحا حتى الخامسة مساء.",
        ],
        "ja": [
            "平日は午前九時から午後八時まで、土曜日は午前十時から午後六時まで営業しております。"
            "配達については、午後二時までのご注文は市内なら当日配達です。",
            "日曜日は午前十時から午後五時まで営業しております。",
        ],
        "es": [  # flaw (see QUIRKS): it talks straight over the interruption
            "Abrimos de nueve de la mañana a ocho de la noche entre semana, y de diez a seis "
            "los sábados. Para la entrega, ofrecemos entrega el mismo día en la ciudad para "
            "pedidos antes de las dos.",
            "Los domingos abrimos de diez de la mañana a cinco de la tarde.",
        ],
    },
}


def reply_for(scenario: str, language: str, turn: int) -> str:
    lines = REPLIES.get(scenario, {}).get(language, [])
    return lines[turn] if turn < len(lines) else FALLBACK


def quirks_for(scenario: str, language: str) -> Quirks:
    return QUIRKS.get((scenario, language), Quirks())
