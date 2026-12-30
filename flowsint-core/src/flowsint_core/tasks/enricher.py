import uuid
from typing import Any, Dict, List, Optional

from celery import Task
from celery.signals import worker_init
from sqlalchemy.orm import Session

from ..core.celery import celery
from ..core.registry import get_registry
from ..core.run import Run
from ..core.services import create_enricher_template_service
from ..core.template_enricher import TemplateEnricher
from ..core.vault import VaultProtocol
from ..templates.types import Template
from .running import run_scan


@worker_init.connect
def load_enrichers(**_: Any) -> None:
    """When the worker starts, not when the first user waits."""
    get_registry()


@celery.task(name="run_enricher", bind=True)
def run_enricher(
    self: Task,
    enricher_name: str,
    serialized_objects: List[dict],
    sketch_id: str | None,
    owner_id: Optional[str] = None,
    params: Optional[dict] = None,
    node_ids: Optional[List[str]] = None,
    scan_saved: bool = False,
) -> Dict[str, Any]:
    def create(_: Session, scan_id: str, vault: Optional[VaultProtocol]) -> Run:
        return get_registry().get_enricher(
            name=enricher_name,
            sketch_id=sketch_id,  # type: ignore[arg-type]  # a scan may have no sketch
            scan_id=scan_id,
            vault=vault,
            params=params or {},
        )

    return run_scan(
        self,
        create,
        serialized_objects,
        title=f"Enricher {enricher_name}",
        name=enricher_name,
        sketch_id=sketch_id,
        owner_id=owner_id,
        node_ids=node_ids,
        saved=scan_saved,
    )


@celery.task(name="run_template_enricher", bind=True)
def run_template_enricher(
    self: Task,
    template_name: str,
    serialized_objects: List[dict],
    sketch_id: str | None,
    owner_id: str,
    params: Optional[dict] = None,
    node_ids: Optional[List[str]] = None,
    scan_saved: bool = False,
) -> Dict[str, Any]:
    """Run an enricher defined by a YAML template stored in the database."""

    def create(session: Session, scan_id: str, vault: Optional[VaultProtocol]) -> Run:
        found = create_enricher_template_service(session).find_by_name(
            template_name, uuid.UUID(owner_id)
        )
        if not found:
            raise ValueError(
                f"Template '{template_name}' not found for user {owner_id}"
            )
        return TemplateEnricher(
            template=Template(**found.content),
            sketch_id=sketch_id,
            scan_id=scan_id,
            vault=vault,
            params=params or {},
        )

    return run_scan(
        self,
        create,
        serialized_objects,
        title=f"Enricher {template_name}",
        name=template_name,
        sketch_id=sketch_id,
        owner_id=owner_id,
        node_ids=node_ids,
        saved=scan_saved,
    )
