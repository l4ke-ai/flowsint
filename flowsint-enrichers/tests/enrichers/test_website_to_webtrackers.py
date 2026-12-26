"""Runs the real recontrack library against prepared pages."""

import pytest
import requests

from flowsint_enrichers.website.to_webtrackers import WebsiteToWebtrackersEnricher
from tests.fakes import failures, run_pipeline

SITE = "https://example.com/"
OTHER = "https://example.org/"


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(WebsiteToWebtrackersEnricher)


@pytest.mark.asyncio
async def test_trackers_are_linked_to_their_own_website(enricher, http, graph):
    http.reply(SITE, text="<script>ga('create', 'UA-12345678-1')</script>")
    http.reply(OTHER, text='<script src="https://example.net/gtm.js?id=GTM-ABC123">')

    trackers = await run_pipeline(enricher, SITE, OTHER)

    assert [(t.name, t.tracker_id) for t in trackers] == [
        ("Google Analytics (UA)", "UA-12345678-1"),
        ("Google Tag Manager", "GTM-ABC123"),
    ]
    assert graph.edges == [
        (SITE, "HAS_TRACKER", "Google Analytics (UA)-UA-12345678-1"),
        (OTHER, "HAS_TRACKER", "Google Tag Manager-GTM-ABC123"),
    ]


@pytest.mark.asyncio
async def test_no_trackers_is_an_empty_result(enricher, http, graph, log_records):
    http.reply(SITE, text="<p>UA-12345678-1 outside of a script</p>")

    assert await run_pipeline(enricher, SITE) == []
    assert graph.nodes == []
    assert not failures(log_records)


@pytest.mark.asyncio
async def test_http_error_is_logged_and_the_rest_is_scanned(
    enricher, http, log_records
):
    http.reply(SITE, status=503)
    http.reply(OTHER, text="<script>GTM-ABC123</script>")

    [tracker] = await run_pipeline(enricher, SITE, OTHER)

    assert tracker.tracker_id == "GTM-ABC123"
    assert any(SITE in message for message in failures(log_records))


@pytest.mark.asyncio
async def test_timeout_is_logged_as_a_failure(enricher, http, log_records):
    http.fail(SITE, requests.Timeout)

    assert await run_pipeline(enricher, SITE) == []
    assert failures(log_records)


@pytest.mark.asyncio
async def test_internal_address_is_refused(enricher, http, log_records):
    assert await run_pipeline(enricher, "http://127.0.0.1/") == []
    assert http.requests == []
    assert failures(log_records)
