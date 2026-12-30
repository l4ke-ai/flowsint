"""The core knows nothing about the packages that are built on it."""

import re
from importlib.metadata import EntryPoint
from pathlib import Path

import pytest

import flowsint_core
from flowsint_core.core import registry

ABOVE = re.compile(
    r"^\s*(?:from|import) (flowsint_enrichers|flowsint_himera|app|tools)\b",
    re.MULTILINE,
)


def test_core_imports_no_package_above_it():
    root = Path(flowsint_core.__path__[0])
    found = {
        str(path.relative_to(root)): names
        for path in root.rglob("*.py")
        if (names := ABOVE.findall(path.read_text(encoding="utf-8")))
    }
    assert found == {}


@pytest.fixture
def installed(monkeypatch):
    """The entry points of the installed packages."""
    points = []
    monkeypatch.setattr(registry, "_registry", None)
    monkeypatch.setattr(registry.metadata, "entry_points", lambda group: points)
    return points


def point(name):
    return EntryPoint(name, f"{__name__}:make", registry.ENTRY_POINT_GROUP)


REGISTRY = object()


def make():
    return REGISTRY


def test_registry_is_found_by_its_entry_point(installed):
    installed.append(point("one"))

    assert registry.get_registry() is REGISTRY


@pytest.mark.parametrize("names", [[], ["one", "two"]])
def test_there_must_be_one_registry(installed, names):
    installed.extend(point(name) for name in names)

    with pytest.raises(RuntimeError, match="uv sync"):
        registry.get_registry()
