"""The endpoint that suggests the next enricher."""

from unittest.mock import MagicMock

import pytest

from app.api.routes import enrichers as enrichers_route
from flowsint_core.core.graph.types import GraphData, GraphNode
from flowsint_core.core.types import Role
from tests.test_enrichers import _seed_user


@pytest.fixture
def ask(client, db_session, monkeypatch):
    # There is no key of the model in the vault: the rules answer
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    graph = MagicMock()
    node = GraphNode(
        id="4:abc:1",
        nodeLabel="example.com",
        nodeType="domain",
        nodeMetadata={},
        nodeProperties={"domain": "example.com"},
    )
    graph.get_nodes_by_ids.side_effect = lambda ids: [node] if ids == [node.id] else []
    graph.get_neighbors.return_value = GraphData(nodes=[node], edges=[])
    monkeypatch.setattr(enrichers_route, "create_graph_service", lambda **kw: graph)

    def send(node_id="4:abc:1", roles=(Role.OWNER,)):
        headers, sketch_id = _seed_user(db_session, roles)
        return client.post(
            "/api/enrichers/next-steps",
            json={"node_id": node_id, "sketch_id": sketch_id},
            headers=headers,
        )

    return send


def test_rules_suggest_enrichers_of_the_type(ask):
    response = ask()
    assert response.status_code == 200
    body = response.json()
    assert (body["source"], body["ai_error"]) == ("rules", "not_configured")
    known = {
        e["name"]
        for e in enrichers_route.ENRICHER_REGISTRY.list_by_input_type("Domain")
    }
    assert len(body["steps"]) == 3
    assert {step["name"] for step in body["steps"]} <= known
    assert all(step["missing_keys"] == [] for step in body["steps"])


def test_an_unknown_node_and_a_reader(ask):
    assert ask(node_id="4:abc:9").status_code == 404
    assert ask(roles=(Role.VIEWER,)).status_code == 403
