from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from flowsint_enrichers.email.to_domain import EmailToDomainEnricher
from flowsint_enrichers.plugins import PluginLoadError, load_external_enrichers
from flowsint_enrichers.registry import EnricherRegistry


class Example(EmailToDomainEnricher):
    @classmethod
    def name(cls):
        return "plugin_example"


@pytest.fixture
def registry():
    return EnricherRegistry()


def point(name="example", classes=(Example,), version=1):
    return SimpleNamespace(
        name=name,
        load=Mock(
            return_value=SimpleNamespace(
                API_VERSION=version, get_enrichers=lambda: classes
            )
        ),
    )


def install(monkeypatch, *points):
    monkeypatch.setattr(
        "flowsint_enrichers.plugins.metadata.entry_points", lambda **kw: points
    )


def test_disabled_plugins_are_not_imported(monkeypatch, registry):
    ep = point()
    install(monkeypatch, ep)
    monkeypatch.delenv("FLOWSINT_ENRICHER_PLUGINS", raising=False)
    load_external_enrichers(registry)
    ep.load.assert_not_called()


def test_environment_discovery_and_idempotence(monkeypatch, registry):
    ep = point()
    install(monkeypatch, ep)
    monkeypatch.setenv("FLOWSINT_ENRICHER_PLUGINS", " example,example, ")
    load_external_enrichers(registry)
    load_external_enrichers(registry)
    assert registry.enricher_exists("plugin_example")
    assert registry.list()[0]["inputs"]["type"] == "Email"
    ep.load.assert_called_once()


def test_cache_is_per_registry(monkeypatch, registry):
    ep = point()
    install(monkeypatch, ep)
    load_external_enrichers(registry, ["example"])
    other = EnricherRegistry()
    load_external_enrichers(other, ["example"])
    assert other.enricher_exists("plugin_example")
    assert ep.load.call_count == 2


@pytest.mark.parametrize("points", [(), (point(), point())])
def test_missing_or_ambiguous_entry_point(monkeypatch, registry, points):
    install(monkeypatch, *points)
    with pytest.raises(PluginLoadError, match="exactly one"):
        load_external_enrichers(registry, ["example"])


@pytest.mark.parametrize("version", [0, 2, True, "1"])
def test_incompatible_api(monkeypatch, registry, version):
    install(monkeypatch, point(version=version))
    with pytest.raises(PluginLoadError):
        load_external_enrichers(registry, ["example"])
    assert not registry._enrichers


@pytest.mark.parametrize("classes", [(), (object,), (Example, Example)])
def test_invalid_provider_is_atomic(monkeypatch, registry, classes):
    install(monkeypatch, point(classes=classes))
    with pytest.raises(PluginLoadError):
        load_external_enrichers(registry, ["example"])
    assert not registry._enrichers


def test_does_not_replace_built_in(monkeypatch, registry):
    registry.register(EmailToDomainEnricher)
    install(monkeypatch, point(classes=(Example, EmailToDomainEnricher)))
    with pytest.raises(PluginLoadError):
        load_external_enrichers(registry, ["example"])
    assert registry._enrichers == {"email_to_domain": EmailToDomainEnricher}


def test_failure_does_not_register_other_plugins(monkeypatch, registry):
    install(monkeypatch, point("a"), point("b", classes=(object,)))
    with pytest.raises(PluginLoadError):
        load_external_enrichers(registry, ["a", "b"])
    assert not registry._enrichers
    assert not registry._loaded_plugins


def test_error_does_not_expose_provider_exception(monkeypatch, registry):
    ep = point()
    ep.load.side_effect = RuntimeError("token=secret-do-not-log")
    install(monkeypatch, ep)
    with pytest.raises(PluginLoadError) as error:
        load_external_enrichers(registry, ["example"])
    assert "secret" not in str(error.value)
    assert error.value.__suppress_context__
