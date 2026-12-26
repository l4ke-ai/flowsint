import pytest
import requests

from flowsint_enrichers.email.to_leaks import EmailToBreachesEnricher
from tests.fakes import failures, run_pipeline

API = "https://haveibeenpwned.com/api/v3/breachedaccount/"
KEY = "hibp-secret"
BREACH = {
    "Name": "Example",
    "Title": "Example Forum",
    "Domain": "example.com",
    "BreachDate": "2020-01-02",
    "PwnCount": 1000,
    "DataClasses": ["Email addresses", "Passwords"],
    "IsVerified": True,
}


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(EmailToBreachesEnricher, {"HIBP_API_KEY": KEY})


@pytest.mark.asyncio
async def test_each_email_is_linked_to_its_own_breaches(enricher, http, graph):
    http.reply(API + "ann@example.com", json=[BREACH])
    http.reply(API + "bob@example.com", status=404)

    [(email, breach)] = await run_pipeline(
        enricher, "ann@example.com", "bob@example.com"
    )

    assert email == "ann@example.com"
    assert (breach.name, breach.pwncount) == ("Example", 1000)
    assert breach.breachdate == "2020-01-02"
    assert breach.dataclasses == ["Email addresses", "Passwords"]
    assert graph.edges == [("ann@example.com", "FOUND_IN_BREACH", "Example Forum")]
    assert http.requests[0].headers["hibp-api-key"] == KEY
    assert "truncateResponse=false" in http.requests[0].url


@pytest.mark.asyncio
async def test_no_breaches_is_not_a_failure(enricher, http, log_records):
    http.reply(API, status=404)

    assert await run_pipeline(enricher, "ann@example.com") == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 429, 503])
async def test_refusal_is_logged_with_its_status(enricher, http, log_records, status):
    http.reply(API, status=status)

    assert await run_pipeline(enricher, "ann@example.com") == []
    assert any(str(status) in message for message in failures(log_records))


@pytest.mark.asyncio
async def test_network_failure_is_logged_without_the_key(enricher, http, log_records):
    http.fail(API, requests.ConnectionError)

    assert await run_pipeline(enricher, "ann@example.com") == []
    assert failures(log_records)
    assert KEY not in str(log_records)


@pytest.mark.asyncio
async def test_missing_key_stops_the_run(make_enricher, http):
    with pytest.raises(Exception, match="HIBP_API_KEY"):
        await run_pipeline(make_enricher(EmailToBreachesEnricher), "ann@example.com")
    assert http.requests == []
