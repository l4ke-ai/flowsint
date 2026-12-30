"""How a flow goes on after a failure, and what is saved and shown at the end."""

import uuid
from typing import Any, List
from unittest.mock import MagicMock

import pytest

from flowsint_core.core import orchestrator
from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.enums import EventLevel
from flowsint_core.core.logger import Logger, LoggerSingleton
from flowsint_core.core.models import Scan
from flowsint_core.tasks import enricher as enricher_task
from flowsint_core.tasks import flow as flow_task
from flowsint_core.tasks import running
from flowsint_types.domain import Domain


class Step(Enricher):
    """What it does depends on its name; adds its name to the domain."""

    InputType = Domain
    OutputType = Domain

    def __init__(self, step_name: str, runs: List[str], **kwargs: Any) -> None:
        super().__init__(graph_service=MagicMock(), **kwargs)
        self.step_name = step_name
        self.runs = runs

    def name(self) -> str:  # type: ignore[override]
        return self.step_name

    @classmethod
    def category(cls) -> str:
        return "Test"

    @classmethod
    def key(cls) -> str:
        return "domain"

    async def scan(self, data: List[Any]) -> List[Any]:
        self.runs.append(self.step_name)
        if self.step_name in ("fails", "partial"):
            Logger.error(self.sketch_id, {"message": "403 refused"})
        if self.step_name in ("fails", "empty"):
            return []
        return [Domain(domain=f"{self.step_name}.{d.domain}") for d in data]

    def postprocess(self, results: List[Any], input_data: Any = None) -> List[Any]:
        return results


@pytest.fixture
def log(monkeypatch):
    records: List[tuple[str, str]] = []
    monkeypatch.setattr(
        LoggerSingleton,
        "_log",
        lambda self, sketch, level, content: records.append(
            (level.value, content["message"])
        ),
    )
    return records


@pytest.fixture
def refreshes(monkeypatch):
    """Events that make the interface reload the graph."""
    events: List[Any] = []
    monkeypatch.setattr(
        "flowsint_core.tasks.event.emit_status_event_task.apply",
        lambda args: events.append(args[2]),
    )
    return events


@pytest.fixture
def runs():
    return []


@pytest.fixture
def launch(monkeypatch, tmp_path, db_session, log, refreshes, runs):
    """Run a flow, each branch is a list of steps, and return the saved scan."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(running, "SessionLocal", lambda: db_session)
    # The scan refers to a sketch that is not in the database.
    db_session.connection().exec_driver_sql("PRAGMA foreign_keys=OFF")

    def get_enricher(name, sketch_id, scan_id, **kwargs):
        if name == "unknown":
            raise ValueError(f"Enricher '{name}' not found in registry")
        return Step(name, runs, sketch_id=sketch_id, scan_id=scan_id, **kwargs)

    registry = MagicMock(get_enricher=get_enricher)
    monkeypatch.setattr(orchestrator, "get_registry", lambda: registry)

    def run(*branches, throw=True):
        flow_task.run_flow.apply(
            args=[
                [branch(f"branch-{n}", steps) for n, steps in enumerate(branches)],
                [{"domain": "example.com"}],
                str(uuid.uuid4()),
                None,
                "My flow",
            ],
            throw=throw,
        )
        return db_session.query(Scan).one()

    return run


def branch(branch_id, names):
    steps = [
        {
            "nodeId": f"{name}-1",
            "enricher_name": name,
            "type": "enricher",
            "inputs": {},
            "outputs": {},
            "status": "pending",
            "branchId": branch_id,
            "depth": depth,
        }
        for depth, name in enumerate(names)
    ]
    return {"id": branch_id, "name": branch_id, "steps": steps}


@pytest.mark.parametrize(
    "branches, status, last_line",
    [
        ([["finds", "more"]], "COMPLETED", "Flow finished."),
        ([["empty"]], "COMPLETED", "Flow finished, nothing found."),
        ([["finds", "empty", "more"]], "COMPLETED", "Flow finished."),
        ([["fails", "more"]], "FAILED", "Flow failed."),
        ([["empty"], ["fails"]], "FAILED", "Flow failed."),
        (
            [["finds", "fails"]],
            "WARNING",
            "Flow finished with errors, the result is partial.",
        ),
        (
            [["fails"], ["finds"]],
            "WARNING",
            "Flow finished with errors, the result is partial.",
        ),
        (
            [["partial"]],
            "WARNING",
            "Flow finished with errors, the result is partial.",
        ),
    ],
)
def test_outcome_of_a_flow(launch, log, tmp_path, branches, status, last_line):
    scan = launch(*branches)

    assert scan.status == EventLevel(status)
    assert bool(scan.error) == (status != "COMPLETED")
    assert scan.name == "My flow"
    assert scan.completed_at >= scan.started_at
    assert log[-1] == (status, last_line)
    # The data of an investigation must not outlive its sketch in a file
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "branches, count",
    [
        ([["empty"]], 0),
        ([["fails"]], 0),
        ([["finds"]], 1),
        ([["finds", "empty", "more"]], 1),
        ([["finds", "more"], ["finds", "other"]], 3),
    ],
)
def test_found_entities_are_counted(launch, branches, count):
    assert launch(*branches).results_count == count


def test_failed_step_stops_only_its_own_branch(launch, runs, monkeypatch):
    results = []
    save = running.save_outcome
    monkeypatch.setattr(
        running,
        "save_outcome",
        lambda session, scan, found, run: (
            results.append(found) or save(session, scan, found, run)
        ),
    )

    scan = launch(["finds", "fails", "after"], ["other", "more"])

    assert runs == ["finds", "fails", "other", "more"]
    assert scan.error == "fails: 403 refused"
    first, second = results[0]["branches"]
    assert [step["status"] for step in first["steps"]] == ["completed", "error"]
    assert first["steps"][1]["error"] == "403 refused"
    assert [step["status"] for step in second["steps"]] == ["completed", "completed"]


def test_partial_result_goes_to_the_next_step(launch, runs):
    launch(["partial", "more"])

    assert runs == ["partial", "more"]


def test_only_successful_steps_are_reused_by_other_branches(launch, runs):
    launch(["finds", "fails"], ["finds", "fails"])

    assert runs == ["finds", "fails", "fails"]


def test_unexpected_error_stops_only_its_own_branch(launch, runs, monkeypatch):
    execute = Step.execute

    async def broken(self, values):
        if self.step_name == "broken":
            raise RuntimeError("bug")
        return await execute(self, values)

    monkeypatch.setattr(Step, "execute", broken)

    scan = launch(["broken", "after"], ["finds"])

    assert runs == ["finds"]
    assert scan.status == EventLevel.WARNING
    assert scan.error == "broken: bug"


@pytest.mark.parametrize("step", ["finds", "empty", "fails", "partial"])
def test_graph_is_reloaded_after_any_outcome(launch, refreshes, step):
    launch([step])

    # After the step and after the flow
    assert refreshes == [EventLevel.COMPLETED] * 2


def test_flow_that_cannot_start_is_shown_as_failed(launch, log, refreshes):
    scan = launch(["unknown"], throw=False)

    assert scan.status == EventLevel.FAILED
    level, message = log[-1]
    assert (level, "'unknown' not found" in message) == ("FAILED", True)
    assert (scan.name, bool(scan.completed_at)) == ("My flow", True)
    assert len(refreshes) == 1


@pytest.mark.parametrize("task", ["run_enricher", "run_template_enricher"])
def test_enricher_that_cannot_start_is_shown_as_failed(
    monkeypatch, db_session, log, refreshes, task
):
    monkeypatch.setattr(running, "SessionLocal", lambda: db_session)
    registry = MagicMock()
    registry.get_enricher.side_effect = ValueError("not found")
    monkeypatch.setattr(enricher_task, "get_registry", lambda: registry)
    db_session.connection().exec_driver_sql("PRAGMA foreign_keys=OFF")

    getattr(enricher_task, task).apply(
        args=["unknown", [], str(uuid.uuid4()), str(uuid.uuid4())]
    )

    assert log[-1][0] == "FAILED"
    assert len(refreshes) == 1
    scan = db_session.query(Scan).one()
    assert (scan.name, bool(scan.completed_at)) == ("unknown", True)
