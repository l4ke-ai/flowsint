"""The connector uses aiohttp, so it talks to a real server on this machine."""

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestServer

from flowsint_enrichers.n8n.connector import N8nConnector
from tests.fakes import run_pipeline

INPUT = {"domain": "example.com"}
TOKEN = "n8n-secret"


@pytest_asyncio.fixture
async def n8n(monkeypatch):
    monkeypatch.setenv("SSRF_ALLOWED_PRIVATE_HOSTS", "127.0.0.1")

    async def handle(request):
        server.received.append((request.headers, await request.json()))
        status, text = server.answer
        return web.Response(status=status, text=text)

    app = web.Application()
    app.router.add_post("/hook", handle)
    server = TestServer(app)
    server.received = []
    server.answer = (200, '[{"found": 1}]')
    async with server:
        server.url = str(server.make_url("/hook"))
        yield server


@pytest.mark.asyncio
async def test_inputs_are_sent_and_the_reply_is_returned(make_enricher, n8n):
    params = {"webhook_url": n8n.url, "extra_payload": '{"case": "A-1"}'}
    enricher = make_enricher(N8nConnector, {"auth_token": TOKEN}, params)

    assert await run_pipeline(enricher, INPUT) == [{"found": 1}]

    [(headers, payload)] = n8n.received
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert (payload["sketch_id"], payload["inputs"]) == ("s", [INPUT])
    assert payload["case"] == "A-1"


@pytest.mark.asyncio
async def test_all_inputs_are_sent_in_one_request(make_enricher, n8n):
    other = {"domain": "example.org"}

    await run_pipeline(
        make_enricher(N8nConnector, params={"webhook_url": n8n.url}), INPUT, other
    )

    [(_, payload)] = n8n.received
    assert payload["inputs"] == [INPUT, other]


@pytest.mark.asyncio
async def test_token_is_not_logged(make_enricher, n8n, log_records):
    enricher = make_enricher(
        N8nConnector, {"auth_token": TOKEN}, {"webhook_url": n8n.url}
    )

    await run_pipeline(enricher, INPUT)

    assert TOKEN not in str(log_records)


@pytest.mark.asyncio
async def test_no_token_sends_no_authorization(make_enricher, n8n):
    await run_pipeline(
        make_enricher(N8nConnector, params={"webhook_url": n8n.url}), INPUT
    )

    [(headers, _)] = n8n.received
    assert "Authorization" not in headers


@pytest.mark.asyncio
async def test_broken_extra_payload_is_reported_and_skipped(
    make_enricher, n8n, log_records
):
    params = {"webhook_url": n8n.url, "extra_payload": "{"}

    await run_pipeline(make_enricher(N8nConnector, params=params), INPUT)

    [(_, payload)] = n8n.received
    assert payload["inputs"] == [INPUT]
    assert any("extra_payload" in message for _, message in log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [302, 404, 500])
async def test_error_status_fails_the_run(make_enricher, n8n, status):
    n8n.answer = (status, "workflow failed")

    with pytest.raises(Exception, match=f"{status}: workflow failed"):
        await run_pipeline(
            make_enricher(N8nConnector, params={"webhook_url": n8n.url}), INPUT
        )


@pytest.mark.asyncio
async def test_plain_text_reply_is_kept(make_enricher, n8n):
    n8n.answer = (200, "done")

    [result] = await run_pipeline(
        make_enricher(N8nConnector, params={"webhook_url": n8n.url}), INPUT
    )

    assert result["raw_response"] == "done"


@pytest.mark.asyncio
async def test_missing_url_stops_the_run(make_enricher):
    with pytest.raises(Exception, match="webhook_url"):
        await run_pipeline(make_enricher(N8nConnector), INPUT)
