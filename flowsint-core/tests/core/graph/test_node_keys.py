"""Nodes are merged by key, not by label."""

import pytest

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.graph.serializer import GraphSerializer
from flowsint_core.core.graph.service import GraphService
from flowsint_core.core.graph.types import GraphNode, NodeMetadata
from flowsint_types import Domain, Individual, Message, Organization, Website

from .in_memory_graph_repository import InMemoryGraphRepository


@pytest.fixture
def repo():
    return InMemoryGraphRepository()


@pytest.fixture
def graph(repo):
    return GraphService("sketch", repo)


def add_old(repo, entity, label=None, **props):
    """A node as the versions without keys wrote it."""
    data = GraphSerializer.flowsint_type_to_neo4j_dict(entity)
    data.update(nodeKey=None, nodeLabel=label or entity.nodeLabel, **props)
    id = f"old:{len(repo._nodes)}"
    repo._nodes[id] = {**data, "sketch_id": "sketch", "deleted_at": None}
    return id


def person(name="Ann Lee"):
    return GraphNode(
        id="",
        nodeLabel=name,
        nodeType="individual",
        nodeProperties={"full_name": name},
        nodeMetadata=NodeMetadata(),
    )


def test_messages_with_the_same_text_stay_apart(graph):
    first = graph.create_node_from_flowsint_type(Message(message_id="1", content="+1"))
    second = graph.create_node_from_flowsint_type(Message(message_id="2", content="+1"))
    assert first != second


def test_new_label_updates_the_same_node(graph, repo):
    first = graph.create_node_from_flowsint_type(Organization(name="Old", siren="1"))
    second = graph.create_node_from_flowsint_type(Organization(name="New", siren="1"))
    assert first == second
    assert repo._nodes[first]["nodeLabel"] == "New"


def test_people_added_by_hand_stay_apart(graph):
    assert graph.create_node(person()) != graph.create_node(person())


def test_old_nodes_get_keys_and_lose_nothing(graph, repo):
    typed = add_old(repo, Website(url="https://example.com"), "https://example.com")
    found = add_old(repo, Website(url="https://example.com"))
    ann = add_old(repo, Individual(full_name="Ann Lee"))
    before = {id: dict(node) for id, node in repo._nodes.items()}

    graph.create_node_from_flowsint_type(Domain(domain="example.com"))

    assert repo._nodes[typed].pop("nodeKey") == "https://example.com/"
    assert repo._nodes[found].pop("nodeKey") == f"https://example.com/#{found}"
    assert repo._nodes[ann].pop("nodeKey") is None
    for id, node in before.items():
        del node["nodeKey"]
        assert repo._nodes[id] == node


def test_unverified_himera_node_does_not_get_the_key_of_a_verified_one(graph, repo):
    id = add_old(
        repo,
        Domain(domain="example.com"),
        "example.com (не подтверждено)",
        **{"nodeProperties.himera_verification": "unverified"},
    )
    assert graph.create_node_from_flowsint_type(Domain(domain="example.com")) != id


def test_enricher_input_has_the_key_of_its_node(graph, repo):
    ann = add_old(repo, Individual(full_name="Ann Lee"))
    [entity] = graph.get_nodes_by_ids_for_task([ann])
    assert entity.nodeKey and entity.nodeKey == repo._nodes[ann]["nodeKey"]
    # It travels to the worker as a dict
    assert Individual(**entity.model_dump(mode="json")).nodeKey == entity.nodeKey


def test_key_is_not_stored_among_the_properties(graph, repo):
    id = graph.create_node_from_flowsint_type(Individual(full_name="A", nodeKey="k"))
    assert repo._nodes[id]["nodeKey"] == "k"
    assert "nodeProperties.nodeKey" not in repo._nodes[id]


def test_key_follows_an_edited_value(graph, repo):
    id = graph.create_node_from_flowsint_type(Domain(domain="a.com"))
    graph.update_node(
        id, {"nodeKey": "x", "nodeProperties": {"domain": "b.com", "nodeKey": "x"}}
    )
    assert repo._nodes[id]["nodeKey"] == "b.com"
    assert "nodeProperties.nodeKey" not in repo._nodes[id]


def test_edit_does_not_replace_a_key_given_from_outside(graph, repo):
    id = graph.create_node_from_flowsint_type(Domain(domain="a.com", nodeKey="k"))
    graph.update_node(id, {"nodeProperties": {"domain": "b.com"}})
    assert repo._nodes[id]["nodeKey"] == "k"


class Finder(Enricher):
    """Finds a person of the same name for every organization."""

    InputType = Organization
    OutputType = Individual
    found_name = "Ann Lee"

    @classmethod
    def name(cls):
        return "finder"

    @classmethod
    def category(cls):
        return "test"

    @classmethod
    def key(cls):
        return "name"

    async def scan(self, data):
        return [Individual(full_name=self.found_name) for _ in data]

    def postprocess(self, results, original_input):
        for found in results:
            # Built anew, as many enrichers do
            organization = Organization(name=original_input[0].name)
            self.create_node(organization)
            self.create_node(found)
            self.create_relationship(
                organization, Individual(full_name=found.full_name), "HAS_LEADER"
            )
        return results


def nodes(repo, kind):
    return {id: n for id, n in repo._nodes.items() if n["nodeType"] == kind}


async def run(graph, *inputs):
    enricher = Finder(sketch_id="sketch", graph_service=graph)
    await enricher.process_inputs(list(inputs))


@pytest.mark.asyncio
async def test_namesakes_of_two_organizations_stay_apart(graph, repo):
    first, second = Organization(name="A"), Organization(name="B")

    await run(graph, first, second)
    await run(graph, first, second)

    assert len(nodes(repo, "individual")) == 2
    assert len({edge["target"] for edge in repo._edges.values()}) == 2


@pytest.mark.asyncio
async def test_input_built_anew_is_the_node_of_the_input_and_keeps_its_label(
    graph, repo
):
    id = graph.create_node_from_flowsint_type(Organization(name="A", nodeKey="k"))
    repo._nodes[id]["nodeLabel"] = "label of the user"

    await run(graph, *graph.get_nodes_by_ids_for_task([id]))

    assert list(nodes(repo, "organization")) == [id]
    assert repo._nodes[id]["nodeLabel"] == "label of the user"
    assert [edge["source"] for edge in repo._edges.values()] == [id]
