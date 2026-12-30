"""Where the enrichers come from.

The core runs enrichers but does not know the package that has them: that package
needs the core, and not the other way round. It names its registry in the entry
point group below.
"""

from importlib import metadata
from threading import Lock
from typing import TYPE_CHECKING, Any, Optional, Protocol

if TYPE_CHECKING:
    from .enricher_base import Enricher

ENTRY_POINT_GROUP = "flowsint.registry"


class EnricherSource(Protocol):
    def enricher_exists(self, name: str) -> bool: ...

    def get_enricher(
        self, name: str, sketch_id: str, scan_id: str, **kwargs: Any
    ) -> "Enricher":
        """Raises an error that tells why if there is no such enricher."""
        ...


_registry: Optional[EnricherSource] = None
_lock = Lock()


def get_registry() -> EnricherSource:
    """The registry with all the enrichers loaded."""
    global _registry
    with _lock:
        if _registry is None:
            found = list(metadata.entry_points(group=ENTRY_POINT_GROUP))
            if len(found) != 1:
                names = ", ".join(entry.value for entry in found) or "none"
                raise RuntimeError(
                    f"There must be one registry of enrichers, found: {names}. "
                    "Install the packages again: uv sync"
                )
            _registry = found[0].load()()
        return _registry
