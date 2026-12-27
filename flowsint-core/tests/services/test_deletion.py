"""A deletion that a failure interrupts is finished later."""

import io

import pytest

from flowsint_core.core.models import (
    Analysis,
    Investigation,
    InvestigationUserRole,
    Log,
    Scan,
    Sketch,
)
from flowsint_core.core.services import deletion
from flowsint_core.core.services.exceptions import (
    DatabaseError,
    NotFoundError,
    PermissionDeniedError,
)
from flowsint_core.core.services.investigation_service import (
    create_investigation_service,
)
from flowsint_core.core.services.sketch_service import create_sketch_service
from tests import factories


class Graphs:
    """Neo4j of the test: counts the removals, may refuse some."""

    def __init__(self):
        self.cleaned = []
        self.broken = set()

    def __call__(self, sketch_id, **_):
        self.sketch_id = sketch_id
        return self

    def delete_all_sketch_nodes(self):
        if self.sketch_id in self.broken:
            raise ConnectionError("Neo4j is down")
        self.cleaned.append(self.sketch_id)


@pytest.fixture
def graphs(monkeypatch, tmp_path):
    monkeypatch.setenv("FLOWSINT_FILES_DIR", str(tmp_path))
    graphs = Graphs()
    monkeypatch.setattr(deletion, "create_graph_service", graphs)
    return graphs


@pytest.fixture
def scheduled(monkeypatch):
    calls = []
    monkeypatch.setattr(
        deletion.celery, "send_task", lambda name, **_: calls.append(name)
    )
    return calls


@pytest.fixture
def case(db_session):
    for name in (
        "Profile",
        "Investigation",
        "InvestigationUserRole",
        "Sketch",
        "Analysis",
        "Scan",
        "Log",
    ):
        getattr(factories, f"{name}Factory")._meta.sqlalchemy_session = db_session
    investigation = factories.InvestigationFactory()
    factories.InvestigationUserRoleFactory(
        investigation=investigation, user=investigation.owner
    )
    factories.AnalysisFactory(investigation=investigation)
    for _ in range(3):
        sketch = factories.SketchFactory(investigation=investigation)
        factories.ScanFactory(sketch=sketch)
        factories.LogFactory(sketch_id=sketch.id)
    return investigation


def rows(db, *models):
    db.expire_all()
    return [
        db.query(model).execution_options(include_deleted=True).count()
        for model in models
    ]


EVERYTHING = (Investigation, Sketch, Scan, Log, Analysis, InvestigationUserRole)


def sketch_ids(db):
    return [str(sketch.id) for sketch in db.query(Sketch)]


def test_nothing_is_left(db_session, case, graphs, scheduled):
    ids = sketch_ids(db_session)

    create_investigation_service(db_session).delete(case.id, case.owner_id)

    assert sorted(graphs.cleaned) == sorted(ids)
    assert rows(db_session, *EVERYTHING) == [0] * len(EVERYTHING)
    assert scheduled == []


def test_interrupted_deletion_is_hidden_and_finished_later(
    db_session, case, graphs, scheduled
):
    owner, id, ids = case.owner_id, case.id, sketch_ids(db_session)
    graphs.broken = {ids[1]}
    investigations = create_investigation_service(db_session)
    sketches = create_sketch_service(db_session)

    investigations.delete(id, owner)

    assert sorted(graphs.cleaned) == sorted([ids[0], ids[2]])
    assert rows(db_session, Investigation, Sketch) == [1, 1]
    assert scheduled == ["finish_deletions"]
    assert investigations.get_accessible_investigations(owner) == []
    assert db_session.query(Sketch).all() == []
    with pytest.raises((NotFoundError, PermissionDeniedError)):
        investigations.delete(id, owner)
    with pytest.raises((NotFoundError, PermissionDeniedError)):
        sketches.create("new", None, id, owner)
    with pytest.raises(DatabaseError):  # Celery tries again after it
        deletion.finish_deletions(db_session)

    graphs.broken = set()
    deletion.finish_deletions(db_session)

    assert ids[1] in graphs.cleaned
    assert rows(db_session, *EVERYTHING) == [0] * len(EVERYTHING)


def test_only_the_deleted_sketch_goes(db_session, case, graphs, scheduled):
    first, *others = db_session.query(Sketch).all()
    first_id = str(first.id)

    create_sketch_service(db_session).delete(first.id, case.owner_id)

    assert graphs.cleaned == [first_id]
    assert rows(db_session, Investigation, Sketch, Scan) == [1, 2, 2]


def test_no_queue_does_not_fail_the_request(db_session, case, graphs, monkeypatch):
    def refuse(*_, **__):
        raise ConnectionError("Redis is down")

    monkeypatch.setattr(deletion.celery, "send_task", refuse)
    graphs.broken = set(sketch_ids(db_session))

    create_investigation_service(db_session).delete(case.id, case.owner_id)

    assert rows(db_session, Investigation, Sketch) == [1, 3]


def test_the_files_of_a_sketch_are_removed_with_it(
    db_session, case, graphs, scheduled, tmp_path
):
    sketch, other = case.sketches[:2]
    service = create_sketch_service(db_session)
    for item in (sketch, other):
        service.add_file(item.id, case.owner_id, "a.jpg", io.BytesIO(b"content"))
    service.delete(sketch.id, case.owner_id)
    assert [p.name for p in tmp_path.iterdir()] == [str(other.id)]
