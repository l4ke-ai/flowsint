from typing import Any, Dict, List, Optional

from celery import Task
from sqlalchemy.orm import Session

from ..core.celery import celery
from ..core.orchestrator import FlowOrchestrator
from ..core.run import Run
from ..core.types import FlowBranch
from ..core.vault import VaultProtocol
from .running import run_scan


@celery.task(name="run_flow", bind=True)
def run_flow(
    self: Task,
    enricher_branches: List[Dict[str, Any]],
    serialized_objects: List[dict],
    sketch_id: str | None,
    owner_id: Optional[str] = None,
    flow_name: Optional[str] = None,
    node_ids: Optional[List[str]] = None,
    scan_saved: bool = False,
) -> Dict[str, Any]:
    def create(_: Session, scan_id: str, vault: Optional[VaultProtocol]) -> Run:
        return FlowOrchestrator(
            sketch_id=sketch_id,
            scan_id=scan_id,
            enricher_branches=[FlowBranch(**branch) for branch in enricher_branches],
            vault=vault,
        )

    return run_scan(
        self,
        create,
        serialized_objects,
        title=f"Flow {flow_name}",
        name=flow_name,
        sketch_id=sketch_id,
        owner_id=owner_id,
        node_ids=node_ids,
        saved=scan_saved,
    )
