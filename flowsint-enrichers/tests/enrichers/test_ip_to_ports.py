import json

import pytest
from docker.errors import DockerException

from flowsint_enrichers.ip.to_ports import IpToPortsEnricher
from tests.fakes import failures, run_pipeline

IMAGE = "projectdiscovery/naabu"
KEY = "pdcp-secret"
ACTIVE = {"mode": "active"}


def line(port, **fields):
    return json.dumps({"ip": "192.0.2.1", "port": port, "protocol": "tcp", **fields})


@pytest.mark.asyncio
async def test_each_port_is_linked_to_its_own_address(make_enricher, docker, graph):
    docker.reply(
        IMAGE,
        lambda command: (
            line(443, service="https", version="nginx") + "\nnoise\n" + line(22)
            if "192.0.2.1" in command
            else line(25)
        ),
    )
    enricher = make_enricher(IpToPortsEnricher, {"PDCP_API_KEY": KEY})

    ports = await run_pipeline(enricher, "192.0.2.1", "192.0.2.2")

    assert [(p.number, p.protocol, p.state) for p in ports] == [
        (443, "TCP", "open"),
        (22, "TCP", "open"),
        (25, "TCP", "open"),
    ]
    assert (ports[0].service, ports[0].banner) == ("https", "nginx")
    assert graph.edges == [
        ("192.0.2.1", "HAS_PORT", "443 https (TCP)"),
        ("192.0.2.1", "HAS_PORT", "22 (TCP)"),
        ("192.0.2.2", "HAS_PORT", "25 (TCP)"),
    ]


@pytest.mark.asyncio
async def test_scan_is_passive_by_default(make_enricher, docker):
    docker.reply(IMAGE, "")
    enricher = make_enricher(IpToPortsEnricher, {"PDCP_API_KEY": KEY})

    assert await run_pipeline(enricher, "192.0.2.1") == []

    [run] = docker.runs
    assert run["command"] == "-host 192.0.2.1 -json -silent -passive -top-ports 100"
    assert run["environment"]["PDCP_API_KEY"] == KEY


@pytest.mark.asyncio
async def test_passive_scan_without_a_key_does_not_start(
    make_enricher, docker, log_records
):
    assert await run_pipeline(make_enricher(IpToPortsEnricher), "192.0.2.1") == []
    assert docker.runs == []
    [message] = failures(log_records)
    assert "PDCP_API_KEY" in str(message)


@pytest.mark.asyncio
async def test_active_scan_uses_the_given_options(make_enricher, docker):
    docker.reply(IMAGE, "")
    # The form in the UI sends every value as text.
    params = {
        **ACTIVE,
        "port_range": "80,443",
        "rate": "500",
        "timeout": "2000",
        "service_detection": "true",
    }

    await run_pipeline(make_enricher(IpToPortsEnricher, params=params), "192.0.2.1")

    assert docker.runs[0]["command"] == (
        "-host 192.0.2.1 -json -silent -p 80,443 -rate 500 -timeout 2000 -sV"
    )


@pytest.mark.asyncio
async def test_tool_failure_is_logged_without_the_key(
    make_enricher, docker, log_records
):
    docker.reply(IMAGE, DockerException("daemon is down"))
    enricher = make_enricher(IpToPortsEnricher, {"PDCP_API_KEY": KEY})

    assert await run_pipeline(enricher, "192.0.2.1") == []
    assert failures(log_records)
    assert KEY not in str(log_records)


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="#20: the label does not include the address")
async def test_same_port_of_two_addresses_is_two_nodes(make_enricher, docker, graph):
    docker.reply(IMAGE, line(443))

    await run_pipeline(
        make_enricher(IpToPortsEnricher, params=ACTIVE), "192.0.2.1", "192.0.2.2"
    )

    assert len({node.nodeLabel for node in graph.nodes}) == 2
