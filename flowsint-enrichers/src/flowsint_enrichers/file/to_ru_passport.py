"""Read a Russian internal passport from a scan with a local RussianDocsOCR service.

The service (github.com/protei300/RussianDocsOCR, ``PROCESSING_MODE=memory``) runs
next to Flowsint and keeps nothing: the scan is posted to ``/api/v1/recognize``
and only the recognised text fields come back. This enricher never asks for
images, never stores the scan and never logs field values (they are personal
data); logs carry only the document type and counts.

Safety: the service URL comes from the environment only (a user-editable param
would turn the enricher into an SSRF primitive), and the scan path must stay
inside ``RUDOCS_INPUT_DIR``.
"""

import asyncio
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import httpx

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.core.vault import VaultProtocol
from flowsint_enrichers.input_files import (
    InputFileError,
    input_dir,
    resolve_input_file,
)
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_enrichers.ru_passport_mrz import NumberCheck, check_number
from flowsint_types.file import File
from flowsint_types.identifier import Identifier
from flowsint_types.individual import Individual

DEFAULT_URL = "http://rudocs:8002"
DEFAULT_MIN_CONFIDENCE = 0.6
MAX_SCAN_BYTES = 15 * 1024 * 1024
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
PASSPORT_DOC_TYPE_PREFIX = "INTPASSPORT"
PASSPORT_SCHEME = "passport_ru"

# How often the service misreads the number: docs/ru-passport-enricher.md
NUMBER_MESSAGES = {
    NumberCheck.CONFIRMED: ". The number matches the machine-readable zone",
    NumberCheck.MISMATCH: (
        ". The number is NOT added: it differs from the machine-readable zone. "
        "Copy it from the scan"
    ),
    NumberCheck.UNCHECKED: (
        ". Compare the number with the scan: 1 is sometimes read as 4, "
        "and there is no machine-readable zone to check it"
    ),
}

_DATE_RE = re.compile(r"^(\d{2})\.(\d{2})\.(\d{4})$")


def parse_min_confidence(raw: Any) -> float:
    """Accept 0.4, "0.4" and "0,4"; anything else (or outside 0-1) is an error."""
    try:
        value = float(str(raw).strip().replace(",", "."))
    except ValueError as e:
        raise ValueError(
            f"min_confidence must be a number from 0 to 1, got {raw!r}"
        ) from e
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"min_confidence must be a number from 0 to 1, got {raw!r}")
    return value


class PassportScanError(Exception):
    """The scan cannot be read or recognised. The message never carries field values."""


@dataclass(frozen=True)
class ParsedPassport:
    individual: Optional[Individual]
    identifier: Optional[Identifier]
    skipped_low_confidence: int
    # None when there is no number. A mismatched number is not in ``identifier``.
    number_check: Optional[NumberCheck] = None


def _field_values(
    payload: Mapping[str, Any], min_confidence: float
) -> tuple[Dict[str, str], int]:
    """Map field name -> text, preferring the normalised value; drop weak fields."""
    values: Dict[str, str] = {}
    skipped = 0
    for field in payload.get("fields") or []:
        name = field.get("name")
        text = field.get("normalized") or field.get("value")
        if not name or not isinstance(text, str) or not text.strip():
            continue
        if float(field.get("conf") or 0) < min_confidence:
            skipped += 1
            continue
        values.setdefault(name, text.strip())
    return values, skipped


def _zone(payload: Mapping[str, Any]) -> Optional[str]:
    """The machine-readable zone at any confidence: its check digits say if it is right."""
    for field in payload.get("fields") or []:
        text = field.get("value")
        if field.get("name") == "MRZ" and isinstance(text, str):
            return text
    return None


def _birth_date(value: Optional[str]) -> Optional[str]:
    match = _DATE_RE.match(value or "")
    if not match:
        return None
    day, month, year = match.groups()
    return f"{year}-{month}-{day}"


def _gender(value: Optional[str]) -> Optional[str]:
    # The service returns the printed letter ("М"/"Ж"); older scans print "МУЖ."/"ЖЕН.".
    text = (value or "").strip().upper()
    if text.startswith("М"):
        return "male"
    if text.startswith("Ж"):
        return "female"
    return None


def parse_passport(
    payload: Mapping[str, Any], min_confidence: float = DEFAULT_MIN_CONFIDENCE
) -> ParsedPassport:
    """Turn a RussianDocsOCR detail response into an Individual and an Identifier.

    Raises PassportScanError when the document is not a recognised internal
    passport. Fields below ``min_confidence`` are dropped, never guessed, and so is
    a number that differs from the one in the machine-readable zone.
    """
    doc_type = str(payload.get("doc_type") or "")
    if not payload.get("recognised") or not doc_type.startswith(
        PASSPORT_DOC_TYPE_PREFIX
    ):
        raise PassportScanError(
            f"not a recognised Russian internal passport (doc_type={doc_type or 'unknown'})"
        )
    values, skipped = _field_values(payload, min_confidence)

    last = values.get("Last_name_ru")
    first = values.get("First_name_ru")
    middle = values.get("Middle_name_ru")
    individual: Optional[Individual] = None
    if last or first:
        full_name = " ".join(part for part in (last, first, middle) if part)
        individual = Individual(
            first_name=first,
            last_name=last,
            middle_name=middle,
            full_name=full_name,
            birth_date=_birth_date(values.get("Birth_date")),
            gender=_gender(values.get("Sex_ru")),  # type: ignore[arg-type]
        )

    # The service names the series+number field "Licence_number" for every
    # document type; a passport has 4 + 6 digits.
    digits = re.sub(r"\D", "", values.get("Licence_number", ""))
    identifier: Optional[Identifier] = None
    number_check: Optional[NumberCheck] = None
    if len(digits) == 10:
        number_check = check_number(digits, _zone(payload))
        # A wrong number would link the person to someone else's passport.
        if number_check is not NumberCheck.MISMATCH:
            identifier = Identifier(value=digits, scheme=PASSPORT_SCHEME, country="RU")
    return ParsedPassport(individual, identifier, skipped, number_check)


def resolve_scan_path(file: File, input_dir: str, sketch_id: str) -> Path:
    """Return the scan path, refusing anything enrichers may not read."""
    try:
        return resolve_input_file(
            file, input_dir, sketch_id, IMAGE_SUFFIXES, MAX_SCAN_BYTES, "scan"
        )
    except InputFileError as e:
        raise PassportScanError(str(e)) from e


@flowsint_enricher
class FileToRuPassport(Enricher):
    """[RussianDocsOCR] Read name, birth date and passport number from a passport scan."""

    InputType = File
    OutputType = Individual

    def __init__(
        self,
        sketch_id: Optional[str] = None,
        scan_id: Optional[str] = None,
        vault: Optional[VaultProtocol] = None,
        params: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(
            sketch_id=sketch_id,
            scan_id=scan_id,
            params_schema=self.get_params_schema(),
            vault=vault,
            params=params,
        )
        self.passport_mapping: List[tuple[File, Individual, ParsedPassport]] = []

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        return [
            {
                "name": "RUDOCS_API_KEY",
                "type": "vaultSecret",
                "description": "X-API-Key of the local RussianDocsOCR service (if it requires one).",
                "required": False,
            },
            {
                "name": "min_confidence",
                # Not "number": the UI renders it as <input type=number> with step 1,
                # which rejects 0.4. A text field takes "0.4" and "0,4".
                "type": "string",
                "description": "Drop fields recognised with lower confidence (0-1). Default: 0.6",
                "required": False,
                # Core validates every param as a string, so the default must be one.
                "default": str(DEFAULT_MIN_CONFIDENCE),
            },
        ]

    @classmethod
    def name(cls) -> str:
        return "file_to_ru_passport"

    @classmethod
    def category(cls) -> str:
        return "File"

    @classmethod
    def key(cls) -> str:
        return "filename"

    async def _recognize(self, scan: Path) -> Dict[str, Any]:
        url = (os.environ.get("RUDOCS_URL") or DEFAULT_URL).rstrip("/")
        headers: Dict[str, str] = {}
        api_key = self.get_secret("RUDOCS_API_KEY", os.environ.get("RUDOCS_API_KEY"))
        if api_key:
            headers["X-API-Key"] = str(api_key)
        content = await asyncio.to_thread(scan.read_bytes)
        try:
            # trust_env=False: a local service must never go through a system proxy.
            async with httpx.AsyncClient(trust_env=False, timeout=120) as client:
                response = await client.post(
                    f"{url}/api/v1/recognize",
                    files={"file": (f"scan{scan.suffix.lower()}", content)},
                    headers=headers,
                )
        except httpx.HTTPError as e:
            raise PassportScanError(
                f"RussianDocsOCR service unreachable: {type(e).__name__}"
            ) from e
        if response.status_code != 200:
            raise PassportScanError(
                f"RussianDocsOCR service returned HTTP {response.status_code}"
            )
        try:
            body = response.json()
        except ValueError as e:
            raise PassportScanError("RussianDocsOCR returned a non-JSON body") from e
        if not isinstance(body, dict):
            raise PassportScanError("RussianDocsOCR returned an unexpected body")
        return body

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        results: List[OutputType] = []
        self.passport_mapping = []
        directory = input_dir()
        # A bad value raises: execute() logs "errored: ..." where the user sees it.
        min_confidence = parse_min_confidence(
            self.params.get("min_confidence", DEFAULT_MIN_CONFIDENCE)
        )
        for file in data:
            try:
                scan = resolve_scan_path(file, directory, self.sketch_id)
                parsed = parse_passport(await self._recognize(scan), min_confidence)
            except PassportScanError as e:
                Logger.error(
                    self.sketch_id,
                    {"message": f"(FileToRuPassport) {file.filename}: {e}"},
                )
                continue
            if parsed.individual is None:
                Logger.warn(
                    self.sketch_id,
                    {
                        "message": f"(FileToRuPassport) {file.filename}: no name "
                        f"fields above confidence {min_confidence}"
                    },
                )
                continue
            Logger.info(
                self.sketch_id,
                {
                    "message": f"(FileToRuPassport) {file.filename}: read passport, "
                    f"identifier={'yes' if parsed.identifier else 'no'}, "
                    f"number={parsed.number_check.value if parsed.number_check else 'none'}, "
                    f"low-confidence fields dropped={parsed.skipped_low_confidence}"
                },
            )
            results.append(parsed.individual)
            self.passport_mapping.append((file, parsed.individual, parsed))
        return results

    def postprocess(
        self, results: List[OutputType], input_data: Optional[List[InputType]] = None
    ) -> List[OutputType]:
        if not self._graph_service:
            return results
        for file, individual, parsed in self.passport_mapping:
            identifier = parsed.identifier
            self.create_node(file)
            self.create_node(individual)
            self.create_relationship(individual, file, "EXTRACTED_FROM")
            if identifier is not None:
                self.create_node(identifier)
                self.create_relationship(individual, identifier, "HAS_IDENTIFIER")
            message = f"(FileToRuPassport) passport data of {file.filename} added to the graph"
            if parsed.number_check is not None:
                message += NUMBER_MESSAGES[parsed.number_check]
            self.log_graph_message(message)
        return results


InputType = FileToRuPassport.InputType
OutputType = FileToRuPassport.OutputType
