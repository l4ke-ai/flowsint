"""Deleting what nobody will read.

The interface shows the log of the last day, and results of scans are in the graph.
Both are data of investigations, which should not be kept for no reason.
"""

import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from celery.signals import worker_ready
from sqlalchemy import null

from ..core.models import Log, Scan
from ..core.postgre_db import SessionLocal

logger = logging.getLogger(__name__)

DEFAULT_DAYS = 30
# After the start of the worker, which has more urgent things to do
FIRST_PAUSE = 60.0
PAUSE = 24 * 60 * 60.0


def retention() -> Optional[timedelta]:
    """How long the log is kept, None if forever."""
    value = os.getenv("LOG_RETENTION_DAYS") or str(DEFAULT_DAYS)
    try:
        days = int(value)
        if days < 0:
            raise ValueError
    except ValueError:
        # Rather keep too much than delete what the user wants to keep
        logger.error("LOG_RETENTION_DAYS is not a number of days: %r", value)
        return None
    return timedelta(days=days) if days else None


def clean_up() -> None:
    """Delete the old messages and the copies of results of old scans."""
    kept = retention()
    if kept is None:
        return
    oldest = datetime.now(timezone.utc) - kept
    with SessionLocal() as db:
        messages = db.query(Log).filter(Log.created_at < oldest).delete()
        # started_at is UTC without the zone
        copies = (
            db.query(Scan)
            .filter(
                Scan.started_at < oldest.replace(tzinfo=None), Scan.details.isnot(None)
            )
            .update({"details": null()}, synchronize_session=False)
        )
        db.commit()
    if messages or copies:
        logger.info(
            "Deleted %d old messages and the results of %d scans", messages, copies
        )


def _clean_up_daily() -> None:
    time.sleep(FIRST_PAUSE)
    while True:
        try:
            clean_up()
        except Exception:
            logger.exception("Could not delete the old messages")
        time.sleep(PAUSE)


@worker_ready.connect
def clean_up_on_start(**_: Any) -> None:
    threading.Thread(target=_clean_up_daily, daemon=True).start()
