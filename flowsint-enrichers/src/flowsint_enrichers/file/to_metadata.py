"""Read the metadata a file carries inside with a local ExifTool.

The file is only read and goes nowhere. Metadata is easy to change: it shows what
is written in the file, not that it is true. The dates of the file system are left
out, copying the file to the input directory has already changed them.
"""

import asyncio
import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from flowsint_core.core.enricher_base import Enricher
from flowsint_core.core.logger import Logger
from flowsint_enrichers.input_files import (
    InputFileError,
    input_dir,
    resolve_input_file,
)
from flowsint_enrichers.registry import flowsint_enricher
from flowsint_types.address import Location
from flowsint_types.device import Device
from flowsint_types.file import File

MAX_FILE_BYTES = 500 * 1024 * 1024
TIMEOUT_SECONDS = 60
MAX_VALUES = 300
MAX_VALUE_LENGTH = 500
SUFFIXES = {
    *(".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff", ".heic", ".heif"),
    *(".dng", ".cr2", ".cr3", ".nef", ".arw", ".psd", ".svg"),
    *(".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".rtf"),
    *(".odt", ".ods", ".odp"),
    *(".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".3gp"),
    *(".mp3", ".m4a", ".ogg", ".opus", ".flac", ".wav"),
}

# Where the same fact is written in different formats, the most exact place first
CAPTURED = (
    "Composite:SubSecDateTimeOriginal",  # The only one with the time zone of EXIF
    "EXIF:DateTimeOriginal",
    "XMP:DateTimeOriginal",
    "QuickTime:CreationDate",
)
CREATED = tuple(
    f"{group}:CreateDate" for group in ("PDF", "XML", "XMP", "EXIF", "QuickTime")
)
MODIFIED = tuple(
    f"{group}:ModifyDate" for group in ("PDF", "XML", "XMP", "EXIF", "QuickTime")
)
AUTHOR = ("PDF:Author", "XMP:Creator", "EXIF:Artist", "IPTC:By-line", "FlashPix:Author")
SOFTWARE = (
    "PDF:Creator",
    "PDF:Producer",
    "XML:Application",
    "FlashPix:Software",
    "EXIF:Software",
    "XMP:CreatorTool",
    "QuickTime:Software",
)
MODIFIED_BY = ("XML:LastModifiedBy", "FlashPix:LastModifiedBy")
MAKE = ("EXIF:Make", "QuickTime:Make", "XMP:Make")
MODEL = ("EXIF:Model", "QuickTime:Model", "XMP:Model")
SERIAL = ("EXIF:SerialNumber", "MakerNotes:SerialNumber", "XMP:SerialNumber")

# About ExifTool itself and the values calculated from others
NOT_METADATA = ("SourceFile", "ExifTool:", "Composite:")

_DATE = re.compile(
    r"(\d{4}):(\d\d):(\d\d) (\d\d:\d\d(?::\d\d(?:\.\d+)?)?)(Z|[+-]\d\d:\d\d)?"
)


def read_tags(path: Path) -> Dict[str, Any]:
    """The tags with their groups, like "EXIF:Make"."""
    command = ["exiftool", "-config", "", "-json", "-G0", "-c", "%+.6f"]
    try:
        done = subprocess.run(
            [*command, "--System:all", str(path)],
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
        )
    except FileNotFoundError as e:
        raise InputFileError("ExifTool is not installed") from e
    except subprocess.TimeoutExpired as e:
        raise InputFileError(
            f"ExifTool did not finish in {TIMEOUT_SECONDS} seconds"
        ) from e
    try:
        tags = json.loads(done.stdout)[0]
    except (ValueError, LookupError) as e:
        raise InputFileError(f"ExifTool failed with code {done.returncode}") from e
    if error := tags.get("ExifTool:Error"):
        raise InputFileError(str(error))
    return dict(tags)


def first(tags: Mapping[str, Any], names: tuple[str, ...]) -> Optional[str]:
    for name in names:
        value = tags.get(name)
        text = ", ".join(map(str, value)) if isinstance(value, list) else value
        if text is not None and str(text).strip():
            return str(text).strip()
    return None


def date(tags: Mapping[str, Any], names: tuple[str, ...]) -> Optional[str]:
    """ISO 8601. Without a time zone if the file does not name it."""
    for name in names:
        match = _DATE.fullmatch(str(tags.get(name, "")).strip())
        if match and match[1] != "0000":
            year, month, day, time, zone = match.groups()
            return f"{year}-{month}-{day}T{time}{zone or ''}"
    return None


def location(tags: Mapping[str, Any]) -> Optional[Location]:
    try:
        latitude = float(tags["Composite:GPSLatitude"])
        longitude = float(tags["Composite:GPSLongitude"])
    except (KeyError, TypeError, ValueError):
        return None
    # Cameras without a signal write 0, 0
    if not (abs(latitude) <= 90 and abs(longitude) <= 180) or (
        latitude == longitude == 0
    ):
        return None
    return Location(
        address=f"{latitude:.6f}, {longitude:.6f}",
        latitude=latitude,
        longitude=longitude,
    )


def camera(tags: Mapping[str, Any]) -> tuple[Optional[str], Optional[Device]]:
    """The name of the camera, and the camera itself if its number is known.

    Without a number two photos of one model may come from different cameras.
    """
    make, model, serial = first(tags, MAKE), first(tags, MODEL), first(tags, SERIAL)
    name = " ".join(part for part in (make, model) if part) or None
    if not name or not serial or not serial.strip("0"):
        return name, None
    return name, Device(
        device_id=f"{name} {serial}",
        type="camera",
        manufacturer=make,
        model=model,
        serial_number=serial,
    )


def original_values(tags: Mapping[str, Any]) -> List[str]:
    lines = [
        f"{name}: {json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value}"
        for name, value in tags.items()
        if not name.startswith(NOT_METADATA) and str(value).strip()
    ]
    return [line[:MAX_VALUE_LENGTH] for line in lines[:MAX_VALUES]]


def describe(file: File, size: int, sha256: str, tags: Mapping[str, Any]) -> File:
    """The same file with what is found in it. What the user has filled in stays."""
    mime = first(tags, ("File:MIMEType",)) or ""
    found: Dict[str, Any] = {
        "file_type": first(tags, ("File:FileType",)),
        "mime_type": mime or None,
        "file_size": size,
        "hash_sha256": sha256,
        "created_date": date(tags, CREATED),
        "modified_date": date(tags, MODIFIED),
        **{
            f"is_{kind}": True
            for kind in ("image", "video", "audio", "text")
            if mime.startswith(f"{kind}/")
        },
    }
    extra = {
        "captured_at": date(tags, CAPTURED),
        "camera": camera(tags)[0],
        "metadata_author": first(tags, AUTHOR),
        "last_modified_by": first(tags, MODIFIED_BY),
        "software": first(tags, SOFTWARE),
        "metadata": original_values(tags),
    }
    update = {k: v for k, v in found.items() if getattr(file, k) in (None, "")} | extra
    return file.model_copy(
        update={
            # The hash would otherwise make it another entity
            "nodeKey": file.nodeKey or file.compute_key(),
            **{k: v for k, v in update.items() if v is not None},
        }
    )


def _sha256(path: Path) -> str:
    with path.open("rb") as content:
        return hashlib.file_digest(content, "sha256").hexdigest()


@flowsint_enricher
class FileToMetadata(Enricher):
    """[ExifTool] Read dates, author, camera and coordinates written inside a file. Metadata can be forged."""

    InputType = File
    OutputType = File

    @classmethod
    def name(cls) -> str:
        return "file_to_metadata"

    @classmethod
    def category(cls) -> str:
        return "File"

    @classmethod
    def key(cls) -> str:
        return "filename"

    async def scan(self, data: List[InputType]) -> List[OutputType]:
        return [await self._read(file) for file in data]

    async def _read(self, file: File) -> File:
        path = resolve_input_file(file, input_dir(), SUFFIXES, MAX_FILE_BYTES, "file")
        sha256 = await asyncio.to_thread(_sha256, path)
        if file.hash_sha256 and file.hash_sha256.lower() != sha256:
            raise InputFileError(
                f"{file.filename}: the file in the input directory is not the one "
                "in the graph, its SHA256 is different"
            )
        tags = await asyncio.to_thread(read_tags, path)
        result = describe(file, path.stat().st_size, sha256, tags)
        self.create_node(result)
        self._report(file, path, tags)

        if place := location(tags):
            self.create_node(place)
            self.create_relationship(result, place, "HAS_COORDINATES")
        if device := camera(tags)[1]:
            self.create_node(device)
            self.create_relationship(result, device, "MADE_WITH")
        return result

    def _report(self, file: File, path: Path, tags: Mapping[str, Any]) -> None:
        """Only the counts: the values may be personal data."""
        self.log_graph_message(
            f"[ExifTool] {file.filename}: {len(original_values(tags))} values read"
        )
        kind = str(tags.get("File:FileType", "unknown"))
        problems = []
        if warning := tags.get("ExifTool:Warning"):
            problems.append(f"the file may be damaged: {warning}")
        if path.suffix.lower() == ".jpg" and kind != "JPEG":
            problems.append(f"the name ends with {path.suffix}, the content is {kind}")
        for problem in problems:
            Logger.warn(
                self.sketch_id, {"message": f"[ExifTool] {file.filename}: {problem}"}
            )


# Make types available at module level for easy access
InputType = FileToMetadata.InputType
OutputType = FileToMetadata.OutputType
