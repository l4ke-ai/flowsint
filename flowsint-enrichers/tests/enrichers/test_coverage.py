"""Every registered enricher needs tests/enrichers/test_<enricher name>.py.

Near-identical enrichers may share a module that lists their names in COVERS.
"""

import importlib
import json
import re
from pathlib import Path

import flowsint_enrichers
from flowsint_enrichers import ENRICHER_REGISTRY

HERE = Path(__file__).parent


def registered():
    return {e["name"] for e in ENRICHER_REGISTRY.list()}


def with_tests():
    names = set()
    for path in HERE.glob("test_*.py"):
        if re.search(r"\b(run_pipeline|scan)\(", path.read_text()):
            module = importlib.import_module(f"tests.enrichers.{path.stem}")
            names |= set(getattr(module, "COVERS", [path.stem.removeprefix("test_")]))
    return names


def test_every_enricher_has_tests():
    missing = registered() - with_tests()
    assert not missing, f"add tests/enrichers/test_<name>.py for: {sorted(missing)}"


def test_every_enricher_module_is_loaded():
    """load_all_enrichers() only prints a warning when an import fails, so a
    broken module would silently drop its enricher from the application."""
    package = Path(flowsint_enrichers.__path__[0])
    declared = {
        ".".join(path.relative_to(package.parent).with_suffix("").parts)
        for path in package.rglob("*.py")
        if re.search(r"^@flowsint_enricher\b", path.read_text(), re.MULTILINE)
    }
    assert declared == {e["module"] for e in ENRICHER_REGISTRY.list()}


def test_every_enricher_and_parameter_has_a_russian_name():
    app = HERE.parents[2] / "flowsint-app/src/locales/ru.json"
    names = json.loads(app.read_text(encoding="utf-8"))
    expected = set()
    for enricher in ENRICHER_REGISTRY.list():
        expected.add(f"enricher:{enricher['name']}")
        expected |= {f"param:{p['name']}" for p in enricher["params_schema"]}
    missing = expected - names.keys()
    assert not missing, f"add to flowsint-app/src/locales/ru.json: {sorted(missing)}"
