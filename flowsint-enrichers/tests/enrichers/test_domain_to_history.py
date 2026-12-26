from urllib.parse import parse_qs, urlsplit

import pytest

from flowsint_enrichers.domain.to_history import DomainToHistoryEnricher
from tests.fakes import failures, run_pipeline

API = "https://api.whoxy.com/"
KEY = "whoxy-secret"
CONTACT = {
    "full_name": "Ann Lee",
    "company_name": "Example LLC",
    "email_address": "ann@example.net, info@example.net",
    "phone_number": "+12025550123",
    "mailing_address": "1 Main St",
    "city_name": "Almaty",
    "zip_code": "050000",
    "country_name": "Kazakhstan",
}


def reply(**contacts):
    return {"status": 1, "whois_records": [{"domain_name": "example.com", **contacts}]}


@pytest.fixture
def enricher(make_enricher, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    return make_enricher(DomainToHistoryEnricher, {"WHOXY_API_KEY": KEY})


@pytest.mark.asyncio
async def test_former_owner_is_linked_to_the_domain(enricher, http, graph):
    http.reply(API, json=reply(registrant_contact=CONTACT))

    [domain] = await run_pipeline(enricher, "example.com")

    assert domain.domain == "example.com"
    assert set(graph.edges) >= {
        ("Ann Lee", "IS_REGISTRANT_CONTACT", "example.com"),
        ("Ann Lee", "HAS_EMAIL", "ann@example.net"),
        ("Ann Lee", "HAS_EMAIL", "info@example.net"),
        ("Ann Lee", "LIVES_AT", "1 Main St, Almaty, Kazakhstan"),
        ("Example LLC", "IS_REGISTRANT_CONTACT", "example.com"),
    }
    assert "HAS_PHONE" in {label for _, label, _ in graph.edges}
    [request] = http.requests
    query = parse_qs(urlsplit(request.url).query)
    assert query == {"key": [KEY], "history": ["example.com"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value",
    ["REDACTED FOR PRIVACY", "REDACTED", "Data Protected", "Privacy Protect LLC"],
)
async def test_hidden_owner_creates_no_people_or_companies(
    enricher, http, graph, value
):
    http.reply(API, json=reply(registrant_contact=dict.fromkeys(CONTACT, value)))

    await run_pipeline(enricher, "example.com")

    assert not {"Individual", "Organization"} & {type(n).__name__ for n in graph.nodes}


@pytest.mark.asyncio
async def test_domain_is_not_related_to_itself(enricher, http, graph):
    http.reply(API, json=reply(registrant_contact=CONTACT))

    await run_pipeline(enricher, "example.com")

    assert not [edge for edge in graph.edges if edge[0] == edge[2]]


@pytest.mark.asyncio
async def test_other_domain_in_the_history_is_related(enricher, http, graph):
    answer = reply(registrant_contact=CONTACT)
    answer["whois_records"][0]["domain_name"] = "example.org"
    http.reply(API, json=answer)

    await run_pipeline(enricher, "example.com")

    assert ("example.com", "HAS_RELATED_DOMAIN", "example.org") in graph.edges


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [
        {"status": 429},
        {"status": 500},
        {"json": {"status": 0, "status_reason": "Invalid API Key"}},
    ],
    ids=["rate limit", "HTTP error", "refused by the API"],
)
async def test_failure_is_logged(enricher, http, graph, log_records, answer):
    http.reply(API, **answer)

    assert await run_pipeline(enricher, "example.com") == []
    assert graph.nodes == []
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["connection", "HTTP status"])
async def test_failure_does_not_log_the_key(enricher, http, log_records, failure):
    if failure == "connection":
        http.fail(API)
    else:
        http.reply(API, status=500)

    await run_pipeline(enricher, "example.com")

    assert KEY not in str(log_records)


@pytest.mark.asyncio
async def test_shared_owner_is_linked_to_both_domains(
    enricher, http, graph, monkeypatch
):
    pauses = []
    monkeypatch.setattr("time.sleep", pauses.append)
    for name in ("example.com", "example.org"):
        record = {"domain_name": name, "registrant_contact": CONTACT}
        http.reply(
            f"{API}?key={KEY}&history={name}",
            json={"status": 1, "whois_records": [record]},
        )

    await run_pipeline(enricher, "example.com", "example.org")

    assert {
        end for start, label, end in graph.edges if label == "IS_REGISTRANT_CONTACT"
    } == {"example.com", "example.org"}
    # The API limits the rate of requests.
    assert pauses == [1]


@pytest.mark.asyncio
async def test_every_role_and_shared_detail_of_a_contact_is_linked(
    enricher, http, graph
):
    http.reply(
        API,
        json=reply(
            registrant_contact=CONTACT,
            administrative_contact=CONTACT,
            technical_contact=CONTACT | {"full_name": "Dana Fox"},
        ),
    )

    await run_pipeline(enricher, "example.com")

    assert set(graph.edges) >= {
        ("Ann Lee", "IS_REGISTRANT_CONTACT", "example.com"),
        ("Ann Lee", "IS_ADMINISTRATIVE_CONTACT", "example.com"),
        ("Example LLC", "IS_ADMINISTRATIVE_CONTACT", "example.com"),
        ("Dana Fox", "IS_TECHNICAL_CONTACT", "example.com"),
        ("Dana Fox", "HAS_EMAIL", "ann@example.net"),
        ("Dana Fox", "LIVES_AT", "1 Main St, Almaty, Kazakhstan"),
    }
    phones = {start for start, label, _ in graph.edges if label == "HAS_PHONE"}
    assert phones == {"Ann Lee", "Dana Fox"}
    assert [n.nodeLabel for n in graph.nodes].count("Ann Lee") == 1


@pytest.mark.asyncio
async def test_nothing_found_is_not_a_failure(enricher, http, log_records):
    http.reply(API, json={"status": 1, "total_results": 0, "whois_records": []})

    assert await run_pipeline(enricher, "example.com") == []
    assert not failures(log_records)
