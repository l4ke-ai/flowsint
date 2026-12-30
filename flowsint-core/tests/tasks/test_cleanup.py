"""Old messages and copies of results are deleted, all else stays."""

import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from flowsint_core.core.enums import EventLevel
from flowsint_core.core.models import Log, Scan
from flowsint_core.tasks import cleanup

NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def data(monkeypatch, db_session):
    session = MagicMock(wraps=db_session)
    session.__enter__.return_value = db_session
    monkeypatch.setattr(cleanup, "SessionLocal", lambda: session)
    for days in (1, 10, 40):
        time = NOW - timedelta(days=days)
        db_session.add(Log(content={"message": str(days)}, created_at=time))
        db_session.add(
            Scan(
                id=uuid.uuid4(),
                name=str(days),
                status=EventLevel.COMPLETED,
                started_at=time,
                details=["found"],
            )
        )
    db_session.commit()


@pytest.mark.parametrize(
    "days, left",
    [
        (None, ["1", "10"]),
        ("", ["1", "10"]),
        ("5", ["1"]),
        ("0", ["1", "10", "40"]),
        # A mistake in the settings must not delete anything
        ("a week", ["1", "10", "40"]),
        ("-1", ["1", "10", "40"]),
    ],
)
def test_only_the_old_is_deleted(monkeypatch, db_session, days, left):
    if days is None:
        monkeypatch.delenv("LOG_RETENTION_DAYS", raising=False)
    else:
        monkeypatch.setenv("LOG_RETENTION_DAYS", days)

    cleanup.clean_up()

    db_session.expire_all()
    assert sorted(log.content["message"] for log in db_session.query(Log)) == left
    scans = db_session.query(Scan).all()
    assert len(scans) == 3
    assert sorted(scan.name for scan in scans if scan.details) == left
