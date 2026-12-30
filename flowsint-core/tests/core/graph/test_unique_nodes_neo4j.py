"""Whether scans that run at once make one node of one entity."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest

from flowsint_core.core.graph.repository import Neo4jGraphRepository

from .test_node_keys_neo4j import connection, graph, pytestmark  # noqa: F401

SCANS = 10


@pytest.fixture
def type_(connection, monkeypatch):  # noqa: F811
    """A type that no other test has, its constraint and index are removed."""
    monkeypatch.setattr(connection, "_indexes", set())
    monkeypatch.setattr(connection, "_unique", set())
    name = f"test{uuid4().hex}"
    yield name
    connection.query(f"MATCH (n:`{name}`) DETACH DELETE n")
    for row in connection.query(
        "SHOW INDEXES YIELD name, labelsOrTypes, owningConstraint"
    ):
        if row["labelsOrTypes"] == [name]:
            if row["owningConstraint"]:
                connection.query(f"DROP CONSTRAINT `{row['owningConstraint']}`")
            else:
                connection.query(f"DROP INDEX `{row['name']}`")


def write_at_once(connection, sketch_id, type_, keys):  # noqa: F811
    barrier = Barrier(SCANS)

    def scan(number):
        repository = Neo4jGraphRepository(connection)
        # In another order in every scan, which may lead to deadlocks
        for key in keys[number:] + keys[:number]:
            repository.add_to_batch(
                "node",
                node_obj={"nodeType": type_, "nodeKey": key, "nodeLabel": key},
                sketch_id=sketch_id,
            )
        barrier.wait()
        repository.flush_batch()

    with ThreadPoolExecutor(SCANS) as pool:
        list(pool.map(scan, range(SCANS)))


def keys_in_graph(graph, type_):  # noqa: F811
    rows = graph.query(
        f"MATCH (n:`{type_}` {{sketch_id: $s}}) RETURN n.nodeKey AS key",
        {"s": graph.sketch_id},
    )
    return sorted(row["key"] for row in rows)


def test_scans_that_run_at_once_do_not_repeat_nodes(connection, graph, type_):  # noqa: F811
    keys = [f"key{number:02}" for number in range(40)]

    write_at_once(connection, graph.sketch_id, type_, keys)

    assert keys_in_graph(graph, type_) == keys


def test_graph_with_repeated_nodes_can_still_be_written(connection, graph, type_):  # noqa: F811
    for _ in range(2):
        connection.query(
            f"CREATE (:`{type_}` {{sketch_id: $s, nodeKey: 'a', nodeType: $t}})",
            {"s": graph.sketch_id, "t": type_},
        )

    node = {"nodeType": type_, "nodeKey": "b", "nodeLabel": "b"}
    assert Neo4jGraphRepository(connection).create_node(node, graph.sketch_id)

    assert keys_in_graph(graph, type_) == ["a", "a", "b"]
