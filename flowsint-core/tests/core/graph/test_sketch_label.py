"""The common label of the nodes: it must never hide a node.

The queries themselves are checked by test_sketch_label_neo4j.py.
"""

from unittest.mock import MagicMock

import pytest

from flowsint_core.core.graph.connection import SKETCH_NODE, Neo4jConnection
from flowsint_core.core.graph.repository import Neo4jGraphRepository


class Database:
    """Counts the nodes that Neo4j would have."""

    def __init__(self, old=0, labelled=0, foreign=0):
        self.old, self.labelled, self.foreign = old, labelled, foreign
        self.queries, self.error, self.meanwhile = [], None, lambda: None

    def query(self, text, parameters=None):
        self.queries.append(text)
        if self.error:
            raise self.error
        if text.startswith("CREATE INDEX"):
            return []
        if "IN TRANSACTIONS" in text:
            self.labelled, self.old = self.labelled + self.old, 0
            self.meanwhile()
            return []
        if "sketch_id IS NULL" in text:
            return [{"nodes": self.foreign}]
        if SKETCH_NODE in text:
            return [{"nodes": self.labelled}]
        return [{"nodes": self.old + self.labelled + self.foreign}]

    def times_labelled(self):
        return sum("IN TRANSACTIONS" in query for query in self.queries)


@pytest.fixture
def connect(monkeypatch):
    def result(database):
        connection = object.__new__(Neo4jConnection)
        monkeypatch.setattr(Neo4jConnection, "_indexes", set())
        connection.query = database.query
        return connection

    return result


def test_old_nodes_get_the_label_once(connect):
    database = Database(old=5, labelled=2, foreign=3)
    connection = connect(database)

    assert [connection.label_sketch_nodes() for _ in range(3)] == [True] * 3

    assert database.old == 0 and database.times_labelled() == 1
    assert sum(query.startswith("CREATE INDEX") for query in database.queries) == 1


def test_labelled_graph_is_not_read(connect):
    database = Database(labelled=1000)

    assert connect(database).label_sketch_nodes()

    # Only the numbers that Neo4j keeps, no condition on the nodes
    assert not [query for query in database.queries if "WHERE" in query]


def test_nodes_of_an_older_worker_are_found_later(connect):
    database = Database(labelled=10, foreign=3)
    connection = connect(database)
    connection.label_sketch_nodes()

    database.old = 1

    assert connection.label_sketch_nodes() and database.old == 0


def test_node_added_during_the_labelling_is_not_taken_for_a_foreign_one(connect):
    database = Database(old=5, foreign=3)
    database.meanwhile = lambda: setattr(database, "old", 1)
    connection = connect(database)
    connection.label_sketch_nodes()
    database.meanwhile = lambda: None

    assert connection.label_sketch_nodes() and database.old == 0


def test_old_node_is_noticed_after_foreign_ones_are_removed(connect):
    database = Database(labelled=10, foreign=3)
    connection = connect(database)
    connection.label_sketch_nodes()
    database.foreign = 1
    connection.label_sketch_nodes()

    database.old = 1

    assert connection.label_sketch_nodes() and database.old == 0


def test_failure_is_not_repeated_at_every_reading(connect, monkeypatch):
    database = Database(old=1)
    connection = connect(database)
    connection.label_sketch_nodes()
    database.error, database.old = RuntimeError("read only"), 1

    assert not connection.label_sketch_nodes()
    asked = len(database.queries)
    assert not connection.label_sketch_nodes() and len(database.queries) == asked

    database.error = None
    monkeypatch.setattr(
        "flowsint_core.core.graph.connection.time.monotonic", lambda: float("inf")
    )
    assert connection.label_sketch_nodes() and database.old == 0


def test_others_do_not_wait_for_the_labelling(connect):
    database = Database(old=1)
    connection = connect(database)
    answers = []
    database.meanwhile = lambda: answers.append(connection.label_sketch_nodes())

    assert connection.label_sketch_nodes()

    assert answers == [False]


READS = {
    "get_sketch_graph": lambda r: r.get_sketch_graph("s"),
    "get_nodes_without_key": lambda r: r.get_nodes_without_key("s"),
    "set_node_keys": lambda r: r.set_node_keys({"1": "a"}, "s"),
    "delete_all_sketch_nodes": lambda r: r.delete_all_sketch_nodes("s"),
}


@pytest.mark.parametrize("ready", [True, False])
@pytest.mark.parametrize("read", READS.values(), ids=READS.keys())
def test_label_is_used_only_when_every_node_has_it(read, ready):
    connection = MagicMock()
    connection.label_sketch_nodes.return_value = ready
    connection.query.return_value = []

    read(Neo4jGraphRepository(neo4j_connection=connection))

    query = connection.query.call_args_list[0].args[0]
    first = query.split("MATCH ")[1].split()[0]
    assert first == (f"(n:{SKETCH_NODE})" if ready else "(n)")
    assert "sketch_id = $sketch_id" in query


@pytest.mark.parametrize("name", ["domain", "", "a;b", SKETCH_NODE])
def test_written_node_has_the_label(name):
    connection = MagicMock()
    node = {"nodeType": name, "nodeLabel": "a", "nodeKey": "a"}

    Neo4jGraphRepository(neo4j_connection=connection).create_node(node, "s")

    assert f"SET n:{SKETCH_NODE}" in connection.execute_write.call_args.args[0]


def test_type_with_the_name_of_the_label_restricts_no_other_nodes():
    connection = MagicMock()
    node = {"nodeType": SKETCH_NODE, "nodeLabel": "a", "nodeKey": "a"}

    Neo4jGraphRepository(neo4j_connection=connection).create_node(node, "s")

    connection.ensure_unique.assert_not_called()


def test_edges_to_nodes_that_are_not_shown_are_left_out():
    connection = MagicMock()
    edge = {"type": "X", "source": "1", "data": {}}
    connection.query.side_effect = [
        [{"id": "1", "labels": ["ip"], "data": {}}],
        [{**edge, "id": "a", "target": "1"}, {**edge, "id": "b", "target": "2"}],
    ]

    graph = Neo4jGraphRepository(neo4j_connection=connection).get_sketch_graph("s", 1)

    assert [edge["id"] for edge in graph["edges"]] == ["a"]
