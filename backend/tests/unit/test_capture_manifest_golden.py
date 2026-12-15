"""This suite pins the exact output of the capture manifest builder, byte for byte.

app.core.capture_manifest implements the exchange contract with Fisqua, so
a manifest it builds, and a refusal it raises, must not change by one byte
when the builder is restructured. Each scenario builds a volume on the
helpers of tests/unit/test_capture_manifest_export.py and
tests/unit/test_colour_card_manifest.py, with capture ids, the manifest id,
the clock and the system version fixed, and compares the result with a
stored file under tests/fixtures/capture_manifest_golden/:

- for a built manifest, the document as json.dumps writes it, keys in the
  order the builder put them;
- for a refusal, the exception's class, its message and every problem's
  rule, message, record ids and image ids, in the order they are reported.

The scenarios cover every branch of the image entry and of the record and
volume checks: a pair, a lone image, a RAW with its preview, a record
missing a side (open and closed) and a placeholder, superseded images,
colour card sets (taken, skipped, waiting, misnamed, sharing an identity,
with the focal length in the shot's settings), rotation on and off, and a
volume with nothing to send, beside each refusal rule.

To write the stored files again, run the suite with
CAPTUA_WRITE_GOLDEN=1; a run without it only compares.

    python -m pytest tests/unit/test_capture_manifest_golden.py

Version: 0.5.0
"""

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

from tests.unit.test_capture_manifest_export import (  # noqa: F401  (tenant and vol are fixtures)
    STEM, TENANT, StagedVolume, _missing_side, _placeholder, _rotate, tenant, vol,
)
from tests.unit.test_colour_card_manifest import card_set

GOLDEN = Path(__file__).resolve().parent.parent / "fixtures" / "capture_manifest_golden"
NOW = datetime(2026, 12, 1, 12, 30, 45, tzinfo=timezone.utc)
MANIFEST_ID = uuid.UUID("11111111-2222-4333-8444-555555555555")


@pytest.fixture
def fixed(monkeypatch):
    """Capture ids from a counter, and a fixed system version."""
    from app.core import config, version

    monkeypatch.setattr(config.settings, "FISQUA_ROTATE_DEG", False)
    count = iter(range(1, 10_000))
    monkeypatch.setattr(uuid, "uuid4", lambda: uuid.UUID(int=next(count), version=4))
    monkeypatch.setattr(version, "system_version", lambda: "0.0.0-golden")


def _ask_for_shots(db):
    from app.core import unit_mode
    unit_mode.set_colour_card_shots(db, True, actor="admin")


# ---------------------------------------------------------------------------
# Scenarios: each builds on `vol` and may change settings through `mp`.
# ---------------------------------------------------------------------------

def s_pair_lone_and_raw(vol, mp):
    vol.record(layout=("left", "right"))
    vol.record(layout=("single",))
    vol.record(layout=("right",))
    vol.record(layout=("left",), ext="cr2")
    vol.record(layout=("right", "left"), ext="nef")
    vol.record(status="rejected", rejection=("blur", "  too dark  "))
    vol.record(status="rejected", rejection=("blur", None), layout=("single",))
    vol.record(status="in_review")


def s_rotation_on(vol, mp):
    _set_mp(mp, "FISQUA_ROTATE_DEG", True)
    rec = vol.record(layout=("left", "right"))
    left, right = sorted(rec.images, key=lambda i: i.role)
    _rotate(left, 90)
    _rotate(right, 0)
    [raw] = vol.record(layout=("single",), ext="cr2").images
    _rotate(raw, 180)
    vol.record(layout=("single",))


def s_rotation_off(vol, mp):
    rec = vol.record(layout=("left", "right"))
    for img in rec.images:
        _rotate(img, 270)


def s_superseded(vol, mp):
    rec = vol.record(layout=("left", "right"))
    vol.supersede(rec)
    vol.capture(rec, ("left", "right"))
    raw = vol.record(layout=("single",), ext="cr2", upload=False, preview_digest_recorded=False)
    vol.supersede(raw)
    vol.capture(raw, ("single",))
    gone = vol.record(status="rejected", rejection=("blur", "x"))
    vol.supersede(gone)


def s_missing_open_and_closed(vol, mp):
    vol.record(status="approved")
    _missing_side(vol, side="left")
    _missing_side(vol, side="right", status="approved", closed="other", note="torn out")
    _missing_side(vol, side="left", status="in_review", closed="foliation_skip")
    _placeholder(vol, request_id="req-1")
    _placeholder(vol, status="approved", closed="captured_elsewhere", note="gone")
    _placeholder(vol, status="approved", closed="leaf_missing_from_volume")
    _missing_side(vol, side="right", status="excluded")
    vol.record(status="excluded", layout=("left", "left"))


def s_only_open_missing(vol, mp):
    _placeholder(vol)


def s_request_captured_into(vol, mp):
    rec = _placeholder(vol, request_id="req-9")
    vol.capture(rec, ("left", "right"))
    rec.missing_side = None
    rec.status = "approved"
    vol.db.commit()


def s_nothing_to_send(vol, mp):
    pass


def s_only_excluded_and_rejected(vol, mp):
    vol.record(status="excluded")
    vol.record(status="rejected", rejection=("blur", None))


def s_tenant_missing(vol, mp):
    vol.record()
    _set_mp(mp, "OFFSITE_TENANT", "  ")


def s_tenant_invalid(vol, mp):
    vol.record(ext="cr2")
    _set_mp(mp, "OFFSITE_TENANT", "Captua Test")


def s_no_stem_no_project(vol, mp):
    """A volume with no stem, whose project cannot be resolved, and whose one handed-over image is verified offsite."""
    from app.core import storage_ops
    from app.models.volume import Volume
    from app.models.record import Record, RecordImage
    db = vol.db
    mp.setattr(storage_ops, "resolve_project", lambda db, volume: None)
    col = Volume(name="Tomo sin raiz", project_id=vol.project.id)
    db.add(col)
    db.commit()
    rec = Record(title="r1", volume_id=col.id, status="approved", sequence=1, capture_mode="single")
    db.add(rec)
    db.commit()
    path = vol.root / "captures" / "loose.jpg"
    path.write_bytes(b"loose")
    img = RecordImage(record_id=rec.id, capture_id=str(uuid.uuid4()), pair_id="p", role="single",
                      filename="loose.jpg", file_path=str(path), format="jpg", is_current=True)
    db.add(img)
    db.commit()
    vol.offsite(img, "capture", f"{TENANT}/loose/captures/loose.jpg", b"loose")
    return col


def s_record_checks(vol, mp):
    vol.record(status="captured", sequence=1)
    vol.record(sequence=1)
    b = vol.record(sequence=3)
    b.sequence = None
    vol.db.commit()
    vol.record(layout=("left", "left"))
    vol.record(layout=(None,))
    bare = vol.record(status="in_review")
    vol.supersede(bare)
    _missing_side(vol, side="left", status="approved", closed="leaf_missing_from_volume")
    both = _placeholder(vol, status="approved", closed="leaf_missing_from_volume")
    vol.capture(both, ("single",))
    wrong = _missing_side(vol, side="right")
    vol.capture(wrong, ("right",))
    vol.db.refresh(vol.col)


def s_object_states(vol, mp):
    vol.record()
    vol.record(upload=False)
    for state in ("uploaded", "reserved"):
        rec = vol.record(layout=("single",), upload=False)
        [img] = rec.images
        vol.offsite(img, "capture", f"{TENANT}/{STEM}/captures/{img.filename}", b"x", state=state)
    for refusal in ("remote_differs", "fixity"):
        rec = vol.record(layout=("single",), upload=False)
        [img] = rec.images
        vol.offsite(img, "capture", f"{TENANT}/{STEM}/captures/{img.filename}", b"x",
                    state="refused", refusal=refusal)
    rec = vol.record(layout=("single",), ext="cr2", upload=False)
    [img] = rec.images
    vol.offsite(img, "capture", f"{TENANT}/{STEM}/captures/{img.filename}", b"x", state="refused")
    vol.record(layout=("single",), capture_id=False)


def s_preview_states(vol, mp):
    vol.record()
    rec = vol.record(layout=("single",), ext="cr2", upload=False)
    [img] = rec.images
    vol.offsite(img, "capture", f"{TENANT}/{STEM}/captures/{img.filename}", b"x")
    vol.offsite(img, "preview", f"{TENANT}/{STEM}/previews/{STEM}-img_0002_c0_preview.jpg", b"y", state="refused")
    rec = vol.record(layout=("single",), ext="cr2", upload=False)
    [img] = rec.images
    vol.offsite(img, "capture", f"{TENANT}/{STEM}/captures/{img.filename}", b"x")
    vol.offsite(img, "preview", f"{TENANT}/{STEM}/previews/{STEM}-img_0003_c0_preview.jpg", b"y", state="uploaded")
    rec = vol.record(layout=("single",), ext="cr2", upload=False)
    [img] = rec.images
    vol.offsite(img, "capture", f"{TENANT}/{STEM}/captures/{img.filename}", b"x")
    rec = vol.record(layout=("single",), ext="cr2", upload=False)
    [img] = rec.images
    (vol.root / "previews" / f"{Path(img.filename).stem}_preview.jpg").unlink()
    vol.offsite(img, "capture", f"{TENANT}/{STEM}/captures/{img.filename}", b"x")
    rec = vol.record(layout=("single",), ext="cr2", upload=False)
    [img] = rec.images
    vol.offsite(img, "capture", f"{TENANT}/{STEM}/captures/{img.filename}", b"x")
    vol.offsite(img, "preview", f"{TENANT}/{STEM}/previews/{STEM}-img_0001_c0_preview.jpg", b"y")
    rec = vol.record(layout=("single",), upload=False)
    [img] = rec.images
    vol.offsite(img, "capture", f"{TENANT}/{STEM}/captures/{STEM}-img_0007_c0.cr2", b"x")
    vol.record(layout=("left", "right"), ext="cr2", preview_digest_recorded=False)


def s_backfilled_preview_digest(vol, mp):
    rec = vol.record(layout=("single",), ext="cr2", preview_digest_recorded=False)
    [img] = rec.images
    import hashlib
    name = f"{Path(img.filename).stem}_preview.jpg"
    digest = hashlib.sha256((vol.root / "previews" / name).read_bytes()).hexdigest()
    vol.manifest_line({"record_type": "preview_digest", "capture_id": img.capture_id, "image_id": img.id,
                       "files": [{"role": "single_preview", "relative_path": f"previews/{name}",
                                  "bytes": 1, "mimetype": "image/jpeg", "sha256": digest}],
                       "computed_at": "2026-10-24T00:00:00+00:00", "backfilled": True})


def s_keys_and_names(vol, mp):
    vol.record()
    keys = [
        f"{TENANT}/xx-other-002/captures/{STEM}-img_0002_c0.jpg",
        f"{TENANT}/{STEM}/captures/sub/{STEM}-img_0003_c0.jpg",
        f"{TENANT}/{STEM}/captures/folio_001.jpg",
        f"{TENANT}/{STEM}/captures/{STEM}-img_0005_c0_img9.jpg",
        f"{TENANT}/{STEM}/captures/{STEM}-img_0001_c0.tif",
        f"{TENANT}/{STEM}/captures/",
    ]
    for key in keys:
        rec = vol.record(layout=("single",), upload=False)
        [img] = rec.images
        vol.offsite(img, "capture", key, b"x")
    rec = vol.record(layout=("single",), record_digest=False)
    [img] = rec.images
    vol.manifest_line({"capture_id": img.capture_id, "files": [
        {"role": "single", "relative_path": f"captures/{img.filename}", "sha256": "ABC" + "0" * 61}]})
    vol.record(layout=("single",), record_digest=False)


def s_colour_cards_present(vol, mp):
    _ask_for_shots(vol.db)
    card_set(vol, raw=True, first={"settings": {"driver": "chdk", "camera": {"zoom_step": 3}, "capture": {},
                                                "exif": {"focal_length": 7.4, "iso": 100}}})
    vol.record()
    vol.record(layout=("single",), ext="cr2")
    card_set(vol, cameras=(0,))
    vol.record(layout=("single",))
    card_set(vol)


def s_colour_cards_skipped(vol, mp):
    _ask_for_shots(vol.db)
    vol.record()
    card_set(vol)
    card_set(vol, outcome="skipped")
    vol.record()


def s_colour_cards_setting_off(vol, mp):
    card_set(vol)
    vol.record()


def s_colour_cards_waiting(vol, mp):
    _ask_for_shots(vol.db)
    card_set(vol, raw=True, preview_upload=False)
    vol.record()


def s_colour_cards_waiting_and_refused(vol, mp):
    _ask_for_shots(vol.db)
    card_set(vol, upload=False)
    vol.record(status="captured")


def s_colour_cards_key_and_identity(vol, mp):
    _ask_for_shots(vol.db)
    _s, shots = card_set(vol, first={"filename": "a/b.jpg"})
    rec = vol.record()
    shots[1].capture_id = rec.images[0].capture_id
    vol.db.commit()


def _set_mp(mp, name, value):
    from app.core import config
    mp.setattr(config.settings, name, value)


SCENARIOS = {name[2:]: fn for name, fn in globals().items() if name.startswith("s_") and callable(fn)}


def _outcome(db, col) -> str:
    from app.core.capture_manifest import ManifestRefused, build_capture_manifest

    try:
        doc = build_capture_manifest(db, col, now=NOW, new_id=lambda: MANIFEST_ID)
    except ManifestRefused as exc:
        return json.dumps({"refused": type(exc).__name__, "message": exc.message,
                           "problems": [p.as_dict() for p in exc.problems]},
                          indent=1, ensure_ascii=False) + "\n"
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


@pytest.mark.unit
@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_the_manifest_is_byte_identical_to_the_stored_one(db_session, vol, fixed, monkeypatch, name):
    col = SCENARIOS[name](vol, monkeypatch) or vol.col
    db_session.expire_all()
    got = _outcome(db_session, col)
    path = GOLDEN / f"{name}.json"
    if os.environ.get("CAPTUA_WRITE_GOLDEN") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(got, encoding="utf-8")
    assert got == path.read_text(encoding="utf-8")


@pytest.mark.unit
def test_every_rule_is_pinned_by_a_scenario():
    """Every refusal rule of the builder appears in at least one stored file."""
    from app.core.capture_manifest import RULES
    seen = set()
    for path in GOLDEN.glob("*.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        seen |= {p["rule"] for p in doc.get("problems", [])}
    assert set(RULES) - seen == set()


@pytest.mark.unit
def test_a_capture_record_naming_unread_exposure_settings_sends_the_same_manifest(db_session, vol, fixed):
    """`exposure_unread` in a capture record's camera configuration (NEH-486) is not sent to Fisqua."""
    from capture.camera import CameraConfig

    _ask_for_shots(db_session)
    card_set(vol)
    vol.record()
    vol.record(layout=("single",), ext="cr2")
    path = vol.root / "metadata" / "manifest.jsonl"
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def with_configs(extra):
        config = {**CameraConfig(camera_index=0).to_dict(), **extra}
        path.write_text("".join(
            json.dumps({**line, "cameras": [{"camera_index": 0, "config": config}]} if "files" in line else line)
            + "\n" for line in lines), encoding="utf-8")
        db_session.expire_all()
        return _outcome(db_session, vol.col)

    without = with_configs({})
    with_field = with_configs({"exposure_unread": ["iso", "aperture"]})

    assert '"refused"' not in without
    assert with_field == without
