"""Repository for Scan model."""

from datetime import datetime, timezone
from typing import Iterable, List
from uuid import UUID

from sqlalchemy.orm import defer

from ..enums import EventLevel
from ..models import Scan, Sketch
from .base import BaseRepository

# Enough to see the habits of the user, few enough to read at once
HISTORY_LENGTH = 1000


class ScanRepository(BaseRepository[Scan]):
    model = Scan

    def start(self, scan_id: UUID) -> bool:
        """Mark a queued scan as running. False if it does not wait any more."""
        started = (
            self._db.query(Scan)
            .filter(Scan.id == scan_id, Scan.status == EventLevel.PENDING)
            .update(
                {"status": EventLevel.RUNNING, "started_at": datetime.now(timezone.utc)}
            )
        )
        return bool(started)

    def stop(self, scan_id: UUID) -> None:
        """Mark a queued or running scan as stopped; one that has ended keeps its outcome."""
        self._db.query(Scan).filter(
            Scan.id == scan_id,
            Scan.status.in_([EventLevel.PENDING, EventLevel.RUNNING]),
        ).update(
            {"status": EventLevel.CANCELLED, "completed_at": datetime.now(timezone.utc)}
        )

    def get_unfinished(self) -> List[Scan]:
        """Scans of all users that wait or run, without loading their results."""
        return (
            self._db.query(Scan)
            .filter(Scan.status.in_([EventLevel.PENDING, EventLevel.RUNNING]))
            .options(defer(Scan.details))  # type: ignore[arg-type]
            .all()
        )

    def fail(self, scan_ids: Iterable[UUID], status: EventLevel, error: str) -> int:
        """End the scans that still have the status. Returns how many there were."""
        return (
            self._db.query(Scan)
            .filter(Scan.id.in_(list(scan_ids)), Scan.status == status)
            .update(
                {
                    "status": EventLevel.FAILED,
                    "error": error,
                    "completed_at": datetime.now(timezone.utc),
                }
            )
        )

    def get_history(self, user_id: UUID) -> List[Scan]:
        """The latest scans the user can see, in the order of launches."""
        inv_ids = self._get_accessible_investigation_ids(user_id)
        if not inv_ids:
            return []

        latest = (
            self._db.query(Scan)
            .join(Sketch, Sketch.id == Scan.sketch_id)
            .filter(Sketch.investigation_id.in_(inv_ids))
            .options(defer(Scan.details), defer(Scan.error))  # type: ignore[arg-type]
            .order_by(Scan.started_at.desc())
            .limit(HISTORY_LENGTH)
            .all()
        )
        return latest[::-1]

    def get_accessible_by_user(self, user_id: UUID) -> List[Scan]:
        inv_ids = self._get_accessible_investigation_ids(user_id)
        if not inv_ids:
            return []

        return (
            self._db.query(Scan)
            .join(Sketch, Sketch.id == Scan.sketch_id)
            .filter(Sketch.investigation_id.in_(inv_ids))
            .all()
        )

    def get_accessible_by_sketch_id(self, user_id: UUID, sketch_id: UUID) -> List[Scan]:
        """Scans of the sketch, the latest first, without loading their results."""
        inv_ids = self._get_accessible_investigation_ids(user_id)
        if not inv_ids:
            return []

        return (
            self._db.query(Scan)
            .join(Sketch, Sketch.id == Scan.sketch_id)
            .filter(Sketch.investigation_id.in_(inv_ids), Sketch.id == sketch_id)
            .options(defer(Scan.details))  # type: ignore[arg-type]
            .order_by(Scan.started_at.desc())
            .all()
        )

    def get_accessible_by_status_and_sketch_id(
        self, user_id: UUID, sketch_id: UUID, status: str
    ) -> List[Scan]:
        inv_ids = self._get_accessible_investigation_ids(user_id)
        if not inv_ids:
            return []

        return (
            self._db.query(Scan)
            .join(Sketch, Sketch.id == Scan.sketch_id)
            .filter(
                Sketch.investigation_id.in_(inv_ids),
                Sketch.id == sketch_id,
                Scan.status == status,
            )
            .all()
        )
