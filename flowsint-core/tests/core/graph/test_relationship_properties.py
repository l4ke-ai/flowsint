"""What a relationship holds reaches the interface and the export."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from flowsint_core.core.services import sketch_service
from flowsint_core.core.services.sketch_service import SketchService
from flowsint_types import Domain

from .test_node_keys_neo4j import connection, graph, pytestmark  # noqa: F401

EVIDENCE = {
    "source": "himera",
    "himera_report": "r1",
    "record_id": "r1-3",
    "evidence": "page 7",
    "confidence": 0.9,
}


@pytest.fixture
def linked(graph):  # noqa: F811
    first, second = (
        graph.create_node_from_flowsint_type(Domain(domain=name))
        for name in ("a.com", "b.com")
    )
    graph.batch_create_edges_by_element_id(
        [
            {
                "from_element_id": first,
                "to_element_id": second,
                "rel_label": "OWNS",
                "caption": "since 2001",
                **EVIDENCE,
            }
        ]
    )
    return first


def test_graph_and_neighbours_have_the_properties(graph, linked):  # noqa: F811
    for found in (graph.get_sketch_graph(), graph.get_neighbors(linked)):
        [edge] = found.edges
        assert (edge.label, edge.caption) == ("OWNS", "since 2001")
        assert edge.properties == EVIDENCE


def test_export_is_complete(graph, linked, monkeypatch):  # noqa: F811
    read = graph.repository.get_sketch_graph
    monkeypatch.setattr(
        graph.repository,
        "get_sketch_graph",
        lambda sketch_id, limit=1: read(sketch_id, limit),
    )
    monkeypatch.setattr(sketch_service, "create_graph_service", lambda **_: graph)
    service = object.__new__(SketchService)
    service._type_registry = None
    sketch = SimpleNamespace(id=graph.sketch_id, title="t", description="d")
    service._get_sketch_with_permission = lambda *_: sketch
    assert len(graph.get_sketch_graph().nodes) == 1  # the view has a limit

    exported = service.export_sketch(uuid4(), uuid4())

    assert len(exported["nodes"]) == 2
    [edge] = json.loads(json.dumps(exported))["edges"]
    assert edge["properties"] == EVIDENCE


def test_relationship_of_an_enricher_has_no_technical_properties(graph):  # noqa: F811
    first, second = Domain(domain="a.com"), Domain(domain="b.com")
    for domain in (first, second):
        graph.create_node_from_flowsint_type(domain)
    graph.create_relationship(first, second, "LINKS")

    [edge] = graph.get_sketch_graph().edges
    assert edge.properties == {}
