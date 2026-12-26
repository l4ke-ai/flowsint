import pytest
from docker.errors import DockerException

from flowsint_enrichers.cidr.to_ips import CidrToIpsEnricher
from tests.fakes import failures, run_pipeline

IMAGE = "projectdiscovery/mapcidr"
KEY = "pdcp-secret"


@pytest.fixture
def enricher(make_enricher):
    return make_enricher(CidrToIpsEnricher, {"PDCP_API_KEY": KEY})


@pytest.mark.asyncio
async def test_each_address_is_linked_to_its_own_network(enricher, docker, graph):
    docker.reply(
        IMAGE,
        lambda command: (
            "192.0.2.0\n192.0.2.1\n" if "192.0.2.0/31" in command else "198.51.100.7\n"
        ),
    )

    ips = await run_pipeline(enricher, "192.0.2.0/31", "198.51.100.7/32")

    assert [ip.address for ip in ips] == ["192.0.2.0", "192.0.2.1", "198.51.100.7"]
    assert graph.edges == [
        ("192.0.2.0/31", "CONTAINS", "192.0.2.0"),
        ("192.0.2.0/31", "CONTAINS", "192.0.2.1"),
        ("198.51.100.7/32", "CONTAINS", "198.51.100.7"),
    ]
    assert docker.runs[0]["command"] == "-cidr 192.0.2.0/31 -silent"
    assert docker.runs[0]["environment"]["PDCP_API_KEY"] == KEY


@pytest.mark.asyncio
async def test_unreadable_line_does_not_lose_the_rest(enricher, docker, log_records):
    docker.reply(IMAGE, "garbage\n192.0.2.1\n")

    [ip] = await run_pipeline(enricher, "192.0.2.0/31")

    assert ip.address == "192.0.2.1"
    assert any("garbage" in message for message in failures(log_records))


@pytest.mark.asyncio
async def test_no_output_is_an_empty_result(enricher, docker, graph):
    docker.reply(IMAGE, "")

    assert await run_pipeline(enricher, "192.0.2.0/31") == []
    assert graph.nodes == []


@pytest.mark.asyncio
async def test_tool_failure_is_logged_without_the_key(enricher, docker, log_records):
    docker.reply(IMAGE, DockerException("daemon is down"))

    assert await run_pipeline(enricher, "192.0.2.0/31") == []
    assert failures(log_records)
    assert KEY not in str(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("network", ["10.0.0.0/15", "2001:db8::/111"])
async def test_too_large_network_is_skipped_with_an_error(
    enricher, docker, log_records, network
):
    docker.reply(IMAGE, "192.0.2.1\n")

    [ip] = await run_pipeline(enricher, network, "192.0.2.1/32")

    assert ip.address == "192.0.2.1"
    assert len(docker.runs) == 1
    [failure] = failures(log_records)
    assert network in failure and "131072" in failure


@pytest.mark.asyncio
@pytest.mark.parametrize("network", ["10.0.0.0/16", "2001:db8::/112"])
async def test_network_of_the_largest_size_is_expanded(enricher, docker, network):
    docker.reply(IMAGE, "192.0.2.1\n")

    assert len(await run_pipeline(enricher, network)) == 1
