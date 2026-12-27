"""Files that enrichers may read: those uploaded to the sketch, and those in one
directory given by the operator."""

import os
from pathlib import Path
from typing import Collection

from flowsint_core.core.files import sketch_files_dir
from flowsint_types.file import File

DEFAULT_INPUT_DIR = "/data/docs"


class InputFileError(Exception):
    """The file cannot be read."""


def input_dir() -> str:
    return os.environ.get("RUDOCS_INPUT_DIR") or DEFAULT_INPUT_DIR


def resolve_input_file(
    file: File,
    directory: str,
    sketch_id: str,
    suffixes: Collection[str],
    max_bytes: int,
    what: str,
) -> Path:
    """Return the path of the file, refusing anything else, files of other sketches too."""
    base = Path(directory).resolve()
    candidate = Path(file.path) if file.path else base / Path(file.filename).name
    resolved = candidate.resolve()
    uploads = sketch_files_dir(sketch_id).resolve()
    if not any(resolved.is_relative_to(allowed) for allowed in (base, uploads)):
        raise InputFileError(f"{what} path is outside the allowed input directory")
    if resolved.suffix.lower() not in suffixes:
        raise InputFileError(f"{what} must be a {', '.join(sorted(suffixes))} file")
    if not resolved.is_file():
        raise InputFileError(f"{what} file not found in the input directory")
    if resolved.stat().st_size > max_bytes:
        raise InputFileError(f"{what} is larger than {max_bytes // 1024 // 1024} MB")
    return resolved
