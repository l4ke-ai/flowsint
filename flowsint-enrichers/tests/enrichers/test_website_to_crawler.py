"""Runs the real reconcrawl library against prepared pages."""

import pytest

from flowsint_enrichers.website.to_crawler import WebsiteToCrawler
from tests.fakes import failures, run_pipeline

SITE = "https://example.com/"
OTHER = "https://example.org/"


@pytest.fixture
def enricher(make_enricher, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    return make_enricher(WebsiteToCrawler)


@pytest.mark.asyncio
async def test_contacts_are_linked_to_their_own_website(enricher, http, graph):
    http.reply(SITE + "contacts", text="<p>Call +1 202-555-0123</p>")
    http.reply(
        SITE, text='<a href="/contacts">Contacts</a> <a href="mailto:ann@example.com">'
    )
    http.reply(OTHER, text="<p>bob@example.org</p>")

    await run_pipeline(enricher, SITE, OTHER)

    assert graph.edges == [
        (SITE, "HAS_EMAIL", "ann@example.com"),
        (SITE, "HAS_PHONE", "+12025550123"),
        (OTHER, "HAS_EMAIL", "bob@example.org"),
    ]


@pytest.mark.asyncio
async def test_other_sites_are_not_crawled(enricher, http):
    http.reply(SITE, text=f'<a href="{OTHER}">Partner</a>')

    await run_pipeline(enricher, SITE)

    assert {request.url for request in http.requests} == {SITE}


@pytest.mark.asyncio
async def test_page_without_contacts_adds_only_the_website(
    enricher, http, graph, log_records
):
    http.reply(SITE, text="<p>Hello</p>")

    await run_pipeline(enricher, SITE)

    assert [node.nodeLabel for node in graph.nodes] == [SITE]
    assert graph.edges == []
    assert not failures(log_records)


@pytest.mark.asyncio
async def test_internal_address_is_refused(enricher, http, log_records):
    await run_pipeline(enricher, "http://127.0.0.1/")

    assert http.requests == []
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [None, 403, 503])
async def test_unreachable_website_is_logged_as_a_failure(
    enricher, http, log_records, status
):
    if status:
        http.reply(SITE, status=status)
    else:
        http.fail(SITE)

    # An empty record would look like a partial result
    assert await run_pipeline(enricher, SITE) == []
    assert failures(log_records)
