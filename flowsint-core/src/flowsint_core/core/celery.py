from importlib import metadata

from celery import Celery

from .config import settings

# Modules with tasks of packages that need the core, and that it does not know
TASKS_GROUP = "flowsint.tasks"

celery = Celery(
    "flowsint",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "flowsint_core.tasks.event",
        "flowsint_core.tasks.enricher",
        "flowsint_core.tasks.flow",
        "flowsint_core.tasks.deletion",
        "flowsint_core.tasks.recovery",
        "flowsint_core.tasks.cleanup",
        *sorted({entry.value for entry in metadata.entry_points(group=TASKS_GROUP)}),
    ],
)

celery.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # What a scan has found is in the graph, its outcome is in the database
    task_ignore_result=True,
    # No task_time_limit: Celery ignores it in a pool of threads, see SCAN_TIMEOUT
    worker_max_tasks_per_child=1000,
    # Tasks that a killed worker has taken but not begun return to the queue only
    # after the timeout, so a worker takes few of them. One that is delivered twice
    # runs once, see start_scan(). The timeout is not less than any countdown.
    worker_prefetch_multiplier=1,
    broker_transport_options={"visibility_timeout": 30 * 60},
)
