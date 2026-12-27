"""Upload of a file to a sketch."""

import pytest

from flowsint_core.core import files
from flowsint_core.core.auth import create_access_token
from flowsint_core.core.models import (
    Investigation,
    InvestigationUserRole,
    Profile,
    Sketch,
)
from flowsint_core.core.types import Role
from tests.test_himera_import import db_session  # noqa: F401


@pytest.fixture
def upload(db_session, client, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FLOWSINT_FILES_DIR", str(tmp_path))
    people = {n: Profile(email=f"{n}@example.com", hashed_password="x") for n in "abc"}
    db_session.add_all(people.values())
    db_session.flush()
    investigation = Investigation(name="i", owner_id=people["a"].id)
    db_session.add(investigation)
    db_session.flush()
    sketch = Sketch(
        title="s", investigation_id=investigation.id, owner_id=people["a"].id
    )
    db_session.add(sketch)
    for name, role in (("a", Role.OWNER), ("b", Role.VIEWER)):
        db_session.add(
            InvestigationUserRole(
                user_id=people[name].id, investigation_id=investigation.id, roles=[role]
            )
        )
    db_session.commit()

    def send(who="a", content=b"content", sketch_id=sketch.id):
        token = create_access_token({"sub": f"{who}@example.com"})
        return client.post(
            f"/api/sketches/{sketch_id}/files",
            files={"file": ("photo.jpg", content)},
            headers={"Authorization": f"Bearer {token}"} if who else {},
        )

    return send


def test_the_answer_is_the_properties_of_the_node(upload, tmp_path):
    answer = upload()
    assert answer.status_code == 200
    body = answer.json()
    assert set(body) == {"filename", "path", "file_size", "hash_sha256"}
    assert body["filename"] == "photo.jpg"
    [stored] = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert body["path"] == str(stored)


def test_only_an_editor_may_upload(upload, tmp_path):
    assert upload("b").status_code == 403  # may only read
    assert upload("c").status_code == 403
    assert upload(None).status_code == 401
    assert upload(sketch_id="00000000-0000-4000-8000-000000000000").status_code == 404
    assert upload(sketch_id="..").status_code in (404, 405, 422)
    assert not list(tmp_path.iterdir())


def test_refused_files(upload, monkeypatch):
    assert upload(content=b"").json() == {"detail": "The file is empty"}
    monkeypatch.setattr(files, "MAX_FILE_BYTES", 3)
    assert upload().status_code == 400
