"""
The capture manifest records of the volume layout migration
(app.core.volume_layout): the records copied from other manifests into a
volume's own `<stem>/metadata/manifest.jsonl` before its files move
(_records_to_copy, _volume_records_to_copy), and the repair of migrated
volumes whose manifests are missing records (_repair_volume_manifests, with
its memo in the data directory).

Its tests are in backend/tests/unit (test_volume_layout_*.py and the others that import
app.core.volume_layout); run them with pytest from backend/.

Version: 0.5.0
"""

import json
import logging
import os
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.core import config
from app.core.paths import CAPTURES_DIR
from app.models.volume import Volume
from app.models.record import Record, RecordImage
from app.core.volume_layout_journal import MISSING_RECORDS_NAME, VolumeLayoutError, _read_json, _write_json

logger = logging.getLogger("app.core.volume_layout")


def _volume_records_to_copy(db: Session, root: Path, volume_id: int) -> Tuple[Optional[Path], List[str]]:
    """The volume's `<stem>/` and the lines its manifest still lacks: its records from every other manifest.

    A volume's records are the capture records of the capture ids of its
    images, and the relocation records of those captures. See
    _records_to_copy for how each copy is made.
    """
    volume = db.get(Volume, volume_id)
    if volume is None or not volume.filename_stem:
        return None, []
    vol = root / volume.filename_stem
    capture_ids = {cid for (cid,) in db.query(RecordImage.capture_id)
                   .join(Record, RecordImage.record_id == Record.id)
                   .filter(Record.volume_id == volume_id, RecordImage.capture_id.isnot(None)).all()}
    if not capture_ids:
        return vol, []
    return vol, _records_to_copy(root, {volume_id: (vol, capture_ids)})[volume_id]


def _records_to_copy(root: Path, wanted: Dict[int, Tuple[Path, Set[str]]]) -> Dict[int, List[str]]:
    """For each volume in `wanted` (id -> (`<stem>/`, capture ids)), the lines to add to its own manifest.

    Every manifest is read once, whatever the number of volumes. For each
    volume, the capture and relocation records of its capture ids found in
    any manifest but its own are copied. Each copy keeps every field of the
    line it is taken from, adds `copied_from` (the source manifest, relative
    to the root; a line that is itself a copy keeps the original's), and has
    its paths (`files[].relative_path`, `from`, `to`) rebased from the source
    manifest's directory onto `<stem>/`, so each names the same absolute
    file and the fixity index gets from the copy the checksum it gets from
    the source. A line the volume's manifest already holds is not copied
    again, so a replayed batch adds nothing.

    Raises VolumeLayoutError when a volume's own manifest cannot be read. A
    manifest to copy from that cannot be read is logged and passed over
    (_copy_records_from).
    """
    from app.core.integrity import _manifests

    own = {cid: vol / "metadata" / "manifest.jsonl" for cid, (vol, _) in wanted.items()}
    present: Dict[int, Set[str]] = {cid: _lines_of_own_manifest(path) for cid, path in own.items()}
    by_capture: Dict[str, List[int]] = {}
    for cid, (_, ids) in wanted.items():
        for capture_id in ids:
            by_capture.setdefault(capture_id, []).append(cid)
    out: Dict[int, List[str]] = {cid: [] for cid in wanted}
    if not by_capture:
        return out
    for manifest in sorted(_manifests(root)):
        _copy_records_from(root, manifest, wanted, own, by_capture, present, out)
    return out


def _lines_of_own_manifest(path: Path) -> Set[str]:
    """The lines a volume's own manifest holds, none when it does not exist; VolumeLayoutError when it cannot be read."""
    from app.core.integrity import read_manifest_lines

    try:
        return set(read_manifest_lines(path)[0]) if path.exists() else set()
    except OSError as e:
        raise VolumeLayoutError(f"The manifest {path} is unreadable: {e}") from e


def _copy_records_from(root: Path, manifest: Path, wanted: Dict[int, Tuple[Path, Set[str]]], own: Dict[int, Path],
                       by_capture: Dict[str, List[int]], present: Dict[int, Set[str]],
                       out: Dict[int, List[str]]) -> None:
    """Add to `out` the copies one manifest gives each volume of `wanted` that is not its own (_records_to_copy).

    `present` holds each volume's lines and the copies added so far, so a
    line is copied once.
    """
    from app.core.integrity import manifest_base, read_manifest_lines

    resolved = manifest.resolve()
    base = manifest_base(manifest, root)
    try:
        lines, _ = read_manifest_lines(manifest)
    except OSError as e:
        logger.warning(f"Volume layout: could not read {manifest} to copy volumes' records: {e}")
        return
    for line in lines:
        try:
            source = json.loads(line)
        except ValueError:
            continue
        if not isinstance(source, dict) or source.get("capture_id") not in by_capture:
            continue
        for cid in by_capture[source["capture_id"]]:
            if resolved == own[cid].resolve():
                continue
            copy = _rebased_copy(line, base, wanted[cid][0], os.path.relpath(manifest, root))
            if copy not in present[cid]:
                present[cid].add(copy)
                out[cid].append(copy)


def _rebased_copy(line: str, base: Path, vol: Path, copied_from: str) -> str:
    """A manifest line copied into `vol`'s manifest: its paths rebased from `base` onto `vol`, marked `copied_from`.

    A line that is itself a copy keeps its `copied_from`.
    """
    entry = json.loads(line)
    if entry.get("record_type") == "relocation":
        for key in ("from", "to"):
            if isinstance(entry.get(key), str):
                entry[key] = _rebase(entry[key], base, vol)
    else:
        for f in entry.get("files") or []:
            if isinstance(f, dict) and isinstance(f.get("relative_path"), str):
                f["relative_path"] = _rebase(f["relative_path"], base, vol)
    entry.setdefault("copied_from", copied_from)
    return json.dumps(entry, ensure_ascii=False)


def _rebase(rel: str, base: Path, vol: Path) -> str:
    """A path relative to `base`, made relative to `vol` so it names the same file."""
    return os.path.relpath(os.path.normpath(base / rel), vol)


def _repair_volume_manifests(db: Session, root: Path, root_forms: Set[str], report: dict, dry_run: bool) -> None:
    """Copy into each migrated volume's own manifest the capture records it lacks.

    A volume qualifies when it has a stem and every image of it under the
    projects root is in its `<stem>/captures/`; a volume with images still
    out of place is left to the migration, which copies when it moves them.
    Its own `metadata/manifest.jsonl` must hold a capture record that parses
    for each capture id of its images. The missing ones (a copy that failed
    or was torn by a power cut) are copied from the other manifests, with
    their relocation records, as the migration copies (_records_to_copy), so
    the next start repairs them. A capture id no manifest holds (an upload
    whose client sent one, a capture whose record was never written) is
    logged and reported under "captures_without_record".

    Cost on a migrated unit with nothing missing: one query over the images
    of the stemmed volumes, a string comparison per row, and reading and
    parsing each stemmed volume's own manifest once; no other manifest is
    read. When something is missing, every manifest is read once more in
    one pass, whatever the number of volumes concerned. The capture ids that
    pass finds in no manifest are kept, with each manifest's path, size and
    modification time, in `volume-layout.missing-records` in the data
    directory; a later start whose missing ids and manifests are the same
    skips the pass (a walk of the tree for the manifests' paths and a stat
    of each remain) and still reports them.

    The volumes and the ids they lack are found by _volumes_missing_records;
    each volume's copies are written by _repair_volume.
    """
    from app.core.integrity import _manifests

    wanted = _volumes_missing_records(db, root, root_forms)
    if not wanted:
        _write_missing_memo(None)
        return
    missing_now = {str(cid): sorted(ids) for cid, (_, ids) in wanted.items()}
    memo = _read_missing_memo()
    if memo is not None and memo.get("missing") == missing_now \
            and memo.get("fingerprint") == _manifest_fingerprint(_manifests(root)):
        # The same capture ids were found in no manifest by the last full
        # pass, and no manifest has changed since, so a pass would find
        # nothing either.
        for cid, (_, ids) in wanted.items():
            logger.warning(f"Volume layout: no manifest holds a capture record for capture(s) {sorted(ids)} "
                           f"of volume {cid} (no manifest changed since the last full search)")
            report["captures_without_record"][cid] = sorted(ids)
        return
    copies = _records_to_copy(root, wanted)
    for cid, (vol, missing) in wanted.items():
        _repair_volume(cid, vol, missing, copies[cid], report, dry_run)
    if not dry_run:
        nowhere = report["captures_without_record"]
        _write_missing_memo({
            "version": 1,
            "missing": {str(cid): ids for cid, ids in sorted(nowhere.items())},
            # Taken after the copies above, so they do not count as a change.
            "fingerprint": _manifest_fingerprint(_manifests(root)),
        } if nowhere else None)


def _volumes_missing_records(db: Session, root: Path, root_forms: Set[str]) -> Dict[int, Tuple[Path, Set[str]]]:
    """Each migrated volume whose own manifest lacks a capture record of its images: id -> (`<stem>/`, the ids it lacks).

    One query over the images of the stemmed volumes (_migrated_capture_ids),
    then each such volume's own manifest read once (_capture_records_held).
    """
    capture_ids, stems = _migrated_capture_ids(db, root_forms)
    wanted: Dict[int, Tuple[Path, Set[str]]] = {}
    for cid, ids in capture_ids.items():
        vol = root / stems[cid]
        have = _capture_records_held(vol / "metadata" / "manifest.jsonl", cid)
        if have is None:
            continue
        missing = ids - have
        if missing:
            wanted[cid] = (vol, missing)
    return wanted


def _migrated_capture_ids(db: Session, root_forms: Set[str]) -> Tuple[Dict[int, Set[str]], Dict[int, str]]:
    """(id -> capture ids, id -> stem) of the stemmed volumes with every image under the root in their `captures/`."""
    rows = (db.query(Volume.id, Volume.filename_stem, RecordImage.capture_id, RecordImage.file_path)
            .join(Record, Record.volume_id == Volume.id)
            .join(RecordImage, RecordImage.record_id == Record.id)
            .filter(Volume.filename_stem.isnot(None)).all())
    prefixes = tuple(r.rstrip(os.sep) + os.sep for r in root_forms)
    capture_ids: Dict[int, Set[str]] = {}
    stems: Dict[int, str] = {}
    out_of_place: Set[int] = set()
    for cid, stem, capture_id, fp in rows:
        stems[cid] = stem
        if fp and fp.startswith(prefixes) and os.path.dirname(fp) not in {
                os.path.join(r, stem, CAPTURES_DIR) for r in root_forms}:
            out_of_place.add(cid)
        if capture_id:
            capture_ids.setdefault(cid, set()).add(capture_id)
    return {cid: ids for cid, ids in capture_ids.items() if cid not in out_of_place}, stems


def _capture_records_held(own: Path, cid: int) -> Optional[Set[str]]:
    """The capture ids whose capture record a volume's own manifest holds; None, logged, when it cannot be read."""
    from app.core.integrity import read_manifest_lines
    from capture.manifestHandler import is_capture_record

    have: Set[str] = set()
    try:
        lines = read_manifest_lines(own)[0] if own.exists() else []
    except OSError as e:
        logger.error(f"Volume layout: could not read {own} to check volume {cid}'s records: {e}")
        return None
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        # A relocation or preview_digest record names the capture but is
        # not its capture record, so it does not stand in for one.
        if is_capture_record(rec) and rec.get("capture_id"):
            have.add(rec["capture_id"])
    return have


def _repair_volume(cid: int, vol: Path, missing: Set[str], copies: List[str], report: dict, dry_run: bool) -> None:
    """Report the capture ids no manifest holds, and append a volume's copies to its own manifest (_repair_volume_manifests).

    A copy that cannot be written is logged at ERROR and reported under
    "manifest_copy_failed". With dry_run nothing is written, and the copies
    are reported as they would be.
    """
    from capture.manifestHandler import append_manifest_lines, is_capture_record

    found = set()
    for line in copies:
        rec = json.loads(line)
        if is_capture_record(rec):
            found.add(rec.get("capture_id"))
    nowhere = sorted(missing - found)
    if nowhere:
        logger.warning(f"Volume layout: no manifest holds a capture record for capture(s) {nowhere} "
                       f"of volume {cid}")
        report["captures_without_record"][cid] = nowhere
    if not copies:
        return
    if not dry_run:
        try:
            append_manifest_lines(vol, copies)
        except OSError as e:
            logger.error(f"Volume layout: could not repair {vol / 'metadata' / 'manifest.jsonl'}: {e}")
            report["manifest_copy_failed"].append({"volume_id": cid, "error": str(e)})
            return
        logger.warning(f"Volume layout: copied {len(copies)} missing record(s) into volume {cid}'s manifest")
    report["manifests_repaired"][cid] = len(copies)


def _missing_memo_file() -> Path:
    return config.settings.data_dir / MISSING_RECORDS_NAME


def _manifest_fingerprint(manifests) -> List[list]:
    """Each manifest's path, size and modification time in nanoseconds, sorted by path."""
    out = []
    for m in sorted(manifests):
        try:
            st = m.stat()
        except OSError:
            continue
        out.append([str(m), st.st_size, st.st_mtime_ns])
    return out


def _read_missing_memo() -> Optional[dict]:
    """The last full search's capture ids found in no manifest, with the manifests' fingerprint; None if absent or unreadable."""
    try:
        return _read_json(_missing_memo_file(), "missing-records memo")
    except VolumeLayoutError as e:
        logger.warning(f"Volume layout: {e}; searching every manifest again")
        return None


def _write_missing_memo(payload: Optional[dict]) -> None:
    """Store the memo in the data directory (beside the journal), or remove it when nothing is missing."""
    try:
        if payload is None:
            _missing_memo_file().unlink(missing_ok=True)
        else:
            _write_json(_missing_memo_file(), payload)
    except OSError as e:
        logger.warning(f"Volume layout: could not store {_missing_memo_file()}: {e}")
