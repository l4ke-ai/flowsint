"""Scans left by a killed worker or by a lost queue."""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from flowsint_core.core.enums import EventLevel
from flowsint_core.core.models import Scan
from flowsint_core.tasks import recovery

NOW = datetime.now(timezone.utc)
AN_HOUR_AGO = NOW - timedelta(hours=1)


@pytest.fixture
def scan(monkeypatch, db_session):
    db_session.connection().exec_driver_sql("PRAGMA foreign_keys=OFF")
    session = MagicMock(wraps=db_session)
    session.__enter__.return_value = db_session
    monkeypatch.setattr(recovery, "SessionLocal", lambda: session)

    def add(status, started_at=AN_HOUR_AGO):
        scan = Scan(id=uuid.uuid4(), name="s", status=status, started_at=started_at)
        db_session.add(scan)
        db_session.commit()
        return scan

    return add


@pytest.fixture
def tasks(monkeypatch):
    """What Redis and the workers know."""
    queued, taken = set(), set()
    monkeypatch.setattr(recovery, "queued_task_ids", lambda: queued)
    monkeypatch.setattr(recovery, "task_ids_of_workers", lambda: taken)
    return queued, taken


@pytest.mark.parametrize(
    "status, error",
    [
        (EventLevel.RUNNING, recovery.INTERRUPTED),
        (EventLevel.PENDING, recovery.LOST),
    ],
)
def test_scan_that_nobody_knows_has_failed(db_session, scan, tasks, status, error):
    lost = scan(status)

    recovery.recover_scans()

    db_session.refresh(lost)
    assert (lost.status, lost.error) == (EventLevel.FAILED, error)
    assert lost.completed_at


@pytest.mark.parametrize("status", [EventLevel.RUNNING, EventLevel.PENDING])
@pytest.mark.parametrize("place", [0, 1])
def test_scan_that_is_queued_or_run_by_a_worker_goes_on(
    db_session, scan, tasks, status, place
):
    known = scan(status)
    tasks[place].add(str(known.id))

    recovery.recover_scans()

    db_session.refresh(known)
    assert (known.status, known.error) == (status, None)


def test_scan_whose_task_is_being_sent_is_not_lost(db_session, scan, tasks):
    new = scan(EventLevel.PENDING, started_at=NOW)

    recovery.recover_scans()

    db_session.refresh(new)
    assert new.status == EventLevel.PENDING


@pytest.mark.parametrize(
    "status", [EventLevel.COMPLETED, EventLevel.WARNING, EventLevel.CANCELLED]
)
def test_finished_scan_keeps_its_outcome(db_session, scan, tasks, status):
    finished = scan(status)

    recovery.recover_scans()

    db_session.refresh(finished)
    assert finished.status == status


def test_scan_that_ends_meanwhile_keeps_its_outcome(db_session, scan, monkeypatch):
    ending = scan(EventLevel.RUNNING)
    monkeypatch.setattr(recovery, "queued_task_ids", set)

    def end():
        db_session.query(Scan).update({"status": EventLevel.COMPLETED})
        return set()

    monkeypatch.setattr(recovery, "task_ids_of_workers", end)

    recovery.recover_scans()

    db_session.refresh(ending)
    assert ending.status == EventLevel.COMPLETED


@pytest.mark.parametrize("silent", ["reserved", "active"])
def test_without_an_answer_of_the_workers_nothing_is_known(monkeypatch, silent):
    inspect = MagicMock()
    inspect.reserved.return_value = inspect.active.return_value = {"w": []}
    getattr(inspect, silent).return_value = None
    monkeypatch.setattr(recovery.celery.control, "inspect", lambda **kwargs: inspect)

    with pytest.raises(recovery.NoAnswer):
        recovery.task_ids_of_workers()


def test_failed_attempt_is_repeated(monkeypatch):
    attempts = MagicMock(side_effect=[recovery.NoAnswer, None])
    monkeypatch.setattr(recovery, "recover_scans", attempts)
    monkeypatch.setattr(recovery, "RETRY_PAUSES", (0, 0, 0))

    recovery._recover_with_retries()

    assert attempts.call_count == 2
