import asyncio

import httpx
import pytest

from flowsint_enrichers.social.vk_client import (
    MAX_CANDIDATES,
    VkAuthError,
    VkCaptchaError,
    VkClient,
    VkMethodUnavailableError,
    VkRateLimitError,
    VkUnavailableError,
)

from .vk_fakes import FakeVk, err, make_client, user, users_by_ref


def run(coro):
    return asyncio.run(coro)


def test_profile_found_maps_public_fields():
    u = user(
        101,
        screen_name="test_user",
        photo_200="https://example.invalid/a.jpg",
        city={"id": 1, "title": "Тестоград"},
        bdate="1.2.1990",
        status="hello",
    )
    fake = FakeVk({"users.get": users_by_ref([u])})
    p = run(make_client(fake).get_profile("test_user"))
    assert p.vk_id == 101
    assert p.screen_name == "test_user"
    assert p.city == "Тестоград"
    assert p.birth_date == "1.2.1990"
    assert p.status == "hello"
    assert p.photo_url == "https://example.invalid/a.jpg"
    assert p.is_closed is False
    assert p.profile_url == "https://vk.com/id101"


def test_profile_not_found_returns_none():
    fake = FakeVk({"users.get": users_by_ref([])})
    assert run(make_client(fake).get_profile("nobody_here")) is None


def test_token_and_version_sent_in_body_not_url():
    fake = FakeVk({"users.get": users_by_ref([user(1)])})
    run(make_client(fake, api_version="5.131").get_profile("1"))
    call = fake.calls[0]
    assert call["access_token"] == "secret-test-token"
    assert call["v"] == "5.131"


def test_auth_error_raised_without_token_in_message():
    fake = FakeVk({"users.get": lambda b: err(5, "User authorization failed")})
    with pytest.raises(VkAuthError) as e:
        run(make_client(fake).get_profile("1"))
    assert "secret-test-token" not in str(e.value)


def test_rate_limit_retried_then_succeeds():
    replies = [err(6, "Too many requests per second"), err(9, "Flood control")]
    fake = FakeVk({"users.get": lambda b: replies.pop(0) if replies else [user(7)]})
    p = run(make_client(fake).get_profile("7"))
    assert p.vk_id == 7
    assert fake.methods() == ["users.get"] * 3


def test_rate_limit_gives_up_after_max_attempts():
    fake = FakeVk({"users.get": lambda b: err(6, "Too many requests per second")})
    with pytest.raises(VkRateLimitError):
        run(make_client(fake, max_attempts=2).get_profile("7"))
    assert len(fake.calls) == 2


def test_captcha_is_not_retried_or_solved():
    fake = FakeVk({"users.get": lambda b: err(14, "Captcha needed")})
    with pytest.raises(VkCaptchaError):
        run(make_client(fake).get_profile("7"))
    assert len(fake.calls) == 1


def test_search_with_service_token_is_method_unavailable():
    fake = FakeVk(
        {
            "users.search": lambda b: err(
                28, "Application authorization failed: method is unavailable"
            )
        }
    )
    with pytest.raises(VkMethodUnavailableError):
        run(make_client(fake).search_users("Тест Тестов"))


def test_search_caps_candidate_count():
    fake = FakeVk({"users.search": lambda b: {"count": 0, "items": []}})
    run(make_client(fake).search_users("Тест Тестов", count=500))
    assert fake.calls[0]["count"] == str(MAX_CANDIDATES)


def test_temporary_unavailability_retried():
    state = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        state["n"] += 1
        if state["n"] == 1:
            raise httpx.ConnectTimeout("timeout")
        if state["n"] == 2:
            return httpx.Response(503)
        return FakeVk({"users.get": users_by_ref([user(3)])})(request)

    assert run(make_client(flaky).get_profile("3")).vk_id == 3
    assert state["n"] == 3


def test_unavailable_after_retries():
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502)

    with pytest.raises(VkUnavailableError):
        run(make_client(down).get_profile("3"))


def test_resolve_screen_name_free_name_is_none():
    fake = FakeVk({"utils.resolveScreenName": lambda b: []})
    assert run(make_client(fake).resolve_screen_name("free_name")) is None


def test_missing_token_rejected():
    with pytest.raises(VkAuthError):
        VkClient(token="")


def test_repr_hides_token():
    assert "secret" not in repr(VkClient(token="secret-test-token"))


def test_non_json_reply_is_unavailable_not_a_crash():
    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>maintenance</html>")

    with pytest.raises(VkUnavailableError):
        run(make_client(html).get_profile("3"))


def test_vk_proxy_env_routes_vk_calls_through_proxy(monkeypatch):
    from flowsint_enrichers.social import vk_client

    seen = []
    real = httpx.AsyncClient

    def recording_client(**kwargs):
        seen.append(kwargs.get("proxy"))
        fake = FakeVk({"users.get": users_by_ref([user(1)])})
        return real(transport=httpx.MockTransport(fake))

    monkeypatch.setattr(vk_client.httpx, "AsyncClient", recording_client)
    monkeypatch.setenv("VK_PROXY", "http://vk-proxy:8080")
    run(VkClient(token="t", min_interval=0).get_profile("1"))
    monkeypatch.delenv("VK_PROXY")
    run(VkClient(token="t", min_interval=0).get_profile("1"))
    assert seen == ["http://vk-proxy:8080", None]


def test_russian_language_requested_by_default(monkeypatch):
    monkeypatch.delenv("VK_API_LANG", raising=False)
    fake = FakeVk({"users.get": users_by_ref([user(1)])})
    run(make_client(fake).get_profile("1"))
    assert fake.calls[0]["lang"] == "ru"
    monkeypatch.setenv("VK_API_LANG", "en")
    run(make_client(fake).get_profile("1"))
    assert fake.calls[1]["lang"] == "en"
