"""Manual smoke test against the real VK API. Skipped unless configured:

    VK_ACCESS_TOKEN=... VK_SMOKE_PROFILE=<public test profile id or screen name> \
        uv run python -m pytest tests/enrichers/test_vk_smoke.py -q

Add VK_USER_TOKEN=... to also try users.search. Never writes to Neo4j.
"""

import asyncio
import os

import pytest

from flowsint_enrichers.social.vk_client import VkClient

TOKEN = os.getenv("VK_ACCESS_TOKEN")
PROFILE = os.getenv("VK_SMOKE_PROFILE")
USER_TOKEN = os.getenv("VK_USER_TOKEN")

pytestmark = pytest.mark.skipif(
    not (TOKEN and PROFILE), reason="set VK_ACCESS_TOKEN and VK_SMOKE_PROFILE"
)


def test_real_profile_lookup():
    profile = asyncio.run(VkClient(token=TOKEN or "").get_profile(PROFILE or ""))
    assert profile is not None
    assert profile.vk_id > 0
    assert profile.profile_url == f"https://vk.com/id{profile.vk_id}"


def test_real_screen_name_resolution():
    client = VkClient(token=TOKEN or "")
    profile = asyncio.run(client.get_profile(PROFILE or ""))
    assert profile is not None and profile.screen_name
    resolved = asyncio.run(client.resolve_screen_name(profile.screen_name))
    assert resolved == {"type": "user", "object_id": profile.vk_id}


@pytest.mark.skipif(not USER_TOKEN, reason="set VK_USER_TOKEN")
def test_real_search_with_user_token():
    client = VkClient(token=USER_TOKEN or "")
    profile = asyncio.run(VkClient(token=TOKEN or "").get_profile(PROFILE or ""))
    assert profile is not None
    found = asyncio.run(client.search_users(profile.full_name))
    assert len(found) <= 10
