"""Read a Himera Search report (PDF) into the graph with a language model.

The analysis is the one of the import panel, see docs/himera-import.md. A PDF
already analysed in this sketch is not paid for again. Only confirmed
relationships are written: the panel is the place to choose among the others.
"""

import asyncio
from typing import Any, Dict, List, Optional
from uuid import UUID

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_core.core.postgre_db import SessionLocal
from flowsint_core.core.services.himera_import_service import (
    MAX_PDF_BYTES,
    create_himera_import_service,
)
from flowsint_core.himera.importer import entity_to_type, report_key
from flowsint_core.himera.schemas import (
    EntityType,
    HimeraExtractionResult,
    SubjectLink,
)
from flowsint_enrichers.input_files import input_dir, resolve_input_file
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.file import File
from flowsint_types.individual import Individual


@flowsint_enricher
class FileToHimeraReport(Enricher):
    """[Himera] Read people, contacts and records from a Himera Search PDF. The text of the report is sent to OpenRouter."""

    InputType = File
    OutputType = Individual

    @classmethod
    def name(cls) -> str:
        return "file_to_himera_report"

    @classmethod
    def category(cls) -> str:
        return "File"

    @classmethod
    def key(cls) -> str:
        return "filename"

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        """Give the subjects of the reports: other people in them are candidates."""
        subjects: List[OutputType] = []
        for file in data:
            path = resolve_input_file(
                file, input_dir(), self.sketch_id, {".pdf"}, MAX_PDF_BYTES, "report"
            )
            pdf = await asyncio.to_thread(path.read_bytes)
            subjects.extend(await self._import(file, pdf))
        return subjects

    async def _import(self, file: File, pdf: bytes) -> List[Individual]:
        # The import belongs to a user: with their rights and their OpenRouter key
        owner_id: Optional[UUID] = getattr(self.vault, "owner_id", None)
        if owner_id is None:
            raise ValueError("the user who launched the enricher is not known")
        Logger.info(
            self.sketch_id,
            {"message": f"[Himera] {file.filename}: the analysis takes a few minutes."},
        )
        with SessionLocal() as db:
            row, summary = await create_himera_import_service(db).import_pdf(
                UUID(self.sketch_id), owner_id, file.filename, pdf, self._graph_service
            )
            result = HimeraExtractionResult.model_validate(row.result)
        self._report(file, result, summary)

        key = report_key(result)
        subjects = [
            person
            for entity in result.entities
            if entity.type == EntityType.INDIVIDUAL
            and entity.subject_link == SubjectLink.SUBJECT
            and isinstance(person := entity_to_type(entity, key), Individual)
        ]
        for person in subjects:
            self.create_relationship(person, file, "EXTRACTED_FROM")
        return subjects

    def _report(
        self, file: File, result: HimeraExtractionResult, summary: Dict[str, Any]
    ) -> None:
        for error in summary["errors"]:
            Logger.error(self.sketch_id, {"message": f"[Himera] {error}"})
        self.log_graph_message(
            f"[Himera] {file.filename}: {summary['nodes_written']} nodes, "
            f"{summary['edges_written']} relationships"
        )
        left_out = len(result.ambiguous_relationships) + len(result.unverified_entities)
        if left_out:
            Logger.warn(
                self.sketch_id,
                {
                    "message": f"[Himera] {left_out} doubtful findings are not added. "
                    "To look through them, open the same PDF in the import panel."
                },
            )


# Make types available at module level for easy access
InputType = FileToHimeraReport.InputType
OutputType = FileToHimeraReport.OutputType
