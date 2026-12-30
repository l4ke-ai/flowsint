"""Ending the scans that nobody will finish.

A worker that was killed leaves its scans running, and a queue that was lost leaves
them waiting. Nothing else would ever change them.
"""

import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Set

from celery.signals import worker_ready

from ..core.celery import celery
from ..core.enums import EventLevel
from ..core.models import Scan
from ..core.postgre_db import SessionLocal
from ..core.repositories import ScanRepository

logger = logging.getLogger(__name__)

# How long all the workers have to tell what they do
ANSWER_TIMEOUT = 5.0
# The API saves a scan just before it sends the task
SENDING_TIME = timedelta(minutes=1)
# Before each attempt. The first gives the worker time to answer for itself.
RETRY_PAUSES = (5, 30, 120, 600)

INTERRUPTED = (
    "The worker was stopped during the scan. What it had found may be in the graph."
)
LOST = "The scan was lost from the queue before it started. Launch it again."


class NoAnswer(Exception):
    """No worker has told what it does, so nothing is known about the scans."""


def queued_task_ids() -> Set[str]:
    """Tasks in Redis: in the queue, or taken by a worker that has not begun them.

    The latter return to the queue if the worker is gone.
    """
    with celery.connection_for_read() as connection:
        channel = connection.default_channel
        messages = [
            json.loads(raw)
            for raw in channel.client.lrange(celery.conf.task_default_queue, 0, -1)
        ]
        messages += [
            json.loads(raw)[0] for raw in channel.client.hvals(channel.unacked_key)
        ]
    return {message["headers"]["id"] for message in messages}


def task_ids_of_workers() -> Set[str]:
    """Tasks that the living workers run or are about to run."""
    inspect = celery.control.inspect(timeout=ANSWER_TIMEOUT)
    # A task moves from the reserved ones to the active ones, so in this order
    answers = [inspect.reserved(), inspect.active()]
    if not all(answers):
        raise NoAnswer
    return {
        task["id"] for answer in answers for tasks in answer.values() for task in tasks
    }


def _just_sent(scan: Scan) -> bool:
    started: Any = scan.started_at
    if started is None:
        return False
    if started.tzinfo is None:  # The database keeps UTC without the zone
        started = started.replace(tzinfo=timezone.utc)
    return bool(datetime.now(timezone.utc) - started < SENDING_TIME)


def recover_scans() -> None:
    with SessionLocal() as db:
        scans = ScanRepository(db)
        # The scans first, then the queue, then the workers: a task goes the same
        # way, so one that is on the move is met at least once
        unfinished = scans.get_unfinished()
        running = {s.id for s in unfinished if s.status == EventLevel.RUNNING}
        waiting = {
            s.id
            for s in unfinished
            if s.status == EventLevel.PENDING and not _just_sent(s)
        }
        if not running and not waiting:
            return
        known = queued_task_ids() | task_ids_of_workers()
        ended = 0
        for ids, status, error in (
            (running, EventLevel.RUNNING, INTERRUPTED),
            (waiting, EventLevel.PENDING, LOST),
        ):
            lost = {id for id in ids if str(id) not in known}
            if lost:
                ended += scans.fail(lost, status, error)
        db.commit()
    if ended:
        logger.warning("%d scans that nobody would finish are marked as failed", ended)


def _recover_with_retries() -> None:
    for pause in RETRY_PAUSES:
        time.sleep(pause)
        try:
            return recover_scans()
        except Exception:
            logger.exception("Could not look for the scans that nobody will finish")


@worker_ready.connect
def recover_on_start(**_: Any) -> None:
    # Not a task: it would wait in the queue behind the scans
    threading.Thread(target=_recover_with_retries, daemon=True).start()
