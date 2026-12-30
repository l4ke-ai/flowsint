"""What the run of an enricher and of a flow have in common."""

from abc import ABC, abstractmethod
from typing import Any, List, Optional

from .enums import EventLevel
from .logger import Logger


class Run(ABC):
    """The errors of a run and what they make of its outcome."""

    def __init__(self, sketch_id: Optional[str], scan_id: Optional[str]) -> None:
        self.sketch_id = sketch_id or "system"
        self.scan_id = scan_id or "default"
        # Errors of the last run, and whether it has found anything
        self.errors: List[str] = []
        self.found = False

    @abstractmethod
    async def execute(self, values: List[Any]) -> Any:
        """Run it. What it has found is in the graph, the errors in `self.errors`."""

    @property
    def outcome(self) -> EventLevel:
        """COMPLETED, WARNING for a partial result, FAILED if there are only errors."""
        if not self.errors:
            return EventLevel.COMPLETED
        return EventLevel.WARNING if self.found else EventLevel.FAILED

    def count_results(self, results: Any) -> Optional[int]:
        """How many entities a run has found, None if it cannot be told."""
        return len(results) if isinstance(results, list) else None

    def log_outcome(self, title: str) -> None:
        """The last line of a run in the log."""
        text = {
            EventLevel.COMPLETED: "finished."
            if self.found
            else "finished, nothing found.",
            EventLevel.WARNING: "finished with errors, the result is partial.",
            EventLevel.FAILED: "failed.",
        }[self.outcome]
        Logger.completed(
            self.sketch_id, {"message": f"{title} {text}"}, outcome=self.outcome
        )
