"""Suggestions of the next enricher: what is chosen and what the model is told."""

import asyncio
import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from flowsint_core.core.enums import EventLevel
from flowsint_core.core.graph.types import (
    GraphData,
    GraphEdge,
    GraphNode,
)
from flowsint_core.core.models import (
    Investigation,
    InvestigationUserRole,
    Key,
    Profile,
    Scan,
    Sketch,
)
from flowsint_core.core.repositories import KeyRepository, ScanRepository
from flowsint_core.core.services import NotFoundError
from flowsint_core.core.services import next_step_service as module
from flowsint_core.core.services.next_step_service import NextStepService
from flowsint_core.core.types import Role

NODE = "4:abc:1"


def enricher(name, *required_keys):
    return {
        "name": name,
        "description": f"What\n   {name} does",
        "outputs": {"type": "Ip"},
        "params_schema": [
            {"name": key, "type": "vaultSecret", "required": True}
            for key in required_keys
        ],
    }


def node(id_, type_, **properties):
    return GraphNode(
        id=id_,
        nodeLabel="Secret Label",
        nodeType=type_,
        nodeMetadata={},
        nodeProperties=properties,
    )


class Graph:
    def __init__(self):
        self.node = node(
            NODE, "domain", domain="secret.example", whois=None, nodeLabel="x"
        )
        self.node.nodeProperties["Secret Person: 1990"] = "x"
        self.edges = []
        self.others = []

    def add(self, label, outgoing=True):
        other = node(f"n{len(self.others)}", "ip", address="192.0.2.7")
        self.others.append(other)
        ends = (NODE, other.id) if outgoing else (other.id, NODE)
        self.edges.append(
            GraphEdge(
                id=str(len(self.edges)), source=ends[0], target=ends[1], label=label
            )
        )

    def get_nodes_by_ids(self, ids):
        return [self.node] if ids == [NODE] else []

    def get_neighbors(self, node_id):
        return GraphData(nodes=[self.node, *self.others], edges=self.edges)


class Llm:
    def __init__(self, answer):
        self.answer, self.messages = answer, []

    async def complete(self, messages):
        self.messages = messages
        if isinstance(self.answer, Exception):
            raise self.answer
        if self.answer == "hang":
            await asyncio.sleep(0.5)
            return choose("a")
        return self.answer

    @property
    def request(self):
        return json.loads(self.messages[1].content)


def choose(*names, reason="Потому что"):
    return json.dumps({"steps": [{"name": n, "reason": reason} for n in names]})


@pytest.fixture
def case(db_session):
    """A user with a sketch, scans can be added to its history."""
    user = Profile(id=uuid.uuid4(), email="owner@example.com", hashed_password="x")
    investigation = Investigation(id=uuid.uuid4(), name="Case", owner_id=user.id)
    db_session.add_all([user, investigation])
    db_session.flush()
    role = InvestigationUserRole(
        user_id=user.id, investigation_id=investigation.id, roles=[Role.OWNER]
    )

    def sketch():
        new = Sketch(
            id=uuid.uuid4(),
            title="s",
            owner_id=user.id,
            investigation_id=investigation.id,
        )
        db_session.add(new)
        db_session.commit()
        return new.id

    db_session.add(role)
    start = datetime.now(timezone.utc) - timedelta(minutes=30)
    count = iter(range(1000))
    first = sketch()

    def scan(
        name, found=1, status=EventLevel.COMPLETED, nodes=(), sketch_id=first, **kw
    ):
        kw.setdefault("started_at", start + timedelta(seconds=next(count)))
        db_session.add(
            Scan(
                id=uuid.uuid4(),
                name=name,
                status=status,
                sketch_id=sketch_id,
                node_ids=list(nodes),
                results_count=found,
                **kw,
            )
        )
        db_session.commit()

    def key(name):
        db_session.add(
            Key(
                id=uuid.uuid4(),
                name=name,
                owner_id=user.id,
                ciphertext=b"1",
                iv=b"1",
                salt=b"1",
                key_version="V1",
            )
        )
        db_session.commit()

    graph = Graph()

    def suggest(llm, *enrichers, node_id=NODE):
        def get_llm(user_id):
            assert user_id == user.id
            if llm is None:
                raise ValueError("API key not configured")
            return llm

        service = NextStepService(
            db=db_session,
            scan_repo=ScanRepository(db_session),
            key_repo=KeyRepository(db_session),
            get_llm=get_llm,
        )
        types = []

        def get_enrichers(type_):
            types.append(type_)
            return list(enrichers)

        answer = asyncio.run(
            service.suggest(first, node_id, user.id, graph, get_enrichers)
        )
        assert types == ["domain"]
        return answer

    return SimpleNamespace(
        scan=scan, key=key, sketch=sketch, suggest=suggest, graph=graph, user=user
    )


def names(answer):
    return [step["name"] for step in answer["steps"]]


def test_the_model_chooses_and_explains(case):
    llm = Llm("Вот ответ:\n```json\n" + choose("b", "a") + "\n```")
    answer = case.suggest(llm, enricher("a"), enricher("b"), enricher("c"))
    assert (answer["source"], answer["ai_error"]) == ("ai", None)
    assert names(answer) == ["b", "a"]
    assert answer["steps"][0]["reason"] == "Потому что"


def test_the_model_cannot_invent_repeat_or_flood(case):
    llm = Llm(choose("rm_rf", "a", "a", "b", "c", "d", reason="x" * 1000))
    answer = case.suggest(llm, *map(enricher, "abcd"))
    assert names(answer) == ["a", "b", "c"]
    assert len(answer["steps"][0]["reason"]) == 300


def test_no_values_leave_for_the_model(case):
    case.graph.add("RESOLVES_TO")
    case.graph.add("RESOLVES_TO")
    case.graph.add("Secret Person paid", outgoing=False)
    llm = Llm(choose("a"))
    case.suggest(llm, enricher("a", "SOME_KEY"))
    assert llm.request["node"] == {
        "type": "domain",
        "filled_fields": ["domain"],
        "relationships": [
            {"label": "RELATED_TO", "from": "ip", "count": 1},
            {"label": "RESOLVES_TO", "to": "ip", "count": 2},
        ],
    }
    sent = " ".join(message.content for message in llm.messages)
    for value in ("Secret", "secret.example", "192.0.2.7", NODE, "1990"):
        assert value not in sent


def test_the_model_learns_the_kind_of_an_identifier(case):
    llm = Llm(choose("a"))
    case.graph.node = node(NODE, "domain", scheme="inn", value="0000000000")
    case.suggest(llm, enricher("a"))
    assert "scheme" not in llm.request["node"]  # Only an identifier has it

    described = module.describe_node(
        node(NODE, "identifier", scheme="inn", value="0000000000"),
        GraphData(nodes=[], edges=[]),
    )
    assert described["scheme"] == "inn"
    assert "0000000000" not in json.dumps(described)


def test_history_reaches_the_model(case):
    other = case.sketch()
    case.scan("whois", 1, sketch_id=other)
    case.scan("dns", 4, sketch_id=other)
    case.scan("dns", 0, sketch_id=other, status=EventLevel.FAILED)
    case.scan("whois", 2)
    llm = Llm(choose("dns"))
    answer = case.suggest(llm, enricher("dns"), enricher("other"))
    [dns, unknown] = llm.request["enrichers"]
    assert dns == {
        "name": "dns",
        "description": "What dns does",
        "output": "Ip",
        "runs": 2,
        "found": 1,
        "often_next": 1,
    }
    assert unknown["runs"] == 0
    assert llm.request["launched_in_this_graph"] == [
        {"name": "whois", "status": "COMPLETED", "found": 2}
    ]
    assert (answer["steps"][0]["runs"], answer["steps"][0]["found"]) == (2, 1)


def test_what_is_done_on_the_node_is_not_suggested(case):
    case.scan("done", nodes=[NODE])
    case.scan("queued", nodes=[NODE], found=None, status=EventLevel.PENDING)
    case.scan("running", nodes=[NODE], found=None, status=EventLevel.RUNNING)
    case.scan("other_node", nodes=["4:abc:2"])
    case.scan("retried", nodes=[NODE], status=EventLevel.FAILED)
    case.scan("retried", nodes=[NODE])
    case.scan("failed", 0, nodes=[NODE], status=EventLevel.FAILED)
    case.scan("partial", nodes=[NODE], status=EventLevel.WARNING)
    case.scan("stopped", nodes=[NODE], found=None, status=EventLevel.CANCELLED)
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    for name, status in (
        ("killed", EventLevel.RUNNING),
        ("never_started", EventLevel.PENDING),
    ):
        case.scan(name, nodes=[NODE], found=None, status=status, started_at=yesterday)
    all_ = (
        "done queued running other_node retried failed partial stopped killed "
        "never_started"
    ).split()
    llm = Llm(choose("failed"))
    answer = case.suggest(llm, *map(enricher, all_))
    offered = {e["name"]: e.get("failed_here", False) for e in llm.request["enrichers"]}
    assert offered == {
        "other_node": False,
        "failed": True,
        "partial": True,
        "stopped": False,
        "killed": True,
        "never_started": False,
    }
    assert answer["steps"][0]["failed_here"] is True


def test_nothing_is_left_to_launch(case):
    case.scan("a", nodes=[NODE])
    llm = Llm(choose("a"))
    answer = case.suggest(llm, enricher("a"))
    assert answer == {"source": "rules", "ai_error": None, "steps": []}
    assert llm.messages == []  # Nothing to pay for


def test_rules_order_by_keys_history_and_failures(case):
    case.key("OWNED_KEY")
    case.scan("empty", 0)
    case.scan("empty", 0)
    case.scan("useful", 3)
    case.scan("useful", 3)
    case.scan("broken", 0, status=EventLevel.FAILED, nodes=[NODE])
    answer = case.suggest(
        None,
        enricher("a_no_key", "ABSENT_KEY"),
        enricher("broken"),
        enricher("empty"),
        enricher("new", "OWNED_KEY"),
        enricher("useful"),
    )
    assert (answer["source"], answer["ai_error"]) == ("rules", "not_configured")
    assert names(answer) == ["useful", "new", "empty"]
    assert answer["steps"][0]["reason"] is None

    [step] = case.suggest(None, enricher("a_no_key", "ABSENT_KEY"))["steps"]
    assert step["missing_keys"] == ["ABSENT_KEY"]


def test_what_usually_follows_comes_first(case):
    other = case.sketch()
    for name in ("dns", "zzz", "dns", "zzz"):
        case.scan(name, 0, sketch_id=other)
    case.scan("dns")
    assert names(case.suggest(None, enricher("aaa"), enricher("zzz"))) == ["zzz", "aaa"]


@pytest.mark.parametrize(
    "answer",
    [
        RuntimeError("401 for key sk-secret"),
        "I cannot help",
        "",
        None,
        "[]",
        '{"steps": "a"}',
        '{"steps": [1, {"name": ["a"]}, {"name": "unknown"}]}',
        "hang",
    ],
)
def test_rules_replace_a_model_that_fails(case, answer, monkeypatch, caplog):
    monkeypatch.setattr(module, "LLM_TIMEOUT", 0.05)
    result = case.suggest(Llm(answer), enricher("a"))
    assert (result["source"], result["ai_error"]) == ("rules", "failed")
    assert names(result) == ["a"]
    assert "sk-secret" not in caplog.text


def test_templates_are_suggested_too(case):
    template = SimpleNamespace(
        name="my-template", description=None, params_schema=[], content={}
    )
    assert names(case.suggest(None, template)) == ["my-template"]


def test_history_of_strangers_is_not_used(case, db_session):
    stranger = Profile(id=uuid.uuid4(), email="s@example.com", hashed_password="x")
    own = Investigation(id=uuid.uuid4(), name="Other", owner_id=stranger.id)
    db_session.add_all([stranger, own])
    db_session.flush()
    db_session.add(
        InvestigationUserRole(
            user_id=stranger.id, investigation_id=own.id, roles=[Role.OWNER]
        )
    )
    db_session.commit()
    case.scan("a")
    assert ScanRepository(db_session).get_history(stranger.id) == []
    assert len(ScanRepository(db_session).get_history(case.user.id)) == 1


def test_an_unknown_node(case):
    with pytest.raises(NotFoundError):
        case.suggest(None, node_id="4:abc:9")
