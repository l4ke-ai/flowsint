"""FileToMetadata on output recorded from ExifTool 13.25 for invented files."""

import hashlib
import json
import shutil
import subprocess

import pytest

from flowsint_core.core.graph import GraphSerializer
from flowsint_enrichers.file import to_metadata as mod
from flowsint_enrichers.file.to_metadata import FileToMetadata
from flowsint_enrichers.input_files import InputFileError
from flowsint_types.file import File
from tests.fakes import FakeGraph, failures, run_pipeline

CONTENT = b"content"
PHOTO = {
    "SourceFile": "/data/docs/photo.jpg",
    "ExifTool:ExifToolVersion": 13.25,
    "File:FileType": "JPEG",
    "File:MIMEType": "image/jpeg",
    "EXIF:Make": "TestCam",
    "EXIF:Model": "T-100",
    "EXIF:Software": "TestEdit 1.0",
    "EXIF:ModifyDate": "2024:05:02 10:00:00",
    "EXIF:Artist": "Выдуманный Автор",
    "EXIF:DateTimeOriginal": "2024:05:01 12:30:00",
    "EXIF:CreateDate": "2024:05:01 12:30:00",
    "EXIF:OffsetTimeOriginal": "+03:00",
    "EXIF:SerialNumber": "SN0001",
    "Composite:SubSecDateTimeOriginal": "2024:05:01 12:30:00+03:00",
    "Composite:GPSLatitude": "+55.755800",
    "Composite:GPSLongitude": -37.617300,
}
PDF = {
    "File:FileType": "PDF",
    "File:MIMEType": "application/pdf",
    "PDF:Producer": "TestPDF",
    "PDF:Author": "Выдуманный Автор",
    "PDF:Creator": "TestWriter",
    "PDF:CreateDate": "2024:05:01 12:30:00+03:00",
    "PDF:ModifyDate": "2024:05:02 10:00:00Z",
}
DOCX = {
    "File:FileType": "DOCX",
    "File:MIMEType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "ZIP:ZipModifyDate": "2026:12:27 08:01:14",
    "XMP:Title": "",
    "XMP:Creator": "Выдуманный Автор",
    "XML:LastModifiedBy": "Второй Автор",
    "XML:CreateDate": "2024:05:01 09:30:00Z",
    "XML:Application": "Microsoft Macintosh Word",
    "XML:HeadingPairs": ["Title", 1],
}
PLAIN = {"File:FileType": "JPEG", "File:MIMEType": "image/jpeg"}


@pytest.fixture
def docs(tmp_path, monkeypatch):
    monkeypatch.setenv("RUDOCS_INPUT_DIR", str(tmp_path))
    for name in ("photo.jpg", "report.pdf", "letter.docx"):
        (tmp_path / name).write_bytes(CONTENT)
    return tmp_path


@pytest.fixture
def exiftool(monkeypatch):
    """Give what the program prints; returns the commands it was started with."""
    commands = []

    def answer(tags, code=0):
        def run(command, **kwargs):
            commands.append((command, kwargs))
            if isinstance(tags, Exception):
                raise tags
            out = tags if isinstance(tags, bytes) else json.dumps([tags]).encode()
            return subprocess.CompletedProcess(command, code, out, b"")

        monkeypatch.setattr(mod.subprocess, "run", run)
        return commands

    return answer


async def launch(*files):
    graph = FakeGraph()
    enricher = FileToMetadata("sketch", "scan", graph_service=graph)
    results = await run_pipeline(enricher, *files)
    return results, graph


def by_type(graph, name):
    return [n for n in graph.nodes if type(n).__name__ == name]


@pytest.mark.asyncio
async def test_photo(docs, exiftool):
    commands = exiftool(PHOTO)
    [file], graph = await launch(File(filename="photo.jpg"))

    assert file.file_type == "JPEG" and file.is_image and file.file_size == 7
    assert file.hash_sha256 == hashlib.sha256(CONTENT).hexdigest()
    assert file.captured_at == "2024-05-01T12:30:00+03:00"
    assert file.created_date == "2024-05-01T12:30:00"  # No zone in the file
    assert file.modified_date == "2024-05-02T10:00:00"
    assert file.camera == "TestCam T-100"
    assert file.metadata_author == "Выдуманный Автор"
    assert "EXIF:OffsetTimeOriginal: +03:00" in file.metadata
    assert not [v for v in file.metadata if v.startswith(("ExifTool", "Source"))]

    [place] = by_type(graph, "Location")
    assert (place.latitude, place.longitude) == (55.7558, -37.6173)
    [device] = by_type(graph, "Device")
    assert device.device_id == "TestCam T-100 SN0001"
    assert graph.edges == [
        ("photo.jpg", "HAS_COORDINATES", "55.755800, -37.617300"),
        ("photo.jpg", "MADE_WITH", "TestCam T-100"),
    ]
    assert not by_type(graph, "Individual")

    [(command, options)] = commands
    assert command[-1] == str(docs / "photo.jpg")
    assert command[1:3] == ["-config", ""]
    assert options["timeout"]


@pytest.mark.asyncio
async def test_the_file_stays_the_same_node(docs, exiftool):
    exiftool(PHOTO)
    source = File(filename="photo.jpg")
    [file], graph = await launch(source)
    [again], _ = await launch(file)
    keys = {GraphSerializer.node_key(f) for f in (source, file, again)}
    assert keys == {"photo.jpg"}
    assert again.model_dump() == file.model_dump()


@pytest.mark.asyncio
async def test_a_place_can_be_read_back_from_the_graph(docs, exiftool):
    exiftool(PHOTO)
    _, graph = await launch(File(filename="photo.jpg"))
    [place] = by_type(graph, "Location")
    stored = place.model_dump(exclude={"nodeLabel", "nodeKey"})
    read = GraphSerializer.parse_flowsint_type(stored, "location")
    assert read.nodeLabel == place.nodeLabel


@pytest.mark.asyncio
async def test_pdf_and_office_file(docs, exiftool):
    exiftool(PDF)
    [pdf], graph = await launch(File(filename="report.pdf"))
    assert pdf.created_date == "2024-05-01T12:30:00+03:00"
    assert pdf.modified_date == "2024-05-02T10:00:00Z"
    assert (pdf.metadata_author, pdf.software) == ("Выдуманный Автор", "TestWriter")
    assert not hasattr(pdf, "captured_at") and not graph.edges

    exiftool(DOCX)
    [docx], _ = await launch(File(filename="letter.docx"))
    assert docx.last_modified_by == "Второй Автор"
    assert docx.created_date == "2024-05-01T09:30:00Z"
    assert docx.modified_date is None  # Not the date of the archive
    assert 'XML:HeadingPairs: ["Title", 1]' in docx.metadata
    assert not [v for v in docx.metadata if v.startswith("XMP:Title")]


@pytest.mark.asyncio
async def test_file_without_metadata(docs, exiftool, log_records):
    exiftool(PLAIN)
    [file], graph = await launch(File(filename="photo.jpg"))
    assert file.file_type == "JPEG" and file.created_date is None
    assert not graph.edges and not failures(log_records)


@pytest.mark.parametrize(
    "tags",
    [
        {"Composite:GPSLatitude": "+0.000000", "Composite:GPSLongitude": "+0.000000"},
        {"Composite:GPSLatitude": 91, "Composite:GPSLongitude": 10},
        {"Composite:GPSLatitude": 10, "Composite:GPSLongitude": 181},
        {"Composite:GPSLatitude": "nan", "Composite:GPSLongitude": 10},
        {"Composite:GPSLatitude": 10},
        {"Composite:GPSLatitude": "", "Composite:GPSLongitude": ""},
    ],
)
def test_no_place_without_valid_coordinates(tags):
    assert mod.location(tags) is None


def test_no_device_without_a_number():
    assert mod.camera({"EXIF:Make": "A", "EXIF:Model": "B"}) == ("A B", None)
    assert mod.camera({"EXIF:Model": "B", "EXIF:SerialNumber": "0000"})[1] is None
    assert mod.camera({"EXIF:SerialNumber": "1"}) == (None, None)


@pytest.mark.parametrize("value", ["0000:00:00 00:00:00", "2024", "", 5])
def test_no_date_is_made_up(value):
    assert mod.date({"PDF:CreateDate": value}, mod.CREATED) is None


@pytest.mark.asyncio
async def test_what_the_user_wrote_stays(docs, exiftool):
    exiftool(PHOTO)
    [file], _ = await launch(File(filename="photo.jpg", created_date="1 мая"))
    assert file.created_date == "1 мая"


@pytest.mark.asyncio
async def test_another_file_with_the_same_name(docs, exiftool):
    commands = exiftool(PHOTO)
    with pytest.raises(InputFileError, match="SHA256 is different"):
        await launch(File(filename="photo.jpg", hash_sha256="0" * 64))
    assert not commands


@pytest.mark.parametrize(
    "output, code, message",
    [
        ({"ExifTool:Error": "File is empty"}, 1, "File is empty"),
        (b"", 1, "failed with code 1"),
        (b"[]", 0, "failed with code 0"),
        (subprocess.TimeoutExpired("exiftool", 60), 0, "did not finish in 60"),
        (FileNotFoundError(), 0, "not installed"),
    ],
)
@pytest.mark.asyncio
async def test_errors_are_named(docs, exiftool, output, code, message):
    exiftool(output, code)
    with pytest.raises(InputFileError, match=message):
        await launch(File(filename="photo.jpg"))


@pytest.mark.asyncio
async def test_files_that_may_not_be_read(docs, exiftool, monkeypatch):
    commands = exiftool(PHOTO)
    (docs / "run.sh").write_text("")
    for file in (
        File(filename="passwd", path="/etc/passwd"),
        File(filename="missing.jpg"),
        File(filename="run.sh"),
    ):
        with pytest.raises(InputFileError):
            await launch(file)
    monkeypatch.setattr(mod, "MAX_FILE_BYTES", 3)
    with pytest.raises(InputFileError, match="larger"):
        await launch(File(filename="photo.jpg"))
    assert not commands


@pytest.mark.asyncio
async def test_warnings_without_values(docs, exiftool, log_records):
    exiftool(PHOTO | {"File:FileType": "TXT", "ExifTool:Warning": "JPEG format error"})
    await launch(File(filename="photo.jpg"))
    text = " ".join(message for _, message in log_records)
    assert "JPEG format error" in text and "the content is TXT" in text
    assert "Автор" not in text and "55.75" not in text and "SN0001" not in text


def test_long_metadata_is_cut():
    lines = mod.original_values({f"XMP:T{i}": "x" * 9000 for i in range(1000)})
    assert len(lines) == mod.MAX_VALUES
    assert max(map(len, lines)) == mod.MAX_VALUE_LENGTH


@pytest.mark.skipif(not shutil.which("exiftool"), reason="needs ExifTool")
@pytest.mark.asyncio
async def test_real_program(docs):
    path = docs / "photo.jpg"
    path.write_bytes(
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        b"\xff\xfe\x00\x07hello\xff\xd9"
    )
    before = path.read_bytes()
    [file], _ = await launch(File(filename="photo.jpg"))
    assert "File:Comment: hello" in file.metadata
    assert path.read_bytes() == before
