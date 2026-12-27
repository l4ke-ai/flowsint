"""The branches of a flow drawn in the editor."""

import pytest

from flowsint_core.core import orchestrator
from flowsint_core.core.flow_branches import compute_flow_branches
from flowsint_core.core.types import FlowEdge, FlowNode


def node(node_id, kind="enricher", **data):
    return FlowNode(id=node_id, data={"type": kind, "outputs": {}, **data})


def branches(nodes, *edges):
    links = [FlowEdge(id=f"{a}>{b}", source=a, target=b) for a, b in edges]
    return compute_flow_branches("example.com", nodes, links)


def steps(branch):
    return [(step.nodeId, step.enricher_name) for step in branch.steps]


def test_fork_gives_two_branches_with_a_common_start():
    nodes = [
        node("Domain-1", "type"),
        node("a", name="domain_to_ip"),
        node("b", name="ip_to_infos"),
        node("c", name="ip_to_asn"),
    ]

    found = branches(nodes, ("Domain-1", "a"), ("a", "b"), ("a", "c"))

    start = [("Domain-1", None), ("a", "domain_to_ip")]
    assert [steps(branch) for branch in found] == [
        start + [("b", "ip_to_infos")],
        start + [("c", "ip_to_asn")],
    ]


def test_name_of_the_enricher_does_not_depend_on_the_id():
    renamed = node("my-node-7", name="domain_to_ip")
    # Saved by a version that did not write the name
    old = node("ip_to_infos-1700000000000")

    [branch] = branches(
        [node("Domain-1", "type"), renamed, old],
        ("Domain-1", renamed.id),
        (renamed.id, old.id),
    )

    assert [step.enricher_name for step in branch.steps] == [
        None,
        "domain_to_ip",
        "ip_to_infos",
    ]


def test_flow_without_a_start_is_an_error():
    [branch] = branches([node("a", name="domain_to_ip")])

    assert [step.type for step in branch.steps] == ["error"]


def test_enricher_is_loaded_by_the_name_of_the_step(monkeypatch):
    asked = []
    registry = orchestrator.ENRICHER_REGISTRY
    monkeypatch.setattr(registry, "enricher_exists", lambda name: True)
    monkeypatch.setattr(
        registry, "get_enricher", lambda name, *_, **__: asked.append(name)
    )
    nodes = [node("Domain-1", "type"), node("my-node-7", name="domain_to_ip")]
    found = branches(nodes, ("Domain-1", "my-node-7"))

    orchestrator.FlowOrchestrator("sketch", "scan", found)
    assert asked == ["domain_to_ip"]

    found[0].steps[1].enricher_name = None
    with pytest.raises(ValueError, match="'my-node-7' has no enricher"):
        orchestrator.FlowOrchestrator("sketch", "scan", found)
