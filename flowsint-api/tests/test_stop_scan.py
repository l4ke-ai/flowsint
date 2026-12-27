"""Who can stop a scan."""

import uuid

import pytest

from flowsint_core.core.auth import create_access_token
from flowsint_core.core.enums import EventLevel
from flowsint_core.core.models import (
    Investigation,
    InvestigationUserRole,
    Profile,
    Scan,
    Sketch,
)
from flowsint_core.core.types import Role
from tests.test_himera_import import db_session  # noqa: F401


@pytest.fixture
def scan(db_session):  # noqa: F811
    owner, viewer, stranger = (
        Profile(email=f"{name}@example.com", hashed_password="x")
        for name in ("owner", "viewer", "stranger")
    )
    db_session.add_all([owner, viewer, stranger])
    db_session.flush()
    investigation = Investigation(name="i", owner_id=owner.id)
    db_session.add(investigation)
    db_session.flush()
    sketch = Sketch(title="s", investigation_id=investigation.id, owner_id=owner.id)
    db_session.add(sketch)
    for person, role in ((owner, Role.OWNER), (viewer, Role.VIEWER)):
        db_session.add(
            InvestigationUserRole(
                user_id=person.id, investigation_id=investigation.id, roles=[role]
            )
        )
    db_session.flush()
    scan = Scan(id=uuid.uuid4(), name="n", sketch_id=sketch.id)
    scan.status = EventLevel.PENDING
    db_session.add(scan)
    db_session.commit()
    return scan


def stop(client, scan_id, who="owner"):
    token = create_access_token({"sub": f"{who}@example.com"})
    return client.post(
        f"/api/scans/{scan_id}/stop", headers={"Authorization": f"Bearer {token}"}
    )


def test_running_scan_is_stopped(client, scan):
    answer = stop(client, scan.id)

    assert (answer.status_code, answer.json()["status"]) == (200, "CANCELLED")
    assert answer.json()["completed_at"]


@pytest.mark.parametrize("who", ["viewer", "stranger"])
def test_only_who_may_edit_the_sketch_can_stop(client, db_session, scan, who):  # noqa: F811
    assert stop(client, scan.id, who).status_code == 403

    db_session.refresh(scan)
    assert scan.status == EventLevel.PENDING


def test_unknown_scan(client, scan):
    assert stop(client, uuid.uuid4()).status_code == 404


def test_scan_without_a_sketch_belongs_to_nobody(client, db_session, scan):  # noqa: F811
    scan.sketch_id = None
    db_session.commit()

    assert stop(client, scan.id).status_code == 404
