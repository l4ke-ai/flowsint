import pytest
import requests

from flowsint_enrichers.domain.to_website import DomainToWebsiteEnricher
from tests.fakes import run_pipeline

PAGE = """
<html><head>
  <title> Example </title>
  <meta name="description" content=" About us ">
  <meta name="generator" content="WordPress 6.5">
  <style>body {color: red}</style>
</head><body><div id="root">Hello</div><script>track()</script></body></html>
"""


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(DomainToWebsiteEnricher)


@pytest.mark.asyncio
async def test_page_details_are_saved(enricher, http, graph):
    http.reply(
        "https://example.com",
        text=PAGE,
        headers={"server": "nginx", "content-type": "text/html", "x-other": "1"},
    )

    [site] = await run_pipeline(enricher, "example.com")

    assert (site.active, site.status_code) == (True, 200)
    assert (site.title, site.description) == ("Example", "About us")
    assert site.content == "Example Hello"
    assert site.technologies == ["WordPress 6.5", "React", "WordPress"]
    assert site.headers == {"server": "nginx", "content-type": "text/html"}
    assert graph.edges == [("example.com", "HAS_WEBSITE", "https://example.com/")]


@pytest.mark.asyncio
@pytest.mark.parametrize("https", ["refused", "error page"])
async def test_http_is_used_when_https_does_not_work(enricher, http, https):
    if https == "refused":
        http.fail("https://example.com")
    else:
        http.reply("https://example.com", status=503)
    http.reply("http://example.com", text="<title>Plain</title>")

    [site] = await run_pipeline(enricher, "example.com")

    assert str(site.url) == "http://example.com/"
    assert (site.active, site.title) == (True, "Plain")


@pytest.mark.asyncio
async def test_unreachable_site_is_saved_as_inactive(enricher, http, graph):
    http.fail("https://example.com", requests.Timeout)
    http.fail("http://example.com", requests.Timeout)

    [site] = await run_pipeline(enricher, "example.com")

    assert str(site.url) == "https://example.com/"
    assert site.active is False
    assert graph.edges == [("example.com", "HAS_WEBSITE", "https://example.com/")]
