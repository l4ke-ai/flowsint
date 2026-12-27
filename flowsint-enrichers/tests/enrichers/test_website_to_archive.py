"""The addresses are neutral; the shape of the answers is that of the real index."""

from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from flowsint_core.core.enums import EventLevel
from flowsint_enrichers.website.to_archive import CDX_URL, WebsiteToArchive, parse_date
from tests.fakes import failures, run_pipeline

PAGE = "https://example.com/"
HEADER = ["timestamp", "original", "mimetype", "digest"]
FIRST = ["20200116000042", "http://user:pass@example.com/", "text/html", "AAAA"]
SECOND = ["20210301120000", "https://example.com/", "text/html", "BBBB"]


@pytest.fixture
def make(make_enricher):
    return lambda **params: make_enricher(WebsiteToArchive, params=params)


def sent(http):
    query = parse_qs(urlsplit(http.requests[-1].url).query)
    return {name: value for name, [value] in query.items()}


@pytest.mark.asyncio
async def test_snapshots_are_linked_to_the_page(make, http, graph):
    http.reply(CDX_URL, json=[HEADER, FIRST, SECOND])

    first, _ = await run_pipeline(make(), PAGE)

    assert (
        first.model_dump(exclude_none=True).items()
        >= {
            "title": "Снимок 2020-01-16 00:00, http://example.com/",
            "nodeKey": "wayback:20200116000042/http://example.com/",
            "doc_type": "archived_page",
            "created_date": "2020-01-16T00:00:42Z",
            "source_url": "https://web.archive.org/web/20200116000042/http://example.com/",
            "original_url": "http://example.com/",
        }.items()
    )
    assert graph.edges == [
        ("Снимок 2020-01-16 00:00, http://example.com/", "SNAPSHOT_OF", PAGE),
        ("Снимок 2021-03-01 12:00, https://example.com/", "SNAPSHOT_OF", PAGE),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "params, expected",
    [
        ({}, {"collapse": "timestamp:4", "limit": "-10"}),
        ({"max_snapshots": "3"}, {"collapse": "timestamp:4", "limit": "-3"}),
        (
            {"from_date": "2019", "to_date": "2020-05"},
            {"from": "2019", "to": "202005", "collapse": "digest", "limit": "11"},
        ),
        (
            {"near_date": "2020"},
            {"closest": "20200101120000", "sort": "closest", "limit": "1"},
        ),
        (
            {"near_date": "2020-05"},
            {"closest": "20200501120000", "sort": "closest", "limit": "1"},
        ),
        (
            {"near_date": "2020-05-17", "from_date": "2020"},
            {
                "closest": "20200517120000",
                "sort": "closest",
                "limit": "1",
                "from": "2020",
            },
        ),
    ],
)
async def test_query(make, http, params, expected):
    http.reply(CDX_URL, json=[])

    await run_pipeline(make(**params), "https://user:secret@example.com/")

    query = sent(http)
    assert query.pop("url") == PAGE
    assert query.pop("filter") == "statuscode:200"
    assert query.pop("output") == "json"
    assert query.pop("fl") == ",".join(HEADER)
    assert query == expected


@pytest.mark.asyncio
async def test_more_versions_than_asked_for(make, http, log_records):
    http.reply(CDX_URL, json=[HEADER, FIRST, SECOND])

    found = await run_pipeline(make(from_date="2020", max_snapshots="1"), PAGE)

    assert [document.digest for document in found] == ["AAAA"]
    assert any("there are more" in str(record) for record in log_records)


@pytest.mark.asyncio
async def test_no_snapshots_is_a_success(make, http, graph):
    http.reply(CDX_URL, json=[])
    enricher = make()

    assert await enricher.execute([{"url": PAGE}]) == []
    assert enricher.outcome == EventLevel.COMPLETED
    assert graph.nodes == []


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["limit", "refused", "timeout", "broken"])
async def test_failure_does_not_look_like_no_snapshots(
    make, http, log_records, problem
):
    if problem == "timeout":
        http.fail(CDX_URL, requests.ReadTimeout)
    elif problem == "broken":
        http.reply(CDX_URL, text="<html>")
    else:
        http.reply(CDX_URL, status=429 if problem == "limit" else 403)
    enricher = make()

    await enricher.execute([{"url": PAGE}])

    assert enricher.outcome == EventLevel.FAILED
    assert failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "params, reason",
    [
        ({"near_date": "17.05.2020"}, "near_date must look like"),
        ({"from_date": "2021", "to_date": "2020"}, "later than"),
        ({"max_snapshots": "0"}, "from 1 to 100"),
        ({"max_snapshots": "101"}, "from 1 to 100"),
    ],
)
async def test_wrong_parameters_are_explained(make, http, params, reason):
    enricher = make(**params)

    await enricher.execute([{"url": PAGE}])

    assert reason in enricher.errors[0]
    assert http.requests == []


@pytest.mark.asyncio
async def test_second_run_finds_the_same_nodes(make, http):
    http.reply(CDX_URL, json=[HEADER, FIRST])

    keys = [(await run_pipeline(make(), PAGE))[0].nodeKey for _ in range(2)]

    assert keys[0] == keys[1]


def test_dates():
    assert [parse_date("d", v) for v in (None, "2020", "2020-5-7")] == [
        "",
        "2020",
        "20200507",
    ]
