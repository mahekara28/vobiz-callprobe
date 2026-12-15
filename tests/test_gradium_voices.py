import httpx
import pytest

from callprobe.gradium import GradiumConfig, GradiumError, voices

CONFIG = GradiumConfig(api_key="k")

CATALOG_JSON = [
    {"uid": "ar-plain", "name": "Zed", "language": "ar"},
    {
        "uid": "ar-service",
        "name": "Layla",
        "language": "ar-SA",
        "tags": [{"category": "use-case", "value": "Customer service"}],
    },
    {"uid": "ja-1", "name": "Yuki", "language": "Japanese"},
    {"uid": "ko-1", "name": "Minji", "language": "ko_KR"},
    {"name": "no uid, ignored", "language": "fi"},
    "not a dict",
]


def test_parse_catalog_normalises_languages():
    catalog = voices.parse_catalog(CATALOG_JSON)
    assert [(v.uid, v.language) for v in catalog] == [
        ("ar-plain", "ar"),
        ("ar-service", "ar"),
        ("ja-1", "ja"),
        ("ko-1", "ko"),
    ]


def test_pick_prefers_customer_service_voices():
    catalog = voices.parse_catalog(CATALOG_JSON)
    assert voices.pick_from_catalog(catalog, "ar").uid == "ar-service"
    assert voices.pick_from_catalog(catalog, "fi") is None


async def test_resolve_order_override_default_catalog():
    catalog = voices.parse_catalog(CATALOG_JSON)
    chosen = await voices.resolve(
        ["en", "hi", "ar", "ja"], CONFIG, {"hi": "my-hindi"}, catalog=catalog
    )
    assert chosen == {
        "en": "Bla6SbVMczYnOhfK",
        "hi": "my-hindi",
        "ar": "ar-service",
        "ja": "ja-1",
    }


async def test_resolve_names_missing_languages():
    with pytest.raises(GradiumError, match="no Gradium voice found for fi, sv"):
        await voices.resolve(["fi", "sv"], CONFIG, catalog=[])


async def test_resolve_does_not_fetch_catalog_when_not_needed():
    # No catalog and no network: every language has an override or a default.
    assert await voices.resolve(["en", "fi"], CONFIG, {"fi": "v"}) == {
        "en": "Bla6SbVMczYnOhfK",
        "fi": "v",
    }


async def test_fetch_catalog_sends_key_and_params():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers["x-api-key"]
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json=CATALOG_JSON)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        catalog = await voices.fetch_catalog(CONFIG, client)
    assert seen == {"key": "k", "params": {"include_catalog": "true", "limit": "10000"}}
    assert len(catalog) == 4


async def test_fetch_catalog_errors():
    transport = httpx.MockTransport(lambda request: httpx.Response(401))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(GradiumError, match="HTTP 401"):
            await voices.fetch_catalog(CONFIG, client)
    with pytest.raises(GradiumError, match="not a list"):
        voices.parse_catalog({"voices": []})


def test_voice_gender_comes_from_the_catalog_tags():
    assert voices.Voice("a", "A", "hi", ("region=in", "gender=female")).gender == "female"
    assert voices.Voice("b", "B", "hi", ("Gender=Male",)).gender == "male"
    assert voices.Voice("c", "C", "hi", ("gender=neutral",)).gender == ""
    assert voices.Voice("d", "D", "hi").gender == ""


async def test_pick_returns_the_default_voice_with_its_details():
    hindi = voices.Voice("3bIdO9CHnAh_pRAf", "Brittany", "hi", ("gender=female",))
    config = GradiumConfig("k")
    picked = await voices.pick("hi", config, catalog=[hindi])
    assert picked == hindi
    assert picked.gender == "female"
    unknown = await voices.pick("hi", config, catalog=[])
    assert unknown.uid == "3bIdO9CHnAh_pRAf"
    assert unknown.gender == ""
