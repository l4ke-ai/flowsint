"""The API tells why a scan has failed."""

import uuid

from app.api.schemas.scan import ScanRead
from flowsint_core.core.enums import EventLevel
from flowsint_core.core.models import Scan


def test_scan_contains_the_status_and_the_error():
    scan = Scan(id=uuid.uuid4(), status=EventLevel.FAILED, error="403 refused")

    data = ScanRead.model_validate(scan).model_dump(mode="json")

    assert (data["status"], data["error"]) == ("FAILED", "403 refused")
