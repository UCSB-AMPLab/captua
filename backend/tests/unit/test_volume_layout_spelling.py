"""A row stored through another spelling of its volume's `captures/` has its stored path rewritten.

A row whose stored path names its volume's `captures/` through another
spelling (`<stem>/captures/../captures/x.jpg`) is out of place by the
string comparison the migration makes at every start, but its file is
already where it belongs. The migration rewrites the stored path to the
file's own path and moves no file; a dry run lists the rewrite under
"paths_respelled" and writes nothing. The next start finds the row in
place.

Uses the fixtures of test_volume_layout_by_stem.

    python -m pytest tests/unit/test_volume_layout_spelling.py

Version: 0.5.0
"""

from pathlib import Path

import pytest

from tests.unit.test_volume_layout_by_stem import capture_settings, data_dir  # noqa: F401
from tests.unit.test_volume_layout_followups import _image, _project_and_volume


@pytest.mark.unit
def test_a_row_stored_through_another_spelling_of_its_captures_has_its_path_rewritten(
        db_session, capture_settings, data_dir, override_projects_root):
    from app.core.volume_layout import migrate_volume_layout
    from app.models.record import RecordImage

    root = override_projects_root
    _p, c = _project_and_volume(db_session)
    real = root / "xx-test-low" / "captures" / "same.jpg"
    real.parent.mkdir(parents=True)
    real.write_bytes(b"the page")
    inode = real.stat().st_ino
    img = _image(db_session, c.id, Path(f"{root}/xx-test-low/captures/../captures/same.jpg"))
    stored = img.file_path
    expected = str(real.resolve())

    planned = migrate_volume_layout(db_session, dry_run=True)

    db_session.expire_all()
    assert db_session.get(RecordImage, img.id).file_path == stored
    assert planned["paths_respelled"] == [{"image_id": img.id, "from": stored, "to": expected}]

    report = migrate_volume_layout(db_session)

    db_session.expire_all()
    row = db_session.get(RecordImage, img.id)
    assert (row.file_path, row.filename) == (expected, "same.jpg")
    assert report["paths_respelled"] == [{"image_id": img.id, "from": stored, "to": expected}]
    assert (report["moved"], report["adopted"], report["skipped"]) == ([], [], [])
    assert real.stat().st_ino == inode and real.read_bytes() == b"the page"

    again = migrate_volume_layout(db_session)

    assert again["out_of_place"] == 0
    assert again["paths_respelled"] == []
