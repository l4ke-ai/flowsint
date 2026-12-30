import pytest

from flowsint_core.core.registry import get_registry
from flowsint_enrichers import ENRICHER_REGISTRY


def test_enricher_registry_enricher_found():
    enricher = ENRICHER_REGISTRY.get_enricher("domain_to_ip", "123", "123")
    assert enricher.name() == "domain_to_ip"


def test_enricher_registry_enricher_not_found():
    with pytest.raises(Exception) as error:
        ENRICHER_REGISTRY.get_enricher("enricher_does_not_exist", "123", "123")
        assert "not found" in str(error.value)


def test_the_core_finds_this_registry():
    assert get_registry() is ENRICHER_REGISTRY


def test_enricher_that_could_not_be_loaded_is_explained(monkeypatch):
    errors = {"flowsint_enrichers.domain.to_ip": "ImportError: no module dns"}
    monkeypatch.setattr(ENRICHER_REGISTRY, "load_errors", errors)

    with pytest.raises(ValueError, match="domain.to_ip: ImportError: no module dns"):
        ENRICHER_REGISTRY.get_enricher("enricher_does_not_exist", "123", "123")


def test_all_enrichers_are_loaded():
    assert ENRICHER_REGISTRY.load_errors == {}
