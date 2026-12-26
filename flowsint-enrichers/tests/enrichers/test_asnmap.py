"""The three asnmap enrichers differ only in the input type and the flag."""

import json
import shlex

import pytest
from docker.errors import DockerException

from flowsint_enrichers.domain.to_asn import DomainToAsnEnricher
from flowsint_enrichers.ip.to_asn import IpToAsnEnricher
from flowsint_enrichers.organization.to_asn import OrgToAsnEnricher
from flowsint_types.organization import Organization
from tests.fakes import failures, run_pipeline

IMAGE = "projectdiscovery/asnmap"
KEY = "pdcp-secret"
# name: (class, flag, edge, factory of inputs, two inputs)
COVERS = {
    "domain_to_asn": (
        DomainToAsnEnricher,
        "-d",
        "HOSTED_IN",
        str,
        ("example.com", "example.org"),
    ),
    "ip_to_asn": (IpToAsnEnricher, "-i", "BELONGS_TO", str, ("192.0.2.1", "192.0.2.2")),
    "org_to_asn": (
        OrgToAsnEnricher,
        "-org",
        "BELONGS_TO",
        lambda name: Organization(name=name),
        ("Example", "Sample"),
    ),
}
pytestmark = pytest.mark.parametrize(
    "cls, flag, edge, make_input, values", COVERS.values(), ids=COVERS
)


def line(number="AS64500", name="EXAMPLE"):
    return json.dumps(
        {
            "as_number": number,
            "as_name": name,
            "as_country": "US",
            "as_range": ["192.0.2.0/24"],
        }
    )


@pytest.fixture
def enricher(make_enricher, cls):
    return make_enricher(cls, {"PDCP_API_KEY": KEY})


@pytest.mark.asyncio
@pytest.mark.parametrize("output", [line(), line() + "\n" + line()])
async def test_asn_is_linked_to_the_input(
    enricher, docker, graph, flag, edge, make_input, values, output
):
    docker.reply(IMAGE, output)

    [asn] = await run_pipeline(enricher, make_input(values[0]))

    assert (asn.asn_str, asn.name, asn.country) == ("AS64500", "EXAMPLE", "US")
    assert graph.edges == [(values[0], edge, "AS64500 - EXAMPLE")]


@pytest.mark.asyncio
async def test_every_asn_is_returned_with_its_own_data(
    enricher, docker, graph, flag, edge, make_input, values
):
    lines = [line(), "noise", line(None), line("AS64501", "SECOND"), line()]
    docker.reply(IMAGE, "\n".join(lines))

    asns = await run_pipeline(enricher, make_input(values[0]))

    assert [(a.asn_str, a.name) for a in asns] == [
        ("AS64500", "EXAMPLE"),
        ("AS64501", "SECOND"),
    ]
    assert graph.edges == [
        (values[0], edge, "AS64500 - EXAMPLE"),
        (values[0], edge, "AS64501 - SECOND"),
    ]


@pytest.mark.asyncio
async def test_asn_is_linked_only_to_the_input_it_was_found_by(
    enricher, docker, graph, flag, edge, make_input, values
):
    docker.reply(IMAGE, lambda command: line() if values[1] in command else "")

    await run_pipeline(enricher, *map(make_input, values))

    assert graph.edges == [(values[1], edge, "AS64500 - EXAMPLE")]


@pytest.mark.asyncio
async def test_input_and_key_are_passed_to_the_tool(
    enricher, docker, flag, edge, make_input, values
):
    docker.reply(IMAGE, "")

    await run_pipeline(enricher, make_input(values[0]))

    [run] = docker.runs
    assert run["command"] == f"{flag} {values[0]} -silent -json"
    assert run["environment"]["PDCP_API_KEY"] == KEY


@pytest.mark.asyncio
async def test_nothing_found_is_an_empty_result(
    enricher, docker, graph, log_records, flag, edge, make_input, values
):
    docker.reply(IMAGE, "")

    assert await run_pipeline(enricher, make_input(values[0])) == []
    assert graph.nodes == []
    assert not failures(log_records)


@pytest.mark.asyncio
@pytest.mark.parametrize("output", [DockerException("daemon is down"), "not json"])
async def test_tool_failure_is_logged_without_the_key(
    enricher, docker, log_records, flag, edge, make_input, values, output
):
    docker.reply(IMAGE, output)

    assert await run_pipeline(enricher, make_input(values[0])) == []
    assert failures(log_records)
    assert KEY not in str(log_records)


@pytest.mark.asyncio
async def test_name_with_a_space_stays_one_argument(
    request, enricher, docker, flag, edge, make_input, values
):
    if "org_to" not in request.node.callspec.id:
        pytest.skip("only organization names have spaces")
    docker.reply(IMAGE, "")

    await run_pipeline(enricher, make_input("Example LLC"))

    # The Docker client splits the command the same way.
    assert shlex.split(docker.runs[0]["command"])[:2] == ["-org", "Example LLC"]
