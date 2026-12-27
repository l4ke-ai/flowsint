"""Relationships written in a batch and the way of a graph through a file."""

import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import TypeAdapter

from flowsint_core.core.graph.repository import Neo4jGraphRepository
from flowsint_core.core.graph.service import GraphService
from flowsint_core.core.services import sketch_service
from flowsint_core.core.services.sketch_service import SketchService
from flowsint_core.imports.file_parser import FileParseResult
from flowsint_core.imports.import_service import EntityMapping, ImportService
from flowsint_types import Domain, Individual, Ip

from .test_node_keys_neo4j import connection, graph, key_of, pytestmark  # noqa: F401


@pytest.fixture
def ids(graph):  # noqa: F811
    return [
        graph.create_node_from_flowsint_type(Domain(domain=name))
        for name in ("a.com", "b.com", "c.com")
    ]


def edge(start, end, **props):
    return {
        "from_element_id": start,
        "to_element_id": end,
        "rel_label": "OWNS",
        **props,
    }


def test_counts_tell_what_happened(graph, ids):  # noqa: F811
    graph.delete_nodes([ids[2]])
    first = edge(ids[0], ids[1], evidence="page 1", note=None)
    second = edge(ids[0], ids[1], evidence="page 2")

    result = graph.batch_create_edges_by_element_id([first, edge(ids[0], ids[2])])
    assert (result["edges_created"], result["edges_existing"]) == (1, 0)
    assert result["errors"] == ["Edge 1: a node of it is not in the sketch"]

    result = graph.batch_create_edges_by_element_id([first, second, second])
    assert (result["edges_created"], result["edges_existing"]) == (1, 2)
    assert result["errors"] == []
    assert sorted(e.properties["evidence"] for e in graph.get_sketch_graph().edges) == [
        "page 1",
        "page 2",
    ]


def test_deleted_relationship_is_restored(graph, ids):  # noqa: F811
    written = edge(ids[0], ids[1], evidence="page 1")
    graph.batch_create_edges_by_element_id([written])
    [found] = graph.get_sketch_graph().edges
    graph.delete_relationships([found.id])

    result = graph.batch_create_edges_by_element_id([written])

    assert result["edges_created"] == 1
    assert [e.id for e in graph.get_sketch_graph().edges] == [found.id]


def test_name_of_a_property_cannot_change_the_query(graph, ids):  # noqa: F811
    name = "x`: 1}]->(to) DETACH DELETE from //"

    graph.batch_create_edges_by_element_id([edge(ids[0], ids[1], **{name: "v"})])

    assert len(graph.get_sketch_graph().nodes) == 3
    [found] = graph.get_sketch_graph().edges
    assert found.properties == {name: "v"}


def test_merge_sets_the_key_in_the_same_transaction(graph, ids, monkeypatch):  # noqa: F811
    monkeypatch.setattr(graph.repository, "set_node_keys", lambda *_: None)

    graph.repository.merge_nodes([ids[1]], ids[0], {}, graph.sketch_id, key="b.com")
    assert key_of(graph, ids[0]) == "b.com"

    graph.repository.merge_nodes([ids[1]], ids[0], {}, graph.sketch_id, key="c.com")
    assert key_of(graph, ids[0]) == f"c.com#{ids[0]}"

    graph.repository.merge_nodes([ids[1]], ids[0], {}, graph.sketch_id)
    assert key_of(graph, ids[0]) == f"c.com#{ids[0]}"


def export(graph, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sketch_service, "create_graph_service", lambda **_: graph)
    service = object.__new__(SketchService)
    service._type_registry = None
    sketch = SimpleNamespace(id=graph.sketch_id, title="t", description="d")
    service._get_sketch_with_permission = lambda *_: sketch
    return service.export_sketch(uuid4(), uuid4())


def content(exported):
    """What was exported without what is new in every sketch."""
    nodes = {
        node["id"]: (
            node["nodeType"],
            node["nodeLabel"],
            node["nodeKey"],
            json.dumps(
                {
                    name: value
                    for name, value in node["nodeProperties"].items()
                    if value not in (None, [], "")
                },
                sort_keys=True,
            ),
        )
        for node in exported["nodes"]
    }
    edges = [
        (
            nodes[e["source"]],
            nodes[e["target"]],
            e["label"],
            e["caption"],
            json.dumps(e["properties"], sort_keys=True),
        )
        for e in exported["edges"]
    ]
    return sorted(nodes.values()), sorted(edges, key=str)


def test_export_import_export_keeps_everything(graph, connection, monkeypatch):  # noqa: F811
    person = Individual(
        full_name="Anna Example",
        birth_date="1990-01-02",
        nodeKey="report|anna",
        himera_verification="confirmed",
    )
    ip = Ip(address="192.0.2.1", city="Paris")
    start, end = (graph.create_node_from_flowsint_type(e) for e in (person, ip))
    graph.batch_create_edges_by_element_id(
        [
            edge(start, end, himera_report=n, evidence=f"page {n}", confidence=0.5)
            for n in ("r1", "r2")
        ]
        + [edge(start, end, caption="since 2001")]
    )
    before = export(graph, monkeypatch)
    assert len(before["edges"]) == 3

    other = GraphService(f"test-{uuid4()}", Neo4jGraphRepository(connection))
    try:
        service = ImportService(other)
        parsed = TypeAdapter(FileParseResult).dump_python(
            service.analyze_file(json.dumps(before).encode(), "graph.json"),
            mode="json",
            serialize_as_any=True,
        )
        result = service.execute_import(
            [
                EntityMapping(
                    id=str(uuid4()),
                    entity_type=found["detected_type"],
                    nodeLabel=found["obj"]["nodeLabel"],
                    data=found["obj"],
                    node_id=found["node_id"],
                )
                for entity in parsed["entities"].values()
                for found in entity["results"]
            ],
            parsed["edges"],
        )
        assert result.errors == []
        assert content(export(other, monkeypatch)) == content(before)
    finally:
        connection.query(
            "MATCH (n {sketch_id: $s}) DETACH DELETE n", {"s": other.sketch_id}
        )
