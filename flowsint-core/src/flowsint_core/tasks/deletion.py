"""Finishing the deletions that a failure of a database has interrupted."""

from typing import Any

from celery.signals import worker_ready

from ..core.celery import celery
from ..core.postgre_db import SessionLocal
from ..core.services.deletion import finish_deletions
from ..core.services.exceptions import DatabaseError


@celery.task(
    name="finish_deletions",
    autoretry_for=(DatabaseError,),
    retry_backoff=60,
    retry_backoff_max=1800,
    max_retries=10,
)
def finish_deletions_task() -> None:
    with SessionLocal() as db:
        finish_deletions(db)


@worker_ready.connect
def finish_on_start(**_: Any) -> None:
    finish_deletions_task.delay()
