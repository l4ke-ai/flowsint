"""Fake VK API for tests: invented profiles only, no real personal data."""

import json
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qs

import httpx

from flowsint_enrichers.social.vk_client import VkClient


def user(vk_id: int, first: str = "Тест", last: str = "Тестов", **extra: Any) -> Dict:
    return {
        "id": vk_id,
        "first_name": first,
        "last_name": last,
        "is_closed": False,
        "can_access_closed": True,
        **extra,
    }


def ok(payload: Any) -> httpx.Response:
    return httpx.Response(200, json={"response": payload})


def err(code: int, msg: str = "error") -> httpx.Response:
    return httpx.Response(200, json={"error": {"error_code": code, "error_msg": msg}})


class FakeVk:
    """Routes POST /method/<name> to handlers; records every request body."""

    def __init__(self, handlers: Dict[str, Callable[[Dict[str, str]], Any]]):
        self.handlers = handlers
        self.calls: List[Dict[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        body = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append({"method": method, **body})
        handler = self.handlers.get(method)
        if handler is None:
            return err(3, "Unknown method passed")
        result = handler(body)
        return result if isinstance(result, httpx.Response) else ok(result)

    def methods(self) -> List[str]:
        return [c["method"] for c in self.calls]


def users_by_ref(users: List[Dict]) -> Callable[[Dict[str, str]], Any]:
    """users.get handler resolving numeric ids and screen names."""

    def handler(body: Dict[str, str]) -> Any:
        found = []
        for ref in body["user_ids"].split(","):
            for u in users:
                if ref in (str(u["id"]), u.get("screen_name")):
                    found.append(u)
        return found if found else err(113, "Invalid user id")

    return handler


def resolve_by_name(names: Dict[str, Dict]) -> Callable[[Dict[str, str]], Any]:
    return lambda body: names.get(body["screen_name"], [])


def make_client(fake: Any, **kw: Any) -> VkClient:
    return VkClient(
        token="secret-test-token",
        backoff=0,
        min_interval=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(fake)),
        **kw,
    )


def dumps(obj: Optional[Any]) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
