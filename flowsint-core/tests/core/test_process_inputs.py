"""Each input goes through scan() and postprocess() on its own."""

from typing import Any, List
from unittest.mock import MagicMock

import pytest

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import LoggerSingleton
from flowsint_types.domain import Domain


class Mirror(Enricher):
    """Finds "www.<domain>", links every result to every input."""

    InputType = Domain
    OutputType = Domain
    failing: tuple[str, ...] = ()

    def __init__(self) -> None:
        super().__init__("s", "scan", graph_service=MagicMock())
        self.calls: List[List[str]] = []
        self.links: List[tuple[str, str]] = []

    @classmethod
    def name(cls) -> str:
        return "mirror"

    @classmethod
    def category(cls) -> str:
        return "Test"

    @classmethod
    def key(cls) -> str:
        return "domain"

    async def scan(self, data: List[Any]) -> List[Any]:
        self.calls.append([d.domain for d in data])
        for domain in data:
            if domain.domain in self.failing:
                raise RuntimeError(f"no answer for {domain.domain}")
        return [Domain(domain=f"www.{d.domain}") for d in data]

    def postprocess(self, results: List[Any], input_data: Any = None) -> List[Any]:
        self.links += [(d.domain, r.domain) for d in input_data for r in results]
        return results


@pytest.fixture
def log(monkeypatch):
    records: List[tuple[str, str]] = []
    monkeypatch.setattr(
        LoggerSingleton,
        "_log",
        lambda self, sketch, level, content: records.append(
            (level.value, content["message"])
        ),
    )
    monkeypatch.setattr(
        "flowsint_core.tasks.event.emit_status_event_task.apply", lambda **kwargs: None
    )
    return records


ONE, TWO = "one.com", "two.com"


@pytest.mark.asyncio
async def test_results_are_linked_only_to_their_own_input(log):
    enricher = Mirror()

    results = await enricher.execute([ONE, TWO])

    assert [r.domain for r in results] == ["www.one.com", "www.two.com"]
    assert enricher.links == [(ONE, "www.one.com"), (TWO, "www.two.com")]
    assert log[-1] == ("COMPLETED", "Enricher mirror finished.")


@pytest.mark.asyncio
async def test_failed_input_is_logged_and_does_not_stop_the_others(log):
    enricher = Mirror()
    enricher.failing = (ONE,)

    results = await enricher.execute([ONE, TWO])

    assert [r.domain for r in results] == ["www.two.com"]
    assert enricher.links == [(TWO, "www.two.com")]
    assert [m for level, m in log if level == "FAILED"] == [
        "Enricher mirror failed for one.com: no answer for one.com"
    ]
    assert log[-1] == (
        "WARNING",
        "Enricher mirror finished with errors, the result is partial.",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("inputs", [[ONE], [ONE, TWO]])
async def test_run_fails_if_every_input_has_failed(log, inputs):
    enricher = Mirror()
    enricher.failing = (ONE, TWO)

    assert await enricher.execute(inputs) == []

    assert log[-2:] == [
        ("FAILED", f"Enricher mirror errored: no answer for {inputs[-1]}"),
        ("FAILED", "Enricher mirror failed."),
    ]


@pytest.mark.asyncio
async def test_enricher_can_take_all_inputs_at_once(log):
    enricher = Mirror()
    enricher.takes_all_inputs = True

    await enricher.execute([ONE, TWO])

    assert enricher.calls == [[ONE, TWO]]


@pytest.mark.asyncio
async def test_empty_result_is_not_a_failure(log):
    assert await Mirror().execute([]) == []

    assert log[-1] == ("COMPLETED", "Enricher mirror finished, nothing found.")
