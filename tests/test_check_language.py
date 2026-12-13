import pytest

from callprobe.checks.base import Status
from callprobe.checks.language import LanguageCheck, detect
from tests.checks_helpers import SPEECH, context, recording


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("Sure, I can help you with your order today.", "en"),
        ("Claro, con gusto le ayudo con su pedido.", "es"),
        ("Bien sûr, je peux vous aider avec votre commande.", "fr"),
        ("Natürlich, ich helfe Ihnen gerne mit Ihrer Bestellung.", "de"),
        ("Claro, posso ajudar você com o seu pedido.", "pt"),
        ("Certo, posso aiutarla con il suo ordine, grazie.", "it"),
        ("Natuurlijk, ik help u graag met uw bestelling.", "nl"),
        ("Toki, voin auttaa teidän tilauksen kanssa, kiitos.", "fi"),
        ("Selvfølgelig, jeg kan hjelpe deg med det, takk.", "no"),
        ("Självklart, jag kan hjälpa dig med det, tack.", "sv"),
        ("Oczywiście, mogę pomóc, czy to jest pana zamówienie?", "pl"),
        ("जी हाँ, मैं आपके ऑर्डर में मदद कर सकती हूँ।", "hi"),
        ("بالتأكيد، يمكنني مساعدتك في طلبك.", "ar"),
        ("はい、ご注文についてお手伝いします。", "ja"),
        ("네, 주문을 도와드리겠습니다.", "ko"),
    ],
)
def test_detects_all_fifteen_languages(text, code):
    assert detect(text) == code


@pytest.mark.parametrize("text", ["", "Okay.", "48213", "हाँ", "はい"])
def test_too_short_is_none(text):
    assert detect(text) is None


async def test_language_pass():
    rec = recording([(1.0, 2.0, False)], [(0.1, SPEECH), (2.5, SPEECH)])
    ctx = context(
        rec,
        "hi",
        greeting="Hello, how can I help you today?",  # fixed opening line: not judged
        t0="आपका ऑर्डर नंबर चार आठ दो एक तीन है।",
    )
    result = await LanguageCheck().run(ctx)
    assert result.status is Status.PASS
    assert result.data == {"turn 1": "hi"}


async def test_language_fails_on_switch_to_english():
    rec = recording([(1.0, 2.0, False)], [(2.5, SPEECH)])
    ctx = context(rec, "hi", t0="Your order number is four eight two one three.")
    result = await LanguageCheck().run(ctx)
    assert result.status is Status.FAIL
    assert result.detail == "expected hi, heard turn 1 in en"


async def test_language_fails_without_any_transcript():
    rec = recording([(1.0, 2.0, False)], [(2.5, SPEECH)])
    result = await LanguageCheck().run(context(rec, "ja"))
    assert result.status is Status.FAIL


async def test_language_skips_when_too_short():
    rec = recording([(1.0, 2.0, False)], [(2.5, SPEECH)])
    result = await LanguageCheck().run(context(rec, "en", t0="Okay."))
    assert result.status is Status.SKIP
