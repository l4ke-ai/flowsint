"""The queries of the node keys, which only a real Neo4j can check.

Runs if NEO4J_TEST_URI and NEO4J_TEST_PASSWORD are set. Every test writes to a
sketch of its own and removes it.
"""

import os
from uuid import uuid4

import pytest

from flowsint_core.core.graph.connection import Neo4jConnection
from flowsint_core.core.graph.repository import Neo4jGraphRepository
from flowsint_core.core.graph.serializer import GraphSerializer
from flowsint_core.core.graph.service import GraphService
from flowsint_core.core.graph.types import NEW_KEY
from flowsint_types import Domain, Individual, Ip, Website

URI = os.environ.get("NEO4J_TEST_URI")

pytestmark = pytest.mark.skipif(not URI, reason="NEO4J_TEST_URI is not set")


@pytest.fixture(scope="module")
def connection():
    # Not the singleton of the application
    connection = object.__new__(Neo4jConnection)
    connection.__init__(
        uri=URI, user="neo4j", password=os.environ["NEO4J_TEST_PASSWORD"]
    )
    yield connection
    connection.close()


@pytest.fixture
def graph(connection):
    sketch = f"test-{uuid4()}"
    yield GraphService(sketch, Neo4jGraphRepository(connection))
    connection.query("MATCH (n {sketch_id: $s}) DETACH DELETE n", {"s": sketch})


def add_old(graph, entity, label=None):
    """A node as the versions without keys wrote it."""
    data = GraphSerializer.flowsint_type_to_neo4j_dict(entity)
    del data["nodeKey"]
    data.update(nodeLabel=label or entity.nodeLabel, sketch_id=graph.sketch_id)
    [row] = graph.query(
        "CREATE (n:$($type)) SET n = $data RETURN elementId(n) AS id",
        {"type": data["nodeType"], "data": data},
    )
    return row["id"]


def key_of(graph, id):
    [row] = graph.query(
        "MATCH (n) WHERE elementId(n) = $id RETURN n.nodeKey AS key", {"id": id}
    )
    return row["key"]


def ann(key):
    return Individual(full_name="Ann Lee", nodeKey=key)


def test_two_old_nodes_of_one_entity_get_different_keys(graph):
    ids = [
        add_old(graph, Website(url="https://example.com"), label)
        for label in ("https://example.com", "https://example.com/")
    ]

    found = graph.create_node_from_flowsint_type(Website(url="https://example.com"))

    assert found in ids
    assert len({key_of(graph, id) for id in ids}) == 2


def test_old_person_is_taken_over_once(graph):
    old = add_old(graph, Individual(full_name="Ann Lee"))

    assert graph.create_node_from_flowsint_type(ann("Ann Lee|organization:a")) == old
    assert graph.create_node_from_flowsint_type(ann("Ann Lee|organization:b")) != old


def test_person_added_by_hand_does_not_take_over_an_old_one(graph):
    old = add_old(graph, Individual(full_name="Ann Lee"))

    assert graph.create_node_from_flowsint_type(ann(f"{NEW_KEY}1")) != old


def test_relationship_leads_to_the_node_of_the_key(graph):
    first, second = (
        graph.create_node_from_flowsint_type(ann(key)) for key in ("one", "two")
    )
    graph.create_node_from_flowsint_type(Domain(domain="example.com"))

    graph.create_relationship(Domain(domain="example.com"), ann("two"), "HAS_CONTACT")

    [edge] = graph.query(
        "MATCH ({sketch_id: $s})-[:HAS_CONTACT]->(n) RETURN elementId(n) AS id",
        {"s": graph.sketch_id},
    )
    assert edge["id"] == second != first


def test_kept_label_and_deleted_node(graph):
    id = graph.create_node_from_flowsint_type(Ip(address="192.0.2.1"))
    graph.update_node(id, {"nodeLabel": "my server"})
    graph.delete_nodes([id])

    again = graph.create_node_from_flowsint_type(
        Ip(address="192.0.2.1"), keep_label=True
    )

    assert again == id
    [node] = graph.get_nodes_by_ids([id])
    assert node.nodeLabel == "my server"
