"""Lists of objects, which Neo4j cannot store as they are."""

import pytest

from flowsint_types import ASN, Individual, Location, Organization

from .test_node_keys_neo4j import connection, graph, pytestmark  # noqa: F401


@pytest.mark.parametrize(
    "entity, field",
    [
        (
            Individual(full_name="A", email_addresses=["a@example.com"]),
            "email_addresses",
        ),
        (Individual(full_name="A", phone_numbers=["+12025550123"]), "phone_numbers"),
        (Individual(full_name="A", ip_addresses=["192.0.2.1"]), "ip_addresses"),
        (
            Individual(
                full_name="A",
                previous_addresses=[
                    Location(address="1 Main St", city="X", country="Y", zip="1")
                ],
            ),
            "previous_addresses",
        ),
        (ASN(asn_str="AS64496", cidrs=[{"network": "192.0.2.0/24"}]), "cidrs"),
        (
            Organization(name="O", dirigeants=[Individual(full_name="A")]),
            "dirigeants",
        ),
        (
            Organization(name="O", matching_etablissements=[{"siret": "1", "n": 2}]),
            "matching_etablissements",
        ),
    ],
)
def test_what_an_enricher_found_is_read_back(graph, entity, field):  # noqa: F811
    id = graph.create_node_from_flowsint_type(entity)

    [node] = graph.get_nodes_by_ids([id])

    def plain(value):
        return [
            item.model_dump(exclude={"nodeLabel", "nodeKey"}, exclude_none=True)
            if hasattr(item, "model_dump")
            else item
            for item in value
        ]

    assert getattr(entity, field)
    assert plain(getattr(node.nodeProperties, field)) == plain(getattr(entity, field))


def test_editing_another_field_keeps_the_list(graph):  # noqa: F811
    id = graph.create_node_from_flowsint_type(
        Individual(full_name="A", email_addresses=["a@example.com"])
    )
    [node] = graph.get_nodes_by_ids([id])
    # The interface sends all the properties it was given
    properties = node.nodeProperties.model_dump(mode="json")

    graph.update_node(id, {"nodeProperties": {**properties, "gender": "female"}})

    [node] = graph.get_nodes_by_ids([id])
    assert node.nodeProperties.gender == "female"
    assert [e.email for e in node.nodeProperties.email_addresses] == ["a@example.com"]
