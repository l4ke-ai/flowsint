"""Opt-in integration test of file_to_ru_passport against a running RussianDocsOCR.

Uses the anonymised samples shipped with RussianDocsOCR, never real documents.

    AUTH_SECRET=ci-only-dummy-secret REDIS_URL=redis://127.0.0.1:6379/0 \
    RUDOCS_LIVE_TEST=1 RUDOCS_URL=http://127.0.0.1:8002 RUDOCS_API_KEY=<key> \
    RUDOCS_SAMPLES=/path/to/RussianDocsOCR/samples \
      uv run --package flowsint-enrichers pytest flowsint-enrichers/tests/integration -q

Skipped unless RUDOCS_LIVE_TEST=1 and the service answers on /health.
Assertions are structural: the sample's values come from OCR, not from us.
"""

import os
import re
import shutil
from pathlib import Path

import httpx
import pytest

from flowsint_enrichers.file.to_ru_passport import FileToRuPassport
from flowsint_enrichers.ru_passport_mrz import NumberCheck
from flowsint_types.file import File

PASSPORT_SAMPLE = "INTPASSPORT_2011/6_CR_INTPASSPORT_2011.jpg"
OTHER_SAMPLE = "DL_2011/1_CR_DL_2010.jpg"
# An invented passport with a machine-readable zone, next to the samples
ZONE_SAMPLE = "../conformance/material/INTPASSPORT_2011/synth_01_INTPASSPORT_2011.jpg"


def _skip_reason() -> str | None:
    if os.environ.get("RUDOCS_LIVE_TEST") != "1":
        return "set RUDOCS_LIVE_TEST=1 to run against a local RussianDocsOCR service"
    samples = os.environ.get("RUDOCS_SAMPLES")
    if not samples or not (Path(samples) / PASSPORT_SAMPLE).is_file():
        return "set RUDOCS_SAMPLES to the RussianDocsOCR samples directory"
    url = (os.environ.get("RUDOCS_URL") or "http://rudocs:8002").rstrip("/")
    try:
        with httpx.Client(trust_env=False, timeout=3) as client:
            if client.get(f"{url}/health").status_code != 200:
                return f"RussianDocsOCR at {url} is not healthy"
    except httpx.HTTPError as exc:
        return f"RussianDocsOCR is not reachable at {url}: {exc}"
    return None


_SKIP = _skip_reason()

pytestmark = [
    pytest.mark.skipif(_SKIP is not None, reason=_SKIP or ""),
    pytest.mark.asyncio,
]


@pytest.fixture
def scans(tmp_path, monkeypatch):
    """Copy the samples into an isolated input dir, as the enricher requires."""
    samples = Path(os.environ["RUDOCS_SAMPLES"])
    for name in (PASSPORT_SAMPLE, OTHER_SAMPLE):
        source = samples / name
        if source.is_file():
            shutil.copy(source, tmp_path / source.name)
    monkeypatch.setenv("RUDOCS_INPUT_DIR", str(tmp_path))
    return tmp_path


def enricher() -> FileToRuPassport:
    return FileToRuPassport(sketch_id="s", scan_id="t", params={})


async def test_passport_sample_becomes_individual_and_identifier(scans):
    file = File(filename=Path(PASSPORT_SAMPLE).name)
    instance = enricher()
    results = await instance.scan([file])

    assert len(results) == 1
    person = results[0]
    assert person.last_name and person.first_name
    assert person.full_name.startswith(person.last_name)
    assert person.birth_date and re.fullmatch(r"\d{4}-\d{2}-\d{2}", person.birth_date)
    assert person.gender in {"male", "female"}

    (_, _, parsed) = instance.passport_mapping[0]
    identifier = parsed.identifier
    assert identifier is not None
    assert re.fullmatch(r"\d{10}", identifier.value)
    assert (identifier.scheme, identifier.country) == ("passport_ru", "RU")


async def test_number_is_confirmed_by_the_machine_readable_zone(scans):
    source = Path(os.environ["RUDOCS_SAMPLES"]) / ZONE_SAMPLE
    if not source.is_file():
        pytest.skip("the sample with a machine-readable zone is not available")
    shutil.copy(source, scans / "zone.jpg")
    instance = enricher()
    assert len(await instance.scan([File(filename="zone.jpg")])) == 1
    (_, _, parsed) = instance.passport_mapping[0]
    assert parsed.number_check is NumberCheck.CONFIRMED
    assert parsed.identifier is not None


async def test_driving_licence_sample_is_not_read_as_a_passport(scans):
    name = Path(OTHER_SAMPLE).name
    if not (scans / name).is_file():
        pytest.skip("driving licence sample is not available")
    assert await enricher().scan([File(filename=name)]) == []


async def test_strict_confidence_drops_weak_fields(scans, monkeypatch):
    file = File(filename=Path(PASSPORT_SAMPLE).name)
    lenient = await enricher().scan([file])
    strict = await FileToRuPassport(
        sketch_id="s", scan_id="t", params={"min_confidence": 0.999}
    ).scan([file])
    assert lenient and strict == []


async def test_file_outside_input_dir_is_not_sent(scans, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "scan.jpg"
    shutil.copy(next(scans.glob("*INTPASSPORT_2011*")), outside)
    file = File(filename="scan.jpg", path=str(outside))
    assert await enricher().scan([file]) == []
