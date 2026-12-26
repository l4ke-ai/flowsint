"""Runs the real reconspread library against prepared pages."""

import socket

import pytest

from flowsint_enrichers.website.to_links import WebsiteToLinks
from tests.fakes import failures, run_pipeline

SITE = "https://example.com/"
ABOUT = "https://example.com/about"
PARTNER = "https://example.org/page"


@pytest.fixture
def enricher(make_enricher, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    return make_enricher(WebsiteToLinks)


@pytest.mark.asyncio
async def test_internal_and_external_links_are_written(enricher, http, graph):
    http.reply(ABOUT, text="About")
    http.reply(PARTNER, text="Partner")
    http.reply(SITE, text=f'<a href="/about">A</a> <a href="{PARTNER}">P</a>')

    await run_pipeline(enricher, SITE)

    assert set(graph.edges) == {
        (SITE, "BELONGS_TO_DOMAIN", "example.com"),
        (SITE, "LINKS_TO", ABOUT),
        (ABOUT, "BELONGS_TO_DOMAIN", "example.com"),
        (SITE, "LINKS_TO", PARTNER),
        (PARTNER, "BELONGS_TO_DOMAIN", "example.org"),
        ("example.com", "LINKS_TO", "example.org"),
    }


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#36: each link is also added as an object")
async def test_each_link_is_returned_once(enricher, http):
    http.reply(ABOUT, text="About")
    http.reply(PARTNER, text="Partner")
    http.reply(SITE, text=f'<a href="/about">A</a> <a href="{PARTNER}">P</a>')

    assert await run_pipeline(enricher, SITE) == [
        {
            "website": SITE,
            "main_domain": "example.com",
            "internal_urls": [ABOUT],
            "external_urls": [PARTNER],
            "external_domains": ["example.org"],
        }
    ]


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#36: links of other sites count as own")
async def test_page_of_another_site_does_not_belong_to_this_one(enricher, http, graph):
    http.reply(PARTNER, text='<a href="/team">Team</a>')
    http.reply("https://example.org/team", text="Team")
    http.reply(SITE, text=f'<a href="{PARTNER}">P</a>')

    await run_pipeline(enricher, SITE)

    own = {start for start, _, end in graph.edges if end == "example.com"}
    assert own == {SITE}


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#36: an IP address is not a Domain")
async def test_link_to_an_ip_address_does_not_stop_the_crawl(enricher, http):
    http.reply("https://93.184.216.34/", text="By address")
    http.reply(SITE, text='<a href="https://93.184.216.34/">By address</a>')

    [result] = await run_pipeline(enricher, SITE)

    assert result["external_urls"] == ["https://93.184.216.34/"]


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#36: an IP address is not a Domain")
async def test_website_on_an_ip_address_does_not_stop_the_scan(enricher, http):
    http.reply("https://93.184.216.34/", text="By address")
    http.reply(SITE, text="Home")

    results = await run_pipeline(enricher, "https://93.184.216.34/", SITE)

    assert len(results) == 2


@pytest.fixture
def intranet(monkeypatch):
    """A public name of a server in the internal network."""
    lookup = socket.getaddrinfo
    monkeypatch.setattr(
        "socket.getaddrinfo",
        lambda host, *args, **kwargs: lookup(
            "10.0.0.5" if host == "intranet.example.com" else host, *args, **kwargs
        ),
    )
    return "http://intranet.example.com/"


@pytest.mark.asyncio
async def test_internal_address_is_refused(enricher, http, log_records, intranet):
    await run_pipeline(enricher, intranet)

    assert http.requests == []
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#19: the library hides the error")
async def test_unreachable_website_is_logged_as_a_failure(enricher, http, log_records):
    http.fail(SITE)

    await run_pipeline(enricher, SITE)

    assert failures(log_records)
