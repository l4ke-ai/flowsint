"""Every registered enricher needs tests/enrichers/test_<enricher name>.py.

Near-identical enrichers may share a module that lists their names in COVERS.
"""

import importlib
import re
from pathlib import Path

import flowsint_enrichers
from flowsint_enrichers import ENRICHER_REGISTRY

HERE = Path(__file__).parent

# Enrichers still without behaviour tests: https://github.com/l4ke-ai/flowsint/issues/25
# Only remove names from here. A new enricher comes with its tests.
PENDING = {
    "cidr_to_ips",
    "domain_to_asn",
    "domain_to_subdomains",
    "ip_to_asn",
    "ip_to_ports",
    "n8n_connector",
    "org_to_asn",
    "username_to_socials_maigret",
    "username_to_socials_sherlock",
    "website_to_crawler",
    "website_to_links",
    "website_to_webtrackers",
}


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
    missing = registered() - with_tests() - PENDING
    assert not missing, f"add tests/enrichers/test_<name>.py for: {sorted(missing)}"


def test_pending_list_is_up_to_date():
    stale = PENDING & with_tests() | PENDING - registered()
    assert not stale, f"remove from PENDING: {sorted(stale)}"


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
