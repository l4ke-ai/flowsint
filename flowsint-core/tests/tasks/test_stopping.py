"""Stopping of a running scan by the user."""

import asyncio
import threading
import uuid
from typing import Any, List
from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import OperationalError

from flowsint_core.core import orchestrator
from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.enums import EventLevel
from flowsint_core.core.logger import LoggerSingleton
from flowsint_core.core.models import Scan
from flowsint_core.core.repositories import ScanRepository
from flowsint_core.tasks import enricher as enricher_task
from flowsint_core.tasks import flow as flow_task
from flowsint_core.tasks import stopping
from flowsint_types.domain import Domain


class Waits(Enricher):
    """Finds the domain, then waits for a server. The user stops it meanwhile."""

    InputType = Domain
    OutputType = Domain
    started: List[str] = []
    on_start: Any = None

    @classmethod
    def name(cls) -> str:
        return "waits"

    @classmethod
    def category(cls) -> str:
        return "Test"

    @classmethod
    def key(cls) -> str:
        return "domain"

    async def scan(self, data: List[Any]) -> List[Any]:
        [domain] = data
        self.started.append(domain.domain)
        self.create_node(domain)
        self.on_start()
        if domain.domain != "blocks.com":
            await asyncio.sleep(30)
        return data


@pytest.fixture
def graph():
    return MagicMock()


@pytest.fixture
def log():
    return []


@pytest.fixture(autouse=True)
def environment(monkeypatch, db_session, graph, log):
    monkeypatch.setattr(
        LoggerSingleton,
        "_log",
        lambda self, sketch, level, content: log.append(content["message"]),
    )
    monkeypatch.setattr(
        "flowsint_core.tasks.event.emit_status_event_task.apply", lambda **kwargs: None
    )
    monkeypatch.setattr(stopping, "CHECK_INTERVAL", 0.01)
    db_session.connection().exec_driver_sql("PRAGMA foreign_keys=OFF")
    for task in (enricher_task, flow_task):
        monkeypatch.setattr(task, "SessionLocal", lambda: db_session)
    registry = orchestrator.ENRICHER_REGISTRY
    monkeypatch.setattr(registry, "enricher_exists", lambda name: True)
    monkeypatch.setattr(
        registry,
        "get_enricher",
        lambda name, sketch_id, scan_id, **kwargs: Waits(
            sketch_id=sketch_id, scan_id=scan_id, graph_service=graph, **kwargs
        ),
    )
    monkeypatch.setattr(Waits, "started", [])
    monkeypatch.setattr(Waits, "on_start", lambda self: stop(db_session))


def stop(session) -> None:
    ScanRepository(session).stop(session.query(Scan.id).scalar())
    session.commit()


def launch(*domains, scan_id=None, saved=False):
    enricher_task.run_enricher.apply(
        args=["waits", [{"domain": d} for d in domains], str(uuid.uuid4())],
        kwargs={"scan_saved": saved},
        task_id=scan_id and str(scan_id),
        throw=True,
    )


def queue(session) -> uuid.UUID:
    """What the API does before a worker takes the task."""
    scan = Scan(id=uuid.uuid4(), name="waits", status=EventLevel.PENDING)
    session.add(scan)
    session.commit()
    return scan.id


def test_stopped_scan(db_session, graph, log):
    launch("first.com", "second.com")

    scan = db_session.query(Scan).one()
    assert (scan.status, scan.error) == (EventLevel.CANCELLED, None)
    assert scan.completed_at
    assert Waits.started == ["first.com"]
    # What was found before that is written
    assert graph.method_calls[-1][0] == "flush"
    assert log[-1] == "Enricher waits was stopped."


def test_scan_stopped_in_the_queue_is_not_started(db_session, graph, log):
    scan_id = queue(db_session)
    stop(db_session)

    launch("first.com", scan_id=scan_id, saved=True)

    assert db_session.query(Scan).one().status == EventLevel.CANCELLED
    assert (Waits.started, graph.method_calls) == ([], [])
    assert log == ["Enricher waits was stopped."]


def test_queued_scan_is_running_once_a_worker_takes_it(db_session, monkeypatch):
    seen = []

    def look(self):
        db_session.expire_all()
        seen.append(db_session.query(Scan).one().status)

    monkeypatch.setattr(Waits, "on_start", look)

    launch("blocks.com", scan_id=queue(db_session))

    assert seen == [EventLevel.RUNNING]
    assert db_session.query(Scan).one().status == EventLevel.COMPLETED


def test_scan_deleted_from_the_queue_is_not_started(db_session, graph):
    scan_id = queue(db_session)
    db_session.query(Scan).delete()
    db_session.commit()

    launch("first.com", scan_id=scan_id, saved=True)

    assert (Waits.started, graph.method_calls) == ([], [])
    assert db_session.query(Scan).count() == 0


@pytest.mark.parametrize("status", [EventLevel.RUNNING, EventLevel.FAILED])
def test_task_delivered_twice_runs_once(db_session, log, status):
    scan_id = queue(db_session)
    db_session.query(Scan).update({"status": status})
    db_session.commit()

    launch("first.com", scan_id=scan_id, saved=True)

    assert db_session.query(Scan).one().status == status
    assert (Waits.started, log) == ([], [])


def test_scan_that_takes_too_long_has_failed(db_session, graph, monkeypatch):
    monkeypatch.setattr(stopping, "SCAN_TIMEOUT", 0.05)
    monkeypatch.setattr(Waits, "on_start", lambda self: None)
    # Celery would write it to Redis
    monkeypatch.setattr(enricher_task.run_enricher, "update_state", lambda **_: None)

    with pytest.raises(stopping.ScanTimedOut):
        launch("first.com", "second.com")

    scan = db_session.query(Scan).one()
    assert scan.status == EventLevel.FAILED
    assert "did not finish in" in scan.error
    assert scan.completed_at
    assert Waits.started == ["first.com"]
    # What was found before that is written
    assert graph.method_calls[-1][0] == "flush"


def test_enricher_that_never_waits_stops_before_the_next_inputs(monkeypatch):
    monkeypatch.setattr(stopping, "CHECK_INTERVAL", 0)

    launch(*["blocks.com"] * 20)

    assert len(Waits.started) < 20


def test_flow_does_not_start_its_next_step(db_session, log):
    steps = [
        {
            "nodeId": f"waits-{depth}",
            "enricher_name": "waits",
            "type": "enricher",
            "inputs": {},
            "outputs": {},
            "status": "pending",
            "branchId": "b",
            "depth": depth,
        }
        for depth in range(2)
    ]
    flow_task.run_flow.apply(
        args=[
            [{"id": "b", "name": "b", "steps": steps}],
            [{"domain": "first.com"}],
            str(uuid.uuid4()),
            None,
            "My flow",
        ],
        throw=True,
    )

    assert db_session.query(Scan).one().status == EventLevel.CANCELLED
    assert Waits.started == ["first.com"]
    assert log[-1] == "Flow My flow was stopped."


def test_scan_stopped_just_before_its_end_stays_stopped(db_session, monkeypatch):
    monkeypatch.setattr(stopping, "CHECK_INTERVAL", 30)

    launch("blocks.com")

    assert db_session.query(Scan).one().status == EventLevel.CANCELLED


def test_scan_that_has_ended_keeps_its_outcome(db_session):
    db_session.add(Scan(id=uuid.uuid4(), name="old", status=EventLevel.FAILED))
    db_session.commit()

    stop(db_session)

    scan = db_session.query(Scan).one()
    assert (scan.status, scan.completed_at) == (EventLevel.FAILED, None)


@pytest.mark.asyncio
async def test_failed_check_does_not_break_the_scan():
    checked = threading.Event()
    session = MagicMock()

    def fail(*args):
        checked.set()
        raise OperationalError("select", {}, Exception("no connection"))

    session.query.side_effect = fail

    async def work():
        while not checked.is_set():
            await asyncio.sleep(0.01)
        return "found"

    result = await stopping.run_until_stopped(work(), lambda: session, uuid.uuid4())
    assert result == "found"
    session.close.assert_called()
