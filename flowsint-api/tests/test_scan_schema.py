"""The API tells why a scan has failed."""

import uuid
from datetime import datetime, timezone

import pytest

from app.api.schemas.scan import ScanRead
from flowsint_core.core.enums import EventLevel
from flowsint_core.core.models import Scan


def test_scan_contains_the_status_and_the_error():
    scan = Scan(id=uuid.uuid4(), status=EventLevel.FAILED, error="403 refused")

    data = ScanRead.model_validate(scan).model_dump(mode="json")

    assert (data["status"], data["error"]) == ("FAILED", "403 refused")


@pytest.mark.parametrize("zone", [None, timezone.utc])
def test_time_of_a_scan_is_sent_as_utc(zone):
    """A browser reads a time without a zone as local."""
    started = datetime(2026, 1, 2, 3, 4, 5, tzinfo=zone)
    scan = Scan(id=uuid.uuid4(), name="domain_to_ip", started_at=started)

    data = ScanRead.model_validate(scan).model_dump(mode="json")

    assert data["name"] == "domain_to_ip"
    assert data["started_at"] == "2026-01-02T03:04:05Z"
    assert data["completed_at"] is None
