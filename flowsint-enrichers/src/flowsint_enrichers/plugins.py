"""Load explicitly enabled, installed enricher packages through entry points."""

import inspect
import os
import re
from importlib import metadata
from typing import TYPE_CHECKING

from flowsint_core.core.enricher_base import Enricher
from flowsint_types import FlowsintType

if TYPE_CHECKING:
    from .registry import EnricherRegistry

API_VERSION = 1
ENTRY_POINT_GROUP = "flowsint.enrichers.v1"


class PluginLoadError(RuntimeError):
    """An enabled plugin is missing, incompatible or cannot be registered."""


def load_external_enrichers(
    registry: "EnricherRegistry", enabled: list[str] | None = None
) -> None:
    """Load module providers once per registry; reject all name collisions.

    A provider exports API_VERSION = 1 and get_enrichers(), returning concrete
    Enricher classes. Classes must not use global registration decorators.
    Installation alone does not activate a plugin: enable its entry point name
    in FLOWSINT_ENRICHER_PLUGINS (comma separated) in both API and workers.
    """
    if enabled is None:
        enabled = [
            name.strip()
            for name in os.getenv("FLOWSINT_ENRICHER_PLUGINS", "").split(",")
            if name.strip()
        ]
    names = sorted(set(enabled) - registry._loaded_plugins)
    if not names:
        return

    available: dict[str, list[metadata.EntryPoint]] = {}
    for entry_point in metadata.entry_points(group=ENTRY_POINT_GROUP):
        available.setdefault(entry_point.name, []).append(entry_point)
    for name in names:
        matches = available.get(name, [])
        if len(matches) != 1:
            raise PluginLoadError(
                f"Plugin {name!r} requires exactly one installed entry point "
                f"in {ENTRY_POINT_GROUP}; found {len(matches)}"
            )

    # Validate the full batch before mutating the registry. A failed provider
    # must not leave a partially registered batch or overwrite built-ins.
    staged: dict[str, type[Enricher]] = {}
    for name in names:
        try:
            provider = available[name][0].load()
            if (
                type(provider.API_VERSION) is not int
                or provider.API_VERSION != API_VERSION
            ):
                raise ValueError("incompatible plugin API")
            classes = tuple(provider.get_enrichers())
            if not classes:
                raise ValueError("empty provider")
            for cls in classes:
                if (
                    not inspect.isclass(cls)
                    or not issubclass(cls, Enricher)
                    or inspect.isabstract(cls)
                ):
                    raise TypeError("expected a concrete Enricher subclass")
                for schema in (cls.InputType, cls.OutputType):
                    if not inspect.isclass(schema) or not issubclass(
                        schema, FlowsintType
                    ):
                        raise TypeError("expected FlowsintType schemas")
                enricher_name = cls.name()
                if not isinstance(enricher_name, str) or not re.fullmatch(
                    r"[a-z][a-z0-9_]*", enricher_name
                ):
                    raise ValueError("invalid enricher name")
                if registry.enricher_exists(enricher_name) or enricher_name in staged:
                    raise ValueError("duplicate enricher name")
                staged[enricher_name] = cls
        except Exception as exc:
            # Provider exceptions may contain credentials or response bodies.
            raise PluginLoadError(
                f"Cannot load plugin {name!r} for API v{API_VERSION}: {type(exc).__name__}"
            ) from None

    for cls in staged.values():
        registry.register(cls)
    registry._loaded_plugins.update(names)
