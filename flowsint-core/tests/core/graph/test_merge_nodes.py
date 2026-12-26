"""What a node looks like after others are merged into it."""

import pytest

from flowsint_core.core.graph.serializer import GraphSerializer
from flowsint_core.core.graph.service import GraphService, merged_attributes
from flowsint_core.core.graph.types import NEW_KEY
from flowsint_types import Domain, Individual

from .in_memory_graph_repository import InMemoryGraphRepository

P = "nodeProperties."


@pytest.fixture
def graph():
    return GraphService("s", InMemoryGraphRepository(), enable_batching=False)


def data_of(graph, id):
    [node] = graph.repository.get_nodes_by_ids([id], "s")
    return node["data"]


@pytest.mark.parametrize(
    "target, others, expected",
    [
        ({"a": "1"}, [{"a": "2", "b": "3"}], {"a": "1", "b": "3"}),
        ({"a": ""}, [{"a": "2"}], {"a": "2"}),
        ({"a": []}, [{"a": ["2"]}], {"a": ["2"]}),
        ({"a": 0, "b": False}, [{"a": 5, "b": True}], {"a": 0, "b": False}),
        ({"a": ["1", "2"]}, [{"a": ["2", "3"]}], {"a": ["1", "2", "3"]}),
        ({}, [{"a": "first"}, {"a": "second"}], {"a": "first"}),
        ({"a.city": "Paris"}, [{"a.city": "Rome", "a.zip": "1"}], {"a.city": "Paris"}),
        ({"a": ""}, [{"a.city": "Rome"}], {"a.city": "Rome"}),
    ],
)
def test_attributes(target, others, expected):
    def stored(data):
        return {P + name: value for name, value in data.items()}

    result = merged_attributes(stored(target), [stored(other) for other in others])

    assert result == stored(expected)


def test_email_typed_by_hand_and_found_by_an_enricher_is_one():
    found = Individual(
        full_name="A", email_addresses=["a@example.com", "b@example.com"]
    )
    name = P + "email_addresses"

    result = merged_attributes(
        {name: ["a@example.com"]},
        [GraphSerializer.flowsint_type_to_neo4j_dict(found)],
    )

    first, second = result[name]
    assert (first, "b@example.com" in second) == ("a@example.com", True)


def test_label_and_look_of_the_target_stay():
    target = {"nodeLabel": "a", "x": 1}

    assert merged_attributes(target, [{"nodeLabel": "b", "nodeColor": "red"}]) == target


def test_merge_writes_the_attributes_and_deletes_the_others(graph):
    ann = Individual(full_name="Ann Lee", nodeKey="one")
    lee = Individual(full_name="A. Lee", gender="female", nodeKey="two")
    target, other = map(graph.create_node_from_flowsint_type, (ann, lee))

    assert graph.merge_nodes([other, target], target) == target

    data = data_of(graph, target)
    assert (data[P + "full_name"], data[P + "gender"]) == ("Ann Lee", "female")
    assert graph.repository.get_nodes_by_ids([other], "s") == []


@pytest.mark.parametrize(
    "target, other, key",
    [
        # An enricher finds the merged person by the key it gave to the other one
        ({"nodeKey": NEW_KEY + "1"}, {"nodeKey": "Ann|site"}, "Ann|site"),
        ({"nodeKey": "Ann|site"}, {"nodeKey": "Ann|firm"}, "Ann|site"),
        ({"nodeKey": NEW_KEY + "1"}, {"nodeKey": NEW_KEY + "2"}, NEW_KEY + "1"),
    ],
)
def test_key_of_people_without_birth_date(graph, target, other, key):
    ids = [
        graph.create_node_from_flowsint_type(Individual(full_name="Ann", **fields))
        for fields in (target, other)
    ]

    graph.merge_nodes(ids, ids[0])

    assert data_of(graph, ids[0])["nodeKey"] == key


def test_key_follows_the_data_taken_from_the_other_node(graph):
    known = Individual(full_name="Ann", birth_date="1990-01-02")
    ids = [
        graph.create_node_from_flowsint_type(person)
        for person in (Individual(full_name="Ann", nodeKey=NEW_KEY + "1"), known)
    ]

    graph.merge_nodes(ids, ids[0])

    assert graph.create_node_from_flowsint_type(known) == ids[0]


def test_what_cannot_be_merged(graph):
    a = graph.create_node_from_flowsint_type(Domain(domain="a.com"))
    b = graph.create_node_from_flowsint_type(Domain(domain="b.com"))
    person = graph.create_node_from_flowsint_type(Individual(full_name="Ann"))

    for ids, target in [([], a), ([a], a), ([a, a], a), ([a, b], "x")]:
        with pytest.raises(ValueError, match="at least one more"):
            graph.merge_nodes(ids, target)
    with pytest.raises(ValueError, match="different types"):
        graph.merge_nodes([a, person], a)
    with pytest.raises(ValueError, match="not in the sketch"):
        graph.merge_nodes([a, "missing"], a)
    assert len(graph.repository.get_nodes_by_ids([a, b, person], "s")) == 3
