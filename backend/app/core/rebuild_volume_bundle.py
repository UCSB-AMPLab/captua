"""
The bundle of a volume rebuild (app.core.rebuild_volume): reading
`plan.json`, `records.jsonl` and `images.jsonl` and checking each record and
image they describe (load_bundle), the Planned records and images that
result, and the refusal and failure a rebuild raises (RebuildRefused,
RebuildFailed).

Its tests are in backend/tests/unit (test_rebuild_volume.py, test_rebuild_volume_refusals.py);
run them with pytest from backend/.

Version: 0.5.0
"""

import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional


SOURCE_BUCKET = "zasqua-transition"  # an images.jsonl line's bucket when it names none
# The buckets a source image may be read from: last year's transition copies,
# and the AHR preservation bags.
SOURCE_BUCKETS = frozenset({"zasqua-transition", "zasqua-preservation"})
ROTATIONS = (0, 90, 180, 270)
MODES = ("dual", "single")
# The roles of a record's images, in the order they are written, and the
# camera each file name carries: as a dual capture with left_camera_index 0
# names them (app.api.cameras_capture.trigger_dual_capture), and a single one.
ROLES = {"dual": ("left", "right"), "single": ("single",)}
CAMERA_FOR_ROLE = {"left": 0, "right": 1, "single": 0}
# A dual record's missingSide, and the role of its one image.
OTHER_SIDE = {"left": "right", "right": "left"}
_SHA1 = re.compile(r"^[0-9a-f]{40}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class RebuildRefused(ValueError):
    """A precondition failed; nothing was written. `problems` names each record or image concerned."""

    def __init__(self, message: str, problems: Optional[List[dict]] = None):
        super().__init__(message)
        self.problems = problems or []


class RebuildFailed(RuntimeError):
    """A record could not be written; it was rolled back, and the run stopped."""


@dataclass
class PlannedImage:
    volume_order: int
    filename: str
    role: str
    rotate_deg: int
    source_key: str
    source_bucket: str  # one of SOURCE_BUCKETS
    size: int
    sha256: str
    sha1: str
    width: int
    height: int
    thumbnail: Path
    exif_orientation: object  # as images.jsonl gives it (None when absent): provenance only


@dataclass
class Planned:
    ordinal: int
    capture_id: str
    pair_id: Optional[str]
    mode: str
    captured_at: datetime  # aware, UTC
    captured_at_source: Optional[str]
    images: List[PlannedImage] = field(default_factory=list)  # in ROLES order
    missing_side: Optional[str] = None  # "left" or "right" for a dual opening that misses that page
    number: int = 0  # its file name index: ordinal + indexOffset (set by load_bundle)


# ---------------------------------------------------------------------------
# The bundle
# ---------------------------------------------------------------------------

def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise RebuildRefused(f"cannot read {path}: {exc.strerror or exc}") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RebuildRefused(f"{path} is not JSON: {exc}") from exc


def _read_jsonl(path: Path) -> list:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RebuildRefused(f"cannot read {path}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise RebuildRefused(f"{path} is not UTF-8: {exc}") from exc
    out = []
    for n, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise RebuildRefused(f"line {n} of {path} is not JSON: {exc}") from exc
    return out


def _captured_at(value) -> Optional[datetime]:
    """capturedAt as an aware UTC datetime, or None when it is not an ISO 8601 time with an offset."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _uuid(value) -> Optional[str]:
    """`value` when it is a UUID in canonical form, else None."""
    try:
        canonical = str(uuid.UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None
    return canonical if canonical == value else None


def _repeats(entries: list, field: str, key: str = "volumeOrder") -> List[dict]:
    seen: Dict[object, int] = {}
    for e in entries:
        if e[field] is not None:
            seen[e[field]] = seen.get(e[field], 0) + 1
    return [{key: e[key], "field": field, "value": e[field], "reason": "repeated"}
            for e in entries if e[field] is not None and seen[e[field]] > 1]


def _record_problem(stem: str, ordinal: int, e: dict, offset: int = 0) -> Optional[dict]:
    """The first reason a plan record (with a valid ordinal) is refused, or None; the record parsed into `e`.

    Its file names and pair id carry its file name index, ordinal + `offset`.
    """
    from app.core.capture_naming import capture_filename_index

    base = {"ordinal": ordinal}
    index = capture_filename_index(stem, ordinal + offset)
    problem = _record_fields_problem(base, index, e)
    if problem is not None:
        return problem
    problem = _record_roles_problem(base, e)
    if problem is not None:
        return problem
    return _record_files_problem(base, index, e["images"])


def _record_fields_problem(base: dict, index: str, e: dict) -> Optional[dict]:
    """The record's mode, capture id, pair id, time, and its images' shape and volume orders."""
    mode, capture_id, pair_id = e.get("mode"), e.get("captureId"), e.get("pairId")
    if mode not in MODES:
        return {**base, "reason": "mode_invalid", "value": mode}
    if _uuid(capture_id) is None:
        return {**base, "reason": "capture_id_invalid", "value": capture_id}
    # A dual capture's pair id is its filename index (capture.service.dual_capture_image).
    wanted_pair = index if mode == "dual" else None
    if pair_id != wanted_pair or (mode == "dual" and not isinstance(pair_id, str)):
        return {**base, "reason": "pair_id_invalid", "value": pair_id, "expected": wanted_pair}
    if _captured_at(e.get("capturedAt")) is None:
        return {**base, "reason": "captured_at_invalid", "value": e.get("capturedAt")}
    images = e.get("images")
    if not isinstance(images, list) or not all(isinstance(i, dict) for i in images):
        return {**base, "reason": "malformed_images"}
    for img in images:
        if not _is_int(img.get("volumeOrder")) or img["volumeOrder"] < 1:
            return {**base, "reason": "volume_order_invalid", "value": img.get("volumeOrder")}
    return None


def _record_roles_problem(base: dict, e: dict) -> Optional[dict]:
    """The record's missing side and its images' roles, for its mode."""
    mode, images = e["mode"], e["images"]
    missing = e.get("missingSide")
    if missing is not None and (mode != "dual" or not isinstance(missing, str) or missing not in OTHER_SIDE):
        return {**base, "reason": "missing_side_invalid", "value": missing}
    roles = sorted(str(img.get("role")) for img in images)
    if missing is not None:
        if roles != [OTHER_SIDE[missing]]:
            return {**base, "reason": "missing_side_images_invalid", "missingSide": missing, "roles": roles}
    elif roles != sorted(ROLES[mode]):
        return {**base, "reason": f"{mode}_{'roles' if mode == 'dual' else 'images'}_invalid", "roles": roles}
    return None


def _record_files_problem(base: dict, index: str, images: list) -> Optional[dict]:
    """The record's images' file names, from its index and their roles, and their rotations."""
    for img in images:
        wanted = f"{index}_c{CAMERA_FOR_ROLE[img['role']]}.jpg"
        if img.get("filename") != wanted:
            return {**base, "volumeOrder": img["volumeOrder"], "reason": "filename_not_its_ordinal",
                    "value": img.get("filename"), "expected": wanted}
    for img in images:
        rotate = img.get("rotateDeg")
        if not _is_int(rotate) or rotate not in ROTATIONS:
            return {**base, "volumeOrder": img["volumeOrder"], "reason": "rotate_deg_invalid", "value": rotate}
    return None


def load_bundle(bundle_dir: str, stem: str) -> tuple:
    """(counterAfter, [Planned] in ordinal order) from a bundle. Raises RebuildRefused.

    Each Planned's `number` is its file name index, its ordinal plus the
    plan's indexOffset (0 when the plan has none).
    """
    bundle = Path(bundle_dir)
    bundle_root, counter_after, offset, entries = _read_plan(bundle, stem)
    records, images = _plan_records(entries, stem, offset)
    facts = _image_facts(bundle, bundle_root)
    _check_facts(facts, images)

    by_record: Dict[int, List[PlannedImage]] = {}
    for i in images:
        f = facts[i["volumeOrder"]]
        by_record.setdefault(i["ordinal"], []).append(PlannedImage(
            i["volumeOrder"], i["filename"], i["role"], i["rotate"], f["sourceKey"], f["sourceBucket"],
            f["bytes"], f["sha256"], f["sha1"], f["width"], f["height"], f["thumbnail"], f["orientation"]))
    out = []
    for r in sorted(records, key=lambda r: r["ordinal"]):
        order = ROLES[r["mode"]]
        out.append(Planned(r["ordinal"], r["captureId"], r["pairId"], r["mode"], r["at"], r["source"],
                           sorted(by_record[r["ordinal"]], key=lambda i: order.index(i.role)),
                           r["missingSide"], r["ordinal"] + offset))
    return counter_after, out


def _read_plan(bundle: Path, stem: str) -> tuple:
    """(the bundle's resolved root, counterAfter, indexOffset, the plan's records); plan.json's envelope checked."""
    from app.core.capture_naming import MAX_CAPTURE_NUMBER

    if not bundle.is_dir():
        raise RebuildRefused(f"{bundle} is not a directory")
    try:
        bundle_root = bundle.resolve()
    except OSError as exc:
        raise RebuildRefused(f"cannot resolve {bundle}: {exc}") from exc
    plan = _read_json(bundle / "plan.json")
    if not isinstance(plan, dict):
        raise RebuildRefused("plan.json is not a JSON object")
    if plan.get("stem") != stem:
        raise RebuildRefused(f"plan.json is for the stem {plan.get('stem')!r}, not {stem!r}")
    counter_after = plan.get("counterAfter")
    if not _is_int(counter_after) or not 0 <= counter_after <= MAX_CAPTURE_NUMBER:
        raise RebuildRefused(f"plan.json's counterAfter {counter_after!r} is not a whole number "
                             f"from 0 to {MAX_CAPTURE_NUMBER}")
    # Absent for a volume rebuilt for the first time; a volume whose earlier
    # records were deleted names its new files after their numbers.
    offset = plan.get("indexOffset", 0)
    if not _is_int(offset) or not 0 <= offset <= MAX_CAPTURE_NUMBER:
        raise RebuildRefused(f"plan.json's indexOffset {offset!r} is not a whole number from 0 to "
                             f"{MAX_CAPTURE_NUMBER}", [{"reason": "index_offset_invalid", "value": offset}])
    entries = plan.get("records")
    if not isinstance(entries, list) or not entries:
        raise RebuildRefused("plan.json has no records (the plan shape of 0.1, one entry per image, "
                             "is not read)")
    return bundle_root, counter_after, offset, entries


def _plan_records(entries: list, stem: str, offset: int) -> tuple:
    """(records, images) of plan.json's records, each checked, none repeating a unique field, ordinals 1 to n."""
    records, images, problems = _parse_plan_records(entries, stem, offset)
    if problems:
        reasons = ", ".join(sorted({p["reason"] for p in problems}))
        raise RebuildRefused(f"plan.json has {len(problems)} invalid record(s) ({reasons})", problems)
    for name in ("ordinal", "captureId", "pairId"):
        problems.extend(_repeats(records, name, key="ordinal"))
    for name in ("volumeOrder", "filename"):
        problems.extend(_repeats(images, name))
    if problems:
        fields = sorted({p["field"] for p in problems})
        raise RebuildRefused(f"plan.json repeats a {', '.join(fields)} across records; each must be unique",
                             problems)
    ordinals = sorted(r["ordinal"] for r in records)
    if ordinals != list(range(1, len(records) + 1)):
        missing = sorted(set(range(1, len(records) + 1)) - set(ordinals))
        raise RebuildRefused(f"plan.json's ordinals are not 1 to {len(records)}",
                             [{"ordinal": n, "reason": "ordinal_missing"} for n in missing])
    return records, images


def _parse_plan_records(entries: list, stem: str, offset: int) -> tuple:
    """(records, images, problems) of plan.json's records, each record refused with its first problem."""
    from app.core.capture_naming import MAX_CAPTURE_NUMBER

    problems = []
    records, images = [], []
    for index, e in enumerate(entries):
        if not isinstance(e, dict):
            problems.append({"index": index, "reason": "malformed_plan_record"})
            continue
        ordinal = e.get("ordinal")
        if not _is_int(ordinal) or not 1 <= ordinal <= MAX_CAPTURE_NUMBER:
            problems.append({"index": index, "reason": "ordinal_invalid", "value": ordinal})
            continue
        problem = _record_problem(stem, ordinal, e, offset)
        if problem is not None:
            problems.append(problem)
            continue
        source = e.get("capturedAtSource")
        records.append({"ordinal": ordinal, "captureId": e["captureId"], "pairId": e.get("pairId"),
                        "mode": e["mode"], "at": _captured_at(e["capturedAt"]),
                        "source": source if isinstance(source, str) else None,
                        "missingSide": e.get("missingSide")})
        images.extend({"ordinal": ordinal, "volumeOrder": i["volumeOrder"], "filename": i["filename"],
                       "role": i["role"], "rotate": i["rotateDeg"]} for i in e["images"])
    return records, images, problems


def _image_facts(bundle: Path, bundle_root: Path) -> dict:
    """{volumeOrder: facts} of images.jsonl's lines, each line checked and no volumeOrder repeated."""
    problems = []
    facts = {}
    for index, line in enumerate(_read_jsonl(bundle / "images.jsonl")):
        order = line.get("volumeOrder") if isinstance(line, dict) else None
        if not _is_int(order):
            problems.append({"line": index + 1, "reason": "malformed_image_line"})
            continue
        if order in facts:
            problems.append({"volumeOrder": order, "field": "volumeOrder", "reason": "repeated"})
            continue
        reason, fact = _image_line_facts(line, bundle_root)
        if reason is not None:
            problems.append({"volumeOrder": order, "reason": reason})
            continue
        facts[order] = fact
    if problems:
        raise RebuildRefused(f"images.jsonl has {len(problems)} invalid or repeated line(s)", problems)
    return facts


def _image_line_facts(line: dict, bundle_root: Path) -> tuple:
    """(None, the facts) of one images.jsonl line, or (the first reason it is refused, None)."""
    sha1 = line.get("sha1").lower() if isinstance(line.get("sha1"), str) else None
    sha256 = line.get("sha256").lower() if isinstance(line.get("sha256"), str) else None
    thumb_rel = line.get("thumbnail")
    source_bucket = line.get("sourceBucket", SOURCE_BUCKET)
    reason = _image_line_reason(line, sha1, sha256, source_bucket)
    thumb = None
    if reason is None:
        try:
            thumb = (bundle_root / thumb_rel).resolve()
        except OSError:
            thumb = None
        if thumb is None or not thumb.is_relative_to(bundle_root) or not thumb.is_file():
            reason = "thumbnail_missing"
    if reason is not None:
        return reason, None
    return None, {"sha1": sha1, "sha256": sha256, "bytes": line.get("bytes"), "width": line.get("width"),
                  "height": line.get("height"), "thumbnail": thumb, "sourceKey": line.get("sourceKey"),
                  "sourceBucket": source_bucket, "orientation": line.get("exifOrientation")}


def _image_line_reason(line: dict, sha1: Optional[str], sha256: Optional[str], source_bucket) -> Optional[str]:
    """The first fact of an images.jsonl line that is invalid, as its reason, or None; the thumbnail's file aside."""
    size, width, height = line.get("bytes"), line.get("width"), line.get("height")
    thumb_rel, source_key = line.get("thumbnail"), line.get("sourceKey")
    if not sha1 or not _SHA1.match(sha1):
        return "sha1_invalid"
    if not sha256 or not _SHA256.match(sha256):
        return "sha256_invalid"
    if not _is_int(size) or size < 0:
        return "bytes_invalid"
    if not _is_int(width) or not _is_int(height) or width < 1 or height < 1:
        return "dimensions_invalid"
    if line.get("format") != "JPEG":
        return "not_a_jpeg"
    if not isinstance(source_key, str) or not source_key:
        return "source_key_missing"
    if not isinstance(source_bucket, str) or source_bucket not in SOURCE_BUCKETS:
        return "source_bucket_invalid"
    if not isinstance(thumb_rel, str) or not thumb_rel or Path(thumb_rel).is_absolute():
        return "thumbnail_invalid"
    return None


def _check_facts(facts: dict, images: list) -> None:
    """Refuse a sourceKey repeated across images.jsonl, and images plan.json and images.jsonl do not share."""
    problems = _repeats([{"volumeOrder": o, "sourceKey": f["sourceKey"]} for o, f in sorted(facts.items())],
                        "sourceKey")
    if problems:
        raise RebuildRefused("images.jsonl repeats a sourceKey across images; each must be unique", problems)

    planned_orders = {i["volumeOrder"] for i in images}
    if planned_orders != set(facts):
        diff = ([{"volumeOrder": o, "reason": "only_in_plan"} for o in sorted(planned_orders - set(facts))]
                + [{"volumeOrder": o, "reason": "only_in_images"} for o in sorted(set(facts) - planned_orders)])
        raise RebuildRefused("plan.json and images.jsonl do not name the same images", diff)


def _index_offset(planned: List[Planned]) -> int:
    """The plan's indexOffset: the same for every record, the amount its file name index exceeds its ordinal."""
    return planned[0].number - planned[0].ordinal


def _all_images(planned: List[Planned]) -> List[tuple]:
    """(record, image) for every planned image, in ordinal order and each record's ROLES order."""
    return [(p, img) for p in planned for img in p.images]
