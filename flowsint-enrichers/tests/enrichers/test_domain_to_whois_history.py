import pytest

from flowsint_enrichers.domain.to_whois_history import DomainToWhoisHistoryEnricher
from tests.fakes import failures, run_pipeline

API = "https://whois-history.whoisxmlapi.com/"
KEY = "whoisxml-secret"
CONTACT = {
    "name": "Ann Lee",
    "organization": "Example LLC",
    "email": "ann@example.net",
    "telephone": "+12025550123",
    "street": "1 Main St",
    "city": "Almaty",
    "postalCode": "050000",
    "country": "KAZAKHSTAN",
}
HIDDEN = [{key: value for key in CONTACT} for value in ("REDACTED", "Data Protected")]


def reply(*contacts):
    records = [
        {
            "domainName": "example.com",
            "registrarName": f"Registrar {number}",
            "createdDateISO8601": "2001-02-03T00:00:00+00:00",
            "registrantContact": contact,
        }
        for number, contact in enumerate(contacts, 1)
    ]
    return {"recordsCount": len(records), "records": records}


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(DomainToWhoisHistoryEnricher, {"WHOISXML_API_KEY": KEY})


@pytest.mark.asyncio
async def test_former_owner_is_linked_to_the_domain(enricher, http, graph):
    http.reply(API, json=reply(CONTACT))

    [record] = await run_pipeline(enricher, "example.com")

    assert (record.registrar, record.city) == ("Registrar 1", "Almaty")
    assert record.creation_date == "2001-02-03T00:00:00+00:00"
    assert set(graph.edges) == {
        ("example.com", "HAS_WHOIS", "example.com - Example LLC"),
        ("Example LLC", "HAS_DOMAIN", "example.com"),
        ("example.com - Example LLC", "REGISTERED_BY", "ann@example.net"),
        ("Ann Lee", "IS_REGISTRANT_CONTACT", "example.com"),
        ("Ann Lee", "HAS_EMAIL", "ann@example.net"),
        ("example.com", "REGISTERED_IN", "1 Main St, Almaty, KAZAKHSTAN"),
    }


@pytest.mark.asyncio
async def test_hidden_owner_creates_no_person_or_address(enricher, http, graph):
    http.reply(API, json=reply(*HIDDEN))

    await run_pipeline(enricher, "example.com")

    assert not {"Individual", "Location"} & {type(n).__name__ for n in graph.nodes}


@pytest.mark.asyncio
async def test_hidden_owner_creates_no_organization(enricher, http, graph):
    http.reply(API, json=reply(*HIDDEN))

    await run_pipeline(enricher, "example.com")

    assert "Organization" not in {type(n).__name__ for n in graph.nodes}


@pytest.mark.asyncio
async def test_no_records_is_an_empty_result(enricher, http, graph, log_records):
    http.reply(API, json={"recordsCount": 0, "records": []})

    assert await run_pipeline(enricher, "example.com") == []
    assert graph.nodes == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [{"status": 403}, {"text": "<html>"}])
async def test_failure_is_logged(enricher, http, log_records, answer):
    http.reply(API, **answer)

    assert await run_pipeline(enricher, "example.com") == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_http_error_does_not_log_the_key(enricher, http, log_records):
    http.reply(API, status=403)

    await run_pipeline(enricher, "example.com")

    assert KEY not in str(log_records)


@pytest.mark.asyncio
async def test_repeated_contact_keeps_all_of_its_links(enricher, http, graph):
    answer = reply(CONTACT, CONTACT | {"organization": "Sample LLC"}, CONTACT)
    first, second, third = answer["records"]
    first["administrativeContact"] = CONTACT
    second["technicalContact"] = CONTACT | {"name": "Dana Fox"}
    third["domainName"] = "example.org"
    http.reply(API, json=answer)

    await run_pipeline(enricher, "example.com")

    assert set(graph.edges) >= {
        ("Ann Lee", "IS_REGISTRANT_CONTACT", "example.com"),
        ("Ann Lee", "IS_ADMINISTRATIVE_CONTACT", "example.com"),
        ("Dana Fox", "IS_TECHNICAL_CONTACT", "example.com"),
        ("Dana Fox", "HAS_EMAIL", "ann@example.net"),
        ("example.com - Example LLC", "REGISTERED_BY", "ann@example.net"),
        ("example.com - Sample LLC", "REGISTERED_BY", "ann@example.net"),
        ("Example LLC", "HAS_DOMAIN", "example.org"),
        ("example.org", "REGISTERED_IN", "1 Main St, Almaty, KAZAKHSTAN"),
    }
    labels = [node.nodeLabel for node in graph.nodes]
    for label in ("Ann Lee", "Example LLC", "ann@example.net"):
        assert labels.count(label) == 1


@pytest.mark.asyncio
async def test_refusal_with_status_200_is_logged(enricher, http, log_records):
    http.reply(API, json={"code": 403, "messages": "Out of credits"})

    assert await run_pipeline(enricher, "example.com") == []
    assert any("Out of credits" in message for message in failures(log_records))
