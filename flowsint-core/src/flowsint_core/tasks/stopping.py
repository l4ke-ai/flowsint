"""Lets the user stop a queued or running scan.

The API marks the scan as CANCELLED, and the worker notices it. The tasks run in
threads, so Celery cannot terminate them: a scan is stopped where it waits, for a
server or between two inputs. A blocking request in progress is finished first.
A scan stopped in the queue is not started at all.
"""

import asyncio
import uuid
from typing import Any, Callable, Coroutine, List, Optional

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..core.enums import EventLevel
from ..core.models import Scan
from ..core.repositories import ScanRepository

CHECK_INTERVAL = 1.0


class ScanStopped(Exception):
    """The user has stopped the scan."""


def start_scan(
    session: Session,
    scan_id: uuid.UUID,
    name: Optional[str],
    sketch_id: Optional[str],
    node_ids: Optional[List[str]],
    saved: bool,
) -> Optional[Scan]:
    """The scan of the task, now running. None if the task was delivered twice.

    `saved` tells that the API has saved the scan. Raises ScanStopped if the user
    has stopped or deleted it.
    """
    scans = ScanRepository(session)
    scan = scans.get_by_id(scan_id)
    if scan is None and saved:
        raise ScanStopped
    if scan is None:
        # Queued by an older version of the API, which left this to the worker
        scan = scans.add(
            Scan(
                id=scan_id,
                name=name,
                status=EventLevel.RUNNING,
                sketch_id=uuid.UUID(sketch_id) if sketch_id else None,
                node_ids=node_ids,
            )
        )
    elif not scans.start(scan_id):
        session.refresh(scan)
        if scan.status == EventLevel.CANCELLED:
            raise ScanStopped
        return None
    session.commit()
    return scan


def is_stopped(open_session: Callable[[], Session], scan_id: uuid.UUID) -> bool:
    session = open_session()
    try:
        status = session.query(Scan.status).filter(Scan.id == scan_id).scalar()
        return bool(status == EventLevel.CANCELLED)
    except SQLAlchemyError:
        return False  # A failed check must not break the scan, there will be another
    finally:
        session.close()


async def run_until_stopped(
    work: Coroutine[Any, Any, Any],
    open_session: Callable[[], Session],
    scan_id: uuid.UUID,
) -> Any:
    """The result of the work. Raises ScanStopped if the user did not wait for it."""
    running = asyncio.ensure_future(work)
    stopped = False
    while not stopped:
        await asyncio.wait([running], timeout=CHECK_INTERVAL)
        if running.done():
            return running.result()
        stopped = is_stopped(open_session, scan_id)
    running.cancel()
    # Let it write what it has found and cancel the task of an MCP server
    await asyncio.wait([running])
    if not running.cancelled() and running.exception() is None:
        return running.result()
    raise ScanStopped
