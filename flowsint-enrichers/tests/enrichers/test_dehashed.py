"""The four Dehashed enrichers differ only in the input type and the query."""

import json

import pytest
import requests

from flowsint_enrichers.domain.to_dehashed import DomainToDehashed
from flowsint_enrichers.email.to_dehashed import EmailToDehashed
from flowsint_enrichers.ip.to_dehashed import IpToIntelligence
from flowsint_enrichers.social.to_dehashed import UsernameToDehashed
from tests.fakes import failures, run_pipeline

API = "https://api.dehashed.com/v2/search"
KEY = "dehashed-secret"
# name: (class, field in the query, two inputs)
COVERS = {
    "email_to_intelligence": (
        EmailToDehashed,
        "email",
        ("ann@example.com", "bob@example.com"),
    ),
    "ip_to_intelligence": (IpToIntelligence, "ip_address", ("192.0.2.1", "192.0.2.2")),
    "domain_to_dehashed": (DomainToDehashed, "domain", ("example.com", "example.org")),
    "username_to_dehashed": (UsernameToDehashed, "username", ("ann", "bob")),
}
pytestmark = pytest.mark.parametrize("cls, field, values", COVERS.values(), ids=COVERS)


def entry(name):
    return {
        "name": [name],
        "email": ["leaked@example.net"],
        "phone": ["+12025550123"],
        "ip_address": ["192.0.2.9"],
        "username": ["leaked"],
        "dob": ["1990-01-02"],
    }


@pytest.fixture
def enricher(make_enricher, cls):
    return make_enricher(cls, {"DEHASHED_API_KEY": KEY})


@pytest.mark.asyncio
async def test_leaked_person_is_linked_to_the_input(
    enricher, http, graph, field, values
):
    http.reply(API, json={"entries": [entry("Ann Lee")], "balance": 5})

    [person] = await run_pipeline(enricher, values[0])

    assert (person.full_name, person.birth_date) == ("Ann Lee", "1990-01-02")
    assert [e.email for e in person.email_addresses] == ["leaked@example.net"]
    assert [p.number for p in person.phone_numbers] == ["+12025550123"]
    assert [ip.address for ip in person.ip_addresses] == ["192.0.2.9"]
    assert graph.edges == [(values[0], "CONNECTION_WITH", "Ann Lee")]
    [request] = http.requests
    assert json.loads(request.body)["query"] == f"{field}:{values[0]}"
    assert request.headers["Dehashed-Api-Key"] == KEY


@pytest.mark.asyncio
async def test_nothing_found_is_an_empty_result(
    enricher, http, graph, log_records, field, values
):
    http.reply(API, json={"entries": []})

    assert await run_pipeline(enricher, values[0]) == []
    assert graph.nodes == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 429, 500])
async def test_refusal_is_logged_as_a_failure(
    enricher, http, log_records, field, values, status
):
    http.reply(API, status=status, json={"error": "refused"})

    assert await run_pipeline(enricher, values[0]) == []
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [requests.Timeout, requests.ConnectionError])
async def test_network_failure_is_logged_without_the_key(
    enricher, http, log_records, field, values, error
):
    http.fail(API, error)

    assert await run_pipeline(enricher, values[0]) == []
    assert failures(log_records)
    assert KEY not in str(log_records)


@pytest.mark.asyncio
async def test_missing_key_stops_the_run(make_enricher, http, cls, field, values):
    with pytest.raises(Exception, match="DEHASHED_API_KEY"):
        await run_pipeline(make_enricher(cls), values[0])
    assert http.requests == []


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#20: records without a name share one node")
async def test_records_without_a_name_stay_separate(enricher, http, field, values):
    records = [{"email": ["a@example.net"]}, {"email": ["b@example.net"]}]
    http.reply(API, json={"entries": records})

    one, two = await run_pipeline(enricher, values[0])

    assert one.nodeLabel != two.nodeLabel


@pytest.mark.asyncio
async def test_people_are_linked_only_to_the_input_they_were_found_by(
    enricher, graph, monkeypatch, field, values
):
    def post(url, data, **kwargs):
        response = requests.Response()
        response.status_code = 200
        name = "Found by " + json.loads(data)["query"].split(":", 1)[1]
        response._content = json.dumps({"entries": [entry(name)]}).encode()
        return response

    monkeypatch.setattr("requests.post", post)

    await run_pipeline(enricher, *values)

    assert graph.edges == [(v, "CONNECTION_WITH", f"Found by {v}") for v in values]


@pytest.mark.asyncio
async def test_unreadable_reply_is_logged(enricher, http, log_records, field, values):
    http.reply(API, text="<html>")

    assert await run_pipeline(enricher, values[0]) == []
    assert failures(log_records)
