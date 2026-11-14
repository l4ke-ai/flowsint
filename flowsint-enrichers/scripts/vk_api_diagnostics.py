"""Check which VK API methods the configured tokens can call. Read-only: never
touches Neo4j or Flowsint, prints only method status and returned field names.

Usage (from flowsint-enrichers/):
    VK_ACCESS_TOKEN=... [VK_USER_TOKEN=...] [VK_API_VERSION=5.199] \
        uv run python scripts/vk_api_diagnostics.py [public_profile_id_or_name]
"""

import asyncio
import os
import sys
from typing import Any

from flowsint_enrichers.social.vk_client import (
    PROFILE_FIELDS,
    VkApiError,
    VkClient,
    VkUnavailableError,
)


async def probe(label: str, client: VkClient, method: str, **params: Any) -> None:
    try:
        result = await client.call(method, **params)
    except VkApiError as e:
        print(f"[{label}] {method}: ERROR {e.code} ({type(e).__name__}): {e}")
        return
    except VkUnavailableError as e:
        print(f"[{label}] {method}: UNAVAILABLE: {e}")
        return
    if isinstance(result, list) and result and isinstance(result[0], dict):
        keys = sorted(result[0])
    elif isinstance(result, dict):
        keys = sorted(result)
    else:
        keys = []
    print(f"[{label}] {method}: OK, fields: {', '.join(keys) or '(empty)'}")


async def main() -> int:
    target = sys.argv[1] if len(sys.argv) > 1 else "1"
    tokens = {
        "service": os.getenv("VK_ACCESS_TOKEN"),
        "user": os.getenv("VK_USER_TOKEN"),
    }
    if not any(tokens.values()):
        print("Set VK_ACCESS_TOKEN (service key) and/or VK_USER_TOKEN.")
        return 2
    for label, token in tokens.items():
        if not token:
            print(f"[{label}] token not set, skipped")
            continue
        client = VkClient(token=token)
        print(f"[{label}] API version {client.api_version}")
        await probe(label, client, "users.get", user_ids=target, fields=PROFILE_FIELDS)
        await probe(label, client, "utils.resolveScreenName", screen_name="durov")
        await probe(label, client, "users.search", q="Иван", count=1)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
