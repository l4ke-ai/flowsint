"""Regression: a failed execute must not look like an empty successful scan."""

import asyncio
from unittest.mock import MagicMock

import pytest

from flowsint_core.core.enricher_errors import EnricherExecutionError, execution_error

from .test_enricher_base_simplified_api import MockEnricher


def test_scan_failure_propagates_without_secret_values(monkeypatch):
    monkeypatch.setattr("flowsint_core.core.enricher_base.Logger", MagicMock())
    enricher = MockEnricher(sketch_id="test", scan_id="test", graph_service=MagicMock())

    async def fail(data):
        raise RuntimeError("Authorization: Bearer private-token")

    monkeypatch.setattr(enricher, "scan", fail)
    with pytest.raises(EnricherExecutionError) as caught:
        asyncio.run(enricher.execute([]))
    assert str(caught.value) == "RuntimeError"
    assert "private-token" not in str(caught.value)


def test_successful_empty_result_is_still_success():
    enricher = MockEnricher(sketch_id="test", scan_id="test", graph_service=MagicMock())
    assert asyncio.run(enricher.execute([])) == []


def test_partial_results_survive_error_wrapping():
    results = [{"value": "already collected"}]
    error = EnricherExecutionError("TimeoutException", partial_results=results)
    assert execution_error(error) is error
    assert error.partial_results == results
    assert "Partial result" in str(error)
