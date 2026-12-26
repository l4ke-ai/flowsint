"""Tests for ScanRepository."""

from datetime import datetime

from sqlalchemy import inspect

from flowsint_core.core.repositories import ScanRepository
from flowsint_core.core.types import Role
from tests.factories import (
    InvestigationFactory,
    InvestigationUserRoleFactory,
    ProfileFactory,
    ScanFactory,
    SketchFactory,
)


class TestScanRepository:
    def _setup(self, db_session):
        ProfileFactory._meta.sqlalchemy_session = db_session
        InvestigationFactory._meta.sqlalchemy_session = db_session
        InvestigationUserRoleFactory._meta.sqlalchemy_session = db_session
        SketchFactory._meta.sqlalchemy_session = db_session
        ScanFactory._meta.sqlalchemy_session = db_session

    def test_get_by_id(self, db_session):
        self._setup(db_session)
        scan = ScanFactory()

        repo = ScanRepository(db_session)
        result = repo.get_by_id(scan.id)

        assert result is not None

    def test_get_accessible_by_user(self, db_session):
        self._setup(db_session)
        user = ProfileFactory()
        inv = InvestigationFactory(owner=user)
        InvestigationUserRoleFactory(user=user, investigation=inv, roles=[Role.OWNER])
        sketch = SketchFactory(investigation=inv, owner_id=user.id)
        ScanFactory(sketch=sketch)

        # Another user's scan
        other = ProfileFactory()
        other_inv = InvestigationFactory(owner=other)
        InvestigationUserRoleFactory(
            user=other, investigation=other_inv, roles=[Role.OWNER]
        )
        other_sketch = SketchFactory(investigation=other_inv, owner_id=other.id)
        ScanFactory(sketch=other_sketch)

        repo = ScanRepository(db_session)
        results = repo.get_accessible_by_user(user.id)

        assert len(results) == 1

    def test_scans_of_a_sketch_come_latest_first_without_results(self, db_session):
        self._setup(db_session)
        user = ProfileFactory()
        inv = InvestigationFactory(owner=user)
        InvestigationUserRoleFactory(user=user, investigation=inv, roles=[Role.OWNER])
        sketch = SketchFactory(investigation=inv, owner_id=user.id)
        for day in (2, 3, 1):
            ScanFactory(sketch=sketch, name=str(day), started_at=datetime(2026, 1, day))
        ScanFactory(sketch=SketchFactory(investigation=inv, owner_id=user.id))
        user_id, sketch_id = user.id, sketch.id
        db_session.expunge_all()

        scans = ScanRepository(db_session).get_accessible_by_sketch_id(
            user_id, sketch_id
        )

        assert [scan.name for scan in scans] == ["3", "2", "1"]
        assert all("details" in inspect(scan).unloaded for scan in scans)

    def test_delete(self, db_session):
        self._setup(db_session)
        scan = ScanFactory()

        repo = ScanRepository(db_session)
        repo.delete(scan)
        db_session.commit()

        assert repo.get_by_id(scan.id) is None
