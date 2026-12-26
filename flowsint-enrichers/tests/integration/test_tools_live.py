"""Opt-in check of the command line tools and Sirene against the real services.

Pulls the ProjectDiscovery images and needs Docker and network access:

    AUTH_SECRET=test REDIS_URL=redis://127.0.0.1:6379/0 TOOLS_LIVE_TEST=1 \
      uv run python -m pytest tests/integration/test_tools_live.py -q

asnmap also needs PDCP_API_KEY. naabu is only started, no ports are scanned.
"""

import os

import pytest
from tools.network.asnmap import AsnmapTool
from tools.network.httpx import HttpxTool
from tools.network.mapcidr import MapcidrTool
from tools.network.naabu import NaabuTool
from tools.network.subfinder import SubfinderTool
from tools.organizations.sirene import SireneTool

pytestmark = pytest.mark.skipif(
    os.environ.get("TOOLS_LIVE_TEST") != "1",
    reason="set TOOLS_LIVE_TEST=1 to run the real tools",
)


def test_mapcidr():
    addresses = MapcidrTool().launch("192.0.2.0/30")

    assert addresses == ["192.0.2.0", "192.0.2.1", "192.0.2.2", "192.0.2.3"]


def test_httpx():
    [result] = HttpxTool().launch("https://example.com")

    assert result["url"] == "https://example.com"


def test_subfinder():
    found = SubfinderTool().launch("example.com")

    assert all(name.endswith(".example.com") for name in found)


def test_naabu_starts():
    tool = NaabuTool()
    tool.install()

    assert tool.version().startswith("v")


@pytest.mark.skipif(not os.environ.get("PDCP_API_KEY"), reason="needs PDCP_API_KEY")
def test_asnmap():
    result = AsnmapTool().launch(
        "example.com", "domain", api_key=os.environ["PDCP_API_KEY"]
    )

    assert result["as_number"].startswith("AS")


def test_sirene():
    [company] = SireneTool().launch("blablacar", 1)

    assert company["siren"]
