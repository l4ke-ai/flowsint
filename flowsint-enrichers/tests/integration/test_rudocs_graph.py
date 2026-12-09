"""Opt-in end-to-end test: passport scan -> RussianDocsOCR -> enricher -> Neo4j graph.

Runs the real enricher (`execute`: scan, postprocess, graph flush) against a running
RussianDocsOCR service and a THROWAWAY Neo4j (never the one holding real sketches):

    docker run -d --name neo4j-rudocs-test -p 127.0.0.1:7699:7687 \
      -e NEO4J_AUTH=neo4j/test-password-123 neo4j:5.26

    AUTH_SECRET=ci-only-dummy-secret REDIS_URL=redis://127.0.0.1:6379/0 \
    RUDOCS_LIVE_TEST=1 RUDOCS_URL=http://127.0.0.1:8002 RUDOCS_API_KEY=<key> \
    RUDOCS_SAMPLES=/path/to/RussianDocsOCR/samples \
    NEO4J_TEST_URI=bolt://127.0.0.1:7699 NEO4J_TEST_PASSWORD=test-password-123 \
      uv run pytest tests/integration/test_rudocs_graph.py -q

Skipped unless all of that is set and both services answer. Uses the anonymised samples
shipped with RussianDocsOCR, never real documents. Every node of the test sketch is
deleted afterwards.
"""

import os
import re
import shutil
import uuid
from pathlib import Path

import httpx
import pytest

from flowsint_core.core.graph.connection import Neo4jConnection
from flowsint_enrichers.file.to_ru_passport import FileToRuPassport
from flowsint_types.file import File
from tests.logger import TestLogger

PASSPORT_SAMPLE = "INTPASSPORT_2011/6_CR_INTPASSPORT_2011.jpg"
OTHER_SAMPLE = "DL_2011/1_CR_DL_2010.jpg"
NEO4J_USER = "neo4j"


def _skip_reason() -> str | None:
    if os.environ.get("RUDOCS_LIVE_TEST") != "1":
        return "set RUDOCS_LIVE_TEST=1 to run against a local RussianDocsOCR service"
    samples = os.environ.get("RUDOCS_SAMPLES")
    if not samples or not (Path(samples) / PASSPORT_SAMPLE).is_file():
        return "set RUDOCS_SAMPLES to the RussianDocsOCR samples directory"
    if not os.environ.get("NEO4J_TEST_URI") or not os.environ.get(
        "NEO4J_TEST_PASSWORD"
    ):
        return "set NEO4J_TEST_URI and NEO4J_TEST_PASSWORD (a throwaway Neo4j)"
    url = (os.environ.get("RUDOCS_URL") or "http://rudocs:8002").rstrip("/")
    try:
        with httpx.Client(trust_env=False, timeout=3) as client:
            if client.get(f"{url}/health").status_code != 200:
                return f"RussianDocsOCR at {url} is not healthy"
    except httpx.HTTPError as exc:
        return f"RussianDocsOCR is not reachable at {url}: {exc}"
    return None


_SKIP = _skip_reason()

pytestmark = [
    pytest.mark.skipif(_SKIP is not None, reason=_SKIP or ""),
    pytest.mark.asyncio,
]


@pytest.fixture
def graph(monkeypatch):
    """Point the Neo4j singleton at the throwaway database; yield a query helper."""
    monkeypatch.setenv("NEO4J_URI_BOLT", os.environ["NEO4J_TEST_URI"])
    monkeypatch.setenv("NEO4J_USERNAME", NEO4J_USER)
    monkeypatch.setenv("NEO4J_PASSWORD", os.environ["NEO4J_TEST_PASSWORD"])
    # The connection is a process-wide singleton: drop any instance built from another env.
    previous = (Neo4jConnection._instance, Neo4jConnection._driver)
    Neo4jConnection._instance = None
    Neo4jConnection._driver = None
    Neo4jConnection._server_checked = False
    connection = Neo4jConnection()
    sketch_id = f"rudocs-e2e-{uuid.uuid4().hex[:12]}"

    def query(cypher: str):
        records, _, _ = connection.get_driver().execute_query(
            cypher, sketch_id=sketch_id
        )
        return [record.data() for record in records]

    try:
        yield sketch_id, query
    finally:
        query("MATCH (n {sketch_id: $sketch_id}) DETACH DELETE n")
        connection.close()
        Neo4jConnection._instance, Neo4jConnection._driver = previous
        Neo4jConnection._server_checked = False


@pytest.fixture
def enricher_errors(monkeypatch):
    """Replace Logger everywhere the enricher reaches it; return the collected errors.

    Enricher.execute swallows exceptions and returns [], so errors must be asserted
    explicitly. The shared test Logger lacks graph_append (the graph service calls it),
    and the real one would write to Postgres.
    """
    errors: list[str] = []

    class E2ELogger(TestLogger):
        @staticmethod
        def error(sketch_id, message):
            errors.append(str(message))

        @staticmethod
        def completed(sketch_id, message):
            pass

        @staticmethod
        def graph_append(sketch_id, message):
            pass

    for target in (
        "flowsint_core.core.logger.Logger",  # imported lazily by create_graph_service
        "flowsint_core.core.enricher_base.Logger",
        "flowsint_enrichers.file.to_ru_passport.Logger",
    ):
        monkeypatch.setattr(target, E2ELogger)
    return errors


@pytest.fixture
def scans(tmp_path, monkeypatch):
    samples = Path(os.environ["RUDOCS_SAMPLES"])
    for name in (PASSPORT_SAMPLE, OTHER_SAMPLE):
        source = samples / name
        if source.is_file():
            shutil.copy(source, tmp_path / source.name)
    monkeypatch.setenv("RUDOCS_INPUT_DIR", str(tmp_path))
    return tmp_path


NODES = "MATCH (n {sketch_id: $sketch_id}) RETURN labels(n)[0] AS label, n.nodeLabel AS name"
EDGES = (
    "MATCH (a {sketch_id: $sketch_id})-[r]->(b {sketch_id: $sketch_id}) "
    "RETURN labels(a)[0] AS src, type(r) AS rel, labels(b)[0] AS dst"
)


async def test_passport_scan_lands_in_the_graph(graph, scans, enricher_errors):
    sketch_id, query = graph
    name = Path(PASSPORT_SAMPLE).name
    enricher = FileToRuPassport(sketch_id=sketch_id, scan_id="e2e", params={})

    await enricher.execute([File(filename=name)])

    assert enricher_errors == []
    nodes = query(NODES)
    assert sorted(node["label"] for node in nodes) == [
        "file",
        "identifier",
        "individual",
    ]
    identifier = next(n for n in nodes if n["label"] == "identifier")
    assert re.search(r"\d{10}", identifier["name"])
    edges = {(e["src"], e["rel"], e["dst"]) for e in query(EDGES)}
    assert edges == {
        ("individual", "EXTRACTED_FROM", "file"),
        ("individual", "HAS_IDENTIFIER", "identifier"),
    }


async def test_running_twice_does_not_duplicate_nodes(graph, scans, enricher_errors):
    sketch_id, query = graph
    name = Path(PASSPORT_SAMPLE).name
    for _ in range(2):
        enricher = FileToRuPassport(sketch_id=sketch_id, scan_id="e2e", params={})
        await enricher.execute([File(filename=name)])

    assert enricher_errors == []
    assert len(query(NODES)) == 3
    assert len(query(EDGES)) == 2


async def test_other_document_leaves_the_graph_empty(graph, scans, enricher_errors):
    sketch_id, query = graph
    name = Path(OTHER_SAMPLE).name
    if not (scans / name).is_file():
        pytest.skip("driving licence sample is not available")
    enricher = FileToRuPassport(sketch_id=sketch_id, scan_id="e2e", params={})

    await enricher.execute([File(filename=name)])

    assert query(NODES) == []
