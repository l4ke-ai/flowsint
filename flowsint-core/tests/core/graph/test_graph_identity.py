from unittest.mock import MagicMock

from flowsint_core.core.graph import GraphSerializer
from flowsint_core.core.graph.identity import entity_node_key, plan_legacy_keys
from flowsint_core.core.graph.repository import Neo4jGraphRepository
from flowsint_types import Domain, File, Individual, Message, SocialAccount


def test_namesakes_are_distinct_and_keys_survive_renaming():
    a = Individual(full_name="Test Person")
    b = Individual(full_name="Test Person")
    key = entity_node_key(a, "individual")
    assert key != entity_node_key(b, "individual")
    a.nodeLabel = "Renamed display label"
    assert entity_node_key(a, "individual") == key


def test_same_filename_does_not_mean_same_file():
    a, b = File(filename="scan.pdf"), File(filename="scan.pdf")
    assert entity_node_key(a, "file") != entity_node_key(b, "file")


def test_messages_have_source_and_chat_scoped_identity():
    a = Message(message_id="1", content="+1", platform="telegram", chat_id="10")
    b = Message(message_id="2", content="+1", platform="telegram", chat_id="10")
    c = Message(message_id="1", content="+1", platform="telegram", chat_id="20")
    assert len({entity_node_key(x, "message") for x in (a, b, c)}) == 3
    repeated = Message(
        message_id="1", content="edited", platform="telegram", chat_id="10"
    )
    assert entity_node_key(a, "message") == entity_node_key(repeated, "message")


def test_account_external_id_survives_profile_rename():
    a = SocialAccount(id="42", platform="VK", profile_url="https://vk.com/old")
    b = SocialAccount(id="42", platform="VK", profile_url="https://vk.com/new")
    assert entity_node_key(a, "socialaccount") == entity_node_key(b, "socialaccount")


def test_repository_merges_by_key_not_display_label():
    repo = Neo4jGraphRepository(MagicMock())
    a = GraphSerializer.flowsint_type_to_neo4j_dict(Individual(full_name="Test Person"))
    b = GraphSerializer.flowsint_type_to_neo4j_dict(Individual(full_name="Test Person"))
    query, params = repo._build_node_query(a, "sketch")
    assert "nodeKey: $node_key" in query
    assert params["node_key"] != repo._build_node_query(b, "sketch")[1]["node_key"]


def test_relationship_endpoints_use_stable_keys():
    a, b = Domain(domain="a.example"), Domain(domain="b.example")
    node = GraphSerializer.flowsint_type_to_neo4j_dict(a)
    edge = GraphSerializer.graph_edge_to_neo4j_dict(a, b, "LINK")
    assert edge["from_key"] == node["nodeKey"]
    a.nodeLabel = "different label"
    assert (
        GraphSerializer.graph_edge_to_neo4j_dict(a, b, "LINK")["from_key"]
        == edge["from_key"]
    )


def test_key_roundtrip_for_an_entity_without_external_id():
    a = Individual(full_name="Test Person")
    data = GraphSerializer.flowsint_type_to_neo4j_dict(a)
    restored = GraphSerializer.neo4j_dict_to_graph_node({"id": "42", "data": data})
    assert restored.nodeKey == data["nodeKey"]
    assert entity_node_key(restored.nodeProperties, "individual") == data["nodeKey"]


def test_legacy_migration_does_not_merge_ambiguous_natural_keys():
    rows = [
        {
            "id": str(i),
            "data": {
                "nodeType": "domain",
                "sketch_id": "s",
                "nodeProperties.domain": "same.example",
            },
        }
        for i in (1, 2)
    ]
    updates = plan_legacy_keys(rows)
    assert updates == [{"id": "1", "key": "legacy:1"}, {"id": "2", "key": "legacy:2"}]
    for row, change in zip(rows, updates):
        row["data"]["nodeKey"] = change["key"]
    assert plan_legacy_keys(rows) == []


def test_raw_properties_retain_an_explicit_key():
    props = {"nodeKey": "source:42", "full_name": "Test Person"}
    assert entity_node_key(props, "individual") == "source:42"


def test_telegram_without_chat_cannot_prove_a_message_match():
    a = Message(message_id="1", content="+1", platform="telegram")
    b = Message(message_id="1", content="+1", platform="telegram")
    assert entity_node_key(a, "message") != entity_node_key(b, "message")


def test_unique_natural_key_backfills_and_is_reused():
    row = {
        "id": "42",
        "data": {
            "nodeType": "domain",
            "sketch_id": "s",
            "nodeProperties.domain": "a.example",
        },
    }
    update = plan_legacy_keys([row])[0]
    assert update["key"] == entity_node_key(Domain(domain="a.example"), "domain")
