"""
Modern Logger implementation with Singleton pattern and batch insertion.

Architecture:
- Singleton: Thread-safe instance
- Immediate event emission: Real-time display in UI
- Batched database insertion: Performance optimization
- SOLID principles: Dependency injection via protocols
- Ordering: Monotonic sequence number + application timestamp
"""

import atexit
import logging
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from queue import Empty, Queue
from typing import Dict, Iterator, List, NamedTuple, Optional, Union
from uuid import UUID, uuid4

from sqlalchemy.exc import DBAPIError, OperationalError

from ..tasks.event import emit_event_task
from .enums import EventLevel
from .models import Log
from .postgre_db import SessionLocal
from .redaction import redact

# Errors of the current run. Most enrichers catch their errors and only log
# them, so the log is the one place that knows about every failure.
_run_errors: ContextVar[Optional[List[str]]] = ContextVar("run_errors", default=None)


@contextmanager
def collect_errors() -> Iterator[List[str]]:
    """The list gets every error logged inside the block, without secrets."""
    errors: List[str] = []
    token = _run_errors.set(errors)
    try:
        yield errors
    finally:
        _run_errors.reset(token)


class LogEntry(NamedTuple):
    sequence: int
    id: UUID
    created_at: datetime
    sketch_id: str
    level: EventLevel
    content: Dict


# How many messages wait for the database at most, the oldest are dropped first
MAX_UNSAVED = 10_000


class LoggerSingleton:
    """
    Thread-safe Singleton Logger with batched database insertion.

    Features:
    - Immediate event emission for real-time UI updates
    - Batched database writes for performance
    - Thread-safe operations
    - Automatic flush on shutdown
    """

    _instance: Optional["LoggerSingleton"] = None
    _lock = threading.Lock()
    _initialized: bool

    def __new__(
        cls, batch_size: int = 50, flush_interval: float = 2.0, auto_start: bool = True
    ) -> "LoggerSingleton":
        """Thread-safe singleton implementation using double-checked locking."""
        if cls._instance is None:
            with cls._lock:
                # Double-check to prevent race condition
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(
        self, batch_size: int = 50, flush_interval: float = 2.0, auto_start: bool = True
    ) -> None:
        """
        Initialize the Logger singleton.

        Args:
            batch_size: Number of logs to batch before writing to DB
            flush_interval: Time in seconds between automatic flushes
            auto_start: Whether to start the batch worker automatically
        """
        # Only initialize once
        if self._initialized:
            return

        self._initialized = True
        self._batch_size = batch_size
        self._flush_interval = flush_interval

        # Queue for batch insertion
        self._log_queue: "Queue[LogEntry]" = Queue()
        # Messages the database could not take yet, see _keep()
        self._unsaved: List[LogEntry] = []
        self._flush_lock = threading.Lock()

        # Monotonic sequence counter for ordering (thread-safe with lock)
        self._sequence_counter = 0
        self._sequence_lock = threading.Lock()

        # Worker thread for batch processing
        self._worker_thread: Optional[threading.Thread] = None
        self._shutdown_event = threading.Event()

        # Register cleanup on exit
        atexit.register(self.shutdown)

        if auto_start:
            self.start()

    def _get_next_sequence(self) -> int:
        """Get the next sequence number in a thread-safe manner."""
        with self._sequence_lock:
            self._sequence_counter += 1
            return self._sequence_counter

    def start(self) -> None:
        """Start the batch worker thread."""
        if self._worker_thread is None or not self._worker_thread.is_alive():
            self._shutdown_event.clear()
            self._worker_thread = threading.Thread(
                target=self._batch_worker, daemon=True, name="LoggerBatchWorker"
            )
            self._worker_thread.start()

    def shutdown(self) -> None:
        """Shutdown the logger and flush all pending logs."""
        self._shutdown_event.set()
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=5.0)
        # Final flush
        self._flush_batch(force=True)

    def _batch_worker(self) -> None:
        """Background worker that flushes logs periodically."""
        while not self._shutdown_event.is_set():
            time.sleep(self._flush_interval)
            self._flush_batch()

    def _flush_batch(self, force: bool = False) -> None:
        """
        Flush pending logs to database.

        Args:
            force: If True, flush all logs regardless of batch size
        """
        if self._log_queue.empty() and not self._unsaved:
            return
        if not self._flush_lock.acquire(blocking=force):
            return  # another thread is writing
        try:
            self._write_pending(force)
        finally:
            self._flush_lock.release()

    def _write_pending(self, force: bool) -> None:
        batch, self._unsaved = self._unsaved, []
        while force or len(batch) < self._batch_size:
            try:
                batch.append(self._log_queue.get_nowait())
            except Empty:
                break
        if not batch:
            return

        batch.sort(key=lambda entry: entry.sequence)
        try:
            self._save(batch)
        except DBAPIError as e:
            if isinstance(e, OperationalError) or e.connection_invalidated:
                self._keep(batch, e)
            else:
                self._save_one_by_one(batch)
        except Exception:
            self._save_one_by_one(batch)

    def _save(self, batch: "List[LogEntry]") -> None:
        db = SessionLocal()
        try:
            db.add_all(
                [
                    Log(
                        id=entry.id,
                        sketch_id=UUID(entry.sketch_id),
                        type=entry.level.value,
                        content=entry.content,
                        created_at=entry.created_at,  # Use application-side timestamp
                    )
                    for entry in batch
                ]
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _save_one_by_one(self, batch: "List[LogEntry]") -> None:
        """One message the database refuses must not take the others with it.

        For example, one of a sketch that has been deleted meanwhile, or one
        saved just before the connection broke.
        """
        for number, entry in enumerate(batch):
            try:
                self._save([entry])
            except OperationalError as e:
                self._keep(batch[number:], e)
                return
            except Exception as e:
                # Without the parameters: they are the text of the message
                logging.error(f"Failed to insert a log: {getattr(e, 'orig', e)}")

    def _keep(self, batch: "List[LogEntry]", error: DBAPIError) -> None:
        """Keep the messages for the next flush, the database is not available."""
        lost = max(0, len(batch) - MAX_UNSAVED)
        self._unsaved = batch[lost:]
        logging.error(
            f"Failed to insert logs, {len(self._unsaved)} wait, {lost} are lost: {error.orig}"
        )

    def _emit_event(
        self, log_id: str, sketch_id: str, level: EventLevel, content: Dict
    ) -> None:
        """
        Emit event immediately for real-time display.

        Args:
            log_id: Log entry ID
            sketch_id: Sketch ID for event routing
            level: Log level
            content: Log content
        """
        try:
            emit_event_task.apply(args=[log_id, str(sketch_id), level, content])
        except Exception as e:
            # Don't let event emission errors break logging
            logging.error(f"Failed to emit event: {e}")

    def _log(
        self, sketch_id: Union[str, UUID], level: EventLevel, content: Dict
    ) -> None:
        """
        Internal logging method.

        Process:
        1. Capture timestamp and sequence number immediately
        2. Emit event immediately (real-time UI)
        3. Queue for batch insertion with ordering info (performance)

        Args:
            sketch_id: Sketch ID for log routing
            level: Log level
            content: Log content/message
        """
        # Here, in the caller's context: the batch worker does not know the secrets
        content = redact(content)

        # Capture timestamp and sequence at the time of logging (not insertion)
        sequence = self._get_next_sequence()
        timestamp = datetime.now(timezone.utc)

        # One ID in the event and in the database, so that they can be matched
        log_id = uuid4()

        # 1. IMMEDIATE: Emit event for real-time display
        self._emit_event(str(log_id), str(sketch_id), level, content)

        # 2. BATCHED: Queue for database insertion with ordering info
        self._log_queue.put(
            LogEntry(sequence, log_id, timestamp, str(sketch_id), level, content)
        )

        # 3. Check if we should flush immediately (batch size reached)
        if self._log_queue.qsize() >= self._batch_size:
            self._flush_batch()

    # Public API methods

    def info(self, sketch_id: Union[str, UUID], message: Dict) -> None:
        """Log an info message."""
        self._log(sketch_id, EventLevel.INFO, message)

    def error(self, sketch_id: Union[str, UUID], message: Dict) -> None:
        """Log an error message."""
        errors = _run_errors.get()
        if errors is not None:
            # Here, because secrets are known only inside the run
            text = message.get("message") if isinstance(message, dict) else message
            errors.append(str(redact(text)))
        self._log(sketch_id, EventLevel.FAILED, message)

    def warn(self, sketch_id: Union[str, UUID], message: Dict) -> None:
        """Log a warning message."""
        self._log(sketch_id, EventLevel.WARNING, message)

    def debug(self, sketch_id: Union[str, UUID], message: Dict) -> None:
        """Log a debug message."""
        self._log(sketch_id, EventLevel.DEBUG, message)

    def success(self, sketch_id: Union[str, UUID], message: Dict) -> None:
        """Log a success message."""
        self._log(sketch_id, EventLevel.SUCCESS, message)

    def completed(
        self,
        sketch_id: Union[str, UUID],
        message: Dict,
        outcome: EventLevel = EventLevel.COMPLETED,
    ) -> None:
        """Log the end of a run, whatever its outcome is."""
        self._log(sketch_id, outcome, message)

        # Also publish to status channel for graph refresh. The event is always
        # COMPLETED: a failed run may have written a part of its data too.
        try:
            from ..tasks.event import emit_status_event_task

            emit_status_event_task.apply(
                args=[
                    str(uuid4()),
                    str(sketch_id),
                    EventLevel.COMPLETED,
                    redact(message),
                ]
            )
        except Exception as e:
            logging.error(f"Failed to emit status event: {e}")

    def pending(self, sketch_id: Union[str, UUID], message: Dict) -> None:
        """Log a pending message."""
        self._log(sketch_id, EventLevel.PENDING, message)

    def graph_append(self, sketch_id: Union[str, UUID], message: Dict) -> None:
        """Log a graph append operation."""
        self._log(sketch_id, EventLevel.GRAPH_APPEND, message)

    def flush(self) -> None:
        """Manually flush all pending logs to database."""
        self._flush_batch(force=True)

    @property
    def queue_size(self) -> int:
        """Get current size of the log queue."""
        return self._log_queue.qsize()


# Global singleton instance
_logger = LoggerSingleton()


# Export the singleton instance as Logger
Logger = _logger
