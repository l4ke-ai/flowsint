import pytest

from flowsint_enrichers.website.to_text import WebsiteToText
from tests.fakes import failures, run_pipeline

ONE, TWO = "https://one.example.com/", "https://two.example.com/"


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(WebsiteToText)


@pytest.mark.asyncio
async def test_page_text_is_linked_to_the_website(enricher, http, graph):
    http.reply(ONE, text="<html><body><p>Hello</p></body></html>")

    results = await run_pipeline(enricher, ONE)

    assert [p.text for p in results] == ["Hello"]
    assert graph.edges == [(ONE, "HAS_INNER_TEXT", "Hello")]


@pytest.mark.asyncio
async def test_empty_page_is_an_empty_result(enricher, http, graph):
    http.reply(ONE, text="<html></html>")

    assert await run_pipeline(enricher, ONE) == []
    assert graph.nodes == []


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#19: the failure is not reported")
async def test_unavailable_page_is_reported(enricher, http, log_records):
    http.reply(ONE, status=503)

    assert await run_pipeline(enricher, ONE) == []
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#30: results are paired by position")
async def test_text_is_not_attributed_to_a_page_that_failed(enricher, http, graph):
    http.reply(ONE, status=503)
    http.reply(TWO, text="Second")

    await run_pipeline(enricher, ONE, TWO)

    assert graph.edges == [(TWO, "HAS_INNER_TEXT", "Second")]
