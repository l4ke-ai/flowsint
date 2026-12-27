"""Files uploaded to sketches: one directory per sketch, removed together with it."""

import hashlib
import os
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO, Union
from uuid import UUID

from flowsint_types.file import File

DEFAULT_DIR = "/data/files"
MAX_FILE_BYTES = 100 * 1024 * 1024
_CHUNK = 1024 * 1024


def sketch_files_dir(sketch_id: Union[str, UUID]) -> Path:
    root = Path(os.environ.get("FLOWSINT_FILES_DIR") or DEFAULT_DIR)
    return root / Path(str(sketch_id)).name


def save_file(sketch_id: UUID, filename: str, content: BinaryIO) -> File:
    """Keep the file under its SHA256, so equal names do not collide.

    Raises ValueError for a file that is not accepted.
    """
    name = Path(filename.replace("\\", "/")).name.strip()
    if not name:
        raise ValueError("The file has no name")
    directory = sketch_files_dir(sketch_id)
    directory.mkdir(parents=True, exist_ok=True)
    digest, size = hashlib.sha256(), 0
    temporary = NamedTemporaryFile(dir=directory, prefix=".", delete=False)
    try:
        with temporary:
            while chunk := content.read(_CHUNK):
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise ValueError(
                        f"The file is larger than {MAX_FILE_BYTES // 1024 // 1024} MB"
                    )
                digest.update(chunk)
                temporary.write(chunk)
        if not size:
            raise ValueError("The file is empty")
        path = directory / f"{digest.hexdigest()}{Path(name).suffix.lower()}"
        os.replace(temporary.name, path)
    finally:
        Path(temporary.name).unlink(missing_ok=True)
    return File(
        filename=name,
        path=str(path),
        file_size=size,
        hash_sha256=digest.hexdigest(),
    )


def remove_sketch_files(sketch_id: UUID) -> None:
    directory = sketch_files_dir(sketch_id)
    if directory.exists():
        shutil.rmtree(directory)
