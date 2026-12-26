"""Enrichers that find domains by registrant through Whoxy reverse WHOIS."""

from urllib.parse import parse_qs, urlsplit

import pytest

from flowsint_enrichers.email.to_domains import EmailToDomainsEnricher
from flowsint_enrichers.individual.to_domains import IndividualToDomainsEnricher
from flowsint_enrichers.organization.to_domains import OrgToDomainsEnricher
from flowsint_types.individual import Individual
from flowsint_types.organization import Organization
from tests.fakes import failures, run_pipeline

API = "https://api.whoxy.com/"
KEY = "whoxy-secret"


def person(name):
    first, last = name.split()
    return Individual(first_name=first, last_name=last, full_name=name)


# name: (class, field in the query, factory of inputs, two inputs)
COVERS = {
    "email_to_domains": (
        EmailToDomainsEnricher,
        "email",
        str,
        ("ann@example.net", "bob@example.net"),
    ),
    "individual_to_domains": (
        IndividualToDomainsEnricher,
        "name",
        person,
        ("Ann Lee", "Bob Ray"),
    ),
    "org_to_domains": (
        OrgToDomainsEnricher,
        "company",
        lambda name: Organization(name=name),
        ("Example LLC", "Sample LLC"),
    ),
}
pytestmark = pytest.mark.parametrize(
    "cls, field, make_input, values", COVERS.values(), ids=COVERS
)
CONTACT = {
    "full_name": "Carl Poe",
    "company_name": "Poe Hosting",
    "email_address": "carl@example.net",
    "phone_number": "+12025550123",
    "mailing_address": "1 Main St",
    "city_name": "Almaty",
    "zip_code": "050000",
    "country_name": "Kazakhstan",
}


def reply(*domains, contact=CONTACT):
    return {
        "status": 1,
        "total_results": len(domains),
        "search_result": [
            {"domain_name": domain, "registrant_contact": contact} for domain in domains
        ],
    }


def linked_domains(graph, value):
    return [
        end
        for start, label, end in graph.edges
        if (start, label) == (value, "HAS_REGISTERED_DOMAIN")
    ]


@pytest.fixture
def enricher(make_enricher, monkeypatch, cls):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    return make_enricher(cls, {"WHOXY_API_KEY": KEY})


@pytest.mark.asyncio
async def test_domain_and_its_contact_are_linked(
    enricher, http, graph, field, make_input, values
):
    http.reply(API, json=reply("example.com"))

    [domain] = await run_pipeline(enricher, make_input(values[0]))

    assert domain.domain == "example.com"
    assert linked_domains(graph, values[0]) == ["example.com"]
    assert set(graph.edges) >= {
        ("Carl Poe", "IS_REGISTRANT_CONTACT", "example.com"),
        ("Carl Poe", "HAS_EMAIL", "carl@example.net"),
        ("Carl Poe", "LIVES_AT", "1 Main St, Almaty, Kazakhstan"),
    }
    assert "WORKS_FOR" not in {label for _, label, _ in graph.edges}
    [request] = http.requests
    query = parse_qs(urlsplit(request.url).query)
    assert query == {"key": [KEY], "reverse": ["whois"], field: [values[0]]}


@pytest.mark.asyncio
@pytest.mark.parametrize("hidden", ["REDACTED FOR PRIVACY", "Data Protected"])
@pytest.mark.parametrize("real", [False, True])
async def test_only_a_real_contact_creates_a_person(
    enricher, http, graph, field, make_input, values, hidden, real
):
    contact = {key: hidden for key in CONTACT}
    if real:
        contact["full_name"] = "Privacy Jones"
    http.reply(API, json=reply("example.com", contact=contact))

    await run_pipeline(enricher, make_input(values[0]))

    labels = [node.nodeLabel for node in graph.nodes]
    assert hidden not in labels
    assert ("Privacy Jones" in labels) == real


@pytest.mark.asyncio
async def test_domain_with_a_hidden_contact_is_still_linked(
    enricher, http, graph, field, make_input, values
):
    hidden = {key: "REDACTED FOR PRIVACY" for key in CONTACT}
    http.reply(API, json=reply("example.com", "example.org", contact=hidden))

    await run_pipeline(enricher, make_input(values[0]))

    assert linked_domains(graph, values[0]) == ["example.com", "example.org"]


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
async def test_failure_is_logged(
    enricher, http, graph, log_records, field, make_input, values, answer
):
    http.reply(API, **answer)

    assert await run_pipeline(enricher, make_input(values[0])) == []
    assert graph.nodes == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_http_error_does_not_log_the_key(
    enricher, http, log_records, field, make_input, values
):
    http.reply(API, status=500)

    await run_pipeline(enricher, make_input(values[0]))

    assert KEY not in str(log_records)


@pytest.mark.asyncio
async def test_contact_is_linked_to_every_domain(
    request, enricher, http, graph, field, make_input, values
):
    http.reply(API, json=reply("example.com", "example.org"))

    await run_pipeline(enricher, make_input(values[0]))

    contacts = ["Carl Poe"]
    if "org_to" in request.node.callspec.id:
        contacts.append("Poe Hosting")
    for contact in contacts:
        assert [
            end
            for start, label, end in graph.edges
            if (start, label) == (contact, "IS_REGISTRANT_CONTACT")
        ] == ["example.com", "example.org"]
    labels = [node.nodeLabel for node in graph.nodes]
    assert [labels.count(contact) for contact in contacts] == [1] * len(contacts)


@pytest.mark.asyncio
async def test_every_role_and_shared_detail_of_a_contact_is_linked(
    enricher, http, graph, field, make_input, values
):
    answer = reply("example.com")
    [found] = answer["search_result"]
    found["administrative_contact"] = CONTACT
    found["technical_contact"] = CONTACT | {"full_name": "Dana Fox"}
    http.reply(API, json=answer)

    await run_pipeline(enricher, make_input(values[0]))

    assert set(graph.edges) >= {
        ("Carl Poe", "IS_REGISTRANT_CONTACT", "example.com"),
        ("Carl Poe", "IS_ADMINISTRATIVE_CONTACT", "example.com"),
        ("Dana Fox", "IS_TECHNICAL_CONTACT", "example.com"),
        ("Dana Fox", "HAS_EMAIL", "carl@example.net"),
        ("Dana Fox", "LIVES_AT", "1 Main St, Almaty, Kazakhstan"),
    }
    phones = [start for start, label, _ in graph.edges if label == "HAS_PHONE"]
    assert {"Carl Poe", "Dana Fox"} <= set(phones)


@pytest.mark.asyncio
async def test_shared_domain_is_linked_to_both_inputs(
    enricher, http, graph, field, make_input, values
):
    http.reply(API, json=reply("example.com"))

    await run_pipeline(enricher, *map(make_input, values))

    assert [linked_domains(graph, value) for value in values] == [["example.com"]] * 2


@pytest.mark.asyncio
async def test_nothing_found_is_not_a_failure(
    enricher, http, graph, log_records, field, make_input, values
):
    http.reply(API, json={"status": 1, "total_results": 0})

    assert await run_pipeline(enricher, make_input(values[0])) == []
    assert graph.nodes == []
    assert not failures(log_records)
