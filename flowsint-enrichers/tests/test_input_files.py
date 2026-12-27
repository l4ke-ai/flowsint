"""Which files an enricher may read."""

import pytest

from flowsint_enrichers.input_files import InputFileError, resolve_input_file
from flowsint_types.file import File


@pytest.fixture
def place(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOWSINT_FILES_DIR", str(tmp_path / "files"))

    def write(relative):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"content")
        return path

    return write


def resolve(tmp_path, file):
    return resolve_input_file(file, str(tmp_path / "docs"), "mine", {".jpg"}, 9, "file")


def test_uploaded_files_and_the_input_directory(place, tmp_path):
    for path in (place("files/mine/a.jpg"), place("docs/b.jpg")):
        assert resolve(tmp_path, File(filename="any.jpg", path=str(path))) == path
    assert resolve(tmp_path, File(filename="b.jpg")) == tmp_path / "docs/b.jpg"


@pytest.mark.parametrize(
    "relative", ["files/other/a.jpg", "files/mine-too/a.jpg", "files/a.jpg", "a.jpg"]
)
def test_no_other_files(place, tmp_path, relative):
    with pytest.raises(InputFileError, match="outside"):
        resolve(tmp_path, File(filename="a.jpg", path=str(place(relative))))


def test_no_way_out_of_the_sketch(place, tmp_path):
    place("files/other/a.jpg")
    place("files/mine/b.jpg")
    path = tmp_path / "files/mine/../other/a.jpg"
    with pytest.raises(InputFileError, match="outside"):
        resolve(tmp_path, File(filename="a.jpg", path=str(path)))
