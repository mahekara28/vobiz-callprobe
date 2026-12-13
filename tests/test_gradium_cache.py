from callprobe.gradium import synthesize
from callprobe.gradium.cache import AudioCache


async def test_cache_hits_skip_gradium(tmp_path, fake_gradium):
    cache = AudioCache(tmp_path)

    async def synth(text: str, voice: str) -> bytes:
        return await synthesize(text, voice, fake_gradium.config)

    first = await cache.fetch("default", "v1", "Hello", synth)
    second = await cache.fetch("default", "v1", "Hello", synth)
    assert first == second
    assert (cache.hits, cache.misses) == (1, 1)
    assert len(fake_gradium.tts_requests) == 1


def test_cache_keys_on_model_voice_and_text(tmp_path):
    cache = AudioCache(tmp_path)
    paths = {
        cache.path_for("default", "v1", "a"),
        cache.path_for("default", "v2", "a"),
        cache.path_for("default", "v1", "b"),
        cache.path_for("other", "v1", "a"),
    }
    assert len(paths) == 4


async def test_corrupt_entries_are_resynthesized(tmp_path):
    cache = AudioCache(tmp_path)
    path = cache.path_for("default", "v1", "x")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"garbage")
    calls = []

    async def synth(text: str, voice: str) -> bytes:
        calls.append(text)
        return b"\x10" * 160

    assert await cache.fetch("default", "v1", "x", synth) == b"\x10" * 160
    assert calls == ["x"]
    assert cache.get("default", "v1", "x") == b"\x10" * 160
