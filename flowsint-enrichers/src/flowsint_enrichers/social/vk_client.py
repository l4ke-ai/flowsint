"""Minimal async client for the official VK API (https://dev.vk.ru/ru/api/overview).

Only public data through documented methods: users.get, utils.resolveScreenName
and users.search. No cookies, passwords, private endpoints or CAPTCHA solving.
The access token is sent in the POST body and never logged or put into error
messages.
"""

import asyncio
import os
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import httpx

VK_API_URL = "https://api.vk.com/method/"
DEFAULT_API_VERSION = "5.199"
# Public profile fields only; is_closed/deactivated come back by default.
PROFILE_FIELDS = "screen_name,photo_200,city,bdate,status"
MAX_CANDIDATES = 10
# VK allows about 3 requests per second per token.
MIN_REQUEST_INTERVAL = 0.34

# Error codes: https://dev.vk.ru/ru/reference/errors
RETRYABLE_CODES = {6, 9, 10, 29}  # too many rps, flood, internal, rate limit
METHOD_UNAVAILABLE_CODES = {27, 28, 1051}  # wrong token type for the method
ACCESS_DENIED_CODES = {15, 30}
NOT_FOUND_CODES = {18, 113}  # deleted/banned, invalid user id


class VkApiError(Exception):
    def __init__(self, code: int, message: str, method: str):
        self.code = code
        self.method = method
        super().__init__(f"VK API {method} error {code}: {message}")


class VkAuthError(VkApiError):
    """Error 5: token missing, expired or revoked."""


class VkRateLimitError(VkApiError):
    """Errors 6/9/29 after all retries."""


class VkCaptchaError(VkApiError):
    """Error 14: VK asks for a CAPTCHA. Never solved automatically."""


class VkAccessDeniedError(VkApiError):
    """Errors 15/30: content not available to this token."""


class VkMethodUnavailableError(VkApiError):
    """Errors 27/28/1051: method needs another token type (e.g. a user token)."""


class VkUnavailableError(Exception):
    """VK API unreachable (network, timeout, HTTP 5xx) after all retries."""


def _error_class(code: int) -> type:
    if code == 5:
        return VkAuthError
    if code == 14:
        return VkCaptchaError
    if code in RETRYABLE_CODES:
        return VkRateLimitError
    if code in ACCESS_DENIED_CODES:
        return VkAccessDeniedError
    if code in METHOD_UNAVAILABLE_CODES:
        return VkMethodUnavailableError
    return VkApiError


@dataclass
class VkProfile:
    vk_id: int
    first_name: str
    last_name: str
    screen_name: Optional[str] = None
    photo_url: Optional[str] = None
    city: Optional[str] = None
    birth_date: Optional[str] = None
    status: Optional[str] = None
    is_closed: Optional[bool] = None
    deactivated: Optional[str] = None  # "deleted" / "banned"

    @property
    def profile_url(self) -> str:
        # id-based URL survives screen_name changes.
        return f"https://vk.com/id{self.vk_id}"

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    @classmethod
    def from_api(cls, user: Dict[str, Any]) -> "VkProfile":
        city = user.get("city")
        return cls(
            vk_id=int(user["id"]),
            first_name=user.get("first_name") or "",
            last_name=user.get("last_name") or "",
            screen_name=user.get("screen_name") or None,
            photo_url=user.get("photo_200") or None,
            city=city.get("title") if isinstance(city, dict) else None,
            birth_date=user.get("bdate") or None,
            status=user.get("status") or None,
            is_closed=user.get("is_closed"),
            deactivated=user.get("deactivated"),
        )


class VkClient:
    def __init__(
        self,
        token: str,
        api_version: Optional[str] = None,
        timeout: float = 10.0,
        max_attempts: int = 3,
        backoff: float = 1.0,
        min_interval: float = MIN_REQUEST_INTERVAL,
        http_client: Optional[httpx.AsyncClient] = None,
        proxy: Optional[str] = None,
        lang: Optional[str] = None,
    ):
        if not token:
            raise VkAuthError(5, "no access token configured", "client")
        self._token = token
        self.api_version = (
            api_version or os.getenv("VK_API_VERSION") or DEFAULT_API_VERSION
        )
        self._timeout = timeout
        self._max_attempts = max_attempts
        self._backoff = backoff
        self._min_interval = min_interval
        self._http = http_client
        # Only VK calls use it, e.g. a Russian VPN exit (docker-compose.vk-proxy.yml).
        self._proxy = proxy or os.getenv("VK_PROXY") or None
        # Without it VK answers in English: "Nizhny Novgorod", Latin names.
        self.lang = lang or os.getenv("VK_API_LANG") or "ru"
        self._lock = asyncio.Lock()
        self._last_call = 0.0

    def __repr__(self) -> str:
        return f"VkClient(api_version={self.api_version!r})"  # no token

    async def _throttle(self) -> None:
        async with self._lock:
            wait = self._last_call + self._min_interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()

    async def _post(self, method: str, data: Dict[str, Any]) -> httpx.Response:
        if self._http is not None:
            return await self._http.post(VK_API_URL + method, data=data)
        async with httpx.AsyncClient(timeout=self._timeout, proxy=self._proxy) as http:
            return await http.post(VK_API_URL + method, data=data)

    async def call(self, method: str, **params: Any) -> Any:
        data = {k: v for k, v in params.items() if v is not None}
        data["access_token"] = self._token
        data["v"] = self.api_version
        data["lang"] = self.lang
        last_error: Exception = VkUnavailableError(f"VK API {method}: no attempts")
        for attempt in range(self._max_attempts):
            if attempt:
                await asyncio.sleep(self._backoff * 2 ** (attempt - 1))
            await self._throttle()
            try:
                response = await self._post(method, data)
            except httpx.HTTPError as e:
                # str(e) of transport errors never includes the POST body.
                last_error = VkUnavailableError(f"VK API {method}: {type(e).__name__}")
                continue
            if response.status_code == 429 or response.status_code >= 500:
                last_error = VkUnavailableError(
                    f"VK API {method}: HTTP {response.status_code}"
                )
                continue
            if response.status_code != 200:
                raise VkUnavailableError(
                    f"VK API {method}: HTTP {response.status_code}"
                )
            try:
                body = response.json()
            except ValueError:
                # e.g. an HTML maintenance page with status 200.
                last_error = VkUnavailableError(f"VK API {method}: non-JSON reply")
                continue
            error = body.get("error")
            if error is None:
                return body.get("response")
            code = int(error.get("error_code", 0))
            exc = _error_class(code)(code, str(error.get("error_msg", "")), method)
            if code in RETRYABLE_CODES:
                last_error = exc
                continue
            raise exc
        raise last_error

    async def get_profiles(self, user_ids: List[str]) -> List[VkProfile]:
        """users.get for numeric ids or screen names; unknown ids are skipped."""
        if not user_ids:
            return []
        try:
            users = await self.call(
                "users.get", user_ids=",".join(user_ids), fields=PROFILE_FIELDS
            )
        except VkApiError as e:
            if e.code in NOT_FOUND_CODES:
                return []
            raise
        return [VkProfile.from_api(u) for u in users or []]

    async def get_profile(self, user_id: str) -> Optional[VkProfile]:
        profiles = await self.get_profiles([user_id])
        return profiles[0] if profiles else None

    async def resolve_screen_name(self, screen_name: str) -> Optional[Dict[str, Any]]:
        """{"type": "user"|"group"|"application", "object_id": int} or None."""
        result = await self.call("utils.resolveScreenName", screen_name=screen_name)
        # VK returns an empty list when the name is free.
        return result if isinstance(result, dict) and result else None

    async def search_users(
        self, query: str, count: int = MAX_CANDIDATES
    ) -> List[VkProfile]:
        """users.search: needs a user token (service token gets error 28)."""
        result = await self.call(
            "users.search",
            q=query,
            count=max(1, min(count, MAX_CANDIDATES)),
            fields=PROFILE_FIELDS,
        )
        return [VkProfile.from_api(u) for u in (result or {}).get("items", [])]
