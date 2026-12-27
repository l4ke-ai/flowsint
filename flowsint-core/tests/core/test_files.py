"""Files of sketches."""

import io
from uuid import uuid4

import pytest

from flowsint_core.core import files


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOWSINT_FILES_DIR", str(tmp_path))
    return tmp_path


def save(sketch, name, content=b"content"):
    return files.save_file(sketch, name, io.BytesIO(content))


def stored(root):
    return sorted(p.name for p in root.rglob("*") if p.is_file())


def test_a_file_is_kept_under_its_hash(root):
    sketch = uuid4()
    file = save(sketch, "Фото.JPG")
    assert file.filename == "Фото.JPG" and file.file_size == 7
    path = root / str(sketch) / f"{file.hash_sha256}.jpg"
    assert file.path == str(path) and path.read_bytes() == b"content"


def test_equal_names_do_not_collide_and_equal_content_is_kept_once(root):
    sketch = uuid4()
    first, second = save(sketch, "a.jpg"), save(sketch, "a.jpg", b"other")
    assert first.compute_key() != second.compute_key()
    assert save(sketch, "b.jpg").path == first.path
    assert len(stored(root)) == 2


@pytest.mark.parametrize("name", ["../../etc/passwd", "C:\\dir\\passwd", "/passwd"])
def test_the_name_does_not_choose_the_place(root, name):
    sketch = uuid4()
    file = save(sketch, name)
    assert file.filename == "passwd"
    assert file.path == str(root / str(sketch) / file.hash_sha256)


@pytest.mark.parametrize("name, content", [("", b"x"), ("/", b"x"), ("a.jpg", b"")])
def test_refused_files_leave_nothing(root, name, content):
    with pytest.raises(ValueError):
        save(uuid4(), name, content)
    assert not stored(root)


def test_a_large_file_is_refused(root, monkeypatch):
    monkeypatch.setattr(files, "MAX_FILE_BYTES", 6)
    with pytest.raises(ValueError, match="larger"):
        save(uuid4(), "a.jpg")
    assert not stored(root)


def test_only_the_files_of_one_sketch_are_removed(root):
    one, other = uuid4(), uuid4()
    save(one, "a.jpg")
    save(other, "a.jpg")
    files.remove_sketch_files(one)
    files.remove_sketch_files(one)
    assert [p.name for p in root.iterdir()] == [str(other)]
