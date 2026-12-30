"""The status and the error saved in the scan, from a launch to the database."""

import uuid
from typing import Any, List
from unittest.mock import MagicMock

import pytest

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.enums import EventLevel
from flowsint_core.core.logger import Logger, LoggerSingleton
from flowsint_core.core.models import Scan
from flowsint_core.core.template_enricher import TemplateEnricher
from flowsint_core.tasks import enricher as enricher_task
from flowsint_core.tasks import running
from flowsint_types.domain import Domain

SECRET = "very-secret-key"
API = "https://api.example.com"


class Lookup(Enricher):
    """What it does depends on the domain."""

    InputType = Domain
    OutputType = Domain

    @classmethod
    def name(cls) -> str:
        return "lookup"

    @classmethod
    def category(cls) -> str:
        return "Test"

    @classmethod
    def key(cls) -> str:
        return "domain"

    async def scan(self, data: List[Any]) -> List[Any]:
        [domain] = data
        if domain.domain == "raises.com":
            self.create_node(domain)
            raise RuntimeError(f"429 for {API}?key={self.get_secret('KEY')}")
        if domain.domain == "logs.com":
            Logger.error(self.sketch_id, {"message": "403 for logs.com"})
        if domain.domain == "warns.com":
            Logger.warn(self.sketch_id, {"message": "nothing serious"})
        return [domain] if domain.domain == "found.com" else []

    def postprocess(self, results: List[Any], input_data: Any = None) -> List[Any]:
        return results


@pytest.fixture
def graph():
    return MagicMock()


@pytest.fixture
def vault():
    vault = MagicMock()
    vault.get_secret.return_value = SECRET
    return vault


@pytest.fixture(autouse=True)
def environment(monkeypatch, db_session, vault):
    monkeypatch.setattr(LoggerSingleton, "_log", lambda *args: None)
    monkeypatch.setattr(
        "flowsint_core.tasks.event.emit_status_event_task.apply", lambda **kwargs: None
    )
    monkeypatch.setattr(running, "SessionLocal", lambda: db_session)
    monkeypatch.setattr(running, "ScanVault", lambda *args: vault)


@pytest.fixture
def launch(monkeypatch, db_session, graph):
    """Run the task for the domains and return the saved scan."""
    registry = MagicMock()
    monkeypatch.setattr(enricher_task, "get_registry", lambda: registry)
    monkeypatch.setattr(
        registry,
        "get_enricher",
        lambda name, **kwargs: Lookup(
            graph_service=graph,
            params_schema=[{"name": "KEY", "type": "vaultSecret", "required": True}],
            **kwargs,
        ),
    )

    def run(*domains):
        enricher_task.run_enricher.apply(
            args=["lookup", list(domains), None, str(uuid.uuid4())], throw=True
        )
        return db_session.query(Scan).one()

    return run


@pytest.mark.parametrize(
    "domains, status, error",
    [
        (["found.com"], EventLevel.COMPLETED, None),
        (["empty.com"], EventLevel.COMPLETED, None),
        (["warns.com"], EventLevel.COMPLETED, None),
        (["raises.com"], EventLevel.FAILED, "429"),
        (["logs.com"], EventLevel.FAILED, "403 for logs.com"),
        (["empty.com", "logs.com"], EventLevel.FAILED, "403 for logs.com"),
        (["found.com", "logs.com"], EventLevel.WARNING, "403 for logs.com"),
        (["raises.com", "found.com"], EventLevel.WARNING, "429"),
    ],
)
def test_outcome_of_an_enricher(launch, domains, status, error):
    scan = launch(*domains)

    assert scan.status == status
    assert (scan.error is None) if error is None else (error in scan.error)
    assert scan.name == "lookup"
    assert scan.completed_at >= scan.started_at
    assert scan.results_count == domains.count("found.com")
    # What is found is in the graph, a copy of it is not kept
    assert scan.details is None


def test_error_does_not_contain_the_secret(launch):
    scan = launch("raises.com")

    assert "?key=***" in scan.error
    assert SECRET not in scan.error


def test_repeated_error_is_saved_once(launch):
    assert launch("logs.com", "logs.com").error == "403 for logs.com"


def test_long_error_is_cut(launch, monkeypatch):
    monkeypatch.setattr(running, "MAX_ERROR_LENGTH", 7)

    assert launch("logs.com").error == "403 for"


def test_data_found_before_a_failure_is_written_to_the_graph(launch, graph):
    launch("raises.com")

    calls = [call[0] for call in graph.method_calls]
    assert calls[-1] == "flush"
    assert "create_node_from_flowsint_type" in calls


def test_graph_that_cannot_be_written_is_a_failure(launch, graph):
    graph.flush.side_effect = RuntimeError("Neo4j is down")

    scan = launch("found.com")

    assert scan.status == EventLevel.FAILED
    assert "Neo4j is down" in scan.error


@pytest.mark.asyncio
async def test_errors_belong_to_one_run(graph):
    enricher = Lookup(graph_service=graph)
    await enricher.execute(["logs.com"])
    first = enricher.errors

    await enricher.execute(["found.com"])
    Logger.error("s", {"message": "after the run"})

    assert first == ["403 for logs.com"]
    assert enricher.errors == []


@pytest.mark.parametrize(
    "codes, status",
    [
        ([200], EventLevel.COMPLETED),
        ([404], EventLevel.COMPLETED),
        ([403], EventLevel.FAILED),
        ([200, 403], EventLevel.WARNING),
    ],
)
def test_outcome_of_a_template(
    monkeypatch, db_session, graph, httpx_mock, codes, status
):
    template = {
        "name": "example",
        "category": "Ip",
        "version": 1.0,
        "input": {"type": "Ip", "key": "address"},
        "request": {"method": "GET", "url": API + "/{{address}}"},
        "response": {"expect": "json", "map": {"address": "ip"}},
        "output": {"type": "Ip"},
    }
    service = MagicMock()
    service.return_value.find_by_name.return_value.content = template
    monkeypatch.setattr(enricher_task, "create_enricher_template_service", service)
    monkeypatch.setattr(
        "flowsint_core.core.template_enricher.validate_url_safe", lambda url: None
    )
    monkeypatch.setattr(
        enricher_task,
        "TemplateEnricher",
        lambda **kwargs: with_graph(TemplateEnricher(**kwargs), graph),
    )
    inputs = [f"8.8.8.{number}" for number in range(len(codes))]
    for address, code in zip(inputs, codes):
        httpx_mock.add_response(
            url=f"{API}/{address}", status_code=code, json={"ip": "1.1.1.1"}
        )

    enricher_task.run_template_enricher.apply(
        args=["example", inputs, None, str(uuid.uuid4())], throw=True
    )

    scan = db_session.query(Scan).one()
    assert scan.status == status
    assert bool(scan.error) == (403 in codes)
    assert scan.name == "example"
    assert scan.completed_at


def with_graph(enricher, graph):
    enricher._graph_service = graph
    return enricher


@pytest.mark.parametrize("domain, count", [("found.com", 1), ("empty.com", 0)])
def test_the_scan_remembers_its_nodes_and_how_much_it_found(
    launch, db_session, domain, count
):
    enricher_task.run_enricher.apply(
        args=["lookup", [domain], None, str(uuid.uuid4())],
        kwargs={"node_ids": ["4:abc:1"]},
        throw=True,
    )
    scan = db_session.query(Scan).one()
    assert (scan.node_ids, scan.results_count) == (["4:abc:1"], count)


INVALID = {"domain": "not a domain"}


def test_input_of_another_type_is_not_looked_up(launch, graph, monkeypatch):
    monkeypatch.setattr(Lookup, "scan", lambda *_: pytest.fail("was launched"))

    scan = launch(INVALID)

    assert scan.status == EventLevel.FAILED
    assert scan.results_count == 0
    assert "1 of 1 inputs do not fit the type Domain" in scan.error
    assert INVALID["domain"] not in scan.error


def test_skipped_input_is_reported(launch, monkeypatch):
    log = []
    monkeypatch.setattr(
        LoggerSingleton,
        "_log",
        lambda self, sketch, level, content: log.append((level, content["message"])),
    )

    scan = launch("found.com", INVALID)

    assert (scan.status, scan.results_count) == (EventLevel.COMPLETED, 1)
    assert (
        EventLevel.WARNING,
        "1 of 2 inputs do not fit the type Domain, skipped.",
    ) in log


def test_scan_holds_no_connection_while_it_works(launch, db_session, monkeypatch):
    held = []
    scan_step = Lookup.scan

    async def scan(self, data):
        held.append(db_session.in_transaction())
        return await scan_step(self, data)

    monkeypatch.setattr(Lookup, "scan", scan)

    launch("found.com")

    assert held == [False]
