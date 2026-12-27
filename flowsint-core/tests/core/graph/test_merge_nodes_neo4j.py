"""How relationships follow a merge, which only a real Neo4j can check."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from flowsint_core.core.graph.repository import Neo4jGraphRepository
from flowsint_types import Domain, Ip

from .test_node_keys_neo4j import connection, graph, pytestmark  # noqa: F401


@pytest.fixture
def ids(graph):  # noqa: F811
    names = ("keep", "gone", "also", "in", "out")
    return {
        name: graph.create_node_from_flowsint_type(Domain(domain=f"{name}.com"))
        for name in names
    }


def link(graph, start, end, label, **props):  # noqa: F811
    graph.query(
        "MATCH (a), (b) WHERE elementId(a) = $a AND elementId(b) = $b"
        " CREATE (a)-[r:$($label)]->(b) SET r = $props",
        {
            "a": start,
            "b": end,
            "label": label,
            "props": {"sketch_id": graph.sketch_id, **props},
        },
    )


def edges(graph, ids):  # noqa: F811
    names = {id: name for name, id in ids.items()}
    data = graph.repository.get_sketch_graph(graph.sketch_id)["edges"]
    return sorted((names[e["source"]], e["type"], names[e["target"]]) for e in data)


@pytest.mark.parametrize("direction", ["in", "out", "both"])
def test_relationships_move_with_their_names_and_properties(graph, ids, direction):  # noqa: F811
    expected = []
    if direction != "out":
        link(graph, ids["in"], ids["gone"], "OWNS", since=2001)
        expected.append(("in", "OWNS", "keep"))
    if direction != "in":
        link(graph, ids["gone"], ids["out"], "USES", since=2001)
        link(graph, ids["also"], ids["out"], "SELLS", since=2001)
        expected += [("keep", "SELLS", "out"), ("keep", "USES", "out")]

    graph.merge_nodes([ids["keep"], ids["gone"], ids["also"]], ids["keep"])

    assert edges(graph, ids) == expected
    moved = graph.repository.get_sketch_graph(graph.sketch_id)["edges"]
    assert {edge["data"]["since"] for edge in moved} == {2001}


def test_same_relationship_is_not_repeated(graph, ids):  # noqa: F811
    link(graph, ids["keep"], ids["out"], "USES", since=1)
    link(graph, ids["gone"], ids["out"], "USES", since=2)
    link(graph, ids["also"], ids["out"], "USES", since=3)

    graph.merge_nodes([ids["keep"], ids["gone"], ids["also"]], ids["keep"])

    [edge] = graph.repository.get_sketch_graph(graph.sketch_id)["edges"]
    assert edge["data"]["since"] == 1


def test_deleted_relationship_of_the_target_comes_back(graph, ids):  # noqa: F811
    link(graph, ids["keep"], ids["out"], "USES", since=1, deleted_at="x")
    link(graph, ids["gone"], ids["out"], "USES", since=2)

    graph.merge_nodes([ids["keep"], ids["gone"]], ids["keep"])

    [edge] = graph.repository.get_sketch_graph(graph.sketch_id)["edges"]
    assert edge["data"]["since"] == 2


@pytest.mark.parametrize("direction", ["in", "out"])
def test_every_report_stays_as_evidence(graph, ids, direction):  # noqa: F811
    def report(node, number, **props):
        ends = (ids[node], ids["out"])
        link(
            graph,
            *(ends if direction == "out" else reversed(ends)),
            "OWNS",
            himera_report=f"r{number}",
            evidence=f"page {number}",
            **props,
        )

    report("keep", 1)
    report("gone", 2)
    report("also", 3)
    report("also", 4, deleted_at="x")

    graph.merge_nodes([ids["keep"], ids["gone"], ids["also"]], ids["keep"])

    links = graph.get_sketch_graph().edges
    assert len({(edge.source, edge.target, edge.label) for edge in links}) == 1
    assert sorted(
        (edge.properties["himera_report"], edge.properties["evidence"])
        for edge in links
    ) == [("r1", "page 1"), ("r2", "page 2"), ("r3", "page 3")]


def test_restored_relationship_has_no_evidence_of_the_deleted_one(graph, ids):  # noqa: F811
    link(graph, ids["keep"], ids["out"], "USES", himera_report="r1", deleted_at="x")
    link(graph, ids["gone"], ids["out"], "USES", since=2)

    graph.merge_nodes([ids["keep"], ids["gone"]], ids["keep"])

    [edge] = graph.get_sketch_graph().edges
    assert edge.properties == {"since": 2}


def test_what_is_not_moved(graph, ids):  # noqa: F811
    link(graph, ids["keep"], ids["gone"], "LINKS")
    link(graph, ids["gone"], ids["also"], "LINKS")
    link(graph, ids["gone"], ids["gone"], "LINKS")
    link(graph, ids["gone"], ids["in"], "DELETED", deleted_at="x")
    graph.delete_nodes([ids["out"]])
    link(graph, ids["gone"], ids["out"], "LINKS")

    graph.merge_nodes([ids["keep"], ids["gone"], ids["also"]], ids["keep"])

    assert edges(graph, ids) == []
    [row] = graph.query(
        "MATCH (n)-[r]-() WHERE elementId(n) = $id RETURN count(r) AS all",
        {"id": ids["keep"]},
    )
    assert row["all"] == 1  # its own link to the merged node, now deleted


def test_merged_node_is_not_brought_back(graph, ids):  # noqa: F811
    graph.merge_nodes([ids["keep"], ids["gone"]], ids["keep"])

    again = graph.create_node_from_flowsint_type(Domain(domain="gone.com"))

    assert again not in ids.values()
    assert (
        graph.create_node_from_flowsint_type(Domain(domain="keep.com")) == ids["keep"]
    )


def test_attributes_are_written(graph):  # noqa: F811
    first, second = (
        graph.create_node_from_flowsint_type(ip)
        for ip in (Ip(address="192.0.2.1"), Ip(address="192.0.2.2", city="Paris"))
    )

    graph.merge_nodes([first, second], first)

    [node] = graph.get_nodes_by_ids([first])
    assert (node.nodeProperties.address, node.nodeProperties.city) == (
        "192.0.2.1",
        "Paris",
    )


def test_failure_in_the_middle_changes_nothing(graph, ids, monkeypatch):  # noqa: F811
    link(graph, ids["gone"], ids["out"], "USES")
    connection = graph.repository._connection  # noqa: F811
    run = connection.execute_batch
    monkeypatch.setattr(
        connection,
        "execute_batch",
        lambda queries: run([*queries[:-1], ("THIS IS NOT CYPHER", {})]),
    )

    with pytest.raises(Exception, match="Invalid input"):
        graph.merge_nodes([ids["keep"], ids["gone"]], ids["keep"])

    assert edges(graph, ids) == [("gone", "USES", "out")]


def test_target_deleted_meanwhile_keeps_the_others(graph, ids):  # noqa: F811
    link(graph, ids["gone"], ids["out"], "USES")
    # After the service has read the nodes, before it writes
    graph.delete_nodes([ids["keep"]])

    merged = graph.repository.merge_nodes(
        [ids["gone"]], ids["keep"], {}, graph.sketch_id
    )

    assert merged is None
    assert edges(graph, ids) == [("gone", "USES", "out")]


def test_target_deleted_by_a_transaction_not_yet_finished(graph, ids):  # noqa: F811
    link(graph, ids["gone"], ids["out"], "USES")
    with (
        ThreadPoolExecutor() as pool,
        graph.repository._connection.get_driver().session() as session,
        session.begin_transaction() as deletion,
    ):
        deletion.run(
            "MATCH (n) WHERE elementId(n) = $id SET n.deleted_at = 'x'",
            {"id": ids["keep"]},
        ).consume()
        merged = pool.submit(
            graph.repository.merge_nodes,
            [ids["gone"]],
            ids["keep"],
            {"x": 1},
            graph.sketch_id,
        )
        with pytest.raises(TimeoutError):
            merged.result(timeout=1)  # waits for the deletion
        deletion.commit()
        assert merged.result(timeout=10) is None

    assert edges(graph, ids) == [("gone", "USES", "out")]


def test_other_sketch_is_out_of_reach(graph, ids):  # noqa: F811
    repository = Neo4jGraphRepository(graph.repository._connection)

    result = repository.merge_nodes([ids["gone"]], ids["keep"], {"x": 1}, "another")

    assert result is None
    assert (
        len(graph.repository.get_nodes_by_ids(list(ids.values()), graph.sketch_id)) == 5
    )
