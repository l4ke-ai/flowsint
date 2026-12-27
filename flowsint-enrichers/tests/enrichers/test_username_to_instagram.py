"""The profile and the posts are invented."""

from datetime import datetime
from types import SimpleNamespace
from typing import Any

import instaloader
import pytest
from instaloader.exceptions import (
    AbortDownloadException,
    ConnectionException,
    LoginRequiredException,
    ProfileNotExistsException,
)

from flowsint_core.core.enums import EventLevel
from flowsint_enrichers.social import to_instagram
from flowsint_enrichers.social.to_instagram import UsernameToInstagram
from flowsint_types.username import Username
from tests.fakes import run_pipeline

NAME = "vydumka.test"


def post(number: int = 1, **fields: Any) -> SimpleNamespace:
    return SimpleNamespace(
        **{
            "shortcode": f"code{number}",
            "caption": "Первая строка\nВторая #тег",
            "caption_hashtags": ["тег"],
            "owner_username": NAME,
            "date_utc": datetime(2026, 1, 2, 3, 4, 5),
            "likes": 7,
            "comments": 2,
            **fields,
        }
    )


@pytest.fixture
def instagram(monkeypatch):
    """Prepares the answer of Instagram; a post can be an error."""

    def answer(*posts: Any, error: Any = None, **fields: Any) -> None:
        def get_posts() -> Any:
            for item in posts:
                if isinstance(item, Exception):
                    raise item
                yield item

        def from_username(context: Any, name: str) -> SimpleNamespace:
            if error:
                raise error
            profile = {
                "username": NAME,
                "userid": 42,
                "full_name": "Выдуманный Профиль",
                "biography": "О себе",
                "followers": 5,
                "followees": 6,
                "is_verified": False,
                "is_private": False,
                "get_posts": get_posts,
            }
            return SimpleNamespace(**{**profile, **fields})

        fake = SimpleNamespace(from_username=from_username)
        monkeypatch.setattr(to_instagram.instaloader, "Profile", fake)

    return answer


@pytest.fixture
def make(make_enricher):
    return lambda **params: make_enricher(UsernameToInstagram, params=params)


@pytest.mark.asyncio
async def test_profile(instagram, make, graph):
    instagram(post())

    [account] = await run_pipeline(make(), Username(value=f"@{NAME}"))

    assert (
        account.model_dump().items()
        >= {
            # The same node as the one found by Sherlock
            "id": f"{NAME}@instagram.com",
            "profile_url": f"https://www.instagram.com/{NAME}/",
            "display_name": "Выдуманный Профиль",
            "bio": "О себе",
            "followers_count": 5,
            "following_count": 6,
            "is_private": False,
            "instagram_id": "42",
        }.items()
    )
    # Posts are not read until asked for
    assert [edge[1] for edge in graph.edges] == ["HAS_SOCIAL_ACCOUNT"]


@pytest.mark.asyncio
async def test_posts(instagram, make, graph):
    instagram(post(1), post(2, owner_username="other"), post(3))

    await run_pipeline(make(max_posts="2"), Username(value=NAME))

    assert [edge[1] for edge in graph.edges] == [
        "HAS_SOCIAL_ACCOUNT",
        "PUBLISHED",
        "CO_PUBLISHED",
    ]
    document = graph.nodes[2]
    assert (
        document.model_dump().items()
        >= {
            "nodeKey": "instagram:post:code1",
            "title": "Первая строка",
            "description": "Первая строка\nВторая #тег",
            "source_url": "https://www.instagram.com/p/code1/",
            "created_date": "2026-01-02T03:04:05Z",
            "keywords": ["тег"],
            "like_count": 7,
        }.items()
    )


@pytest.mark.parametrize(
    "caption, title",
    [(None, "Instagram code1"), ("а" * 81, "а" * 80 + "…"), ("а" * 80, "а" * 80)],
)
def test_title_of_a_post(caption, title):
    assert to_instagram.to_document(post(caption=caption)).title == title


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "problem, reason",
    [
        (LoginRequiredException("x"), "Instagram asks to log in"),
        (ConnectionException("429 Too Many Requests"), "429"),
        (AbortDownloadException("checkpoint_required"), "checkpoint_required"),
    ],
)
async def test_posts_read_before_an_error_are_kept(
    instagram, make, graph, log_records, problem, reason
):
    instagram(post(1), problem)

    await run_pipeline(make(max_posts="5"), Username(value=NAME))

    assert len(graph.nodes) == 3
    assert "1 posts of 5 are added" in str(log_records)
    assert reason in str(log_records)


@pytest.mark.asyncio
async def test_private_profile(instagram, make, graph, log_records):
    instagram(AssertionError("must not be read"), is_private=True)

    [account] = await run_pipeline(make(max_posts="5"), Username(value=NAME))

    assert account.is_private
    assert "the profile is private" in str(log_records)


@pytest.mark.asyncio
async def test_hidden_profile_is_not_called_missing(
    instagram, make, graph, log_records
):
    instagram(error=ProfileNotExistsException("x"))

    assert await run_pipeline(make(), Username(value=NAME)) == []

    assert "It may still exist" in str(log_records)
    assert graph.nodes == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error", [ConnectionException("429"), AbortDownloadException("429")]
)
async def test_refusal_fails_the_scan(instagram, make, error):
    instagram(error=error)
    enricher = make()

    await enricher.execute([{"value": NAME}])

    assert enricher.outcome == EventLevel.FAILED
    assert "429" in enricher.errors[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["../accounts", "a b", "имя", "a" * 31])
async def test_other_names_are_not_sent(instagram, make, name):
    instagram(error=AssertionError("must not be asked"))
    enricher = make()

    await enricher.execute([{"value": name}])

    assert "cannot be an Instagram username" in enricher.errors[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["-1", "13"])
async def test_limit_of_posts_is_checked(instagram, make, value):
    instagram()
    enricher = make(max_posts=value)

    await enricher.execute([{"value": NAME}])

    assert "from 0 to 12" in enricher.errors[0]


def test_client_does_not_sleep_when_limited():
    """With the real Instaloader."""
    client = to_instagram.new_client()

    assert client.context.max_connection_attempts == 1
    assert client.context.request_timeout == 30
    assert not client.context.is_logged_in
    with pytest.raises(instaloader.ConnectionException, match="in 30 min"):
        client.context._rate_controller.sleep(1800)
