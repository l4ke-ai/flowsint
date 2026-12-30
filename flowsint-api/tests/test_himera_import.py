"""End-to-end Himera import through the API with a mocked OpenRouter and graph."""

import importlib.util
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy.orm import sessionmaker

import flowsint_himera.tasks  # noqa: F401  # registers the task
from flowsint_core.core.auth import create_access_token
from flowsint_core.core.celery import celery
from flowsint_core.core.enums import EventLevel
from flowsint_core.core.logger import LoggerSingleton
from flowsint_core.core.models import (
    HimeraImport,
    Investigation,
    InvestigationUserRole,
    Profile,
    Scan,
    Sketch,
)
from flowsint_core.core.types import Role
from flowsint_core.tasks.recovery import INTERRUPTED
from flowsint_himera.config import HimeraSettings
from flowsint_himera.service import NO_FILE, STOPPED

HIMERA_TESTS = Path(__file__).resolve().parents[2] / "flowsint-himera" / "tests"


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f"himera_{name}", HIMERA_TESTS / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


fakes = _load("fakes")


@pytest.fixture
def db_session():
    """In-memory SQLite shared across threads (TestClient runs handlers in a worker thread)."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from flowsint_core.core.models import Base

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


class MergingGraph:
    def __init__(self):
        self.nodes, self.edges = {}, {}

    def batch_create_nodes(self, nodes):
        ids = []
        for n in nodes:
            key = (n["nodeType"], n["nodeLabel"])
            self.nodes.setdefault(key, {}).update(n)
            ids.append("|".join(key))
        return {"nodes_created": len(ids), "node_ids": ids, "errors": []}

    def batch_create_edges_by_element_id(self, edges):
        for e in edges:
            self.edges[tuple(sorted((k, str(v)) for k, v in e.items()))] = e
        return {"edges_created": len(edges), "edges_existing": 0, "errors": []}


@pytest.fixture
def setup(db_session, client, monkeypatch, tmp_path):
    user = Profile(email="analyst@example.com", hashed_password="x")
    viewer = Profile(email="viewer@example.com", hashed_password="x")
    db_session.add_all([user, viewer])
    db_session.flush()
    inv = Investigation(name="inv", owner_id=user.id)
    db_session.add(inv)
    db_session.flush()
    sketch = Sketch(title="s", investigation_id=inv.id, owner_id=user.id)
    db_session.add(sketch)
    db_session.add_all(
        [
            InvestigationUserRole(
                user_id=user.id, investigation_id=inv.id, roles=[Role.OWNER]
            ),
            InvestigationUserRole(
                user_id=viewer.id, investigation_id=inv.id, roles=[Role.VIEWER]
            ),
        ]
    )
    db_session.commit()

    fake = fakes.FakeOpenRouter(
        {
            "himera_records": fakes.perfect_records_handler(),
            "himera_entities": fakes.perfect_entities_handler(),
        }
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-test")
    monkeypatch.setattr(
        HimeraSettings,
        "from_env",
        classmethod(lambda cls, env=None: HimeraSettings(pages_per_chunk=2)),
    )

    monkeypatch.setattr(
        "flowsint_himera.openrouter.OpenRouterClient", lambda *args, **kwargs: fake
    )
    monkeypatch.setenv("FLOWSINT_FILES_DIR", str(tmp_path))

    from app.api.routes import himera as route

    # The worker, with sessions of its own. Queued tasks wait for run().
    sessions = sessionmaker(bind=db_session.get_bind())
    for module in ("flowsint_core.tasks.running", "flowsint_himera.tasks"):
        monkeypatch.setattr(f"{module}.SessionLocal", sessions)
    monkeypatch.setattr(LoggerSingleton, "_log", lambda *args: None)
    queue = []
    monkeypatch.setattr(
        celery, "send_task", lambda name, **message: queue.append((name, message))
    )

    def run():
        while queue:
            name, message = queue.pop(0)
            celery.tasks[name].apply(**message)
        db_session.expire_all()

    graph = MergingGraph()
    monkeypatch.setattr(route, "create_graph_service", lambda **kw: graph)

    def headers(email="analyst@example.com"):
        return {"Authorization": f"Bearer {create_access_token({'sub': email})}"}

    return {
        "sketch": sketch,
        "fake": fake,
        "graph": graph,
        "headers": headers,
        "queue": queue,
        "run": run,
        "files": lambda: [p for p in tmp_path.rglob("*") if p.is_file()],
    }


def upload(client, setup, headers=None, name="report.pdf", data=None, run=True):
    response = client.post(
        f"/api/sketches/{setup['sketch'].id}/import/himera",
        files={"file": (name, data or fakes.synthetic_pdf(), "application/pdf")},
        headers=headers or setup["headers"](),
    )
    if run:
        setup["run"]()
    return response


def read(client, setup, import_id):
    return client.get(
        f"/api/sketches/{setup['sketch'].id}/import/himera/{import_id}",
        headers=setup["headers"](),
    ).json()


def test_full_flow_upload_preview_import(client, setup):
    res = upload(client, setup)
    assert res.status_code == 200, res.text
    import_id = res.json()["id"]
    assert res.json()["status"] == "processing"

    res = client.get(
        f"/api/sketches/{setup['sketch'].id}/import/himera/{import_id}",
        headers=setup["headers"](),
    )
    body = res.json()
    assert body["status"] == "completed", body
    assert body["cost_usd"] > 0 and body["model"] == "test/model"
    progress = body["progress"]
    assert progress["stage"] == "validating" and progress["calls"] >= 2
    result = body["result"]
    assert len(result["records"]) == 11
    assert result["ambiguous_relationships"] and result["unverified_entities"]

    res = client.post(
        f"/api/sketches/{setup['sketch'].id}/import/himera/{import_id}/execute",
        json={},
        headers=setup["headers"](),
    )
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "completed"
    graph = setup["graph"]
    assert ("email", "petrov.ps@example.com") in graph.nodes
    assert ("username", "petrov_ps") in graph.nodes
    worked = [e for e in graph.edges.values() if e["rel_label"] == "WORKED_AT"]
    assert worked[0]["record_id"] == "p02-03" and worked[0]["page_start"] == 2


def test_same_pdf_is_not_analysed_twice(client, setup, db_session):
    first = upload(client, setup).json()
    calls = len(setup["fake"].calls)
    second = upload(client, setup).json()
    assert second["id"] == first["id"] and second["reused"] is True
    assert len(setup["fake"].calls) == calls
    assert db_session.query(HimeraImport).count() == 1


def test_viewer_cannot_upload(client, setup):
    res = upload(client, setup, headers=setup["headers"]("viewer@example.com"))
    assert res.status_code == 403


def test_rejects_non_pdf(client, setup):
    assert upload(client, setup, name="a.txt").status_code == 400
    assert upload(client, setup, data=b"hello").status_code == 400


def test_missing_key_marks_failed(client, setup, monkeypatch, db_session):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    import_id = upload(client, setup).json()["id"]
    body = read(client, setup, import_id)
    assert body["status"] == "failed" and "OPENROUTER_API_KEY" in body["error"]
    scan = db_session.get(Scan, uuid.UUID(import_id))
    assert scan.status == EventLevel.FAILED and "OPENROUTER_API_KEY" in scan.error


def test_analysis_is_a_scan(client, setup, db_session):
    import_id = upload(client, setup, run=False).json()["id"]

    assert read(client, setup, import_id)["progress"]["stage"] == "queued"
    scan = db_session.get(Scan, uuid.UUID(import_id))
    assert (scan.name, scan.status) == ("himera_import", EventLevel.PENDING)
    # Redis gets no personal data, the worker takes the PDF from the directory
    [(_, message)] = setup["queue"]
    assert message["args"] == [import_id, str(setup["sketch"].id)]
    assert len(setup["files"]()) == 1

    setup["run"]()

    db_session.refresh(scan)
    assert (scan.status, scan.results_count) == (EventLevel.COMPLETED, 21)
    assert read(client, setup, import_id)["status"] == "completed"
    assert setup["files"]() == []


@pytest.mark.parametrize("started", [False, True])
def test_analysis_can_be_stopped(client, setup, db_session, started):
    import_id = upload(client, setup, run=False).json()["id"]
    if started:
        db_session.get(Scan, uuid.UUID(import_id)).status = EventLevel.RUNNING
        db_session.commit()

    stop = client.post(f"/api/scans/{import_id}/stop", headers=setup["headers"]())
    assert stop.status_code == 200, stop.text
    setup["run"]()

    body = read(client, setup, import_id)
    assert (body["status"], body["error"]) == ("failed", STOPPED)
    assert setup["fake"].calls == []
    assert setup["files"]() == []
    # The same report can be analysed again
    again = upload(client, setup).json()
    assert again["id"] != import_id
    assert read(client, setup, again["id"])["status"] == "completed"


def test_analysis_of_a_killed_worker_has_failed(client, setup, db_session):
    import_id = upload(client, setup, run=False).json()["id"]
    scan = db_session.get(Scan, uuid.UUID(import_id))
    scan.status, scan.error = EventLevel.FAILED, INTERRUPTED  # see tasks/recovery.py
    db_session.commit()

    active = client.get(
        f"/api/sketches/{setup['sketch'].id}/import/himera/active",
        headers=setup["headers"](),
    )

    assert active.json() is None
    body = read(client, setup, import_id)
    assert (body["status"], body["error"]) == ("failed", INTERRUPTED)


def test_long_analysis_is_not_taken_for_lost(client, setup, db_session):
    import_id = upload(client, setup, run=False).json()["id"]
    row = db_session.get(HimeraImport, uuid.UUID(import_id))
    row.created_at = datetime.now(timezone.utc) - timedelta(minutes=50)
    db_session.commit()

    again = upload(client, setup, run=False).json()

    assert (again["id"], again["reused"]) == (import_id, True)


def test_worker_without_the_file_says_so(client, setup):
    import_id = upload(client, setup, run=False).json()["id"]
    [file] = setup["files"]()
    file.unlink()

    setup["run"]()

    body = read(client, setup, import_id)
    assert (body["status"], body["error"]) == ("failed", NO_FILE)


def test_nothing_is_left_if_the_queue_is_not_there(
    client, setup, db_session, monkeypatch
):
    def refuse(*args, **kwargs):
        raise ConnectionError("no Redis")

    monkeypatch.setattr(celery, "send_task", refuse)

    with pytest.raises(ConnectionError):
        upload(client, setup)

    assert db_session.query(HimeraImport).count() == 0
    assert db_session.query(Scan).count() == 0
    assert setup["files"]() == []


def test_stale_analysis_of_the_enricher_is_not_reused(client, setup, db_session):
    """It is a part of another scan, only its age tells that it is lost."""
    first = upload(client, setup).json()
    row = db_session.get(HimeraImport, uuid.UUID(first["id"]))
    row.status = "processing"
    row.created_at = datetime.now(timezone.utc) - timedelta(hours=2)
    db_session.delete(db_session.get(Scan, row.id))
    db_session.commit()

    second = upload(client, setup).json()

    assert second["id"] != first["id"] and second["reused"] is False


def test_balance_endpoint(client, setup, monkeypatch):
    from flowsint_himera.openrouter import Balance

    class Client:
        async def get_balance(self):
            return Balance(remaining_usd=4.25, total_usage=5.75, total_credits=10.0)

    monkeypatch.setattr(
        "flowsint_himera.openrouter.OpenRouterClient", lambda *args, **kwargs: Client()
    )
    res = client.get(
        f"/api/sketches/{setup['sketch'].id}/import/himera/balance",
        headers=setup["headers"](),
    )
    assert res.status_code == 200, res.text
    assert res.json()["remaining_usd"] == 4.25
    monkeypatch.delenv("OPENROUTER_API_KEY")
    res = client.get(
        f"/api/sketches/{setup['sketch'].id}/import/himera/balance",
        headers=setup["headers"](),
    )
    assert res.status_code == 400 and "OPENROUTER_API_KEY" in res.json()["detail"]


def test_active_import_is_resumable_until_imported(client, setup):
    base = f"/api/sketches/{setup['sketch'].id}/import/himera"
    h = setup["headers"]()
    assert client.get(f"{base}/active", headers=h).json() is None
    import_id = upload(client, setup).json()["id"]
    active = client.get(f"{base}/active", headers=h).json()
    assert active["id"] == import_id and active["created_at"]
    client.post(f"{base}/{import_id}/execute", json={}, headers=h)
    assert client.get(f"{base}/active", headers=h).json() is None


@pytest.mark.parametrize(
    "broken, status",
    [
        ("batch_create_nodes", "failed"),
        ("batch_create_edges_by_element_id", "completed_with_errors"),
    ],
)
def test_import_with_errors_can_be_repeated(client, setup, monkeypatch, broken, status):
    h = setup["headers"]()
    base = f"/api/sketches/{setup['sketch'].id}/import/himera"
    import_id = upload(client, setup).json()["id"]

    def execute():
        res = client.post(f"{base}/{import_id}/execute", json={}, headers=h)
        return res.json()["status"]

    nothing = {"node_ids": [], "nodes_created": 0, "edges_created": 0}
    with monkeypatch.context() as m:
        m.setattr(
            setup["graph"],
            broken,
            lambda items: {**nothing, "edges_existing": 0, "errors": ["Neo4j is down"]},
        )
        assert execute() == status
    assert client.get(f"{base}/active", headers=h).json()["id"] == import_id

    assert execute() == "completed"
    assert client.get(f"{base}/active", headers=h).json() is None
