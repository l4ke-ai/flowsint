"""The analysis of a report in the queue of scans."""

from typing import Any, List
from uuid import UUID

from celery import Task

from flowsint_core.core.celery import celery
from flowsint_core.core.logger import Logger
from flowsint_core.core.postgre_db import SessionLocal
from flowsint_core.core.run import Run
from flowsint_core.tasks.running import run_scan

from .service import SCAN_NAME, TASK, create_himera_import_service

TITLE = "Analysis of the Himera report"


class Analysis(Run):
    """It writes nothing into the graph, the user confirms that in the panel."""

    async def execute(self, values: List[Any]) -> List[Any]:
        self._log("started. It takes a few minutes.")
        with SessionLocal() as db:
            service = create_himera_import_service(db)
            row = await service.process_launched(UUID(self.scan_id))
            if row.status != "completed":
                self.errors.append(row.error or "The analysis failed")
                Logger.error(self.sketch_id, {"message": f"{TITLE}: {row.error}"})
                return []
            found: List[Any] = (row.result or {}).get("entities", [])
        self.found = bool(found)
        self._log(f"finished, entities to look through: {len(found)}.")
        return found

    def _log(self, text: str) -> None:
        # Not log_outcome(): the graph is the same, there is nothing to show anew
        Logger.info(self.sketch_id, {"message": f"{TITLE} {text}"})


@celery.task(name=TASK, bind=True)
def analyse_himera_report(
    self: Task, import_id: str, sketch_id: str, scan_saved: bool = False
) -> None:
    run_scan(
        self,
        lambda session, scan_id, vault: Analysis(sketch_id, scan_id),
        [],
        title=TITLE,
        name=SCAN_NAME,
        sketch_id=sketch_id,
        owner_id=None,
        node_ids=None,
        saved=scan_saved,
    )
