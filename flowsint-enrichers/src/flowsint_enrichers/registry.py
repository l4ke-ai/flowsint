"""
This module provides an automatic enricher registration system using decorators.
All Enricher subclasses can be decorated with @flowsint_enricher to automatically
register themselves in the global ENRICHER_REGISTRY.

Auto-discovery is performed by calling load_all_enrichers() which imports all modules
in the flowsint_enrichers package, triggering the @flowsint_enricher decorators.
"""

import importlib
import inspect
import logging
import os
import sys
from typing import Any, Dict, List, Optional, Type, TypeVar

from flowsint_core.core.enricher_base import Enricher

logger = logging.getLogger(__name__)

E = TypeVar("E", bound=Enricher)


class EnricherRegistry:
    """
    Global registry for Flowsint enrichers.
    Stores mappings: enricher name -> enricher class
    """

    def __init__(self) -> None:
        self._enrichers: Dict[str, Type[Enricher]] = {}
        self._loaded_plugins: set[str] = set()
        # Modules of this package that could not be imported, and why
        self.load_errors: Dict[str, str] = {}

    def register(self, enricher_class: Type[E]) -> Type[E]:
        """
        Register an enricher in the registry.
        Args:
            enricher_class: The enricher class to register
        Returns:
            The same class (for use as a decorator)
        """
        self._enrichers[enricher_class.name()] = enricher_class
        return enricher_class

    def enricher_exists(self, name: str) -> bool:
        return name in self._enrichers

    def why_missing(self, name: str) -> str:
        """The message for a user who asks for an enricher that is not there."""
        message = f"Enricher '{name}' not found in registry"
        if self.load_errors:
            message += ". Some could not be loaded, it may be among them: " + "; ".join(
                f"{module}: {error}" for module, error in self.load_errors.items()
            )
        return message

    def get_enricher(
        self, name: str, sketch_id: str, scan_id: str, **kwargs: Any
    ) -> Enricher:
        if name not in self._enrichers:
            raise ValueError(self.why_missing(name))
        return self._enrichers[name](sketch_id=sketch_id, scan_id=scan_id, **kwargs)

    def _create_enricher_metadata(self, enricher: Type[Enricher]) -> Dict[str, str]:
        """Helper method to create enricher metadata dictionary."""
        return {
            "class_name": enricher.__name__,
            "name": enricher.name(),
            "module": enricher.__module__,
            "description": enricher.__doc__,
            "documentation": inspect.cleandoc(enricher.documentation()),
            "category": enricher.category(),
            "inputs": enricher.input_schema(),
            "outputs": enricher.output_schema(),
            "params": {},
            "params_schema": enricher.get_params_schema(),
            "required_params": enricher.required_params(),
            "icon": enricher.icon(),
        }

    def list(
        self, exclude: Optional[List[str]] = None, wobbly_type: Optional[bool] = False
    ) -> List[Dict[str, Any]]:
        if exclude is None:
            exclude = []
        return sorted(
            [
                {
                    **self._create_enricher_metadata(enricher),
                    "wobblyType": wobbly_type,
                }
                for enricher in self._enrichers.values()
                if enricher.name() not in exclude
            ],
            key=lambda item: item["name"],
        )

    def list_by_categories(self) -> Dict[str, List[Dict[str, str]]]:
        enrichers_by_category: Dict[str, List[Dict[str, str]]] = {}

        for enricher in self._enrichers.values():
            category = enricher.category()
            enrichers_by_category.setdefault(category, []).append(
                self._create_enricher_metadata(enricher)
            )

        for items in enrichers_by_category.values():
            items.sort(key=lambda x: x["name"])

        return {
            category: enrichers_by_category[category]
            for category in sorted(enrichers_by_category.keys())
        }

    def list_by_input_type(
        self, input_type: str, exclude: Optional[List[str]] = None
    ) -> List[Dict[str, str]]:
        if exclude is None:
            exclude = []
        input_type_lower = input_type.lower()
        if input_type_lower == "any":
            items = [
                self._create_enricher_metadata(enricher)
                for enricher in self._enrichers.values()
                if enricher.name() not in exclude
            ]
        else:
            items = [
                self._create_enricher_metadata(enricher)
                for enricher in self._enrichers.values()
                if enricher.input_schema()["type"].lower() in ("any", input_type_lower)
                and enricher.name() not in exclude
            ]
        items.sort(key=lambda x: x["name"])

        return items


# Global enricher registry instance
ENRICHER_REGISTRY = EnricherRegistry()


def flowsint_enricher(cls: Type[E]) -> Type[E]:
    """
    Decorator to automatically register an Enricher subclass.

    Usage:
        @flowsint_enricher
        class SubdomainEnricher(Enricher):
            InputType = Domain
            OutputType = Domain
            ...

    This will automatically register the enricher in ENRICHER_REGISTRY with
    the name returned by enricher_class.name()

    Args:
        cls: The enricher class to register

    Returns:
        The same class (unmodified)
    """
    return ENRICHER_REGISTRY.register(cls)


# Auto-discovery cache
_enrichers_loaded = False


def load_all_enrichers() -> None:
    """
    Automatically discover and import all enricher modules in the flowsint_enrichers package.

    This function uses importlib to dynamically import all Python modules in the
    flowsint_enrichers package (including subdirectories), which triggers the
    @flowsint_enricher decorators and registers all enrichers in ENRICHER_REGISTRY.

    Features:
    - Only imports modules once (cached via _enrichers_loaded flag)
    - Ignores private modules (starting with _)
    - Only imports .py files
    - Recursively scans subdirectories (domain/, ip/, etc.) even without __init__.py
    - Uses os.walk for comprehensive discovery

    This function is idempotent - calling it multiple times is safe and efficient.
    """
    global _enrichers_loaded

    # Early return if already loaded
    if _enrichers_loaded:
        from .plugins import load_external_enrichers

        load_external_enrichers(ENRICHER_REGISTRY)
        return

    try:
        # Get the flowsint_enrichers package
        import flowsint_enrichers

        package = flowsint_enrichers
    except ImportError:
        # Package not available - skip auto-discovery
        logger.error("The package flowsint_enrichers is not found")
        _enrichers_loaded = True
        return

    # Get the root path of the enrichers package
    package_path = package.__path__[0]
    package_name = package.__name__

    # Walk through all directories and files
    for root, dirs, files in os.walk(package_path):
        # Skip __pycache__ directories
        dirs[:] = [d for d in dirs if not d.startswith("__pycache__")]

        # Calculate the module prefix for this directory
        rel_path = os.path.relpath(root, package_path)
        if rel_path == ".":
            module_prefix = package_name
        else:
            # Convert path separators to dots for module names
            module_parts = rel_path.replace(os.sep, ".")
            module_prefix = f"{package_name}.{module_parts}"

        # Import all Python files in this directory
        for filename in files:
            # Skip non-Python files and private files
            if not filename.endswith(".py") or filename.startswith("_"):
                continue

            # Build the full module name
            module_basename = filename[:-3]  # Remove .py extension
            module_name = f"{module_prefix}.{module_basename}"

            # Skip if already imported
            if module_name in sys.modules:
                continue

            # Import the module to trigger @flowsint_enricher decorators
            try:
                importlib.import_module(module_name)
            except Exception as e:
                # One broken module, for example because of a new version of a
                # library, must not stop the others. get_enricher() tells about it.
                ENRICHER_REGISTRY.load_errors[module_name] = f"{type(e).__name__}: {e}"
                logger.exception("Enrichers of %s are not available", module_name)

    # Mark as loaded
    _enrichers_loaded = True

    from .plugins import load_external_enrichers

    load_external_enrichers(ENRICHER_REGISTRY)


def get_registry() -> EnricherRegistry:
    """The entry point through which flowsint-core finds the enrichers."""
    load_all_enrichers()
    return ENRICHER_REGISTRY
