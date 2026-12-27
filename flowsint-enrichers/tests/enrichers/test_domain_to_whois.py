import pytest
from whois.parser import WhoisEntry

from flowsint_enrichers.domain.to_whois import WhoisEnricher
from tests.fakes import failures, run_pipeline

RAW = """\
Domain Name: EXAMPLE.COM
Registry Domain ID: 1234_DOMAIN_COM-VRSN
Registrar: Example Registrar
Creation Date: 2001-02-03T04:05:06Z
Registry Expiry Date: 2031-02-03T04:05:06Z
Registrant Organization: Example LLC
Registrant City: Almaty
Registrant Country: KZ
Registrant Email: owner@example.com
"""


@pytest.fixture
def raw_whois(monkeypatch):
    """Raw WHOIS answers by domain, parsed by the real python-whois."""
    answers = {}

    def whois(domain):
        if domain not in answers:
            raise ConnectionError("whois server is down")
        return WhoisEntry.load(domain, answers[domain])

    monkeypatch.setattr("flowsint_enrichers.domain.to_whois.whois.whois", whois)
    return answers


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(WhoisEnricher)


@pytest.mark.asyncio
async def test_registration_data_is_saved_and_linked(enricher, raw_whois, graph):
    raw_whois["example.com"] = RAW

    [record] = await run_pipeline(enricher, "example.com")

    assert record.registrar == "Example Registrar"
    assert (record.city, record.country) == ("Almaty", "KZ")
    assert record.creation_date.startswith("2001-02-03T04:05:06")
    assert record.expiration_date.startswith("2031-02-03T04:05:06")
    label = "example.com - Example LLC"
    assert graph.edges == [
        ("example.com", "HAS_WHOIS", label),
        ("Example LLC", "HAS_DOMAIN", "example.com"),
        (label, "REGISTERED_BY", "owner@example.com"),
    ]


@pytest.mark.asyncio
async def test_first_of_several_dates_is_used(enricher, raw_whois):
    raw_whois["example.com"] = RAW + "Creation Date: 2011-01-01T00:00:00Z\n"

    [record] = await run_pipeline(enricher, "example.com")

    assert record.creation_date.startswith("2001-02-03")


@pytest.mark.asyncio
async def test_hidden_registrant_gives_only_the_whois_node(enricher, raw_whois, graph):
    raw_whois["example.com"] = "Domain Name: EXAMPLE.COM\nRegistrar: Example\n"

    await run_pipeline(enricher, "example.com")

    assert graph.edges == [("example.com", "HAS_WHOIS", "example.com")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "owner",
    [
        "REDACTED FOR PRIVACY",
        "DATA REDACTED",
        "Privacy Protect LLC",
        "Statutory Masking / Anonymised",
        "Data Protected",
    ],
)
async def test_hidden_owner_creates_no_organization(enricher, raw_whois, graph, owner):
    raw_whois["example.com"] = RAW.replace("Example LLC", owner)

    [record] = await run_pipeline(enricher, "example.com")

    assert record.organization is None
    assert "Organization" not in {type(node).__name__ for node in graph.nodes}
    assert ("example.com", "HAS_WHOIS", "example.com") in graph.edges


ABUSE = "Registrar Abuse Contact Email: abuse@example.net\n"


@pytest.mark.asyncio
# The parser has its own rules for each zone
@pytest.mark.parametrize(
    "domain", ["example.com", "example.org", "example.us", "example.bz"]
)
@pytest.mark.parametrize(
    "owner, expected",
    [
        ("Registrant Email: owner@example.com\n", ["owner@example.com"]),
        ("Registrant Email: REDACTED FOR PRIVACY\n", []),
        ("Registrant Email: example.com@domainsbyproxy.com\n", []),
        ("Registrant Email: https://example.net/contact\n", []),
        ("Registrant Email:\nAdmin Email: admin@example.net\n", []),
        ("Admin Email: admin@example.net\n", []),
        ("", []),
    ],
)
async def test_only_the_email_of_the_owner_is_the_registrant(
    enricher, raw_whois, graph, domain, owner, expected
):
    raw_whois[domain] = f"Domain Name: {domain}\n{ABUSE}{owner}"

    [record] = await run_pipeline(enricher, domain)

    assert [to for _, label, to in graph.edges if label == "REGISTERED_BY"] == expected
    assert (record.email is None) == (not expected)


@pytest.mark.asyncio
async def test_owner_in_the_format_of_a_national_zone(enricher, raw_whois, graph):
    raw_whois["example.com.ua"] = """\
domain: example.com.ua
% Registrar:
abuse-email: abuse@example.net
% Registrant:
e-mail: owner@example.com
% Administrative Contacts:
e-mail: admin@example.net
"""

    await run_pipeline(enricher, "example.com.ua")

    [email] = [to for _, label, to in graph.edges if label == "REGISTERED_BY"]
    assert email == "owner@example.com"


@pytest.mark.asyncio
async def test_hidden_city_and_country_are_not_places(enricher, raw_whois):
    """As github.com answered on 2026-12-27: only the country was open."""
    hidden = RAW.replace("Almaty", "REDACTED FOR PRIVACY")
    raw_whois["example.com"] = hidden
    raw_whois["example.org"] = hidden.replace("KZ", "DATA REDACTED")

    records = await run_pipeline(enricher, "example.com", "example.org")

    assert [(r.city, r.country) for r in records] == [(None, "KZ"), (None, None)]


@pytest.mark.asyncio
async def test_failure_is_logged_and_does_not_stop_the_batch(
    enricher, raw_whois, log_records
):
    raw_whois["example.com"] = RAW

    results = await run_pipeline(enricher, "example.org", "example.com")

    assert [r.domain.domain for r in results] == ["example.com"]
    assert any("example.org" in message for message in failures(log_records))


@pytest.mark.asyncio
async def test_unregistered_domain_is_not_a_failure(enricher, raw_whois, log_records):
    raw_whois["example.com"] = 'No match for "EXAMPLE.COM".'

    assert await run_pipeline(enricher, "example.com") == []
    assert not failures(log_records)
