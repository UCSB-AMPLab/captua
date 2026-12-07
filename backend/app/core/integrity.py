"""Database <-> filesystem <-> manifest reconciliation.

Field operations that are expected on this appliance (an SD re-clone, a
DB-snapshot restore) can leave the database and the image files silently
disagreeing, and nothing surfaces it until an export drops a page or a thumbnail
404s. This module compares, in both directions, the RecordImage rows against the
files on disk, spot-checks file bytes against the capture-time manifest hashes,
and reports parentless records. It is strictly read-only: it never moves,
deletes, or rewrites anything.

Version: 0.5.0
"""

import hashlib
import json
import logging
import os
import random
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.core import config
from app.core.paths import (
    ADOPTION_REPAIR_STAGING_DIR, FULL_SIZE_TEMP_DIR, OFFSITE_STAGING_DIR, QUICK_SCAN_DIR, RAW_SUFFIXES, FileIdentities, is_raw_suffix,
    preview_sidecar_of, raw_buffer_of, raw_sidecar_of,
    resolve_within_storage,
)
from app.models.record import Record, RecordImage

logger = logging.getLogger(__name__)

# Original capture/upload formats. Thumbnails are derived artifacts and are excluded from the orphan scan by path (see _iter_image_files)
# RAW members come from RAW_SUFFIXES, the set the preview endpoint and the sidecar rule use.
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"} | RAW_SUFFIXES
_SHA_CHUNK = 1024 * 1024


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_SHA_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def _scan_roots() -> List[Path]:
    """Directories walked to find image files on disk (captures and uploads)."""
    s = config.settings
    candidates = [s.projects_dir, s.data_dir / "uploads"]
    seen: set = set()
    out: List[Path] = []
    for r in candidates:
        try:
            rp = r.resolve()
        except OSError:
            continue
        if str(rp) not in seen and rp.exists():
            seen.add(str(rp))
            out.append(rp)
    return out


def _iter_image_files(root: Path):
    """Yield original image files under root, skipping derived thumbnails and reduced previews, the staged files of the offsite upload and of an adoption's repair, and the temporary full-size files."""
    for p in root.rglob("*"):
        if "thumbnails" in p.parts:
            continue
        if p.relative_to(root).parts[:1] in ((OFFSITE_STAGING_DIR,), (ADOPTION_REPAIR_STAGING_DIR,),
                                             (FULL_SIZE_TEMP_DIR,), (QUICK_SCAN_DIR,)):
            continue
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            yield p


@dataclass
class FixityIndex:
    """The capture-time checksums the manifests hold, and how to find an image's.

    by_path and by_name: capture_id -> {absolute path or file name: sha256},
    from the capture records and from relocation records with no image id.
    by_image: (capture_id, image id) -> sha256, from relocation records that
    name their image; None when two such records disagree. captured: the
    capture ids that have a capture record in some manifest.
    """
    by_path: Dict[str, Dict[str, str]] = field(default_factory=dict)
    by_name: Dict[str, Dict[str, str]] = field(default_factory=dict)
    by_image: Dict[Tuple[str, int], Optional[str]] = field(default_factory=dict)
    captured: Set[str] = field(default_factory=set)
    # Absolute paths of RAW previews the manifests give a digest for: a
    # capture record's `<role>_preview` entries and `preview_digest` records.
    previews: Set[str] = field(default_factory=set)
    # Absolute paths the manifests' colour card lines name
    # (capture.manifestHandler.CALIBRATION_RECORD_TYPE). A shot's file is
    # known through its row, never through its line.
    calibration: Set[str] = field(default_factory=set)

    def expected(self, capture_id: Optional[str], image_id: Optional[int], resolved: Path) -> Optional[str]:
        """The sha256 an image's file should have, or None if none can be resolved.

        A relocation record naming the image decides first: it needs no chain
        and no order, and a name reused by a later renumber cannot mislead it.
        Two such records that disagree resolve to None. Otherwise the file's
        resolved path, then its name, under its capture id.
        """
        if not capture_id:
            return None
        key = (capture_id, image_id)
        if image_id is not None and key in self.by_image:
            return self.by_image[key]
        paths = self.by_path.get(capture_id)
        expected = paths.get(str(resolved)) if paths else None
        if expected is None:
            names = self.by_name.get(capture_id)
            expected = names.get(resolved.name) if names else None
        return expected


def read_manifest_lines(path: Path) -> Tuple[List[str], int]:
    """A manifest's lines, decoded one by one, and how many could not be decoded.

    The file is split on newline bytes and each line decoded as UTF-8 on
    its own, so a line a power cut cut inside a multibyte character (copies
    are written with ensure_ascii=False) is skipped, and counted, while the
    lines around it are read. Lines are returned without their newline.
    Raises OSError when the file cannot be read.
    """
    lines: List[str] = []
    undecodable = 0
    for raw in path.read_bytes().split(b"\n"):
        try:
            lines.append(raw.decode("utf-8"))
        except UnicodeDecodeError:
            undecodable += 1
    return lines, undecodable


def build_fixity_index(projects_dir: Path, include=None) -> FixityIndex:
    """Index every metadata/manifest.jsonl under `projects_dir`: each project's, and each stemmed volume's.

    A capture record's paths are relative to the directory that holds its
    `metadata/`: the project's directory, or the volume's `<stem>/`.

    An upload record (capture.manifestHandler.append_upload_record) has the
    shape of a capture record and is read as one: every upload carries a
    capture id, the client's or one of its own.

    Capture records give each file's sha256 by resolved path and by name (the
    name map is a fallback for when a stored absolute path differs from the
    manifest's, e.g. after an SD re-clone remounts the tree elsewhere).

    A relocation record (capture.manifestHandler.append_relocation_record)
    says a captured file was renamed. One that carries `image_id` and
    `sha256` (every record the appliance writes) gives that image its
    checksum directly; no order between records matters. One without
    `image_id` (written by hand, or in an older format) is followed as a
    chain: its `to` path and name get the sha256 its `from` path or name has.
    Those are applied in line order within each manifest; a chain whose
    links sit in different manifests is completed by sweeping the manifests
    again, up to once per manifest, until a sweep changes nothing.
    `relocated_at` is information only and is never used for ordering,
    because a unit without a real-time clock can stamp a later rename with
    an earlier time.

    A RAW preview's digest comes from either source: its `<role>_preview`
    entry in the capture record (written at capture), or a `preview_digest`
    record (capture.manifestHandler.PREVIEW_DIGEST_RECORD_TYPE, appended by
    the backfill). Both are read into by_path and by_name under the capture
    id, so FixityIndex.expected finds a preview with image_id None. A
    `preview_digest` record is not a capture record: its capture id is not
    added to `captured`, and it never enters by_image, which holds masters.
    Each preview's path goes into `previews`.

    A preview renamed with its master has no relocation record of its own:
    app.core.storage_ops.relocate_image and the layout migration move a RAW
    master's preview to the name preview_sidecar_of derives from the
    master's new path, and write a record for the master only. So every
    relocation record of a RAW master, with or without an image id, is also
    read as one for its preview: the preview of `from` has moved to the
    preview of `to`, and keeps its digest. Those are applied after the
    masters' chains, swept the same way, so a preview renamed twice, by
    records in any order or in different manifests, resolves.

    A JPEG master's `.raw` buffer (a multi-format capture, NEH-261) is
    followed by the same rule: every relocation record of a JPEG master is
    also read as one for the buffer raw_sidecar_of names beside it, which
    keeps its capture-time digest. It is not a preview.

    With `include` (app.core.testing_space.manifest_filter), a manifest for
    which include(manifest) is false is not read: a check made for one
    volume reads the manifests of that volume's space only. Without it,
    every manifest is read, as the whole-card integrity report and the
    startup layout migration read them.

    Each manifest is read by _index_manifest; the chains and the sidecar
    moves it gathers are followed once every manifest has been read
    (_follow_chains, then _follow_sidecar_moves for the previews and for
    the `.raw` buffers).
    """
    index = FixityIndex()
    if not projects_dir.exists():
        return index
    moves = _Moves()
    for manifest in _manifests(projects_dir):
        if include is not None and not include(manifest):
            continue
        _index_manifest(index, moves, manifest, manifest_base(manifest, projects_dir))
    _follow_chains(index, moves.chains)
    _follow_sidecar_moves(index, moves.previews, previews=True)
    _follow_sidecar_moves(index, moves.raw_buffers, previews=False)
    return index


@dataclass
class _Moves:
    """The renames build_fixity_index follows once every manifest has been read."""
    # Per manifest, in line order: (capture_id, from abs, to abs), from the relocation records with no image id.
    chains: List[List[Tuple[str, str, str]]] = field(default_factory=list)
    # (capture_id, preview of from, preview of to), absolute: every relocation record of a RAW master.
    previews: List[Tuple[str, str, str]] = field(default_factory=list)
    # (capture_id, raw buffer of from, raw buffer of to), absolute: every relocation record of a JPEG master.
    raw_buffers: List[Tuple[str, str, str]] = field(default_factory=list)


def _index_manifest(index: FixityIndex, moves: _Moves, manifest: Path, project_root: Path) -> None:
    """Read one manifest into `index` and `moves` (build_fixity_index); an unreadable one is passed over.

    Blank lines, lines that are not JSON objects and records with no
    capture id are skipped. The lines that do not parse (a write a power cut
    tore) are counted with the undecodable ones and logged once. A record
    whose fields the index cannot use (_is_malformed), written by hand or
    corrupted, is skipped whole and logged with its line.
    """
    try:
        lines, unparsed = read_manifest_lines(manifest)
    except OSError:
        return
    chain: List[Tuple[str, str, str]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            # A line a power cut tore: the appends start a new line after it.
            unparsed += 1
            continue
        if not (isinstance(rec, dict) and rec.get("capture_id")):
            continue
        if _is_malformed(rec):
            logger.warning(f"Capture manifest {manifest}: skipped a malformed line: {line[:300]}")
            continue
        _index_record(index, moves, chain, rec, project_root)
    if unparsed:
        logger.warning(f"Capture manifest {manifest}: skipped {unparsed} line(s) that are not JSON or not "
                       "UTF-8 (torn writes)")
    if chain:
        moves.chains.append(chain)


def _is_malformed(rec: dict) -> bool:
    """Whether a record holds a field the index cannot use.

    That is a capture id that cannot be a dictionary key (a list or an
    object); `files` set to something other than a list; or a `from`, `to`
    or `files[].relative_path` set to something other than a string, or to
    a string with a NUL character, which Path.resolve refuses. An entry of
    `files` that is not an object is passed over by _index_files and
    _index_calibration, and does not make the record malformed.
    """
    if isinstance(rec.get("capture_id"), (list, dict)):
        return True
    files = rec.get("files") or []
    if not isinstance(files, list):
        return True
    paths = [rec.get("from"), rec.get("to")] + [f.get("relative_path") for f in files if isinstance(f, dict)]
    return any(p and (not isinstance(p, str) or "\0" in p) for p in paths)


def _index_record(index: FixityIndex, moves: _Moves, chain: List[Tuple[str, str, str]], rec: dict,
                  project_root: Path) -> None:
    """Read one record with a capture id: a relocation, a colour card shot, or a record of files and their digests."""
    from capture.manifestHandler import CALIBRATION_RECORD_TYPE

    if rec.get("record_type") == "relocation":
        _index_relocation(index, moves, chain, rec, project_root)
    elif rec.get("record_type") == CALIBRATION_RECORD_TYPE:
        _index_calibration(index, rec, project_root)
    else:
        _index_files(index, rec, project_root)


def _index_relocation(index: FixityIndex, moves: _Moves, chain: List[Tuple[str, str, str]], rec: dict,
                      project_root: Path) -> None:
    """A relocation record: its sidecars' moves, then its image's digest, or a link of `chain` when it names no image."""
    cid = rec.get("capture_id")
    _note_preview_move(moves.previews, cid, project_root, rec.get("from"), rec.get("to"))
    _note_raw_buffer_move(moves.raw_buffers, cid, project_root, rec.get("from"), rec.get("to"))
    image_id, sha = rec.get("image_id"), rec.get("sha256")
    if isinstance(image_id, int) and sha:
        _note_image_digest(index, cid, image_id, sha)
        return
    frm, to = rec.get("from"), rec.get("to")
    if frm and to:
        try:
            chain.append((cid, str((project_root / frm).resolve()), str((project_root / to).resolve())))
        except OSError:
            pass


def _note_image_digest(index: FixityIndex, cid: str, image_id: int, sha: str) -> None:
    """Give an image the digest its relocation record carries; two records that disagree leave None, and a WARNING."""
    key = (cid, image_id)
    if key in index.by_image and index.by_image[key] != sha:
        logger.warning(f"Relocation records of image {image_id} (capture {cid}) disagree on its sha256")
        index.by_image[key] = None
    elif key not in index.by_image:
        index.by_image[key] = sha


def _index_calibration(index: FixityIndex, rec: dict, project_root: Path) -> None:
    """A colour card shot's record: never a capture, and its digest is its row's, so only its paths are kept."""
    for f in rec.get("files", []) or []:
        if isinstance(f, dict) and f.get("relative_path"):
            try:
                index.calibration.add(str((project_root / f["relative_path"]).resolve()))
            except OSError:
                pass


def _index_files(index: FixityIndex, rec: dict, project_root: Path) -> None:
    """A capture, upload or preview_digest record: each file's digest by path and by name, and the previews' paths."""
    from capture.manifestHandler import PREVIEW_DIGEST_RECORD_TYPE

    cid = rec.get("capture_id")
    backfilled = rec.get("record_type") == PREVIEW_DIGEST_RECORD_TYPE
    if not backfilled:
        index.captured.add(cid)
    for f in rec.get("files", []) or []:
        if not isinstance(f, dict):
            continue
        sha = f.get("sha256")
        rel = f.get("relative_path")
        if not sha or not rel:
            continue
        try:
            abs_path = str((project_root / rel).resolve())
        except OSError:
            continue
        index.by_path.setdefault(cid, {})[abs_path] = sha
        index.by_name.setdefault(cid, {})[Path(rel).name] = sha
        if backfilled or str(f.get("role", "")).endswith("_preview"):
            index.previews.add(abs_path)


def _digest_at(index: FixityIndex, cid: str, path: str) -> Optional[str]:
    """The digest held for `path` under its capture id: by path, then by name (the record may predate an SD re-clone)."""
    return index.by_path.get(cid, {}).get(path) or index.by_name.get(cid, {}).get(Path(path).name)


def _set_digest(index: FixityIndex, cid: str, path: str, sha: str) -> None:
    index.by_path.setdefault(cid, {})[path] = sha
    index.by_name.setdefault(cid, {})[Path(path).name] = sha


def _follow_chains(index: FixityIndex, chains: List[List[Tuple[str, str, str]]]) -> None:
    """Give each link's `to` the digest its `from` has, sweeping up to once per manifest until nothing changes."""
    for _ in range(len(chains)):
        changed = False
        for chain in chains:
            for cid, frm, to in chain:
                changed |= _carry_chain_digest(index, cid, frm, to)
        if not changed:
            break


def _carry_chain_digest(index: FixityIndex, cid: str, frm: str, to: str) -> bool:
    """Give `to` the digest `frm` has, by path and by name; whether anything changed."""
    sha = _digest_at(index, cid, frm)
    if not sha:
        return False
    if index.by_path.get(cid, {}).get(to) == sha and index.by_name.get(cid, {}).get(Path(to).name) == sha:
        return False
    _set_digest(index, cid, to, sha)
    return True


def _follow_sidecar_moves(index: FixityIndex, moves: List[Tuple[str, str, str]], previews: bool) -> None:
    """Give each sidecar's new path the digest its old path has, sweeping until nothing changes (build_fixity_index).

    `previews` says the sidecars are RAW previews, whose paths also go into
    index.previews; a JPEG master's `.raw` buffer is not a preview.
    """
    for _ in range(len(moves) + 1):
        changed = False
        for cid, frm, to in moves:
            changed |= _carry_sidecar_digest(index, cid, frm, to, previews)
        if not changed:
            break


def _carry_sidecar_digest(index: FixityIndex, cid: str, frm: str, to: str, previews: bool) -> bool:
    """Give a sidecar's `to` the digest its `from` has, found as a master's is; whether anything changed."""
    sha = _digest_at(index, cid, frm)
    if not sha:
        return False
    if index.by_path.get(cid, {}).get(to) == sha and not (previews and to not in index.previews):
        return False
    _set_digest(index, cid, to, sha)
    if previews:
        index.previews.add(to)
    return True


def _note_preview_move(moves: list, cid: str, project_root: Path, frm, to) -> None:
    """Record that a RAW master's relocation from `frm` to `to` moved its preview too (build_fixity_index)."""
    if not (isinstance(frm, str) and isinstance(to, str) and frm and to):
        return
    if not (is_raw_suffix(Path(frm)) or is_raw_suffix(Path(to))):
        return
    try:
        src = (project_root / frm).resolve()
        dst = (project_root / to).resolve()
    except OSError:
        return
    moves.append((cid, str(preview_sidecar_of(src)), str(preview_sidecar_of(dst))))


def _note_raw_buffer_move(moves: list, cid: str, project_root: Path, frm, to) -> None:
    """Record that a JPEG master's relocation from `frm` to `to` moved its `.raw` buffer too (NEH-261).

    The same rule as _note_preview_move: app.core.storage_ops.relocate_image
    and the layout migration move the buffer to the name raw_sidecar_of
    derives from the master's new path and write a record for the master only.
    """
    if not (isinstance(frm, str) and isinstance(to, str) and frm and to):
        return
    if is_raw_suffix(Path(frm)) or is_raw_suffix(Path(to)):
        return
    try:
        src = (project_root / frm).resolve()
        dst = (project_root / to).resolve()
    except OSError:
        return
    moves.append((cid, str(raw_sidecar_of(src)), str(raw_sidecar_of(dst))))


RETIRED_MANIFESTS_DIR = ".retired-manifests"
# `<project dir>-<UTC timestamp>[-<n>]-manifest.jsonl` (storage_ops.retire_project_manifest)
_RETIRED_NAME = re.compile(r"^(?P<dir>.+)-\d{8}T\d{6}Z(-\d+)?-manifest\.jsonl$")


def _manifests(projects_dir: Path) -> List[Path]:
    """Every capture manifest under `projects_dir`.

    Each project's and each stemmed volume's metadata/manifest.jsonl, and the
    manifests of deleted projects kept in `.retired-manifests/`.
    """
    if not projects_dir.exists():
        return []
    found = list(projects_dir.glob("**/metadata/manifest.jsonl"))
    found.extend(p for p in projects_dir.glob(f"{RETIRED_MANIFESTS_DIR}/*-manifest.jsonl")
                 if _RETIRED_NAME.match(p.name))
    return found


def manifest_base(manifest: Path, projects_dir: Path) -> Path:
    """The directory a manifest's paths are relative to.

    The directory holding its `metadata/`: a project's directory or a
    volume's `<stem>/`. A retired manifest's paths stay relative to the
    project directory it was taken from, `<projects root>/<project dir>`,
    which its name carries.
    """
    if manifest.parent.name == RETIRED_MANIFESTS_DIR:
        m = _RETIRED_NAME.match(manifest.name)
        if m:
            return projects_dir / m.group("dir")
    return manifest.parent.parent


def capture_record_lines(projects_dir: Path, capture_ids: Set[str],
                         volume_root: Optional[Path] = None, include=None) -> List[str]:
    """The capture records of `capture_ids`, as their manifest lines: one per capture, unless two records of one capture are not copies.

    With `volume_root` (a stemmed volume's `<stem>/`), a capture whose
    record in that volume's own manifest names only files under that
    volume gets that record, and no other manifest's, whether or not it is
    marked `copied_from`: an adoption's copies (app.core.adopt_manifest)
    name the files under their new names there, while the layout
    migration's copies name the files where they were captured, outside
    the volume (`../<project>/...`), and so do not take the place of the
    capture-time record. Without it, or for any other capture, the rule
    below holds.

    Read from every manifest build_fixity_index reads. A volume captured
    before it had a stem has its earlier capture records in its project's
    manifest (or a retired one) and its later ones in its own, so all are
    read. The startup migration copies a volume's records into its own
    manifest, marked `copied_from`; where the capture-time record is still
    there, it is the one returned, and a copy only for a capture whose
    original no manifest holds. Two records of one capture that are not
    copies and differ (each line is returned once) are both returned: no
    rule picks one, and the export bag, the one reader of these lines,
    needs the one naming the file it exports. An upload record with one of the capture ids
    is returned as a capture record is. Relocation and preview_digest records
    are left out: they are the appliance's own bookkeeping, of files renamed
    after capture and of preview digests computed after it. Manifests are
    read in path order and each in line order. Unreadable manifests and
    lines that are not JSON objects are skipped. With `include`, a manifest
    for which include(manifest) is false is not read.

    The records are gathered by _capture_records_in and the lines returned
    chosen among them by _preferred_capture_lines.
    """
    found: List[Tuple[str, str, bool, bool]] = []   # (capture id, line, a copy, the volume's own naming only its files)
    own_manifest = str((volume_root / "metadata" / "manifest.jsonl").resolve()) if volume_root is not None else None
    for manifest in sorted(_manifests(projects_dir)):
        if include is not None and not include(manifest):
            continue
        in_volume = own_manifest is not None and str(manifest.resolve()) == own_manifest
        found.extend(_capture_records_in(manifest, capture_ids, in_volume))
    return _preferred_capture_lines(found)


def _capture_records_in(manifest: Path, capture_ids: Set[str], in_volume: bool) -> List[Tuple[str, str, bool, bool]]:
    """(capture id, stripped line, a copy, the volume's own naming only its files) for each capture record of `capture_ids` in one manifest, in line order.

    `in_volume` says the manifest is the volume's own (capture_record_lines).
    An unreadable manifest gives nothing; a line that is not JSON is skipped.
    """
    from capture.manifestHandler import is_capture_record

    try:
        lines, _ = read_manifest_lines(manifest)
    except OSError:
        return []
    found: List[Tuple[str, str, bool, bool]] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            entry = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if (is_capture_record(entry) and entry.get("capture_id") in capture_ids):
            found.append((entry["capture_id"], stripped, "copied_from" in entry,
                          in_volume and _names_only_files_under(entry)))
    return found


def _preferred_capture_lines(found: List[Tuple[str, str, bool, bool]]) -> List[str]:
    """The lines capture_record_lines returns, from what _capture_records_in found, in the order found.

    A capture the volume's own manifest holds naming only its files gets
    that record; any other gets every record that is not a copy, each line
    once. A capture left with no line gets its first copy.
    """
    owned = {cid for cid, _, _, own in found if own}
    kept: List[str] = []
    kept_lines: Set[str] = set()
    seen: Set[str] = set()
    for cid, line, copy, own in found:
        if (own if cid in owned else not copy) and line not in kept_lines:
            kept_lines.add(line)
            kept.append(line)
            seen.add(cid)
    for cid, line, copy, _ in found:
        if copy and cid not in seen:
            kept.append(line)
            seen.add(cid)
    return kept


def _names_only_files_under(entry: dict) -> bool:
    """Whether a capture record names at least one file and every path it names stays under its manifest's base."""
    paths = [f.get("relative_path") for f in entry.get("files") or [] if isinstance(f, dict)]
    if not paths:
        return False
    for rel in paths:
        if not isinstance(rel, str) or not rel or Path(rel).is_absolute():
            return False
        normal = Path(os.path.normpath(rel))
        if normal.parts[:1] == ("..",):
            return False
    return True


def _build_manifest_index(projects_dir: Path) -> Tuple[Dict[str, Dict[str, str]], Dict[str, Dict[str, str]]]:
    """(by_path, by_name) of build_fixity_index: capture_id -> {absolute path: sha256}, {file name: sha256}."""
    index = build_fixity_index(projects_dir)
    return index.by_path, index.by_name


def verify_images_against_manifest(images) -> List[dict]:
    """Re-hash each image and compare it to its capture-time manifest sha256.

    Returns the images that fail: each entry has "reason" "mismatch" (the
    bytes on disk differ from what was recorded at capture, with both
    sha256s) or "unresolved" (the image's capture id has a capture record in
    some manifest, but no checksum can be resolved for this image: a master
    renamed whose relocation record was not written, say). An image with no
    capture id, or whose capture id has no capture record in any manifest,
    is skipped, as there is no capture-time fixity to check: an upload made
    before uploads were written to the manifest is one. A later upload is
    checked against its upload record. A missing file is skipped too; it is
    a separate failure the caller handles. So is a master freed from the
    card (app.core.offsite_free): its bytes are in the bucket, verified by
    SHA1 when it was freed. Read-only. Only the manifests of the images'
    space are read (app.core.testing_space.manifest_filter_for_images).
    """
    from app.core.testing_space import manifest_filter_for_images

    images = list(images)
    projects_dir = config.settings.projects_dir.resolve()
    index = build_fixity_index(projects_dir, include=manifest_filter_for_images(images, projects_dir))
    mismatches: List[dict] = []
    for img in images:
        if not img.capture_id or getattr(img, "master_freed_at", None) is not None:
            continue
        resolved = resolve_within_storage(img.file_path)
        if resolved is None or not resolved.exists():
            continue
        failure = _manifest_failure(index, img, resolved)
        if failure is not None:
            mismatches.append(failure)
    return mismatches


def _manifest_failure(index: FixityIndex, img, resolved: Path) -> Optional[dict]:
    """How an image on disk fails verify_images_against_manifest, or None when it passes or cannot be checked."""
    expected = index.expected(img.capture_id, img.id, resolved)
    if expected is None:
        if img.capture_id not in index.captured:
            return None
        return {
            "reason": "unresolved",
            "record_image_id": img.id,
            "record_id": img.record_id,
            "capture_id": img.capture_id,
            "file_path": img.file_path,
        }
    try:
        actual = _sha256(resolved)
    except OSError:
        return None
    if actual == expected:
        return None
    return {
        "reason": "mismatch",
        "record_image_id": img.id,
        "record_id": img.record_id,
        "file_path": img.file_path,
        "expected_sha256": expected,
        "actual_sha256": actual,
    }


def run_integrity_check(db: Session, verify_hashes: bool = True,
                        max_hash_checks: Optional[int] = None) -> dict:
    """Reconcile the database, the image files, and the capture manifest.

    verify_hashes recomputes sha256 for manifested files (the expensive part);
    max_hash_checks caps how many are hashed (None = all). Returns a report dict
    with a summary and per-category detail lists.

    In order: the rows against the files (_check_rows), the files on disk
    against what the rows and the manifests make known (_known_files,
    _colour_card_files, _orphan_files), the bytes against the capture-time
    digests (_check_hashes), and the records with neither a project nor a
    volume.
    """
    images = db.query(RecordImage).all()
    rows = _check_rows(images)

    # Manifest index is cheap (no hashing) and is needed both to spot-check hashes
    # and to recognize legitimate captured sidecars (e.g. raw files) that have no
    # dedicated row, so it is always built.
    index = build_fixity_index(config.settings.projects_dir.resolve())
    known = _known_files(index, images, rows)
    # Colour card shots (app.core.colour_card): each shot's master, its RAW
    # preview and a multi-format capture's `.raw` buffer are known through
    # the shot's row; a row whose master is gone is reported. The shots'
    # manifest lines make nothing known (FixityIndex.calibration).
    card_known, missing_card_files, card_shots = _colour_card_files(db)
    known |= card_known

    # files -> rows: image files known to neither the database nor the manifest
    orphan_files = _orphan_files(known)

    # bytes vs capture-time manifest hashes
    hashes = _check_hashes(db, images, index, max_hash_checks) if verify_hashes else _HashFindings()

    orphan_records = [
        {"record_id": r.id, "title": r.title}
        for r in db.query(Record).filter(
            Record.project_id.is_(None), Record.volume_id.is_(None)
        ).all()
    ]

    summary = {
        "db_images": len(images),
        "missing_files": len(rows.missing_files),
        "freed_files": len(rows.freed_files),
        "missing_thumbnails": len(rows.missing_thumbnails),
        "orphan_files": len(orphan_files),
        "hashes_checked": hashes.checked,
        "hashes_eligible": hashes.eligible,
        "hash_sampled": hashes.checked < hashes.eligible,
        "manifest_mismatches": len(hashes.manifest_mismatches),
        "manifest_missing_entry": len(hashes.manifest_missing_entry),
        "orphan_records": len(orphan_records),
        "colour_card_shots": card_shots,
        "missing_colour_card_files": len(missing_card_files),
        "colour_card_mismatches": len(hashes.card_mismatches),
    }
    # "ok" reflects hard divergences (data loss or corruption). Missing thumbnails
    # are regenerable and a missing manifest entry is often benign (an image
    # uploaded before uploads were written to the manifest has none), so they
    # are reported but do not by themselves fail the check.
    summary["ok"] = (
        summary["missing_files"] == 0
        and summary["missing_colour_card_files"] == 0
        and summary["colour_card_mismatches"] == 0
        and summary["orphan_files"] == 0
        and summary["manifest_mismatches"] == 0
    )

    return {
        "summary": summary,
        "missing_files": rows.missing_files,
        "freed_files": rows.freed_files,
        "missing_thumbnails": rows.missing_thumbnails,
        "orphan_files": orphan_files,
        "manifest_mismatches": hashes.manifest_mismatches,
        "manifest_missing_entry": hashes.manifest_missing_entry,
        "orphan_records": orphan_records,
        "missing_colour_card_files": missing_card_files,
        "colour_card_mismatches": hashes.card_mismatches,
    }


@dataclass
class _RowFindings:
    """What run_integrity_check finds by checking each image row against the files (_check_rows)."""
    # Resolved paths of the masters and thumbnails the rows name that are on disk.
    referenced: Set[str] = field(default_factory=set)
    missing_files: List[dict] = field(default_factory=list)
    freed_files: List[dict] = field(default_factory=list)
    missing_thumbnails: List[dict] = field(default_factory=list)
    # A RAW preview kept on the card after its master was freed (a hand
    # clearance of the masters only) has its master's name to go by.
    kept_previews: Set[str] = field(default_factory=set)


def _check_rows(images) -> _RowFindings:
    """Each row's master and thumbnail against the files on disk, in row order (run_integrity_check)."""
    rows = _RowFindings()
    for img in images:
        _check_master(rows, img)
        if img.thumbnail_path:
            _check_thumbnail(rows, img)
    return rows


def _check_master(rows: _RowFindings, img) -> None:
    """A row's master: freed from the card, missing, or on disk and so referenced."""
    resolved = resolve_within_storage(img.file_path)
    if img.master_freed_at is not None:
        # Stored offsite and freed from the card on purpose: not missing (NEH-248).
        rows.freed_files.append({
            "record_image_id": img.id,
            "record_id": img.record_id,
            "file_path": img.file_path,
            "freed_at": img.master_freed_at.isoformat(),
        })
        if resolved is not None and is_raw_suffix(resolved) and img.preview_freed_at is None:
            rows.kept_previews.add(str(preview_sidecar_of(resolved)))
        if resolved is not None and resolved.exists():
            rows.referenced.add(str(resolved))  # still on the card: its row's, not an orphan
    elif resolved is None or not resolved.exists():
        rows.missing_files.append({
            "record_image_id": img.id,
            "record_id": img.record_id,
            "file_path": img.file_path,
        })
    else:
        rows.referenced.add(str(resolved))


def _check_thumbnail(rows: _RowFindings, img) -> None:
    """A row's thumbnail: missing, or on disk and so referenced."""
    th = resolve_within_storage(img.thumbnail_path)
    if th is None or not th.exists():
        rows.missing_thumbnails.append({
            "record_image_id": img.id,
            "thumbnail_path": img.thumbnail_path,
        })
    else:
        rows.referenced.add(str(th))


def _known_files(index: FixityIndex, images, rows: _RowFindings) -> Set[str]:
    """The resolved paths the rows and the manifests make known, and the sidecars known through their masters."""
    manifest_paths: set = set()
    for paths in index.by_path.values():
        manifest_paths.update(paths.keys())
    # A preview's manifest entry does not make it known: the manifest keeps
    # the lines of deleted captures, so a preview counts as known only
    # through its master, below.
    manifest_paths -= index.previews
    known = rows.referenced | manifest_paths
    # A RAW master's `_preview.jpg` sidecar has no row and no manifest entry of
    # its own, so it counts as known when its master is known and still on
    # disk. The manifest is append-only and keeps the lines of deleted
    # captures, so a known path alone does not mean the master exists; a
    # sidecar whose master is gone is the orphan a delete that ignored
    # sidecars leaves (NEH-257), and it is reported.
    known |= {
        str(preview_sidecar_of(Path(k)))
        for k in known
        if is_raw_suffix(Path(k)) and Path(k).is_file()
    }
    row_masters = FileIdentities(img.file_path for img in images if img.file_path)
    known |= {
        # A JPEG master's `.raw` buffer (a multi-format capture, NEH-261) has
        # no row; a move or rename carries it to the master's new stem, where
        # no manifest names it, so it is known through its master in the
        # same way, through raw_buffer_of: a `.raw` some row has as its own
        # master is known as that row's, not as a buffer.
        str(raw_buffer_of(Path(k), row_masters))
        for k in known
        if raw_buffer_of(Path(k), row_masters) is not None and Path(k).is_file()
    }
    known |= rows.kept_previews
    return known


def _orphan_files(known: Set[str]) -> List[str]:
    """The image files under the scan roots, resolved, that are not in `known`, in walk order."""
    orphan_files: List[str] = []
    for root in _scan_roots():
        for p in _iter_image_files(root):
            try:
                rp = str(p.resolve())
            except OSError:
                continue
            if rp not in known:
                orphan_files.append(rp)
    return orphan_files


@dataclass
class _HashFindings:
    """What run_integrity_check finds by hashing files against their recorded digests (_check_hashes)."""
    eligible: int = 0
    checked: int = 0
    manifest_mismatches: List[dict] = field(default_factory=list)
    manifest_missing_entry: List[dict] = field(default_factory=list)
    card_mismatches: List[dict] = field(default_factory=list)


def _check_hashes(db: Session, images, index: FixityIndex, max_hash_checks: Optional[int]) -> _HashFindings:
    """Hash the pages' masters and the colour card shots' files, or a random sample of them, against their digests.

    Finding the manifest entry is cheap, so it runs over every image (a
    missing entry is worth reporting for all). Only the sha256 recompute is
    expensive, so when capped it hashes a random sample of the eligible
    files rather than the first N - a bounded but representative sweep.

    Every colour card shot's master and preview on disk joins the same list
    (_colour_card_hash_targets), so one budget, max_hash_checks, bounds
    every file this check reads. The sample is drawn uniformly from the one
    combined list, the pages' own rule, so each file, page or shot, is as
    likely to be hashed as any other on every run, and neither kind can
    starve the other over repeated runs. Finding the files (a row's path,
    whether it exists) reads no contents and stays outside the budget, as
    it does for pages (missing_files, missing_colour_card_files).
    """
    hashes = _HashFindings()
    eligible = _page_hash_targets(images, index, hashes.manifest_missing_entry)
    eligible.extend(_colour_card_hash_targets(db))

    hashes.eligible = len(eligible)
    to_hash = eligible
    if max_hash_checks is not None and hashes.eligible > max_hash_checks:
        to_hash = random.sample(eligible, max_hash_checks)

    for img, resolved, expected in to_hash:
        try:
            actual = _sha256(resolved)
        except OSError:
            continue
        hashes.checked += 1
        if actual != expected:
            _note_hash_mismatch(hashes, img, expected, actual)
    return hashes


def _page_hash_targets(images, index: FixityIndex, missing_entry: List[dict]) -> List[Tuple]:
    """(row, resolved path, recorded sha256) for each page master on disk with a capture-time digest; no file is read.

    A row with a capture id whose digest cannot be resolved is appended to
    `missing_entry`. A row with no capture id, a freed master and a missing
    file are passed over: the last is reported under missing_files.
    """
    eligible: List[Tuple] = []
    for img in images:
        if not img.capture_id or img.master_freed_at is not None:
            continue
        resolved = resolve_within_storage(img.file_path)
        if resolved is None or not resolved.exists():
            continue  # already reported under missing_files
        expected = index.expected(img.capture_id, img.id, resolved)
        if expected is None:
            missing_entry.append({
                "record_image_id": img.id,
                "capture_id": img.capture_id,
                "file_path": img.file_path,
            })
            continue
        eligible.append((img, resolved, expected))
    return eligible


def _note_hash_mismatch(hashes: _HashFindings, target, expected: str, actual: str) -> None:
    """Report a hashed file whose bytes differ from its recorded digest: a colour card shot's file, or a page's master."""
    if isinstance(target, _ShotFile):
        hashes.card_mismatches.append({"colour_card_shot_id": target.shot_id, "kind": target.kind,
                                       "file_path": target.file_path, "expected_sha256": expected,
                                       "actual_sha256": actual})
        return
    hashes.manifest_mismatches.append({
        "record_image_id": target.id,
        "file_path": target.file_path,
        "expected_sha256": expected,
        "actual_sha256": actual,
    })


@dataclass(frozen=True)
class _ShotFile:
    """A colour card shot's file in the integrity check's hash list."""
    shot_id: int
    kind: str  # "shot" or "preview"
    file_path: str


def _colour_card_hash_targets(db: Session) -> List[Tuple]:
    """(_ShotFile, resolved path, recorded sha256) for every shot master and preview on disk; no file is read."""
    from app.models.colour_card import ColourCardShot

    out: List[Tuple] = []
    for shot in db.query(ColourCardShot).all():
        for kind, stored, expected in (("shot", shot.file_path, shot.sha256),
                                       ("preview", shot.preview_path, shot.preview_sha256)):
            path = resolve_within_storage(stored) if stored else None
            if path is None or not path.is_file() or not expected:
                continue  # a missing file is reported under missing_colour_card_files
            out.append((_ShotFile(shot.id, kind, stored), path, expected))
    return out


def _colour_card_files(db: Session) -> Tuple[Set[str], List[dict], int]:
    """(known paths, missing, count) for the colour card shots: what each shot's row makes known, and each file it names that is gone (`kind` shot or preview)."""
    from app.models.colour_card import ColourCardSet, ColourCardShot

    known: Set[str] = set()
    missing: List[dict] = []
    rows = (db.query(ColourCardShot, ColourCardSet.volume_id)
            .join(ColourCardSet, ColourCardShot.set_id == ColourCardSet.id).all())
    for shot, volume_id in rows:
        # Every file the row names: its master and, when it has one, its preview.
        for kind, stored in (("shot", shot.file_path), ("preview", shot.preview_path)):
            if kind == "preview" and not stored:
                continue
            path = resolve_within_storage(stored)
            if path is None or not path.exists():
                missing.append({"colour_card_shot_id": shot.id, "volume_id": volume_id, "kind": kind,
                                "file_path": stored})
                continue
            known.update(_shot_file_known(kind, path))
    return known, missing, len(rows)


def _shot_file_known(kind: str, path: Path) -> List[str]:
    """A shot's file on disk and, for a JPEG master, its `.raw` buffer when one is beside it (NEH-261)."""
    if kind != "shot" or is_raw_suffix(path):
        return [str(path)]
    buffer = raw_sidecar_of(path)
    return [str(path), str(buffer)] if buffer.is_file() else [str(path)]
