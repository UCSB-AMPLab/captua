"""PUT /projects/{id} with a new name: the move of the project's tree, its journal and its failures.

A rename whose directory name changes writes the rename journal, moves the
tree (storage_ops.move_project_tree), rebases every stored image and
thumbnail path under the old root, commits, and clears the journal. A move
refused because the directory exists is a 409, and any other failure of the
move a 500 logged at ERROR; both clear the journal. A commit that fails
moves the tree back and clears the journal, and the error is raised. A
rename that keeps the directory name moves nothing and writes no journal.

The tree is real, the layout of test_relocation_rollback.py: project
"proj" with volume A holding three records.

    python -m pytest tests/unit/test_project_rename_disk.py

Version: 0.5.0
"""

import logging

import pytest

from tests.unit.test_relocation_rollback import _as_operator, capture_settings, layout  # noqa: F401  (fixtures)


def _journal():
    from app.core.storage_ops import read_rename_journal
    return read_rename_journal()


def _paths(db_session):
    from app.models.record import RecordImage
    db_session.expire_all()
    return sorted((i.file_path, i.thumbnail_path) for i in db_session.query(RecordImage).all())


@pytest.fixture
def api(client):
    return _as_operator(client)


@pytest.mark.unit
def test_a_rename_moves_the_tree_rebases_every_path_and_clears_the_journal(api, db_session, layout):
    from capture.project_manager import project_capture_root
    old_root = project_capture_root("proj")
    before = _paths(db_session)

    resp = api.put(f"/projects/{layout['proj'].id}", json={"name": "renamed"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "renamed"
    new_root = project_capture_root("renamed")
    assert not old_root.exists() and new_root.is_dir()
    after = _paths(db_session)
    assert after == sorted((f.replace(str(old_root), str(new_root)), t.replace(str(old_root), str(new_root)))
                           for f, t in before)
    assert all(new_root.as_posix() in f for f, _ in after)
    assert _journal() is None


@pytest.mark.unit
def test_a_rename_that_keeps_the_directory_name_moves_nothing(api, db_session, layout, monkeypatch):
    from app.api import projects
    from app.core import storage_ops
    written = []
    monkeypatch.setattr(storage_ops, "write_rename_journal", lambda *a: written.append(a))
    monkeypatch.setattr(projects, "move_project_tree", lambda *a: pytest.fail("the tree was moved"))
    monkeypatch.setattr("capture.project_manager.secure_project_filename", lambda name: "same")
    before = _paths(db_session)

    resp = api.put(f"/projects/{layout['proj'].id}", json={"name": "Proj 2"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == "Proj 2"
    assert written == []
    assert _paths(db_session) == before


@pytest.mark.unit
@pytest.mark.parametrize("error,status,detail", [
    (FileExistsError("there"), 409, "A project directory with this name already exists on disk"),
    (OSError("disk"), 500, "Failed to move project files on disk"),
])
def test_a_move_that_fails_answers_and_clears_the_journal(api, db_session, layout, monkeypatch, caplog,
                                                          error, status, detail):
    from app.api import projects
    from app.core import storage_ops
    journals = []
    real_write = storage_ops.write_rename_journal

    def write(*args):
        real_write(*args)
        journals.append(_journal())

    def move(old_root, new_root):
        raise error

    monkeypatch.setattr(storage_ops, "write_rename_journal", write)
    monkeypatch.setattr(projects, "move_project_tree", move)
    before = _paths(db_session)

    with caplog.at_level(logging.ERROR, logger="app.api.projects"):
        resp = api.put(f"/projects/{layout['proj'].id}", json={"name": "renamed"})

    assert resp.status_code == status, resp.text
    assert resp.json()["detail"] == detail
    assert len(journals) == 1 and journals[0] is not None
    assert _journal() is None
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    if status == 500:
        assert any("Failed to move project directory" in m and "disk" in m for m in errors), errors
    else:
        assert not any("Failed to move project directory" in m for m in errors), errors
    assert _paths(db_session) == before


@pytest.mark.unit
def test_a_commit_that_fails_moves_the_tree_back_and_clears_the_journal(api, db_session, layout, monkeypatch):
    from capture.project_manager import project_capture_root
    old_root = project_capture_root("proj")
    real_commit = db_session.commit
    calls = []

    def commit():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("commit failed")
        return real_commit()

    monkeypatch.setattr(db_session, "commit", commit)

    with pytest.raises(RuntimeError, match="commit failed"):
        api.put(f"/projects/{layout['proj'].id}", json={"name": "renamed"})

    assert old_root.is_dir()
    assert not project_capture_root("renamed").exists()
    assert _journal() is None

