from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from flowsint_enrichers.phone.to_carrier import PhoneToCarrier
from tests.fakes import run_pipeline

API = "https://api.veriphone.io/v2/verify"
KEY = "veriphone-secret"
PHONE = "+12025550123"


@pytest.fixture
def enricher(make_enricher, monkeypatch):
    monkeypatch.delenv("VERIPHONE_API_KEY", raising=False)
    return make_enricher(PhoneToCarrier, {"VERIPHONE_API_KEY": KEY})


@pytest.mark.asyncio
async def test_carrier_is_written_to_the_phone_node(enricher, http, graph):
    http.reply(API, json={"status": "success", "carrier": "Example Mobile"})

    results = await run_pipeline(enricher, PHONE)

    assert results == [{"number": PHONE, "carrier": "Example Mobile"}]
    [node] = graph.nodes
    assert (node.number, node.carrier) == (PHONE, "Example Mobile")
    [request] = http.requests
    assert parse_qs(urlsplit(request.url).query)["key"] == [KEY]


@pytest.mark.asyncio
async def test_unknown_carrier_is_an_empty_result(enricher, http, graph, log_records):
    http.reply(API, json={"status": "success", "carrier": ""})

    assert await run_pipeline(enricher, PHONE) == []
    assert graph.nodes == []
    assert not [r for r in log_records if r[0] == "FAILED"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply",
    [{"status": 429, "json": {"carrier": "Example Mobile"}}, {"text": "<html>"}],
    ids=["HTTP error", "not JSON"],
)
async def test_bad_reply_is_logged_as_a_failure(
    enricher, http, graph, log_records, reply
):
    http.reply(API, **reply)

    assert await run_pipeline(enricher, PHONE) == []
    assert graph.nodes == []
    assert [r for r in log_records if r[0] == "FAILED"]


@pytest.mark.asyncio
async def test_timeout_is_logged_as_a_failure(enricher, http, log_records):
    http.fail(API, requests.Timeout)

    assert await run_pipeline(enricher, PHONE) == []
    assert [r for r in log_records if r[0] == "FAILED"]


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#28: the key is in the URL quoted by the error")
async def test_connection_error_does_not_log_the_key(enricher, http, log_records):
    http.fail(API)

    await run_pipeline(enricher, PHONE)

    assert KEY not in str(log_records)


@pytest.mark.asyncio
async def test_missing_key_stops_the_run(make_enricher, http):
    with pytest.raises(Exception, match="VERIPHONE_API_KEY"):
        await run_pipeline(make_enricher(PhoneToCarrier), PHONE)
    assert http.requests == []
