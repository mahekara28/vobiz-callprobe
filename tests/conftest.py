from collections.abc import AsyncIterator

import pytest

from tests.fakes.gradium import FakeGradium


@pytest.fixture
async def fake_gradium() -> AsyncIterator[FakeGradium]:
    server = await FakeGradium().start()
    try:
        yield server
    finally:
        await server.stop()
