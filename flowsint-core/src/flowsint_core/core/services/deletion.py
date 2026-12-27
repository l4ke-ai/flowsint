"""Deleting sketches and investigations from both databases.

PostgreSQL and Neo4j have no common transaction. So `deleted_at` is committed
first: from then on nobody sees the item, see hide_deleted() in models.py. The
data is removed after that, and an interrupted removal can be repeated.
"""

import logging
from datetime import datetime, timezone
from typing import List, Sequence, Type, Union
from uuid import UUID

from sqlalchemy.orm import Session

from ..celery import celery
from ..files import remove_sketch_files
from ..graph import create_graph_service
from ..models import Analysis, Investigation, Sketch
from .exceptions import DatabaseError

logger = logging.getLogger(__name__)

Item = Union[Investigation, Sketch]


def mark_deleted(items: Sequence[Item]) -> None:
    now = datetime.now(timezone.utc)
    for item in items:
        item.deleted_at = now


def _marked(db: Session, model: Type[Item]) -> List[UUID]:
    rows = (
        db.query(model.id)
        .execution_options(include_deleted=True)
        .filter(model.deleted_at.is_not(None))
        .all()
    )
    return [row.id for row in rows]


def _remove_sketch(db: Session, sketch_id: UUID) -> None:
    sketch = (
        db.query(Sketch)
        .execution_options(include_deleted=True)
        .filter(Sketch.id == sketch_id)
        .with_for_update(skip_locked=True)  # another worker removes it
        .first()
    )
    if sketch:
        create_graph_service(
            sketch_id=str(sketch_id), enable_batching=False
        ).delete_all_sketch_nodes()
        remove_sketch_files(sketch_id)
        db.delete(sketch)
    db.commit()


def _remove_investigation(db: Session, investigation_id: UUID) -> None:
    everything = db.query(Sketch.id).execution_options(include_deleted=True)
    if everything.filter(Sketch.investigation_id == investigation_id).first():
        return  # its row is needed until all the graphs are clean
    investigation = (
        db.query(Investigation)
        .execution_options(include_deleted=True)
        .filter(Investigation.id == investigation_id)
        .with_for_update(skip_locked=True)
        .first()
    )
    if investigation:
        for analysis in db.query(Analysis).filter_by(investigation_id=investigation_id):
            db.delete(analysis)
        db.delete(investigation)
    db.commit()


def finish_deletions(db: Session) -> None:
    """Remove the data of everything marked as deleted.

    One failure does not stop the others, DatabaseError tells about it at the end.
    """
    failed = []
    for remove, model in (
        (_remove_sketch, Sketch),
        (_remove_investigation, Investigation),
    ):
        for id in _marked(db, model):
            try:
                remove(db, id)
            except Exception:
                db.rollback()
                logger.exception("Could not remove %s %s", model.__name__, id)
                failed.append(id)
    if failed:
        raise DatabaseError(f"{len(failed)} deletions are not finished")


def finish_deletions_or_retry_later(db: Session) -> None:
    try:
        finish_deletions(db)
    except DatabaseError:
        try:
            celery.send_task("finish_deletions", countdown=30)
        except Exception:  # then the worker does it when it starts
            logger.exception("Could not schedule the unfinished deletions")
