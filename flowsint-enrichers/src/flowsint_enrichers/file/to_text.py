"""The text of a PDF, a scan or a photo, page by page, with a local Tesseract.

Text that a PDF already has is taken as it is. The file goes nowhere.
Why Tesseract: docs/ocr-comparison.md. How to use it: docs/file-text-enricher.md.
"""

import asyncio
import csv
import hashlib
import io
import os
import statistics
import subprocess
import threading
from pathlib import Path
from typing import Any, Dict, Iterator, List, NamedTuple, Optional

import pypdfium2
from PIL import Image, ImageOps

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_enrichers.input_files import (
    InputFileError,
    input_dir,
    resolve_input_file,
)
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.document import Document
from flowsint_types.file import File

SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}
MAX_FILE_BYTES = 100 * 1024 * 1024
MAX_PAGES = 100
SECONDS_PER_PAGE = 60
THREADS = 3
DOTS_PER_INCH = 200
# An A3 page with 300 dots per inch is 17 million
MAX_PIXELS = 40_000_000
# A scan may have only a stamp or a page number as its own text
MIN_OWN_TEXT = 50
# Below it half of the words may be wrong, see docs/ocr-comparison.md
LOW_CONFIDENCE = 70

# PDFium cannot be used by two threads at once, and scans run in threads
_pdfium = threading.Lock()


class Page(NamedTuple):
    text: str
    # None for the text that was already in the PDF
    confidence: Optional[float] = None


class PageError(Exception):
    """One page cannot be read, others may be."""


def recognize(image: Image.Image) -> Page:
    """What Tesseract reads and how sure it is, from 0 to 100."""
    if image.width * image.height > MAX_PIXELS:
        raise PageError("the picture is too large")
    content = io.BytesIO()
    image.convert("RGB").save(content, "PNG")
    try:
        done = subprocess.run(
            ["tesseract", "-", "-", "-l", "rus+eng", "--psm", "1", "tsv"],
            input=content.getvalue(),
            capture_output=True,
            timeout=SECONDS_PER_PAGE,
            env={**os.environ, "OMP_THREAD_LIMIT": str(THREADS)},
        )
    except FileNotFoundError as e:
        raise InputFileError("Tesseract is not installed") from e
    except subprocess.TimeoutExpired as e:
        raise PageError(f"not finished in {SECONDS_PER_PAGE} seconds") from e
    if done.returncode:
        raise PageError(f"Tesseract failed with code {done.returncode}")
    return from_table(done.stdout.decode("utf-8", "replace"))


def from_table(table: str) -> Page:
    """The words of Tesseract put back into lines and paragraphs."""
    text, confidences, place = "", [], None
    for row in csv.DictReader(
        io.StringIO(table), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        word = (row["text"] or "").strip()
        if not word:
            continue
        paragraph, line = (row["block_num"], row["par_num"]), row["line_num"]
        if place:
            same_line = place == (paragraph, line)
            text += " " if same_line else "\n" if place[0] == paragraph else "\n\n"
        text += word
        place = (paragraph, line)
        confidences.append(float(row["conf"]))
    return Page(text, statistics.mean(confidences) if confidences else 0.0)


def read_pdf_page(pdf: pypdfium2.PdfDocument, number: int) -> Page:
    with _pdfium:
        page = pdf[number]
        own = page.get_textpage().get_text_bounded().replace("\r\n", "\n").strip()
        if len("".join(own.split())) >= MIN_OWN_TEXT:
            return Page(own)
        width, height = page.get_size()
        scale = DOTS_PER_INCH / 72
        if width * height * scale**2 > MAX_PIXELS:
            raise PageError("the page is too large")
        image = page.render(scale=scale).to_pil()
    found = recognize(image)
    return found if len(found.text) > len(own) else Page(own)


class Pages:
    """The pages of a PDF or of a picture."""

    def __init__(self, path: Path) -> None:
        try:
            if path.suffix.lower() == ".pdf":
                with _pdfium:
                    self._pdf = pypdfium2.PdfDocument(path)
                    self.count = len(self._pdf)
            else:
                self._pdf = None
                self._image = Image.open(path)
                self.count = getattr(self._image, "n_frames", 1)
        except pypdfium2.PdfiumError as e:
            password = "password" in str(e).lower()
            raise InputFileError(
                "the PDF needs a password" if password else "the PDF is damaged"
            ) from e
        except (OSError, Image.DecompressionBombError) as e:
            raise InputFileError("the picture is damaged or too large") from e

    def read(self, number: int) -> Page:
        if self._pdf:
            return read_pdf_page(self._pdf, number)
        try:
            self._image.seek(number)
            # Phones turn the picture only in its EXIF
            return recognize(ImageOps.exif_transpose(self._image))
        except OSError as e:
            raise PageError("the picture is damaged") from e

    def close(self) -> None:
        if self._pdf:
            with _pdfium:
                self._pdf.close()
        else:
            self._image.close()


def describe(page: Page) -> str:
    if page.confidence is None:
        return "текст из файла"
    return f"распознано, уверенность {round(page.confidence)} из 100"


def to_document(
    file: File, sha256: str, count: int, pages: Dict[int, Page]
) -> Document:
    recognized = any(page.confidence is not None for page in pages.values())
    return Document(
        nodeKey=f"text:{sha256}",
        title=f"{file.filename} (текст)",
        doc_type="text",
        page_count=count,
        text="\n\n".join(  # type: ignore[call-arg]  # extra fields
            f"[Страница {number}]\n{page.text}" for number, page in pages.items()
        ),
        pages=[f"{number}: {describe(page)}" for number, page in pages.items()],
        ocr="Tesseract, rus+eng, --psm 1" if recognized else None,
    )


@flowsint_enricher
class FileToText(Enricher):
    """[Tesseract] Read the text of a PDF, a scan or a photo in Russian or English. Check names and numbers with the file."""

    InputType = File
    OutputType = Document

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(params_schema=self.get_params_schema(), **kwargs)

    @classmethod
    def name(cls) -> str:
        return "file_to_text"

    @classmethod
    def category(cls) -> str:
        return "File"

    @classmethod
    def key(cls) -> str:
        return "filename"

    @classmethod
    def get_params_schema(cls) -> List[Dict[str, Any]]:
        return [
            {
                "name": "max_pages",
                "type": "number",
                "description": f"How many first pages to read, up to {MAX_PAGES}.",
                "required": False,
                "default": "20",
            }
        ]

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        limit = int(self.params.get("max_pages") or 20)
        if not 1 <= limit <= MAX_PAGES:
            raise ValueError(f"max_pages must be from 1 to {MAX_PAGES}")
        results = [await self._read(file, limit) for file in data]
        return [document for document in results if document]

    async def _read(self, file: File, limit: int) -> Optional[Document]:
        path = resolve_input_file(
            file, input_dir(), self.sketch_id, SUFFIXES, MAX_FILE_BYTES, "file"
        )
        sha256 = hashlib.sha256(await asyncio.to_thread(path.read_bytes)).hexdigest()
        source = await asyncio.to_thread(Pages, path)
        pages: Dict[int, Page] = {}
        failed: Dict[int, str] = {}
        try:
            for number in range(1, min(source.count, limit) + 1):
                try:
                    # Page by page in a thread, so that the scan can be stopped
                    pages[number] = await asyncio.to_thread(source.read, number - 1)
                except PageError as error:
                    failed[number] = str(error)
        finally:
            source.close()
        if not pages:
            raise InputFileError(f"no page could be read: {failed.get(1)}")
        for problem in self._problems(source.count, limit, pages, failed):
            Logger.warn(
                self.sketch_id, {"message": f"[Tesseract] {file.filename}: {problem}"}
            )
        if not any(page.text for page in pages.values()):
            return None
        document = to_document(file, sha256, source.count, pages)
        self.create_node(file)
        self.create_node(document)
        self.create_relationship(file, document, "HAS_TEXT")
        # Only the counts: the text may have personal data
        self.log_graph_message(
            f"[Tesseract] {file.filename}: {len(pages)} pages of {source.count} are read"
        )
        return document

    @staticmethod
    def _problems(
        count: int, limit: int, pages: Dict[int, Page], failed: Dict[int, str]
    ) -> Iterator[str]:
        if count > limit:
            yield f"only the first {limit} pages of {count} are read"
        for number, reason in failed.items():
            yield f"page {number} is not read: {reason}"
        for number, page in pages.items():
            if not page.text:
                yield f"no text is found on page {number}"
            elif page.confidence is not None and page.confidence < LOW_CONFIDENCE:
                yield f"page {number} is hard to read, there are probably many mistakes"


# Make types available at module level for easy access
InputType = FileToText.InputType
OutputType = FileToText.OutputType
