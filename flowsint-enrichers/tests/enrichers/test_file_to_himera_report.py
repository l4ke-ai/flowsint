"""FileToHimeraReport: the invented report goes through the real analysis and
import, only OpenRouter and Neo4j are replaced."""

import importlib.util
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from flowsint_core.core.models import (
    Base,
    HimeraImport,
    Investigation,
    InvestigationUserRole,
    Profile,
    Sketch,
)
from flowsint_core.core.services.exceptions import (
    PermissionDeniedError,
    ValidationError,
)
from flowsint_core.core.types import Role
from flowsint_core.himera import openrouter
from flowsint_enrichers.file import to_himera_report as mod
from flowsint_enrichers.file.to_himera_report import FileToHimeraReport
from flowsint_enrichers.input_files import InputFileError
from flowsint_types.file import File
from flowsint_types.individual import Individual
from tests.fakes import FakeGraph, failures, run_pipeline

REPORT = File(filename="report.pdf")


def load_fakes():
    path = Path(__file__).parents[3] / "flowsint-core/tests/himera/fakes.py"
    spec = importlib.util.spec_from_file_location("himera_fakes", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


fakes = load_fakes()


class BatchGraph(FakeGraph):
    """Also takes the batches of the import."""

    def __init__(self):
        super().__init__()
        self.batch_nodes, self.batch_edges, self.errors = [], [], []

    def batch_create_nodes(self, nodes):
        self.batch_nodes += nodes
        return {"node_ids": [str(i) for i in range(len(nodes))], "errors": []}

    def batch_create_edges_by_element_id(self, edges):
        self.batch_edges += edges
        return {
            "edges_created": len(edges),
            "edges_existing": 0,
            "errors": self.errors,
        }


@pytest.fixture
def graph():
    return BatchGraph()


@pytest.fixture
def db(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(mod, "SessionLocal", sessions)
    with sessions() as session:
        yield session


@pytest.fixture
def model(monkeypatch):
    """The language model, it gives the right answers."""
    fake = fakes.FakeOpenRouter(
        {
            "himera_records": fakes.perfect_records_handler(),
            "himera_entities": fakes.perfect_entities_handler(),
        }
    )
    monkeypatch.setattr(openrouter, "OpenRouterClient", lambda key, **_: fake)
    monkeypatch.setenv("OPENROUTER_API_KEY", "invented-key-0001")
    return fake


@pytest.fixture
def make(db, model, make_enricher, monkeypatch, tmp_path):
    monkeypatch.setenv("RUDOCS_INPUT_DIR", str(tmp_path))
    (tmp_path / "report.pdf").write_bytes(fakes.synthetic_pdf())
    owner, viewer = (
        Profile(email=f"{name}@example.com", hashed_password="x")
        for name in ("owner", "viewer")
    )
    db.add_all([owner, viewer])
    db.flush()
    investigation = Investigation(name="i", owner_id=owner.id)
    db.add(investigation)
    db.flush()
    sketch = Sketch(title="s", investigation_id=investigation.id, owner_id=owner.id)
    roles = ((owner, Role.OWNER), (viewer, Role.VIEWER))
    db.add_all(
        [
            sketch,
            *(
                InvestigationUserRole(
                    user_id=user.id, investigation_id=investigation.id, roles=[role]
                )
                for user, role in roles
            ),
        ]
    )
    db.commit()
    users = {"owner": owner.id, "viewer": viewer.id, None: None}

    def build(user="owner"):
        enricher = make_enricher(FileToHimeraReport)
        enricher.sketch_id = str(sketch.id)
        enricher.vault.owner_id = users[user]
        return enricher

    return build


@pytest.mark.asyncio
async def test_report_becomes_nodes_with_evidence(make, graph, db):
    [subject] = await run_pipeline(make(), REPORT)

    assert isinstance(subject, Individual)
    assert graph.edges == [(subject.nodeLabel, "EXTRACTED_FROM", "report.pdf")]
    stored = [n for n in graph.batch_nodes if n["nodeLabel"] == subject.nodeLabel]
    assert len(stored) == 1, "the link must lead to the node of the import"
    assert {"email", "sourcerecord"} <= {n["nodeType"] for n in graph.batch_nodes}
    assert all(edge["evidence"] for edge in graph.batch_edges)
    assert db.query(HimeraImport).one().imported_at is not None


@pytest.mark.asyncio
async def test_doubtful_findings_are_left_out_and_told_about(make, graph, log_records):
    await run_pipeline(make(), REPORT)

    assert not [n for n in graph.batch_nodes if "не подтверждено" in n["nodeLabel"]]
    assert {e["status"] for e in graph.batch_edges} <= {"confirmed", "validated"}
    assert [m for level, m in log_records if level == "WARNING" and "doubtful" in m]


@pytest.mark.asyncio
async def test_same_report_is_paid_for_once(make, model, db):
    await run_pipeline(make(), REPORT)
    calls = len(model.calls)

    await run_pipeline(make(), REPORT)

    assert calls and len(model.calls) == calls
    assert db.query(HimeraImport).count() == 1


@pytest.mark.asyncio
async def test_errors_of_the_graph_are_shown(make, graph, log_records):
    graph.errors = ["Neo4j is down"]

    await run_pipeline(make(), REPORT)

    assert failures(log_records) == ["[Himera] Neo4j is down"]


@pytest.mark.asyncio
async def test_failed_and_running_analyses_are_errors(make, model, db, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(ValidationError, match="OPENROUTER_API_KEY is not configured"):
        await run_pipeline(make(), REPORT)

    db.query(HimeraImport).one().status = "processing"
    db.commit()
    with pytest.raises(ValidationError, match="being analysed already"):
        await run_pipeline(make(), REPORT)
    assert not model.calls


@pytest.mark.asyncio
async def test_rights_of_the_user_are_checked(make, model):
    with pytest.raises(PermissionDeniedError):
        await run_pipeline(make("viewer"), REPORT)
    with pytest.raises(ValueError, match="not known"):
        await run_pipeline(make(None), REPORT)
    assert not model.calls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "file, reason",
    [
        (File(filename="other.pdf"), "not found"),
        (File(filename="report.txt"), "must be a .pdf"),
        (File(filename="x.pdf", path="/etc/x.pdf"), "outside"),
    ],
)
async def test_only_a_pdf_of_the_input_directory_is_read(make, model, file, reason):
    with pytest.raises(InputFileError, match=reason):
        await run_pipeline(make(), file)
    assert not model.calls
