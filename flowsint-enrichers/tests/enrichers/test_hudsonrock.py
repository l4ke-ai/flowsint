"""The three HudsonRock enrichers differ only in the input type and the URL."""

from urllib.parse import parse_qs, quote, urlsplit

import pytest
import requests

from flowsint_enrichers.email.to_hudsonrock import HudsonRockToEmail
from flowsint_enrichers.phone.to_hudsonrock import HudsonRockToPhone
from flowsint_enrichers.social.to_hudsonrock import HudsonRockToUsername
from tests.fakes import failures, run_pipeline

API = "https://cavalier.hudsonrock.com/api/json/v2/osint-tools/"
COVERS = {
    "email_to_device_hudsonrock": (
        HudsonRockToEmail,
        ("ann@example.com", "bob@example.com"),
    ),
    "phone_to_device_hudsonrock": (HudsonRockToPhone, ("+12025550123", "+12025550124")),
    "username_to_device_hudsonrock": (HudsonRockToUsername, ("ann", "bob")),
}
pytestmark = pytest.mark.parametrize("cls, values", COVERS.values(), ids=COVERS)


def stealer(name, ip="192.0.2.1"):
    return {
        "computer_name": name,
        "operating_system": "Windows 10",
        "date_compromised": "2024-01-02",
        "stealer_family": "RedLine",
        "ip": ip,
    }


def reply(*stealers):
    return {"total_user_services": len(stealers), "stealers": list(stealers)}


@pytest.fixture
def enricher(make_enricher, cls):
    return make_enricher(cls)


@pytest.mark.asyncio
async def test_infected_device_is_linked_to_the_input(enricher, http, graph, values):
    http.reply(API, json=reply(stealer("PC-1")))

    [device] = await run_pipeline(enricher, values[0])

    assert (device.device_id, device.os) == ("PC-1", "Windows 10")
    assert device.source == "RedLine (stealer)"
    assert device.last_seen == "2024-01-02"
    assert graph.edges == [(values[0], "ASSOCIATED_WITH_DEVICE", "PC-1")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "ip, expected",
    [
        ("Not Found", []),
        ("", []),
        (None, []),
        ("192.0.2.1", ["192.0.2.1"]),
        (["192.0.2.1", "192.0.2.2"], ["192.0.2.1", "192.0.2.2"]),
    ],
)
async def test_device_addresses(enricher, http, values, ip, expected):
    http.reply(API, json=reply(stealer("PC-1", ip)))

    [device] = await run_pipeline(enricher, values[0])

    assert device.ip_addresses == expected


@pytest.mark.asyncio
async def test_nothing_found_is_an_empty_result(
    enricher, http, graph, values, log_records
):
    http.reply(API, json=reply())

    assert await run_pipeline(enricher, values[0]) == []
    assert graph.nodes == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "answer",
    [{"status": 429, "json": reply(stealer("PC-1"))}, {"text": "<html>"}],
    ids=["HTTP error", "not JSON"],
)
async def test_bad_reply_is_logged_as_a_failure(
    enricher, http, log_records, values, answer
):
    http.reply(API, **answer)

    assert await run_pipeline(enricher, values[0]) == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_timeout_is_logged_as_a_failure(enricher, http, log_records, values):
    http.fail(API, requests.Timeout)

    assert await run_pipeline(enricher, values[0]) == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_successful_run_logs_no_failure(enricher, http, log_records, values):
    http.reply(API, json=reply(stealer("PC-1")))

    await run_pipeline(enricher, values[0])

    assert not failures(log_records)


@pytest.mark.asyncio
async def test_devices_are_linked_only_to_the_input_they_were_found_by(
    enricher, http, graph, cls, values
):
    first, second = values
    field = "email" if cls is HudsonRockToEmail else "username"
    url = f"{API}search-by-{field}?{field}="
    http.reply(url + quote(first, safe=""), json=reply())
    http.reply(url + quote(second, safe=""), json=reply(stealer("PC-1")))

    [device] = await run_pipeline(enricher, first, second)

    assert graph.edges == [(second, "ASSOCIATED_WITH_DEVICE", device.device_id)]


@pytest.mark.asyncio
async def test_value_is_encoded_in_the_query(enricher, http, cls, values):
    value = {
        HudsonRockToEmail: "ann+shop@example.com",
        HudsonRockToPhone: values[0],
        HudsonRockToUsername: "ann&page=2",
    }[cls]
    http.reply(API, json=reply())

    await run_pipeline(enricher, value)

    [request] = http.requests
    [sent] = parse_qs(urlsplit(request.url).query).values()
    assert sent == [value]
