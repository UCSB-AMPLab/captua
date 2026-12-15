"""The rebuild's refusals of a bundle's plan.json and images.jsonl, and two late refusals of an applied run.

load_bundle reads a bundle without the database: each refusal is pinned by
its message and its problems, on the default bundle of
test_rebuild_volume.py with one field changed. _record_problem is pinned on
one plan record at a time. The run's two late refusals are a counter above
counterAfter with a record of the volume's own, and a master put on the card
between the checks and the counter's raise.

    python -m pytest tests/unit/test_rebuild_volume_refusals.py

Version: 0.5.0
"""

import json
from pathlib import Path

import pytest

from tests.unit.test_image_upload import STEM, _volume, remote  # noqa: F401
from tests.unit.test_rebuild_volume import (
    COUNTER_AFTER, _bundle, _capture_id, _name, _pair_id, _rebuild, _refused, _set_counter,
)


def _load(bundle: Path, stem: str = STEM):
    from app.core.rebuild_volume_bundle import load_bundle

    return load_bundle(str(bundle), stem)


def _load_refused(bundle: Path):
    from app.core.rebuild_volume_bundle import RebuildRefused

    with pytest.raises(RebuildRefused) as caught:
        _load(bundle)
    return str(caught.value), caught.value.problems


def _plan(bundle: Path) -> dict:
    return json.loads((bundle / "plan.json").read_text())


def _write_plan(bundle: Path, plan) -> None:
    (bundle / "plan.json").write_text(json.dumps(plan))


def _image_lines(bundle: Path) -> list:
    return [json.loads(line) for line in (bundle / "images.jsonl").read_text().splitlines()]


def _write_image_lines(bundle: Path, lines: list) -> None:
    (bundle / "images.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))


@pytest.mark.unit
def test_a_default_bundle_loads_in_ordinal_order(tmp_path):
    counter_after, planned = _load(_bundle(tmp_path, None, put=False))
    assert counter_after == COUNTER_AFTER
    assert [(p.ordinal, p.number, p.mode, p.capture_id, p.pair_id) for p in planned] == [
        (1, 1, "dual", _capture_id(1), _pair_id(1)), (2, 2, "dual", _capture_id(2), _pair_id(2)),
        (3, 3, "single", _capture_id(3), None)]
    assert [[(i.volume_order, i.filename, i.role) for i in p.images] for p in planned] == [
        [(2, _name(1, 0), "left"), (1, _name(1, 1), "right")],
        [(4, _name(2, 0), "left"), (3, _name(2, 1), "right")],
        [(5, _name(3, 0), "single")]]
    assert planned[0].images[0].source_bucket == "zasqua-transition"


@pytest.mark.unit
def test_a_bundle_that_is_not_a_directory_is_refused(tmp_path):
    message, problems = _load_refused(tmp_path / "absent")
    assert message == f"{tmp_path / 'absent'} is not a directory"
    assert problems == []


@pytest.mark.unit
@pytest.mark.parametrize("plan,message", [
    ([1, 2], "plan.json is not a JSON object"),
    ({"stem": STEM, "counterAfter": -1, "records": [{}]},
     "plan.json's counterAfter -1 is not a whole number from 0 to 9999"),
    ({"stem": STEM, "counterAfter": "5", "records": [{}]},
     "plan.json's counterAfter '5' is not a whole number from 0 to 9999"),
    ({"stem": STEM, "counterAfter": 5, "records": []},
     "plan.json has no records (the plan shape of 0.1, one entry per image, is not read)"),
    ({"stem": STEM, "counterAfter": 5},
     "plan.json has no records (the plan shape of 0.1, one entry per image, is not read)"),
])
def test_a_plan_envelope_that_cannot_be_read_is_refused(tmp_path, plan, message):
    from app.core.capture_naming import MAX_CAPTURE_NUMBER

    bundle = _bundle(tmp_path, None, put=False)
    _write_plan(bundle, plan)
    got, problems = _load_refused(bundle)
    assert got == message.replace("9999", str(MAX_CAPTURE_NUMBER))
    assert problems == []


@pytest.mark.unit
def test_an_index_offset_out_of_range_is_refused_with_its_problem(tmp_path):
    from app.core.capture_naming import MAX_CAPTURE_NUMBER

    bundle = _bundle(tmp_path, None, put=False, envelope_over={"indexOffset": -2})
    message, problems = _load_refused(bundle)
    assert message == f"plan.json's indexOffset -2 is not a whole number from 0 to {MAX_CAPTURE_NUMBER}"
    assert problems == [{"reason": "index_offset_invalid", "value": -2}]


@pytest.mark.unit
def test_plan_records_that_are_not_objects_or_have_no_valid_ordinal_are_refused_together(tmp_path):
    bundle = _bundle(tmp_path, None, put=False)
    plan = _plan(bundle)
    plan["records"][1] = "a record"
    plan["records"][2]["ordinal"] = 0
    plan["records"][0]["mode"] = "triple"
    _write_plan(bundle, plan)
    message, problems = _load_refused(bundle)
    assert message == "plan.json has 3 invalid record(s) (malformed_plan_record, mode_invalid, ordinal_invalid)"
    assert problems == [{"ordinal": 1, "reason": "mode_invalid", "value": "triple"},
                        {"index": 1, "reason": "malformed_plan_record"},
                        {"index": 2, "reason": "ordinal_invalid", "value": 0}]


@pytest.mark.unit
def test_a_record_problem_after_a_repeat_check_is_the_one_reported(tmp_path):
    """A record refused is not checked for repeats: only the record's own problems are reported."""
    bundle = _bundle(tmp_path, None, put=False)
    plan = _plan(bundle)
    plan["records"][2]["captureId"] = plan["records"][0]["captureId"]
    plan["records"][1]["capturedAt"] = "not a time"
    _write_plan(bundle, plan)
    message, problems = _load_refused(bundle)
    assert message == "plan.json has 1 invalid record(s) (captured_at_invalid)"
    assert problems == [{"ordinal": 2, "reason": "captured_at_invalid", "value": "not a time"}]


@pytest.mark.unit
def test_a_repeated_capture_id_is_refused_naming_both_records(tmp_path):
    bundle = _bundle(tmp_path, None, put=False)
    plan = _plan(bundle)
    plan["records"][2]["captureId"] = plan["records"][0]["captureId"]
    _write_plan(bundle, plan)
    message, problems = _load_refused(bundle)
    assert message == "plan.json repeats a captureId across records; each must be unique"
    assert problems == [
        {"ordinal": 1, "field": "captureId", "value": _capture_id(1), "reason": "repeated"},
        {"ordinal": 3, "field": "captureId", "value": _capture_id(1), "reason": "repeated"}]


@pytest.mark.unit
def test_ordinals_with_a_gap_are_refused_naming_the_missing_one(tmp_path):
    bundle = _bundle(tmp_path, None, put=False)
    plan = _plan(bundle)
    rec = plan["records"][2]
    rec["ordinal"] = 4
    rec["images"][0]["filename"] = _name(4, 0)
    _write_plan(bundle, plan)
    message, problems = _load_refused(bundle)
    assert message == "plan.json's ordinals are not 1 to 3"
    assert problems == [{"ordinal": 3, "reason": "ordinal_missing"}]


def _set(field, value):
    def change(line):
        line[field] = value
    return change


def _drop(field):
    def change(line):
        line.pop(field, None)
    return change


@pytest.mark.unit
@pytest.mark.parametrize("change,reason", [
    (_set("sha1", "x" * 40), "sha1_invalid"),
    (_drop("sha1"), "sha1_invalid"),
    (_set("sha256", "ab"), "sha256_invalid"),
    (_set("bytes", -1), "bytes_invalid"),
    (_set("bytes", "12"), "bytes_invalid"),
    (_set("width", 0), "dimensions_invalid"),
    (_set("height", "3000"), "dimensions_invalid"),
    (_set("format", "PNG"), "not_a_jpeg"),
    (_set("sourceKey", ""), "source_key_missing"),
    (_drop("sourceKey"), "source_key_missing"),
    (_set("sourceBucket", "another"), "source_bucket_invalid"),
    (_set("thumbnail", ""), "thumbnail_invalid"),
    (_set("thumbnail", "/abs/thumb.jpg"), "thumbnail_invalid"),
    (_set("thumbnail", "thumbs/none.jpg"), "thumbnail_missing"),
    (_set("thumbnail", "../outside.jpg"), "thumbnail_missing"),
])
def test_an_image_line_with_an_invalid_fact_is_refused_with_its_reason(tmp_path, change, reason):
    bundle = _bundle(tmp_path, None, put=False)
    (bundle.parent / "outside.jpg").write_bytes(b"outside")
    lines = _image_lines(bundle)
    change(lines[2])
    _write_image_lines(bundle, lines)
    message, problems = _load_refused(bundle)
    assert message == "images.jsonl has 1 invalid or repeated line(s)"
    assert problems == [{"volumeOrder": 3, "reason": reason}]


@pytest.mark.unit
def test_image_lines_malformed_or_repeated_are_refused_together(tmp_path):
    bundle = _bundle(tmp_path, None, put=False)
    lines = _image_lines(bundle)
    lines.insert(1, ["not", "an", "object"])
    lines.insert(2, {"volumeOrder": "2"})
    lines.append(dict(lines[0]))
    _write_image_lines(bundle, lines)
    message, problems = _load_refused(bundle)
    assert message == "images.jsonl has 3 invalid or repeated line(s)"
    assert problems == [{"line": 2, "reason": "malformed_image_line"},
                        {"line": 3, "reason": "malformed_image_line"},
                        {"volumeOrder": 1, "field": "volumeOrder", "reason": "repeated"}]


@pytest.mark.unit
def test_plan_and_images_naming_different_images_are_refused_naming_each_side(tmp_path):
    bundle = _bundle(tmp_path, None, put=False)
    lines = _image_lines(bundle)
    lines[4]["volumeOrder"] = 7
    _write_image_lines(bundle, lines)
    message, problems = _load_refused(bundle)
    assert message == "plan.json and images.jsonl do not name the same images"
    assert problems == [{"volumeOrder": 5, "reason": "only_in_plan"}, {"volumeOrder": 7, "reason": "only_in_images"}]


# ---------------------------------------------------------------------------
# One plan record
# ---------------------------------------------------------------------------

def _record(**over) -> dict:
    rec = {"ordinal": 1, "captureId": _capture_id(1), "pairId": _pair_id(1), "mode": "dual",
           "capturedAt": "2023-03-01T15:00:00+00:00",
           "images": [{"volumeOrder": 2, "filename": _name(1, 0), "role": "left", "rotateDeg": 270},
                      {"volumeOrder": 1, "filename": _name(1, 1), "role": "right", "rotateDeg": 90}]}
    rec.update(over)
    return rec


@pytest.mark.unit
@pytest.mark.parametrize("over,problem", [
    ({}, None),
    ({"mode": None}, {"ordinal": 1, "reason": "mode_invalid", "value": None}),
    ({"captureId": "not-a-uuid"}, {"ordinal": 1, "reason": "capture_id_invalid", "value": "not-a-uuid"}),
    ({"captureId": _capture_id(1).replace("-", "")},
     {"ordinal": 1, "reason": "capture_id_invalid", "value": _capture_id(1).replace("-", "")}),
    ({"pairId": None}, {"ordinal": 1, "reason": "pair_id_invalid", "value": None, "expected": _pair_id(1)}),
    ({"capturedAt": None}, {"ordinal": 1, "reason": "captured_at_invalid", "value": None}),
    ({"images": None}, {"ordinal": 1, "reason": "malformed_images"}),
    ({"images": ["x"]}, {"ordinal": 1, "reason": "malformed_images"}),
    ({"images": [{"volumeOrder": 0}]}, {"ordinal": 1, "reason": "volume_order_invalid", "value": 0}),
    ({"images": [{"volumeOrder": "1"}]}, {"ordinal": 1, "reason": "volume_order_invalid", "value": "1"}),
    ({"missingSide": "left", "images": [{"volumeOrder": 1, "filename": _name(1, 1), "role": "right",
                                         "rotateDeg": 90}]}, None),
    ({"missingSide": "top"}, {"ordinal": 1, "reason": "missing_side_invalid", "value": "top"}),
    ({"missingSide": "left"}, {"ordinal": 1, "reason": "missing_side_images_invalid", "missingSide": "left",
                               "roles": ["left", "right"]}),
    ({"images": [{"volumeOrder": 2, "filename": _name(1, 0), "role": "left", "rotateDeg": 270},
                 {"volumeOrder": 1, "filename": _name(1, 1), "role": "right", "rotateDeg": 45}]},
     {"ordinal": 1, "volumeOrder": 1, "reason": "rotate_deg_invalid", "value": 45}),
])
def test_a_plan_record_is_refused_for_its_first_problem(over, problem):
    from app.core.rebuild_volume_bundle import _record_problem

    assert _record_problem(STEM, 1, _record(**over)) == problem


@pytest.mark.unit
def test_a_single_record_with_missing_side_is_refused():
    from app.core.rebuild_volume_bundle import _record_problem

    rec = _record(mode="single", pairId=None, missingSide="left",
                  images=[{"volumeOrder": 1, "filename": _name(1, 0), "role": "single", "rotateDeg": 0}])
    assert _record_problem(STEM, 1, rec) == {"ordinal": 1, "reason": "missing_side_invalid", "value": "left"}


@pytest.mark.unit
def test_a_record_named_after_its_offset_index_is_accepted():
    from app.core.rebuild_volume_bundle import _record_problem

    rec = _record(pairId=_pair_id(4), images=[
        {"volumeOrder": 2, "filename": _name(4, 0), "role": "left", "rotateDeg": 270},
        {"volumeOrder": 1, "filename": _name(4, 1), "role": "right", "rotateDeg": 90}])
    assert _record_problem(STEM, 1, rec, 3) is None
    assert _record_problem(STEM, 1, rec)["reason"] == "pair_id_invalid"


# ---------------------------------------------------------------------------
# The run's late refusals
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_counter_above_counter_after_with_a_record_of_the_volumes_own_is_refused(
        remote, db_session, override_projects_root, tmp_path):
    from app.models.record import Record

    vol = _volume(db_session)
    db_session.add(Record(title="t", volume_id=vol.id, capture_mode="single", sequence=1))
    db_session.commit()
    _set_counter(db_session, vol, COUNTER_AFTER + 1)
    refusal = _refused(db_session, _bundle(tmp_path, remote), override_projects_root,
                       match=f"^volume '{STEM}' already has records this bundle did not make$")
    assert refusal.problems


@pytest.mark.unit
def test_a_master_put_on_the_card_before_the_counters_raise_is_refused(
        remote, db_session, override_projects_root, tmp_path, monkeypatch):
    from app.core import capture_counter
    from app.core.rebuild_volume_bundle import RebuildRefused

    _volume(db_session)
    bundle = _bundle(tmp_path, remote)
    master = override_projects_root / STEM / "captures" / _name(3, 0)
    real = capture_counter.raise_capture_counter

    def raise_and_put(*args, **kwargs):
        out = real(*args, **kwargs)
        master.parent.mkdir(parents=True, exist_ok=True)
        master.write_bytes(b"a master meanwhile")
        return out

    monkeypatch.setattr(capture_counter, "raise_capture_counter", raise_and_put)
    with pytest.raises(RebuildRefused, match="^a planned master is already on the card$") as caught:
        _rebuild(db_session, bundle, apply=True)
    assert caught.value.problems == [{"ordinal": 3, "volumeOrder": 5, "path": str(master),
                                      "reason": "master_on_card"}]
