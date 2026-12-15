"""A malformed manifest line is skipped and logged, and the rest of the manifest is read.

A capture manifest can hold lines written by hand or corrupted on the card.
A line whose `from`, `to` or `files[].relative_path` holds a value that is
not text (a number, a list) or text with a NUL character cannot name a
file; a line whose `files` is not a list, or whose capture id is
a list or an object, cannot be indexed. The fixity index skips such a line
whole, with one warning naming the manifest and quoting the line, as it
skips a line that does not parse. The integrity report and the start-up
layout migration both read that index, so one such line stops neither.
"""

import json

import pytest

from tests.unit.test_volume_layout_by_stem import (  # noqa: F401
    STEMS, _capture_records, capture_settings, data_dir, legacy,
)

GOOD1 = {"capture_id": "cap-1", "files": [{"relative_path": "captures/a.jpg", "sha256": "aa" * 32}]}
GOOD2 = {"capture_id": "cap-2", "files": [{"relative_path": "captures/b.jpg", "sha256": "bb" * 32}]}

BAD_LINES = {
    "relocation_from": {"capture_id": "cap-1", "record_type": "relocation", "from": 7, "to": "captures/c.jpg"},
    "relocation_to": {"capture_id": "cap-1", "record_type": "relocation", "from": "captures/a.jpg", "to": ["x"]},
    "calibration": {"capture_id": "cap-9", "record_type": "colour_card",
                    "files": [{"relative_path": 12, "sha256": "cc" * 32}]},
    "files": {"capture_id": "cap-3", "files": [{"relative_path": 12, "sha256": "dd" * 32}]},
    "files_not_a_list": {"capture_id": "cap-3", "files": 5},
    "capture_id_list": {"capture_id": ["cap-3"], "files": []},
    "capture_id_object": {"capture_id": {"id": "cap-3"}, "files": []},
    "nul_in_relocation": {"capture_id": "cap-1", "record_type": "relocation", "from": "captures/a\x00.jpg",
                          "to": "captures/c.jpg"},
    "nul_in_files": {"capture_id": "cap-3", "files": [{"relative_path": "captures/d\x00.jpg", "sha256": "dd" * 32}]},
}


def _write_manifest(root, bad: dict):
    m = root / "xx-test-nt" / "metadata" / "manifest.jsonl"
    m.parent.mkdir(parents=True)
    m.write_text("\n".join(json.dumps(r) for r in (GOOD1, bad, GOOD2)) + "\n")
    return m


@pytest.mark.unit
@pytest.mark.parametrize("kind", sorted(BAD_LINES))
def test_the_index_skips_and_logs_a_malformed_line(override_projects_root, capture_settings, caplog, kind):
    from app.core.integrity import build_fixity_index
    from capture.manifestHandler import CALIBRATION_RECORD_TYPE

    bad = dict(BAD_LINES[kind])
    if kind == "calibration":
        bad["record_type"] = CALIBRATION_RECORD_TYPE
    m = _write_manifest(override_projects_root, bad)

    with caplog.at_level("WARNING", logger="app.core.integrity"):
        index = build_fixity_index(override_projects_root.resolve())

    assert {"cap-1", "cap-2"} <= index.captured
    assert "cap-3" not in index.captured
    assert index.by_name["cap-2"]["b.jpg"] == "bb" * 32
    assert str(m) in caplog.text and json.dumps(bad) in caplog.text
    assert sum(str(m) in r.getMessage() for r in caplog.records) == 1


@pytest.mark.unit
def test_a_restored_database_is_pointed_at_the_moved_files_past_a_non_text_path(db_session, legacy):
    """The migration reads the fixity index to point a restored row at its moved file; a bad line does not stop it."""
    import app.core.volume_layout as vl
    from app.models.record import RecordImage

    _capture_records(db_session, legacy)
    before = {i.id: (i.file_path, i.filename, i.thumbnail_path) for i in db_session.query(RecordImage).all()}
    vl.migrate_volume_layout_at_startup(db_session)
    own = legacy["root"] / STEMS["a1"] / "metadata" / "manifest.jsonl"
    bad = json.dumps({"capture_id": "cap-i1", "record_type": "relocation", "from": 7, "to": "captures/x.jpg"})
    with own.open("a") as f:
        f.write(bad + "\n")
    for img in db_session.query(RecordImage).all():
        img.file_path, img.filename, img.thumbnail_path = before[img.id]
    db_session.commit()

    report = vl.migrate_volume_layout(db_session)  # the index raised TypeError here

    assert sorted(a["image_id"] for a in report["adopted"]) == sorted(
        legacy[k].id for k in ("i1", "i2", "i3a", "i3b", "i4"))
