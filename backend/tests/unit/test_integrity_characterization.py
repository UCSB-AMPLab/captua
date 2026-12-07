"""The integrity module's whole output over one tree, pinned before its functions were split (NEH-277).

build_fixity_index, capture_record_lines, verify_images_against_manifest and
run_integrity_check decide whether archival files are intact. Each test here
builds one tree that reaches every branch those functions take on real
input, runs the function as it is, and compares everything it returns, and
the WARNING lines it logs, with what the code returned before the split:
the files missing, changed, extra and freed, the manifests that cannot be
read, the lines that do not parse, chains of relocations across manifests,
two relocation records that disagree, sidecars that follow their masters,
colour card shots, and a file that cannot be read.

Paths are compared relative to the per-test projects root, written `<root>`.

Version: 0.5.0
"""

import hashlib
import json
import logging
import os
from datetime import datetime
from pathlib import Path

import pytest


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _lines(path: Path, records) -> None:
    """Write a manifest: each item a dict (one JSON line) or a str (written as it is)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in records) + "\n", encoding="utf-8")


def _norm(value, root: Path):
    """`value` with the root's spellings written `<root>`, sets sorted into lists, tuple keys joined."""
    real, plain = str(root.resolve()), str(root)
    if isinstance(value, str):
        return value.replace(real, "<root>").replace(plain, "<root>")
    if isinstance(value, dict):
        return {(_norm("|".join(map(str, k)), root) if isinstance(k, tuple) else _norm(k, root)): _norm(v, root)
                for k, v in value.items()}
    if isinstance(value, (set, frozenset)):
        return sorted(_norm(v, root) for v in value)
    if isinstance(value, (list, tuple)):
        return [_norm(v, root) for v in value]
    return value


@pytest.fixture
def data_dir(override_projects_root, tmp_path, monkeypatch):
    """A data directory of this test's own, so the uploads the check walks are this test's only."""
    from app.core import config

    d = tmp_path / "data"
    d.mkdir()
    monkeypatch.setattr(config.settings, "DATA_DIR", str(d))
    return d


# ---------------------------------------------------------------------------
# build_fixity_index and capture_record_lines
# ---------------------------------------------------------------------------

def _manifest_tree(root: Path) -> None:
    """Manifests that reach every branch of build_fixity_index and capture_record_lines. Digests are labels; nothing is hashed."""
    _lines(root / "proj" / "metadata" / "manifest.jsonl", [
        "",
        '{"capture_id": "torn", "files": [',
        "[1, 2]",
        {"files": [{"sha256": "s-nocid", "relative_path": "images/nocid.jpg"}]},
        {"capture_id": "c1", "timestamp_utc": "t1", "files": [
            "not a file entry",
            {"relative_path": "images/nosha.jpg"},
            {"sha256": "s-a1", "relative_path": "images/a1.jpg"},
            {"sha256": "s-a2", "relative_path": "images/a2.cr2"},
            {"sha256": "s-a2p", "relative_path": "images/a2_preview.jpg", "role": "main_preview"},
        ]},
        # Two relocation records of one image that disagree, and two that agree.
        {"record_type": "relocation", "capture_id": "c2", "image_id": 2, "sha256": "s-x", "from": "images/x0.jpg",
         "to": "images/x1.jpg"},
        {"record_type": "relocation", "capture_id": "c2", "image_id": 2, "sha256": "s-y", "from": "images/x1.jpg",
         "to": "images/x2.jpg"},
        {"record_type": "relocation", "capture_id": "c2", "image_id": 3, "sha256": "s-z", "from": "images/y0.jpg",
         "to": "images/y1.jpg"},
        {"record_type": "relocation", "capture_id": "c2", "image_id": 3, "sha256": "s-z", "from": "images/y1.jpg",
         "to": "images/y2.jpg"},
        # A chain with no image id, continued in the volume's manifest.
        {"capture_id": "c4", "files": [{"sha256": "s-b", "relative_path": "images/b0.jpg"}]},
        {"record_type": "relocation", "capture_id": "c4", "from": "images/b0.jpg", "to": "images/b1.jpg"},
        {"record_type": "relocation", "capture_id": "c4", "from": "images/b0.jpg"},
        # A colour card shot: its paths only.
        {"record_type": "calibration", "capture_id": "c9", "files": [
            {"relative_path": "calibration/card.jpg", "sha256": "s-card"}, "bad", {"sha256": "s-none"}]},
        # A backfilled preview digest.
        {"record_type": "preview_digest", "capture_id": "c1",
         "files": [{"sha256": "s-a3p", "relative_path": "images/a3_preview.jpg"}]},
        # A RAW master renamed with its image id: its preview follows.
        {"capture_id": "c5", "files": [{"sha256": "s-r", "relative_path": "images/r0.cr2"},
                                       {"sha256": "s-rp", "relative_path": "images/r0_preview.jpg",
                                        "role": "main_preview"}]},
        {"record_type": "relocation", "capture_id": "c5", "image_id": 5, "sha256": "s-r", "from": "images/r0.cr2",
         "to": "images/r1.cr2"},
        # A JPEG master with a `.raw` buffer, renamed by a chain: the buffer follows.
        {"capture_id": "c6", "files": [{"sha256": "s-j", "relative_path": "images/j0.jpg"},
                                       {"sha256": "s-jr", "relative_path": "images/j0.raw"}]},
        {"record_type": "relocation", "capture_id": "c6", "from": "images/j0.jpg", "to": "images/j1.jpg"},
        # A relocation whose `from` is not text: skipped and logged (NEH-464).
        {"record_type": "relocation", "capture_id": "c6", "from": 7, "to": None},
    ])
    _lines(root / "xx-test-001" / "metadata" / "manifest.jsonl", [
        {"record_type": "relocation", "capture_id": "c4", "from": "../proj/images/b1.jpg",
         "to": "../proj/images/b2.jpg"},
        # A copy naming the files where they were captured, outside the volume.
        {"capture_id": "c1", "timestamp_utc": "t1", "copied_from": "proj/metadata/manifest.jsonl",
         "files": [{"sha256": "s-a1", "relative_path": "../proj/images/a1.jpg"}]},
        # The volume's own, naming only its files: an adoption's copy, and a capture made there.
        {"capture_id": "c7", "copied_from": "other/metadata/manifest.jsonl",
         "files": [{"sha256": "s-v1", "relative_path": "captures/v1.jpg"}]},
        {"capture_id": "c8", "files": [{"sha256": "s-v2", "relative_path": "captures/v2.jpg"}]},
        # A capture whose record only a copy holds.
        {"capture_id": "c11", "copied_from": "gone/metadata/manifest.jsonl",
         "files": [{"sha256": "s-v3", "relative_path": "../gone/images/v3.jpg"}]},
        "not json",
    ])
    _lines(root / "other" / "metadata" / "manifest.jsonl", [
        {"capture_id": "c7", "files": [{"sha256": "s-v1", "relative_path": "images/v1.jpg"}]},
        {"capture_id": "c8", "files": [{"sha256": "s-v2", "relative_path": "images/v2.jpg"}]},
    ])
    # A manifest that cannot be read.
    (root / "broken" / "metadata" / "manifest.jsonl").mkdir(parents=True)
    # A deleted project's manifest: its paths stay relative to the project's directory.
    _lines(root / ".retired-manifests" / "old-20260101T000000Z-manifest.jsonl", [
        {"capture_id": "c10", "files": [{"sha256": "s-old", "relative_path": "images/z.jpg"}]},
    ])


EXPECTED_INDEX = {
    "by_path": {
        "c1": {"<root>/proj/images/a1.jpg": "s-a1", "<root>/proj/images/a2.cr2": "s-a2",
               "<root>/proj/images/a2_preview.jpg": "s-a2p", "<root>/proj/images/a3_preview.jpg": "s-a3p"},
        "c10": {"<root>/old/images/z.jpg": "s-old"},
        "c11": {"<root>/gone/images/v3.jpg": "s-v3"},
        "c4": {"<root>/proj/images/b0.jpg": "s-b", "<root>/proj/images/b1.jpg": "s-b",
               "<root>/proj/images/b2.jpg": "s-b"},
        "c5": {"<root>/proj/images/r0.cr2": "s-r", "<root>/proj/images/r0_preview.jpg": "s-rp",
               "<root>/proj/images/r1_preview.jpg": "s-rp"},
        "c6": {"<root>/proj/images/j0.jpg": "s-j", "<root>/proj/images/j0.raw": "s-jr",
               "<root>/proj/images/j1.jpg": "s-j", "<root>/proj/images/j1.raw": "s-jr"},
        "c7": {"<root>/other/images/v1.jpg": "s-v1", "<root>/xx-test-001/captures/v1.jpg": "s-v1"},
        "c8": {"<root>/other/images/v2.jpg": "s-v2", "<root>/xx-test-001/captures/v2.jpg": "s-v2"},
    },
    "by_name": None,
    "by_image": {"c2|2": None, "c2|3": "s-z", "c5|5": "s-r"},
    "captured": ["c1", "c10", "c11", "c4", "c5", "c6", "c7", "c8"],
    "previews": ["<root>/proj/images/a2_preview.jpg", "<root>/proj/images/a3_preview.jpg",
                 "<root>/proj/images/r0_preview.jpg", "<root>/proj/images/r1_preview.jpg"],
    "calibration": ["<root>/proj/calibration/card.jpg"],
}


def _index_as_dict(index, root):
    return _norm({"by_path": index.by_path, "by_name": index.by_name, "by_image": index.by_image,
                  "captured": index.captured, "previews": index.previews, "calibration": index.calibration}, root)


@pytest.mark.unit
def test_the_fixity_index_of_a_tree_of_manifests(override_projects_root, caplog):
    from app.core.integrity import build_fixity_index

    root = override_projects_root
    _manifest_tree(root)
    with caplog.at_level(logging.WARNING, logger="app.core.integrity"):
        index = build_fixity_index(root)
    got = _index_as_dict(index, root)
    expected = dict(EXPECTED_INDEX)
    expected["by_name"] = {cid: {Path(p).name: sha for p, sha in paths.items()}
                           for cid, paths in EXPECTED_INDEX["by_path"].items()}
    assert got == expected
    assert sorted(_norm(r.getMessage(), root) for r in caplog.records) == [
        "Capture manifest <root>/proj/metadata/manifest.jsonl: skipped 1 line(s) that are not JSON or not "
        "UTF-8 (torn writes)",
        "Capture manifest <root>/proj/metadata/manifest.jsonl: skipped a line whose path is not text: "
        '{"record_type": "relocation", "capture_id": "c6", "from": 7, "to": null}',
        "Capture manifest <root>/xx-test-001/metadata/manifest.jsonl: skipped 1 line(s) that are not JSON or not "
        "UTF-8 (torn writes)",
        "Relocation records of image 2 (capture c2) disagree on its sha256",
    ]


@pytest.mark.unit
def test_the_fixity_index_of_a_missing_root_and_of_a_filtered_tree(override_projects_root):
    from app.core.integrity import build_fixity_index

    root = override_projects_root
    empty = build_fixity_index(root / "nowhere")
    assert _index_as_dict(empty, root) == {"by_path": {}, "by_name": {}, "by_image": {}, "captured": [],
                                           "previews": [], "calibration": []}
    _manifest_tree(root)
    only_volume = build_fixity_index(root, include=lambda m: m.parent.parent.name == "xx-test-001")
    assert _index_as_dict(only_volume, root) == {
        "by_path": {"c1": {"<root>/proj/images/a1.jpg": "s-a1"}, "c11": {"<root>/gone/images/v3.jpg": "s-v3"},
                    "c7": {"<root>/xx-test-001/captures/v1.jpg": "s-v1"},
                    "c8": {"<root>/xx-test-001/captures/v2.jpg": "s-v2"}},
        "by_name": {"c1": {"a1.jpg": "s-a1"}, "c11": {"v3.jpg": "s-v3"}, "c7": {"v1.jpg": "s-v1"},
                    "c8": {"v2.jpg": "s-v2"}},
        "by_image": {}, "captured": ["c1", "c11", "c7", "c8"], "previews": [], "calibration": [],
    }


@pytest.mark.unit
def test_the_capture_record_lines_of_a_tree_of_manifests(override_projects_root):
    from app.core.integrity import capture_record_lines

    root = override_projects_root
    _manifest_tree(root)
    ids = {"c1", "c4", "c7", "c8", "c10", "c11", "c2", "c9", "nowhere"}

    def captures(lines):
        return [(json.loads(line)["capture_id"], "copied_from" in json.loads(line),
                 [f.get("relative_path") for f in json.loads(line)["files"] if isinstance(f, dict)])
                for line in lines]

    assert captures(capture_record_lines(root, ids)) == [
        ("c10", False, ["images/z.jpg"]),
        ("c7", False, ["images/v1.jpg"]),
        ("c8", False, ["images/v2.jpg"]),
        ("c1", False, ["images/nosha.jpg", "images/a1.jpg", "images/a2.cr2", "images/a2_preview.jpg"]),
        ("c4", False, ["images/b0.jpg"]),
        # Two records of c8 that are not copies: both are returned.
        ("c8", False, ["captures/v2.jpg"]),
        ("c11", True, ["../gone/images/v3.jpg"]),
    ]
    assert captures(capture_record_lines(root, ids, volume_root=root / "xx-test-001")) == [
        ("c10", False, ["images/z.jpg"]),
        ("c1", False, ["images/nosha.jpg", "images/a1.jpg", "images/a2.cr2", "images/a2_preview.jpg"]),
        ("c4", False, ["images/b0.jpg"]),
        ("c7", True, ["captures/v1.jpg"]),
        ("c8", False, ["captures/v2.jpg"]),
        ("c11", True, ["../gone/images/v3.jpg"]),
    ]
    assert captures(capture_record_lines(root, ids, include=lambda m: m.parent.parent.name == "proj")) == [
        ("c1", False, ["images/nosha.jpg", "images/a1.jpg", "images/a2.cr2", "images/a2_preview.jpg"]),
        ("c4", False, ["images/b0.jpg"]),
    ]


# ---------------------------------------------------------------------------
# verify_images_against_manifest and run_integrity_check
# ---------------------------------------------------------------------------

def _check_tree(db, root: Path, data_dir: Path) -> dict:
    """Rows, files and manifests that reach every branch of the two checks; returns the unreadable file."""
    from app.models.volume import Volume
    from app.models.colour_card import ColourCardSet, ColourCardShot
    from app.models.project import Project
    from app.models.record import Record, RecordImage

    project = Project(name="p")
    db.add(project)
    db.commit()
    record = Record(title="r", project_id=project.id, status="in_review", capture_mode="single")
    loose = Record(title="loose", status="in_review", capture_mode="single")
    db.add_all([record, loose])
    db.commit()

    images = root / "p" / "images"
    images.mkdir(parents=True)
    thumbs = images / "thumbnails"
    thumbs.mkdir()
    freed = datetime(2026, 11, 1)
    files = {}

    def put(name: str, data: bytes) -> Path:
        (images / name).write_bytes(data)
        files[name] = _sha(data)
        return images / name

    put("a.jpg", b"a")
    (thumbs / "a_t.jpg").write_bytes(b"thumb a")
    put("c.jpg", b"c")
    put("d.cr2", b"d")
    put("d_preview.jpg", b"d preview")
    put("e_preview.jpg", b"e preview")
    put("f.jpg", b"f changed")
    put("g.jpg", b"g")
    put("h.cr2", b"h")
    put("h_preview.jpg", b"h preview")
    put("i.jpg", b"i")
    put("i.raw", b"i buffer")
    unreadable = put("j.jpg", b"j")
    put("stray.jpg", b"stray")
    put("z_preview.jpg", b"z preview")
    put("notes.txt", b"not an image")

    _lines(root / "p" / "metadata" / "manifest.jsonl", [
        {"capture_id": "c-a", "files": [{"sha256": files["a.jpg"], "relative_path": "images/a.jpg"}]},
        {"capture_id": "c-b", "files": [{"sha256": _sha(b"b"), "relative_path": "images/b.jpg"}]},
        {"capture_id": "c-c", "files": [{"sha256": files["c.jpg"], "relative_path": "images/c.jpg"}]},
        {"capture_id": "c-d", "files": [{"sha256": files["d.cr2"], "relative_path": "images/d.cr2"}]},
        {"capture_id": "c-f", "files": [{"sha256": _sha(b"f"), "relative_path": "images/f.jpg"}]},
        {"capture_id": "c-g", "files": [{"sha256": _sha(b"other"), "relative_path": "images/other.jpg"}]},
        {"capture_id": "c-h", "files": [{"sha256": files["h.cr2"], "relative_path": "images/h.cr2"}]},
        {"capture_id": "c-i", "files": [{"sha256": files["i.jpg"], "relative_path": "images/i.jpg"}]},
        {"capture_id": "c-j", "files": [{"sha256": files["j.jpg"], "relative_path": "images/j.jpg"}]},
        # A deleted capture's RAW master and its preview: the preview is an orphan.
        {"capture_id": "c-z", "files": [{"sha256": _sha(b"z"), "relative_path": "images/z.cr2"},
                                        {"sha256": files["z_preview.jpg"], "relative_path": "images/z_preview.jpg",
                                         "role": "main_preview"}]},
    ])

    def row(name, capture_id, **kw):
        db.add(RecordImage(record_id=record.id, filename=name, file_path=str(images / name), capture_id=capture_id,
                           format=name.rsplit(".", 1)[1], file_size=1, **kw))

    row("a.jpg", "c-a", thumbnail_path=str(thumbs / "a_t.jpg"))
    row("b.jpg", "c-b")
    row("c.jpg", "c-c", thumbnail_path=str(thumbs / "gone_t.jpg"))
    row("d.cr2", "c-d", master_freed_at=freed, master_freed_bytes=1)
    row("e.cr2", "c-e", master_freed_at=freed, master_freed_bytes=1)
    row("f.jpg", "c-f")
    row("g.jpg", "c-g")
    row("h.cr2", "c-h")
    row("i.jpg", "c-i")
    row("j.jpg", "c-j")
    row("k.jpg", None)
    db.add(RecordImage(record_id=record.id, filename="out.jpg", file_path="/elsewhere/out.jpg", capture_id="c-out",
                       format="jpg", file_size=1))
    db.commit()

    uploads = data_dir / "uploads"
    uploads.mkdir()
    (uploads / "u.png").write_bytes(b"upload")

    vol = Volume(name="v", project_id=project.id, filename_stem="xx-test-002")
    db.add(vol)
    db.commit()
    card = ColourCardSet(volume_id=vol.id, number=1, outcome="taken", capture_mode="dual", cameras=[],
                         opened_at=freed, completed_at=freed, after_image_id=0)
    db.add(card)
    db.commit()
    cal = root / "xx-test-002" / "calibration"
    cal.mkdir(parents=True)
    (cal / "s1.jpg").write_bytes(b"s1")
    (cal / "s1.raw").write_bytes(b"s1 buffer")
    (cal / "s2.cr2").write_bytes(b"s2 changed")
    db.add_all([
        ColourCardShot(set_id=card.id, camera_index=0, capture_id="k1", filename="s1.jpg", file_path=str(cal / "s1.jpg"),
                       sha256=_sha(b"s1"), captured_at=freed),
        ColourCardShot(set_id=card.id, camera_index=1, capture_id="k2", filename="s2.cr2", file_path=str(cal / "s2.cr2"),
                       sha256=_sha(b"s2"), preview_filename="s2_preview.jpg",
                       preview_path=str(cal / "s2_preview.jpg"), preview_sha256=_sha(b"s2 preview"),
                       captured_at=freed),
    ])
    db.commit()
    return {"unreadable": unreadable, "files": files}


@pytest.fixture
def check_tree(db_session, override_projects_root, data_dir):
    tree = _check_tree(db_session, override_projects_root, data_dir)
    os.chmod(tree["unreadable"], 0)
    yield tree
    os.chmod(tree["unreadable"], 0o644)


@pytest.mark.unit
def test_verify_images_against_manifest_over_every_kind_of_image(db_session, override_projects_root, check_tree):
    from app.core.integrity import verify_images_against_manifest
    from app.models.record import RecordImage

    files = check_tree["files"]
    got = _norm(verify_images_against_manifest(db_session.query(RecordImage).order_by(RecordImage.id).all()),
                override_projects_root)
    assert got == [
        {"reason": "mismatch", "record_image_id": 6, "record_id": 1, "file_path": "<root>/p/images/f.jpg",
         "expected_sha256": _sha(b"f"), "actual_sha256": files["f.jpg"]},
        {"reason": "unresolved", "record_image_id": 7, "record_id": 1, "capture_id": "c-g",
         "file_path": "<root>/p/images/g.jpg"},
    ]


@pytest.mark.unit
def test_the_integrity_report_over_every_kind_of_file(db_session, override_projects_root, data_dir, check_tree):
    from app.core.integrity import run_integrity_check

    files = check_tree["files"]
    report = _norm(run_integrity_check(db_session, verify_hashes=True, max_hash_checks=None), override_projects_root)
    report["orphan_files"] = sorted(report["orphan_files"])
    uploads = str((data_dir / "uploads" / "u.png").resolve())
    assert report == {
        "summary": {
            "db_images": 12, "missing_files": 3, "freed_files": 2, "missing_thumbnails": 1, "orphan_files": 3,
            "hashes_checked": 7, "hashes_eligible": 8, "hash_sampled": True, "manifest_mismatches": 1,
            "manifest_missing_entry": 1, "orphan_records": 1, "colour_card_shots": 2,
            "missing_colour_card_files": 1, "colour_card_mismatches": 1, "ok": False,
        },
        "missing_files": [
            {"record_image_id": 2, "record_id": 1, "file_path": "<root>/p/images/b.jpg"},
            {"record_image_id": 11, "record_id": 1, "file_path": "<root>/p/images/k.jpg"},
            {"record_image_id": 12, "record_id": 1, "file_path": "/elsewhere/out.jpg"},
        ],
        "freed_files": [
            {"record_image_id": 4, "record_id": 1, "file_path": "<root>/p/images/d.cr2",
             "freed_at": "2026-11-01T00:00:00"},
            {"record_image_id": 5, "record_id": 1, "file_path": "<root>/p/images/e.cr2",
             "freed_at": "2026-11-01T00:00:00"},
        ],
        "missing_thumbnails": [{"record_image_id": 3, "thumbnail_path": "<root>/p/images/thumbnails/gone_t.jpg"}],
        "orphan_files": sorted(["<root>/p/images/stray.jpg", "<root>/p/images/z_preview.jpg", uploads]),
        "manifest_mismatches": [{"record_image_id": 6, "file_path": "<root>/p/images/f.jpg",
                                 "expected_sha256": _sha(b"f"), "actual_sha256": files["f.jpg"]}],
        "manifest_missing_entry": [{"record_image_id": 7, "capture_id": "c-g",
                                    "file_path": "<root>/p/images/g.jpg"}],
        "orphan_records": [{"record_id": 2, "title": "loose"}],
        "missing_colour_card_files": [{"colour_card_shot_id": 2, "volume_id": 1, "kind": "preview",
                                       "file_path": "<root>/xx-test-002/calibration/s2_preview.jpg"}],
        "colour_card_mismatches": [{"colour_card_shot_id": 2, "kind": "shot",
                                    "file_path": "<root>/xx-test-002/calibration/s2.cr2",
                                    "expected_sha256": _sha(b"s2"), "actual_sha256": _sha(b"s2 changed")}],
    }


@pytest.mark.unit
def test_the_integrity_report_without_hashing(db_session, override_projects_root, check_tree):
    from app.core.integrity import run_integrity_check

    summary = run_integrity_check(db_session, verify_hashes=False)["summary"]
    assert (summary["hashes_checked"], summary["hashes_eligible"], summary["hash_sampled"],
            summary["manifest_mismatches"], summary["manifest_missing_entry"], summary["colour_card_mismatches"],
            summary["ok"]) == (0, 0, False, 0, 0, 0, False)
