"""What a scan is, whatever it runs: an enricher, a template or a flow."""

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, List, Optional

from celery import Task
from sqlalchemy.orm import Session

from ..core.enums import EventLevel
from ..core.logger import Logger
from ..core.models import Scan
from ..core.postgre_db import SessionLocal
from ..core.run import Run
from ..core.vault import ScanVault, VaultProtocol
from .stopping import ScanStopped, run_until_stopped, start_scan

logger = logging.getLogger(__name__)

MAX_ERROR_LENGTH = 10_000

# Makes the run from the session, the ID of the scan and the vault of the user
CreateRun = Callable[[Session, str, Optional[VaultProtocol]], Run]


def run_scan(
    task: Task,
    create: CreateRun,
    values: List[dict],
    *,
    title: str,
    name: Optional[str],
    sketch_id: Optional[str],
    owner_id: Optional[str],
    node_ids: Optional[List[str]],
    saved: bool,
) -> None:
    """Run what `create` makes and save its outcome in the scan of the task.

    `title` is what the log calls it, `saved` is explained in start_scan().
    """
    scan_id = uuid.UUID(task.request.id)
    session = SessionLocal()
    try:
        scan = start_scan(session, scan_id, name, sketch_id, node_ids, saved)
        if scan is None:
            return
        run = create(session, str(scan_id), _open_vault(owner_id, sketch_id))
        # Gives the connection back: the run may take an hour
        session.commit()
        results = asyncio.run(
            run_until_stopped(run.execute(values), SessionLocal, scan_id)
        )
        save_outcome(session, scan, results, run)
        session.commit()

    except ScanStopped:
        Logger.completed(
            sketch_id or "system",
            {"message": f"{title} was stopped."},
            outcome=EventLevel.WARNING,
        )

    except Exception as e:
        session.rollback()
        error = f"An error occurred: {e}"
        logger.error("%s: %s", title, error)
        _save_failure(session, scan_id, error)
        if sketch_id:
            Logger.completed(sketch_id, {"message": error}, outcome=EventLevel.FAILED)
        raise

    finally:
        session.close()


def _open_vault(
    owner_id: Optional[str], sketch_id: Optional[str]
) -> Optional[VaultProtocol]:
    if not owner_id:
        return None
    try:
        return ScanVault(SessionLocal, uuid.UUID(owner_id))
    except Exception as e:
        # Many enrichers need no keys
        Logger.error(sketch_id or "system", {"message": f"Failed to create vault: {e}"})
        return None


def save_outcome(session: Session, scan: Scan, results: Any, run: Run) -> None:
    session.refresh(scan, with_for_update=True)
    if scan.status == EventLevel.CANCELLED:
        return  # Stopped by the user just before the end
    scan.status = run.outcome
    if run.errors:
        # Scan.error is a legacy Column(), not Mapped[], so the stubs read it as
        # Column[str] rather than str.
        scan.error = "\n".join(dict.fromkeys(run.errors))[:MAX_ERROR_LENGTH]  # type: ignore[assignment]
    scan.results_count = run.count_results(results)
    scan.completed_at = datetime.now(timezone.utc)  # type: ignore[assignment]


def _save_failure(session: Session, scan_id: uuid.UUID, error: str) -> None:
    scan = session.query(Scan).filter(Scan.id == scan_id).first()
    if scan:
        scan.status = EventLevel.FAILED
        scan.error = error  # type: ignore[assignment]
        scan.completed_at = datetime.now(timezone.utc)  # type: ignore[assignment]
        session.commit()
