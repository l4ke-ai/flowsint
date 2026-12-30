"""Where the graph of the stand is: in memory, or in a real Neo4j if there is one."""

import importlib.util
import os
from pathlib import Path
from typing import Any, Callable

CORE_TESTS = Path(__file__).resolve().parents[3] / "flowsint-core" / "tests"


def memory() -> Callable[[], Any]:
    """Makes repositories that share one graph, as connections to Neo4j do."""
    path = CORE_TESTS / "core" / "graph" / "in_memory_graph_repository.py"
    spec = importlib.util.spec_from_file_location("in_memory_graph", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    shared = module.InMemoryGraphRepository()

    def open_graph() -> Any:
        repository = module.InMemoryGraphRepository()
        repository._nodes, repository._edges = shared._nodes, shared._edges
        repository._write_lock = shared._write_lock
        return repository

    return open_graph


def neo4j() -> Callable[[], Any]:
    from flowsint_core.core.graph.connection import Neo4jConnection
    from flowsint_core.core.graph.repository import Neo4jGraphRepository

    # Not the singleton of the application
    connection: Any = object.__new__(Neo4jConnection)
    connection.__init__(
        uri=os.environ["NEO4J_TEST_URI"],
        user="neo4j",
        password=os.environ["NEO4J_TEST_PASSWORD"],
    )
    return lambda: Neo4jGraphRepository(connection)
