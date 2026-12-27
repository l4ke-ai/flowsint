"""Writing an entity again keeps what the user arranged in the graph."""

import pytest

from flowsint_core.core.graph.serializer import GraphSerializer
from flowsint_core.core.graph.service import GraphService
from flowsint_types import Ip

from .in_memory_graph_repository import InMemoryGraphRepository
from .test_node_keys_neo4j import (
    URI,
    connection,  # noqa: F401
    graph,  # noqa: F401
)

LAYOUT = {
    "x": 450.0,
    "y": 700.0,
    "nodeColor": "#ff0000",
    "nodeIcon": "star",
    "nodeImage": "https://example.com/a.png",
    "nodeFlag": "red",
    "nodeShape": "square",
    "nodeSize": 30,
}


@pytest.fixture(params=["memory", "neo4j"])
def service(request):
    if request.param == "memory":
        return GraphService("s", InMemoryGraphRepository())
    if not URI:
        pytest.skip("NEO4J_TEST_URI is not set")
    return request.getfixturevalue("graph")


def layout(node):
    return {name: getattr(node, name) for name in LAYOUT}


def write(service, how, entity):
    if how == "batch":
        dicts = service.batch_create_nodes(
            [GraphSerializer.flowsint_type_to_neo4j_dict(entity)]
        )
        return dicts["node_ids"][0]
    return service.create_node_from_flowsint_type(entity)


@pytest.mark.parametrize("how", ["single", "batch"])
def test_known_entity_stays_as_arranged(service, how):
    id = write(service, how, Ip(address="192.0.2.1"))
    [new] = service.get_nodes_by_ids([id])
    assert (new.x, new.y, new.nodeShape) == (100, 100, "circle")
    service.update_node(id, {**LAYOUT, "nodeMetadata": {"notes": "mine"}})

    assert write(service, how, Ip(address="192.0.2.1", city="Paris")) == id

    [node] = service.get_nodes_by_ids([id])
    assert layout(node) == LAYOUT
    assert node.nodeProperties.city == "Paris"
    assert node.nodeMetadata.notes == "mine"
    assert node.nodeMetadata.created_at == new.nodeMetadata.created_at


def test_user_can_still_clear_the_layout(service):
    id = write(service, "single", Ip(address="192.0.2.1"))
    service.update_node(id, LAYOUT)

    service.update_node(id, {"nodeColor": None})

    [node] = service.get_nodes_by_ids([id])
    assert node.nodeColor is None and node.nodeFlag == "red"


def test_deleted_entity_comes_back_as_a_new_node(service):
    id = write(service, "single", Ip(address="192.0.2.1"))
    service.update_node(id, LAYOUT)
    service.delete_nodes([id])

    write(service, "single", Ip(address="192.0.2.1"))

    [node] = service.get_nodes_by_ids([id])
    assert (node.x, node.y, node.nodeColor) == (100, 100, None)
