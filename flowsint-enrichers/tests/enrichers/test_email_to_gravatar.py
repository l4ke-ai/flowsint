import hashlib

import pytest

from flowsint_enrichers.email.to_gravatar import EmailToGravatarEnricher
from tests.fakes import failures, run_pipeline

EMAIL = "ann@example.com"
HASH = hashlib.md5(EMAIL.encode()).hexdigest()
AVATAR = f"https://www.gravatar.com/avatar/{HASH}"
PROFILE = f"https://www.gravatar.com/{HASH}.json"


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(EmailToGravatarEnricher)


@pytest.mark.asyncio
async def test_profile_is_linked_to_the_email(enricher, http, graph):
    http.reply(AVATAR)
    entry = {"displayName": "Ann", "aboutMe": "Hi", "currentLocation": "Almaty"}
    http.reply(PROFILE, json={"entry": [entry]})

    [gravatar] = await run_pipeline(enricher, EMAIL)

    assert gravatar.hash == HASH
    assert gravatar.display_name == "Ann"
    assert (gravatar.about_me, gravatar.location) == ("Hi", "Almaty")
    assert graph.edges == [(EMAIL, "HAS_GRAVATAR", "Ann")]


@pytest.mark.asyncio
async def test_avatar_without_a_public_profile_is_kept(enricher, http, graph):
    http.reply(AVATAR)
    http.reply(PROFILE, status=404)

    [gravatar] = await run_pipeline(enricher, EMAIL)

    assert (gravatar.hash, gravatar.exists) == (HASH, True)
    assert graph.edges == [(EMAIL, "HAS_GRAVATAR", HASH)]


@pytest.mark.asyncio
async def test_no_avatar_is_an_empty_result(enricher, http, graph, log_records):
    http.reply(AVATAR, status=404)

    assert await run_pipeline(enricher, EMAIL) == []
    assert graph.nodes == []
    assert not failures(log_records)


@pytest.mark.asyncio
async def test_connection_error_is_logged_as_a_failure(enricher, http, log_records):
    http.fail(AVATAR)

    assert await run_pipeline(enricher, EMAIL) == []
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#19: looks the same as no avatar")
async def test_rate_limit_is_reported(enricher, http, log_records):
    http.reply(AVATAR, status=429)

    await run_pipeline(enricher, EMAIL)

    assert failures(log_records)
