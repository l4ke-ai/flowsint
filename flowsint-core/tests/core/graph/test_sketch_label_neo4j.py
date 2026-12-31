"""Whether a sketch is found by an index, and old nodes with it."""

import json

from flowsint_core.core.graph.connection import SKETCH_NODE
from flowsint_types import Domain, Ip

from .test_indexes_neo4j import operators
from .test_node_keys_neo4j import (  # noqa: F401
    add_old,
    connection,
    graph,
    pytestmark,
)


def labels_of(graph, id):  # noqa: F811
    [row] = graph.query(
        "MATCH (n) WHERE elementId(n) = $id RETURN labels(n) AS labels", {"id": id}
    )
    return sorted(row["labels"])


def test_old_nodes_stay_in_the_graph_and_get_the_label(graph):  # noqa: F811
    for number in range(2):
        old = add_old(graph, Domain(domain=f"old{number}.com"))
        new = graph.create_node_from_flowsint_type(Ip(address=f"192.0.2.{number}"))

        shown = {node.id for node in graph.get_sketch_graph().nodes}

        assert {old, new} <= shown and len(shown) == 2 * (number + 1)
        assert labels_of(graph, old) == sorted([SKETCH_NODE, "domain"])
        assert labels_of(graph, new) == sorted([SKETCH_NODE, "ip"])


def test_common_label_is_not_shown(graph):  # noqa: F811
    graph.create_node_from_flowsint_type(Domain(domain="example.com"))

    [node] = graph.repository.get_sketch_graph(graph.sketch_id)["nodes"]

    assert node["labels"] == ["domain"]


def test_node_without_a_sketch_is_left_alone(connection, graph):  # noqa: F811
    [row] = connection.query("CREATE (n:Foreign) RETURN elementId(n) AS id")
    try:
        connection.label_sketch_nodes()
        assert labels_of(graph, row["id"]) == ["Foreign"]
    finally:
        connection.query(
            "MATCH (n) WHERE elementId(n) = $id DELETE n", {"id": row["id"]}
        )


def test_whole_sketch_is_read_and_deleted_by_the_index(graph, monkeypatch):  # noqa: F811
    first, second = Domain(domain="example.com"), Ip(address="192.0.2.1")
    graph.create_node_from_flowsint_type(first)
    graph.create_node_from_flowsint_type(second)
    graph.create_relationship(first, second)
    target = graph.repository._connection
    assert target.label_sketch_nodes()
    graph.query("CALL db.awaitIndexes()")
    run, asked = target.query, []

    def query(text, parameters=None):
        if "sketch_id" in (parameters or {}) or "node_ids" in (parameters or {}):
            asked.append((text, parameters))
        return run(text, parameters)

    monkeypatch.setattr(target, "query", query)
    assert len(graph.get_sketch_graph().edges) == 1
    graph.repository.get_nodes_without_key(graph.sketch_id)
    assert graph.repository.delete_all_sketch_nodes(graph.sketch_id) == 2

    assert len(asked) == 4
    for text, parameters in asked:
        with target.get_driver().session() as session:
            plan = session.run("EXPLAIN " + text, parameters).consume().plan
        used = set(operators(plan))
        assert not {"AllNodesScan", "NodeByLabelScan"} & used, json.dumps(sorted(used))
