import pytest

from callprobe.checks.base import Status
from callprobe.checks.readback import ReadbackCheck, digit_stream
from tests.checks_helpers import SPEECH, context, recording


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Your order number is four, eight, two, one, three.", "en"),
        ("Your order is 48213.", "en"),
        ("Order 48,213, got it.", "en"),
        ("El número es cuatro ocho dos uno tres.", "es"),
        ("Le numéro est quatre huit deux un trois.", "fr"),
        ("Die Nummer ist vier acht zwei eins drei.", "de"),
        ("O número é quatro oito dois um três.", "pt"),
        ("Il numero è quattro otto due uno tre.", "it"),
        ("Het nummer is vier acht twee een drie.", "nl"),
        ("Numero on neljä kahdeksan kaksi yksi kolme.", "fi"),
        ("Nummeret er fire åtte to en tre.", "no"),
        ("Numret är fyra åtta två ett tre.", "sv"),
        ("Numer to cztery osiem dwa jeden trzy.", "pl"),
        ("आपका ऑर्डर नंबर चार आठ दो एक तीन है।", "hi"),
        ("आपका ऑर्डर नंबर ४८२१३ है।", "hi"),
        ("رقم طلبك هو أربعة ثمانية اثنان واحد ثلاثة.", "ar"),
        ("رقم طلبك هو ٤٨٢١٣.", "ar"),
        ("ご注文番号は、よん、はち、に、いち、さんです。", "ja"),
        ("ご注文番号は四八二一三です。", "ja"),
        ("ご注文番号は４８２１３です。", "ja"),
        ("주문 번호는 사 팔 이 일 삼 입니다.", "ko"),
    ],
)
def test_digit_stream_reads_digits_in_every_language(text, language):
    assert "48213" in digit_stream(text, language)


def test_quantity_does_not_count_as_digits():
    assert "48213" not in digit_stream("forty-eight thousand two hundred and thirteen", "en")


async def test_readback_pass_and_fail():
    rec = recording([(1.0, 2.0, False)], [(2.5, SPEECH)])
    good = await ReadbackCheck().run(context(rec, t0="That's four eight two one three."))
    assert good.status is Status.PASS
    bad = await ReadbackCheck().run(context(rec, t0="That's four eight two one eight."))
    assert bad.status is Status.FAIL
    assert bad.detail == "expected 48213; agent said 48218"


async def test_readback_is_judged_per_reply():
    # "...four eight" at the end of one reply and "two one three" at the start of the next
    # must not join into a false 48213.
    rec = recording([(1.0, 2.0, False), (4.0, 5.0, False)], [(2.5, SPEECH), (5.5, SPEECH)])
    ctx = context(rec, t0="Your code starts four eight.", t1="Two one three is the rest.")
    result = await ReadbackCheck().run(ctx)
    assert result.status is Status.FAIL
    assert result.detail == "expected 48213; agent said 48, 213"


async def test_readback_reports_distinct_digits_once():
    rec = recording([(1.0, 2.0, False), (4.0, 5.0, False)], [(2.5, SPEECH), (5.5, SPEECH)])
    ctx = context(rec, t0="It is 48218.", t1="Yes, 48218.")
    result = await ReadbackCheck().run(ctx)
    assert result.detail == "expected 48213; agent said 48218"


async def test_readback_fails_without_transcripts():
    rec = recording([(1.0, 2.0, False)], [])
    result = await ReadbackCheck().run(context(rec))
    assert result.status is Status.FAIL


async def test_readback_skips_when_not_expected():
    from callprobe import scenarios

    rec = recording([(1.0, 2.0, False)], [(2.5, SPEECH)])
    ctx = context(rec, t0="Hello")
    ctx.scenario = scenarios.parse(
        {"id": "x", "title": "X", "goal": "g", "locales": {"en": {"turns": ["a"]}}}
    )
    assert (await ReadbackCheck().run(ctx)).status is Status.SKIP
