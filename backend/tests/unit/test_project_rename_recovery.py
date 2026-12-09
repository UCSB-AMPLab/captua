#!/usr/bin/env python3
"""Crash-safe recovery for an interrupted project rename.

Power loss is this appliance's defining failure mode, so a rename that moves the
on-disk tree and then commits new paths must survive a crash between the two
steps without leaving records dangling. reconcile_pending_rename replays or
discards the intent journal at startup; these tests cover its three branches.

Version: 0.5.0
"""
import pytest

import app.core.project_rename_recovery as rr
from app.models.project import Project
from app.models.record import Record, RecordImage


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Point the journal at a writable temp data dir (default /var/lib/captua is not writable in tests)."""
    from app.core.config import settings
    monkeypatch.setattr(settings, "DATA_DIR", str(tmp_path / "data"))
    return tmp_path


def _add_project(db, name):
    p = Project(name=name)
    db.add(p)
    db.commit()
    return p


def _add_image(db, record_id, path):
    img = RecordImage(
        record_id=record_id,
        filename=path.name,
        file_path=str(path),
        thumbnail_path=str(path.with_suffix(".thumb.jpg")),
        capture_id="c1",
        format="jpg",
        file_size=1,
    )
    db.add(img)
    db.commit()
    return img


@pytest.mark.unit
def test_reconcile_finishes_db_when_files_already_moved(db_session, data_dir):
    """Crash after the FS move but before the commit: DB still old, files at new_root -> finish the DB side."""
    root = data_dir / "projects"
    old_root, new_root = root / "old", root / "new"
    old_root.mkdir(parents=True)
    (old_root / "img.jpg").write_text("x")

    p = _add_project(db_session, "old")
    rec = Record(title="r", project_id=p.id, status="in_review", capture_mode="single")
    db_session.add(rec)
    db_session.commit()
    _add_image(db_session, rec.id, old_root / "img.jpg")

    rr.write_rename_journal(p.id, "old", "new", old_root, new_root)
    # The tree moved, and the crash came before the commit.
    old_root.rename(new_root)
    rr.reconcile_pending_rename(db_session)

    db_session.refresh(p)
    img = db_session.query(RecordImage).first()
    assert p.name == "new"
    assert img.file_path == str(new_root / "img.jpg")
    assert rr.read_rename_journal() is None


@pytest.mark.unit
def test_reconcile_aborts_when_move_never_happened(db_session, data_dir):
    """Crash before the FS move: DB and disk are both still old -> discard the journal, change nothing."""
    root = data_dir / "projects"
    old_root, new_root = root / "p", root / "p_ren"
    old_root.mkdir(parents=True)

    p = _add_project(db_session, "p")
    rr.write_rename_journal(p.id, "p", "p_ren", old_root, new_root)
    rr.reconcile_pending_rename(db_session)

    db_session.refresh(p)
    assert p.name == "p"
    assert rr.read_rename_journal() is None


@pytest.mark.unit
def test_reconcile_completes_move_when_db_already_renamed(db_session, data_dir):
    """Crash after the commit but before clearing the journal: DB new, files still old -> finish the FS move."""
    root = data_dir / "projects"
    old_root, new_root = root / "old2", root / "new2"
    old_root.mkdir(parents=True)
    (old_root / "f").write_text("y")

    p = _add_project(db_session, "new2")
    rr.write_rename_journal(p.id, "old2", "new2", old_root, new_root)
    rr.reconcile_pending_rename(db_session)

    assert new_root.exists() and not old_root.exists()
    assert rr.read_rename_journal() is None


# ---------------------------------------------------------------------------
# Every other state a crash or a later change can leave, as the recovery treats it now
# ---------------------------------------------------------------------------

def _not_completed(db):
    from app.models.system_log import SystemLog
    return [(log.level, log.subject, log.detail) for log in
            db.query(SystemLog).filter(SystemLog.action == "project_rename_not_completed").all()]


@pytest.mark.unit
def test_a_journal_for_a_deleted_project_is_cleared(db_session, data_dir):
    root = data_dir / "projects"
    (root / "a").mkdir(parents=True)
    rr.write_rename_journal(9999, "a", "b", root / "a", root / "b")
    rr.reconcile_pending_rename(db_session)
    assert rr.read_rename_journal() is None
    assert (root / "a").is_dir() and not (root / "b").exists()
    assert _not_completed(db_session) == []


@pytest.mark.unit
def test_an_unreadable_journal_is_discarded(db_session, data_dir):
    rr.write_rename_journal(1, "a", "b", data_dir / "a", data_dir / "b")
    rr._rename_journal_file().write_text("{not json")
    rr.reconcile_pending_rename(db_session)
    assert not rr._rename_journal_file().exists()


@pytest.mark.unit
def test_db_renamed_and_both_directories_present_is_left_and_logged(db_session, data_dir):
    root = data_dir / "projects"
    old_root, new_root = root / "old3", root / "new3"
    (old_root / "images").mkdir(parents=True)
    (new_root / "images").mkdir(parents=True)
    p = _add_project(db_session, "new3")
    rr.write_rename_journal(p.id, "old3", "new3", old_root, new_root)
    rr.reconcile_pending_rename(db_session)
    assert (old_root / "images").is_dir() and (new_root / "images").is_dir()
    assert rr.read_rename_journal() is not None
    assert _not_completed(db_session) == [
        ("ERR", f"project {p.id}",
         f"both directories exist; the tree is not moved onto the new one; journal kept: {old_root} -> {new_root}")]


@pytest.mark.unit
def test_db_renamed_and_the_move_failing_keeps_the_journal_without_a_log(db_session, data_dir, monkeypatch):
    root = data_dir / "projects"
    old_root, new_root = root / "old4", root / "new4"
    old_root.mkdir(parents=True)
    p = _add_project(db_session, "new4")
    rr.write_rename_journal(p.id, "old4", "new4", old_root, new_root)

    def refuse(a, b):
        raise OSError("device busy")

    monkeypatch.setattr(rr, "move_project_tree", refuse)
    rr.reconcile_pending_rename(db_session)
    assert old_root.is_dir() and not new_root.exists()
    assert rr.read_rename_journal() is not None
    assert _not_completed(db_session) == []


@pytest.mark.unit
def test_db_renamed_and_the_tree_already_moved_clears_the_journal(db_session, data_dir):
    """Crash after the move and the commit, before the journal was cleared."""
    root = data_dir / "projects"
    old_root, new_root = root / "old5", root / "new5"
    (new_root / "images").mkdir(parents=True)
    p = _add_project(db_session, "new5")
    rr.write_rename_journal(p.id, "old5", "new5", old_root, new_root)
    rr.reconcile_pending_rename(db_session)
    assert (new_root / "images").is_dir()
    assert rr.read_rename_journal() is None
    assert _not_completed(db_session) == []


@pytest.mark.unit
def test_db_old_and_both_directories_present_changes_nothing_and_clears(db_session, data_dir):
    root = data_dir / "projects"
    old_root, new_root = root / "old6", root / "new6"
    (old_root / "images").mkdir(parents=True)
    (new_root / "images").mkdir(parents=True)
    p = _add_project(db_session, "old6")
    rr.write_rename_journal(p.id, "old6", "new6", old_root, new_root)
    rr.reconcile_pending_rename(db_session)
    db_session.refresh(p)
    assert p.name == "old6"
    assert (old_root / "images").is_dir() and (new_root / "images").is_dir()
    assert rr.read_rename_journal() is None
    assert _not_completed(db_session) == []


@pytest.mark.unit
def test_a_project_renamed_again_since_has_a_stale_journal(db_session, data_dir):
    root = data_dir / "projects"
    old_root, new_root = root / "old7", root / "new7"
    old_root.mkdir(parents=True)
    p = _add_project(db_session, "third")
    rr.write_rename_journal(p.id, "old7", "new7", old_root, new_root)
    rr.reconcile_pending_rename(db_session)
    db_session.refresh(p)
    assert p.name == "third"
    assert old_root.is_dir() and not new_root.exists()
    assert rr.read_rename_journal() is None


@pytest.mark.unit
def test_finishing_the_db_side_rebases_thumbnails_and_leaves_paths_outside_the_tree(db_session, data_dir):
    root = data_dir / "projects"
    old_root, new_root = root / "old8", root / "new8"
    old_root.mkdir(parents=True)
    p = _add_project(db_session, "old8")
    rec = Record(title="r", project_id=p.id, status="in_review", capture_mode="single")
    db_session.add(rec)
    db_session.commit()
    inside = _add_image(db_session, rec.id, old_root / "img.jpg")
    outside = _add_image(db_session, rec.id, data_dir / "uploads" / "u.jpg")
    rr.write_rename_journal(p.id, "old8", "new8", old_root, new_root)
    old_root.rename(new_root)
    rr.reconcile_pending_rename(db_session)
    db_session.refresh(inside)
    db_session.refresh(outside)
    assert inside.file_path == str(new_root / "img.jpg")
    assert inside.thumbnail_path == str(new_root / "img.thumb.jpg")
    assert outside.file_path == str(data_dir / "uploads" / "u.jpg")
    assert outside.thumbnail_path == str(data_dir / "uploads" / "u.thumb.jpg")
