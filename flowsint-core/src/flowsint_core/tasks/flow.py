import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from celery import Task, states
from sqlalchemy.orm import Session

from ..core.celery import celery
from ..core.enums import EventLevel
from ..core.logger import Logger
from ..core.models import Scan
from ..core.orchestrator import FlowOrchestrator
from ..core.postgre_db import SessionLocal, get_db
from ..core.services import create_vault_service
from ..core.types import FlowBranch
from .enricher import save_outcome
from .stopping import ScanStopped, run_until_stopped

db: Session = next(get_db())


@celery.task(name="run_flow", bind=True)
def run_flow(
    self: Task,
    enricher_branches: List[Dict[str, Any]],
    serialized_objects: List[dict],
    sketch_id: str | None,
    owner_id: Optional[str] = None,
    flow_name: Optional[str] = None,
    node_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    session = SessionLocal()

    try:
        if not enricher_branches:
            raise ValueError("enricher_branches not provided in the input enricher")

        scan_id = uuid.UUID(self.request.id)

        scan = Scan(
            id=scan_id,
            name=flow_name,
            status=EventLevel.PENDING,
            sketch_id=uuid.UUID(sketch_id) if sketch_id else None,
            node_ids=node_ids,
        )
        session.add(scan)
        session.commit()

        # Create vault instance if owner_id is provided
        vault = None
        if owner_id:
            try:
                vault = create_vault_service(session).for_user(uuid.UUID(owner_id))
            except Exception as e:
                Logger.error(
                    sketch_id or "system",
                    {"message": f"Failed to create vault: {str(e)}"},
                )

        enricher = FlowOrchestrator(
            sketch_id=sketch_id,
            scan_id=str(scan_id),
            enricher_branches=[FlowBranch(**branch) for branch in enricher_branches],
            vault=vault,
        )

        # Pass serialized objects instead of strings - the preprocess will handle them
        results = asyncio.run(
            run_until_stopped(
                enricher.execute(values=serialized_objects), SessionLocal, scan_id
            )
        )

        save_outcome(session, scan, results, enricher)
        session.commit()

        return {"result": scan.details}

    except ScanStopped:
        Logger.completed(
            sketch_id or "system",
            {"message": f"Flow {flow_name} was stopped."},
            outcome=EventLevel.WARNING,
        )
        return {"result": None}

    except Exception as ex:
        session.rollback()
        error_logs = f"An error occurred: {str(ex)}"
        print(f"Error in task: {error_logs}")

        failed_scan = (
            session.query(Scan).filter(Scan.id == uuid.UUID(self.request.id)).first()
        )
        if failed_scan:
            failed_scan.status = EventLevel.FAILED
            # A legacy Column(), see run_enricher
            failed_scan.error = error_logs  # type: ignore[assignment]
            failed_scan.completed_at = datetime.now(timezone.utc)  # type: ignore[assignment]
            session.commit()

        if sketch_id:
            Logger.completed(
                sketch_id, {"message": error_logs}, outcome=EventLevel.FAILED
            )

        self.update_state(state=states.FAILURE)
        raise ex

    finally:
        session.close()
