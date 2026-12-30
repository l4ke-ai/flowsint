"""Whether writing nodes gets slower as the graph grows."""

import json

import pytest

from flowsint_core.core.graph.repository import Neo4jGraphRepository
from flowsint_types import Domain, Ip

from .test_node_keys_neo4j import connection, graph, pytestmark  # noqa: F401


def operators(plan):
    yield plan["operatorType"].split("@")[0]
    for child in plan.get("children", []):
        yield from operators(child)


def test_nodes_are_found_by_an_index(graph):  # noqa: F811
    domain, ip = Domain(domain="example.com"), Ip(address="192.0.2.1")
    graph.create_node_from_flowsint_type(domain)
    graph.create_node_from_flowsint_type(ip)
    graph.query("CALL db.awaitIndexes()")
    repository = Neo4jGraphRepository(graph.repository._connection)
    node = {"nodeType": "domain", "nodeKey": "a", "nodeLabel": "a"}
    edge = {"from_type": "domain", "from_key": "a", "to_type": "ip", "to_key": "b"}

    for query, params in (
        repository._build_node_query(node, graph.sketch_id),
        repository._build_relationship_query({**edge, "rel_label": "X"}, "s"),
    ):
        with repository._connection.get_driver().session() as session:
            plan = session.run("EXPLAIN " + query, params).consume().plan
        used = set(operators(plan))
        # The index of a constraint is read by NodeUniqueIndexSeek(Locking)
        seeks = {name for name in used if "IndexSeek" in name}
        assert seeks, json.dumps(sorted(used))
        assert not {"NodeByLabelScan", "AllNodesScan", "DynamicLabelNodeLookup"} & used


@pytest.mark.parametrize("name", ["тип", "my type", "a-b", "9"])
def test_type_with_an_unusual_name(graph, name):  # noqa: F811
    node = {"nodeType": name, "nodeKey": "k", "nodeLabel": "l"}

    first, second = (
        graph.repository.create_node(node, graph.sketch_id) for _ in range(2)
    )

    assert first and first == second


def test_writing_works_without_the_right_to_create_indexes(graph, monkeypatch):  # noqa: F811
    target = graph.repository._connection
    monkeypatch.setattr(target, "_indexes", set())
    monkeypatch.setattr(target, "_unique", set())
    run = target.query

    def query(text, *args):
        if "CREATE" in text:
            raise RuntimeError("not allowed")
        return run(text, *args)

    monkeypatch.setattr(target, "query", query)

    assert graph.create_node_from_flowsint_type(Domain(domain="example.com"))
