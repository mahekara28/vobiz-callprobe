import pytest

from callprobe import languages


def test_fifteen_languages_matching_gradium_codes():
    assert len(languages.LANGUAGES) == 15
    assert set(languages.LANGUAGES) == {
        *["en", "fr", "de", "es", "pt", "ar", "nl", "fi", "hi", "it", "ja", "ko", "no", "pl", "sv"],
    }


def test_get_is_case_and_space_insensitive():
    assert languages.get(" HI ").name == "Hindi"


def test_get_unknown_lists_supported():
    with pytest.raises(languages.UnknownLanguageError, match="Gradium supports: en"):
        languages.get("ta")


def test_parse_list_keeps_order_and_dedupes():
    assert [lang.code for lang in languages.parse_list("hi, ar,hi,ja")] == ["hi", "ar", "ja"]


def test_parse_list_all():
    assert len(languages.parse_list("all")) == 15


@pytest.mark.parametrize("value", ["", " , ", "xx"])
def test_parse_list_rejects_bad_input(value):
    with pytest.raises(languages.UnknownLanguageError):
        languages.parse_list(value)
