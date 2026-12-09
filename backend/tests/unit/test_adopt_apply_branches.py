"""The adoption's apply, recovery, manifest lines and repair on paths the other adoption tests do not reach.

The apply step is refused when the source's records change between the plan
and the locks, when a shot's offsite row cannot be retired, and when another
run's journal appears; it fails, changing nothing, when the source's manifest
cannot be written. Startup recovery renames forward a file a landed
adoption left at its old path. The target's manifest lines skip what is not
a capture or preview digest record of the plan's captures, rewrite each
mapped path and pair id, and refuse a capture record naming a path no
rename maps. The repair's precheck reads a journal whose moves are malformed
as unreadable; each missing file is named with why it cannot be repaired;
and the fetch refuses a failed copy, a destination taken meanwhile and a
failed write, removing its staging directory each time, and derives a
thumbnail from the master it fetched.

The volumes are those of tests/unit/test_adopt_apply.py and
tests/unit/test_adopt_colour_card.py; the kill points those of
tests/unit/test_adopt_journal.py.

    python -m pytest tests/unit/test_adopt_apply_branches.py

Version: 0.5.0
"""

import copy
import errno
import os
from pathlib import Path

import pytest

from tests.unit.test_adopt_apply import _adopt, _journal, _manifest, _setup, _snapshot
from tests.unit.test_adopt_captures_plan import SRC, TGT, own_data_dir, tenant  # noqa: F401
from tests.unit.test_adopt_colour_card import _with_shots
from tests.unit.test_adopt_journal import Killed, _assert_adopted, _inventory, _kill_at_phase, _recover


@pytest.fixture
def kill():
    with pytest.MonkeyPatch.context() as patch:
        yield patch


def _refused_unchanged(db, root, src, tgt):
    """The adoption's refusal, with every row and file as before and no journal left."""
    from app.core.adopt_apply import AdoptRefused

    before = _snapshot(db, root)
    with pytest.raises(AdoptRefused) as refused:
        _adopt(db, src, tgt)
    assert _snapshot(db, root) == before
    assert not _journal().exists()
    return refused.value


# ---------------------------------------------------------------------------
# The apply step
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_records_that_change_between_the_plan_and_the_locks_refuse(db_session, override_projects_root, tenant,
                                                                   monkeypatch):
    from app.core import adopt_apply

    root = override_projects_root
    src, tgt, _, _ = _setup(db_session, root)
    real = adopt_apply._lock
    monkeypatch.setattr(adopt_apply, "_lock", lambda db, s, t: real(db, s, t)[:-1])

    refused = _refused_unchanged(db_session, root, src, tgt)

    assert (refused.status_code, refused.codes, refused.message) == (409, ["source_records_changed"],
                                                                     adopt_apply.CHANGED_MESSAGE)


@pytest.mark.unit
def test_a_source_manifest_that_cannot_be_written_fails_changing_nothing(db_session, override_projects_root, tenant,
                                                                        monkeypatch):
    from app.core import adopt_apply
    from app.core.adopt_apply import AdoptFailed

    root = override_projects_root
    src, tgt, _, _ = _setup(db_session, root)
    source_manifest = _manifest(root, SRC).read_bytes()
    before = _snapshot(db_session, root)

    def refuse(src_root, lines):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(adopt_apply, "_append_source_lines", refuse)
    with pytest.raises(AdoptFailed) as failed:
        _adopt(db_session, src, tgt)

    assert (failed.value.message, failed.value.restored) == (
        "The source's manifest could not be written. Nothing was changed.", True)
    assert _snapshot(db_session, root) == before
    assert _manifest(root, SRC).read_bytes() == source_manifest
    assert not _journal().exists()


@pytest.mark.unit
def test_a_shot_row_that_cannot_be_retired_refuses(db_session, override_projects_root, tenant, monkeypatch):
    from app.core import adopt_apply, offsite_retired

    root = override_projects_root
    src, tgt, _, _, shots = _with_shots(db_session, root)
    unverified = [{"shot_id": shots[0].id, "kind": "shot", "key": "k", "state": "pending"}]

    def refuse(db, shot_ids, *, now):
        raise offsite_retired.CardRetireRefused(unverified)

    monkeypatch.setattr(offsite_retired, "retire_card_rows", refuse)
    refused = _refused_unchanged(db_session, root, src, tgt)

    assert (refused.status_code, refused.codes, refused.details, refused.message) == (
        409, ["offsite_rows_not_verified"], {"offsite_rows_not_verified": unverified},
        adopt_apply.NOT_VERIFIED_MESSAGE)


@pytest.mark.unit
def test_a_journal_another_run_holds_refuses_as_unfinished(db_session, override_projects_root, tenant, monkeypatch):
    from app.core import adopt_journal

    root = override_projects_root
    src, tgt, _, _ = _setup(db_session, root)

    def taken(payload):
        raise adopt_journal.JournalTaken("another run's journal")

    monkeypatch.setattr(adopt_journal, "create_journal", taken)
    refused = _refused_unchanged(db_session, root, src, tgt)

    assert (refused.status_code, refused.codes, refused.message) == (409, ["adoption_unfinished"],
                                                                     adopt_journal.unfinished_message())


# ---------------------------------------------------------------------------
# Recovery
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_recovery_renames_forward_a_file_a_landed_adoption_left_at_its_old_path(db_session, override_projects_root,
                                                                               tenant, kill):
    root = override_projects_root
    src, tgt, _, plan = _setup(db_session, root)
    inventory = _inventory(root)
    _kill_at_phase(kill, "committed")
    with pytest.raises(Killed):
        _adopt(db_session, src, tgt)
    kill.undo()
    back = plan.renames[0]
    os.rename(back.new_path, back.old_path)

    report = _recover()

    assert report == {"outcome": "completed", "reason": "renamed=1 lines_appended=7"}
    _assert_adopted(db_session, root, plan, tgt, inventory)


# ---------------------------------------------------------------------------
# The target's manifest lines
# ---------------------------------------------------------------------------

ADOPTED_AT = "2026-11-19T12:00:00+00:00"
SRC_ROOT = Path("/projects") / SRC
TGT_ROOT = Path("/projects") / TGT


def _manifest_plan():
    from app.core.adopt_captures import AdoptPlan, ImageRename

    raw = ImageRename(
        image_id=11, record_id=1, is_current=True, number=1,
        old_name=f"{SRC}-img_0001_c0.CR2", new_name=f"{TGT}-img_0001_c0.CR2",
        old_path=SRC_ROOT / "captures" / f"{SRC}-img_0001_c0.CR2",
        new_path=TGT_ROOT / "captures" / f"{TGT}-img_0001_c0.CR2",
        old_preview_path=SRC_ROOT / "previews" / f"{SRC}-img_0001_c0_preview.jpg",
        new_preview_path=TGT_ROOT / "previews" / f"{TGT}-img_0001_c0_preview.jpg",
        old_pair_id=f"{SRC}-img_0001", new_pair_id=f"{TGT}-img_0001", capture_id="c1")
    jpeg = ImageRename(
        image_id=12, record_id=2, is_current=True, number=2,
        old_name=f"{SRC}-img_0002_c0.jpg", new_name=f"{TGT}-img_0002_c0.jpg",
        old_path=SRC_ROOT / "captures" / f"{SRC}-img_0002_c0.jpg",
        new_path=TGT_ROOT / "captures" / f"{TGT}-img_0002_c0.jpg",
        old_raw_buffer_path=SRC_ROOT / "captures" / f"{SRC}-img_0002_c0.raw",
        new_raw_buffer_path=TGT_ROOT / "captures" / f"{TGT}-img_0002_c0.raw",
        capture_id="c2")
    return AdoptPlan(source_id=1, target_id=2, source_stem=SRC, target_stem=TGT, renames=[raw, jpeg])


SOURCE_LINES = [
    {"capture_id": "c1", "pair_id": f"{SRC}-img_0001",
     "files": [{"relative_path": f"captures/{SRC}-img_0001_c0.CR2", "sha256": "aa"},
               {"relative_path": f"previews/{SRC}-img_0001_c0_preview.jpg", "sha256": "bb"},
               "not a file", {"role": "no path"}]},
    {"record_type": "relocation", "capture_id": "c1", "files": []},
    {"record_type": "calibration", "capture_id": "c1",
     "files": [{"relative_path": f"captures/{SRC}-img_0001_c0.CR2"}]},
    {"record_type": "preview_digest", "capture_id": "c1",
     "files": [{"relative_path": "previews/elsewhere.jpg", "sha256": "dd"}]},
    {"record_type": "preview_digest", "capture_id": "c2",
     "files": [{"relative_path": f"captures/{SRC}-img_0002_c0.raw", "sha256": "ee"}]},
    {"capture_id": "c2", "pair_id": "unchanged", "copied_from": "earlier",
     "files": [{"relative_path": f"captures/{SRC.upper()}-IMG_0002_C0.JPG", "sha256": "cc"}]},
    {"capture_id": "zz", "files": []},
    "not a line",
]


@pytest.mark.unit
def test_the_target_lines_keep_the_plans_capture_and_preview_digest_records_rewritten():
    from app.core.adopt_manifest import adopt_manifest_lines

    given = copy.deepcopy(SOURCE_LINES)
    target, source = adopt_manifest_lines(_manifest_plan(), given, adopted_at=ADOPTED_AT)

    assert given == SOURCE_LINES
    provenance = f"{SRC}/metadata/manifest.jsonl"
    assert target == [
        {"capture_id": "c1", "pair_id": f"{TGT}-img_0001",
         "files": [{"relative_path": f"captures/{TGT}-img_0001_c0.CR2", "sha256": "aa"},
                   {"relative_path": f"previews/{TGT}-img_0001_c0_preview.jpg", "sha256": "bb"},
                   "not a file", {"role": "no path"}],
         "copied_from": provenance},
        {"record_type": "preview_digest", "capture_id": "c2",
         "files": [{"relative_path": f"captures/{TGT}-img_0002_c0.raw", "sha256": "ee"}],
         "copied_from": provenance},
        {"capture_id": "c2", "pair_id": "unchanged", "copied_from": "earlier",
         "files": [{"relative_path": f"captures/{TGT}-img_0002_c0.jpg", "sha256": "cc"}]},
    ]
    assert source == [
        {"record_type": "relocation", "capture_id": "c1", "image_id": 11, "sha256": "aa",
         "from": f"captures/{SRC}-img_0001_c0.CR2", "to": f"../{TGT}/captures/{TGT}-img_0001_c0.CR2",
         "relocated_at": ADOPTED_AT},
        {"record_type": "relocation", "capture_id": "c2", "image_id": 12, "sha256": "cc",
         "from": f"captures/{SRC}-img_0002_c0.jpg", "to": f"../{TGT}/captures/{TGT}-img_0002_c0.jpg",
         "relocated_at": ADOPTED_AT},
    ]


@pytest.mark.unit
def test_a_capture_record_naming_a_path_no_rename_maps_is_refused():
    from app.core.adopt_manifest import adopt_manifest_lines

    lines = [{"capture_id": "c1", "files": [{"relative_path": f"captures/{SRC}-img_0001_c0.CR2", "sha256": "aa"},
                                            {"relative_path": "captures/stray.CR2", "sha256": "ff"}]}]
    with pytest.raises(ValueError) as refused:
        adopt_manifest_lines(_manifest_plan(), lines, adopted_at=ADOPTED_AT)
    assert str(refused.value) == ("the capture record of c1 names captures/stray.CR2, which no rename of the plan "
                                  "maps")


@pytest.mark.unit
def test_a_line_whose_relocation_has_no_digest_gives_no_relocation_record():
    from app.core.adopt_manifest import adopt_manifest_lines

    lines = [{"capture_id": "c1", "files": [{"relative_path": f"captures/{SRC}-img_0001_c0.CR2"}]}]
    target, source = adopt_manifest_lines(_manifest_plan(), lines, adopted_at=ADOPTED_AT)
    assert [f["relative_path"] for f in target[0]["files"]] == [f"captures/{TGT}-img_0001_c0.CR2"]
    assert source == []


# ---------------------------------------------------------------------------
# The repair
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_journal_whose_moves_are_malformed_is_unreadable_to_the_precheck(db_session, override_projects_root):
    from app.core import adopt_journal, adopt_repair

    journal = {"target_root": str(override_projects_root / TGT), "record_ids": [1], "moves": [{"kind": "master"}]}

    checked = adopt_repair.precheck(db_session, journal, repair_running=False, adoption_running=False)

    assert (checked.refusal, checked.extra) == (adopt_journal.UNREADABLE, {"missing": []})


def _move(tmp_path: Path, kind: str, owner: int, name: str, id_key: str = "image_id") -> dict:
    return {"kind": kind, id_key: owner, "old": str(tmp_path / "old" / name), "new": str(tmp_path / "new" / name)}


@pytest.mark.unit
@pytest.mark.parametrize("landed,reasons", [
    (True, ["no_verified_object", "never_uploaded", "thumbnail_source_missing", "no_verified_object",
            "unknown_kind"]),
    (False, ["no_verified_object", "never_uploaded", "thumbnail_source_missing", "no_verified_object",
             "unknown_kind"]),
    (None, ["undecided", "never_uploaded", "undecided", "undecided", "undecided"]),
])
def test_each_missing_file_is_named_with_why_it_cannot_be_repaired(db_session, tmp_path, landed, reasons):
    from app.core.adopt_repair import _missing

    present = _move(tmp_path, "preview", 990001, "present_preview.jpg")
    Path(present["old"]).parent.mkdir(parents=True)
    Path(present["old"]).write_bytes(b"still here")
    moves = [_move(tmp_path, "master", 990001, "a.jpg"), _move(tmp_path, "buffer", 990001, "a.raw"),
             _move(tmp_path, "thumbnail", 990001, "a_thumb.jpg"), present,
             _move(tmp_path, "colour_card_shot", 990002, "s.CR2", id_key="shot_id"),
             _move(tmp_path, "mystery", 990003, "m.bin")]

    missing = _missing(db_session, {"moves": moves}, landed)

    assert [(m.kind, m.id_key, m.owner) for m in missing] == [
        ("master", "image_id", 990001), ("buffer", "image_id", 990001), ("thumbnail", "image_id", 990001),
        ("colour_card_shot", "shot_id", 990002), ("mystery", "image_id", 990003)]
    assert [m.why_not for m in missing] == reasons
    assert all(m.key is None and m.sha1 is None for m in missing)


def _missing_master(root: Path, owner: int = 5):
    from app.core.adopt_repair import _Missing

    old, new = root / SRC / "captures" / f"{SRC}-x.jpg", root / TGT / "captures" / f"{TGT}-x.jpg"
    old.parent.mkdir(parents=True, exist_ok=True)
    new.parent.mkdir(parents=True, exist_ok=True)
    m = _Missing("master", old, new, "image_id", owner)
    m.key, m.sha1 = "captua-test/k", "0" * 40
    return m


def _copy_writes(monkeypatch, body: bytes = b"fetched bytes"):
    from app.core import adopt_refetch, offsite_restore

    def copy_result(key, path):
        Path(path).write_bytes(body)
        return 0, None

    monkeypatch.setattr(offsite_restore, "_copy_result", copy_result)
    monkeypatch.setattr(adopt_refetch, "_verify", lambda path, m, sha1, sha256, index, code, source_kind=None: index)


@pytest.mark.unit
def test_a_failed_copy_refuses_and_removes_the_staging_directory(override_projects_root, monkeypatch):
    from app.core import adopt_refetch, adopt_repair, offsite_restore
    from app.core.adopt_repair import RepairRefused

    m = _missing_master(override_projects_root)
    staging = adopt_repair.staging_dir()
    monkeypatch.setattr(offsite_restore, "_copy_result", lambda key, path: (1, "rclone stopped"))

    with pytest.raises(RepairRefused) as refused:
        adopt_refetch._fetch_and_place(True, [m], staging)

    assert (refused.value.status_code, refused.value.code, refused.value.message) == (
        503, "repair_copy_failed", adopt_repair.COPY_FAILED_MESSAGE)
    assert refused.value.extra == {"file": {"kind": "master", "image_id": 5, "path": str(m.new),
                                            "key": "captua-test/k"}}
    assert not os.path.lexists(staging) and not m.new.exists()


@pytest.mark.unit
def test_a_destination_taken_meanwhile_refuses_and_places_nothing(override_projects_root, monkeypatch):
    from app.core import adopt_refetch, adopt_repair
    from app.core.adopt_repair import RepairRefused

    m = _missing_master(override_projects_root)
    m.old.write_bytes(b"put back by hand")
    staging = adopt_repair.staging_dir()
    _copy_writes(monkeypatch)

    with pytest.raises(RepairRefused) as refused:
        adopt_refetch._fetch_and_place(True, [m], staging)

    assert (refused.value.status_code, refused.value.code, refused.value.message) == (
        409, "repair_destination_taken", adopt_repair.TAKEN_MESSAGE)
    assert refused.value.extra == {"file": {"kind": "master", "image_id": 5, "path": str(m.new),
                                            "key": "captua-test/k"}}
    assert not os.path.lexists(staging) and not m.new.exists()
    assert m.old.read_bytes() == b"put back by hand"


@pytest.mark.unit
def test_a_placement_that_cannot_be_written_refuses_and_removes_the_staging_directory(override_projects_root,
                                                                                       monkeypatch):
    from app.core import adopt_refetch, adopt_repair
    from app.core.adopt_repair import RepairRefused

    m = _missing_master(override_projects_root)
    staging = adopt_repair.staging_dir()
    _copy_writes(monkeypatch)

    def place(path, dest):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(adopt_refetch, "_place", place)
    with pytest.raises(RepairRefused) as refused:
        adopt_refetch._fetch_and_place(False, [m], staging)

    assert (refused.value.status_code, refused.value.code, refused.value.message, refused.value.extra) == (
        409, "repair_write_failed", adopt_repair.WRITE_MESSAGE, {})
    assert not os.path.lexists(staging) and not m.old.exists() and not m.new.exists()


@pytest.mark.unit
def test_a_thumbnail_is_derived_from_the_master_fetched_with_it(override_projects_root, monkeypatch):
    from app.core import adopt_refetch, adopt_repair
    from app.core.adopt_repair import _Missing

    root = override_projects_root
    m = _missing_master(root)
    thumb_old = root / SRC / "thumbnails" / "t_thumb.jpg"
    thumb_new = root / TGT / "thumbnails" / "t_thumb.jpg"
    thumb_new.parent.mkdir(parents=True, exist_ok=True)
    thumb = _Missing("thumbnail", thumb_old, thumb_new, "image_id", 5)
    thumb.source = ("master", 5)
    staging = adopt_repair.staging_dir()
    _copy_writes(monkeypatch)
    sources = []

    def derive(missing, source, staging_dir):
        sources.append((missing, source.read_bytes(), source.parent))
        made = staging_dir / "derived.part"
        made.write_bytes(b"derived thumbnail")
        return made

    monkeypatch.setattr(adopt_refetch, "_derive_thumbnail", derive)
    placed = adopt_refetch._fetch_and_place(True, [thumb, m], staging)

    assert placed == [m, thumb]
    assert sources == [(thumb, b"fetched bytes", staging)]
    assert (m.dest, thumb.dest) == (m.new, thumb_new)
    assert m.new.read_bytes() == b"fetched bytes" and thumb_new.read_bytes() == b"derived thumbnail"
    assert not os.path.lexists(staging)
