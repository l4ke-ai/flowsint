"""When the nodes of a type get a constraint, without a database."""

import logging
from typing import Any, Dict, List

import pytest

from flowsint_core.core.graph.connection import Neo4jConnection

KEY = ("sketch_id", "nodeKey")
INDEX = {
    "name": "old_index",
    "labelsOrTypes": ["ip"],
    "properties": list(KEY),
    "owningConstraint": None,
}
CONSTRAINT = (
    "CREATE CONSTRAINT IF NOT EXISTS FOR (n:`ip`) "
    "REQUIRE (n.sketch_id, n.nodeKey) IS UNIQUE"
)


class Database(Neo4jConnection):
    """Records the queries that change the schema."""

    def __new__(cls, *args: Any, **kwargs: Any) -> "Database":
        return object.__new__(cls)

    def __init__(self, indexes: List[Dict[str, Any]], repeated: int = 0) -> None:
        self._indexes = set()
        self._unique = set()
        self.found, self.repeated = indexes, repeated
        self.changes: List[str] = []
        self.refuses = ""

    def query(self, query: str, parameters: Any = None) -> List[Dict[str, Any]]:
        if self.refuses and self.refuses in query:
            raise RuntimeError("refused")
        if query.startswith("SHOW INDEXES"):
            return self.found
        if query.startswith("MATCH"):
            return [{"repeated": self.repeated}]
        self.changes.append(query)
        return []


def test_constraint_takes_the_place_of_the_index():
    database = Database([INDEX, {**INDEX, "name": "other", "labelsOrTypes": ["asn"]}])

    for _ in range(2):
        database.ensure_unique("`ip`", KEY)

    assert database.changes == ["DROP INDEX `old_index` IF EXISTS", CONSTRAINT]


def test_existing_constraint_stays():
    database = Database([{**INDEX, "owningConstraint": "c"}])

    database.ensure_unique("`ip`", KEY)

    assert database.changes == []


def test_repeated_nodes_are_reported_and_keep_the_index(caplog):
    database = Database([INDEX], repeated=3)

    with caplog.at_level(logging.WARNING):
        database.ensure_unique("`ip`", KEY)

    assert "3 nodes of `ip` are in the graph more than once" in caplog.text
    [change] = database.changes
    assert change.startswith("CREATE INDEX IF NOT EXISTS")


@pytest.mark.parametrize("refused", ["SHOW INDEXES", "CREATE CONSTRAINT"])
def test_without_the_constraint_there_is_an_index(refused):
    database = Database([INDEX])
    database.refuses = refused

    database.ensure_unique("`ip`", KEY)

    assert database.changes[-1].startswith("CREATE INDEX IF NOT EXISTS")
