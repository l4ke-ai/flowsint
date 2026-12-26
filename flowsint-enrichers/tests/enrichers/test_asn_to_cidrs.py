import json

import pytest
from docker.errors import DockerException

from flowsint_enrichers.asn.to_cidrs import AsnToCidrsEnricher
from flowsint_types.asn import ASN
from tests.fakes import run_pipeline

IMAGE = "projectdiscovery/asnmap"
KEY = "pdcp-secret"


def line(*ranges):
    return json.dumps({"as_number": "AS64500", "as_range": list(ranges)})


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(AsnToCidrsEnricher, {"PDCP_API_KEY": KEY})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "output",
    [
        line("192.0.2.0/24", "198.51.100.0/24"),
        line("192.0.2.0/24") + "\n" + line("198.51.100.0/24"),
    ],
    ids=["one line", "several lines"],
)
async def test_announced_ranges_are_linked_to_the_asn(enricher, docker, graph, output):
    docker.reply(IMAGE, output)

    results = await run_pipeline(enricher, ASN(asn_str="AS64500"))

    assert [str(c.network) for c in results] == ["192.0.2.0/24", "198.51.100.0/24"]
    asn_label = ASN(asn_str="AS64500").nodeLabel
    assert graph.edges == [
        (asn_label, "ANNOUNCES", "192.0.2.0/24"),
        (asn_label, "ANNOUNCES", "198.51.100.0/24"),
    ]
    [run] = docker.runs
    assert "-a AS64500 " in run["command"]
    assert run["environment"]["PDCP_API_KEY"] == KEY


@pytest.mark.asyncio
async def test_no_ranges_is_an_empty_result(enricher, docker, graph, log_records):
    docker.reply(IMAGE, "")

    assert await run_pipeline(enricher, ASN(asn_str="AS64500")) == []
    assert graph.nodes == []
    assert not [r for r in log_records if r[0] == "FAILED"]


@pytest.mark.asyncio
@pytest.mark.parametrize("output", [DockerException("daemon is down"), "not json"])
async def test_tool_failure_is_logged(enricher, docker, graph, log_records, output):
    docker.reply(IMAGE, output)

    assert await run_pipeline(enricher, ASN(asn_str="AS64500")) == []
    assert graph.nodes == []
    assert [r for r in log_records if r[0] == "FAILED"]
    assert KEY not in str(log_records)


@pytest.mark.asyncio
async def test_unparsable_range_does_not_drop_the_others(enricher, docker):
    docker.reply(IMAGE, line("garbage", "192.0.2.0/24"))

    results = await run_pipeline(enricher, ASN(asn_str="AS64500"))

    assert [str(c.network) for c in results] == ["192.0.2.0/24"]
