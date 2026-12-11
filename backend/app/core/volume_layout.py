"""
Move the files of each volume that has a file name stem into its stem layout.

A volume with a stem keeps its files in `<projects root>/<stem>/`, with no
project level (capture.project_manager.volume_root):

    captures/     masters: CR2, or JPEG/TIFF
    previews/     the `_preview.jpg` extracted from a RAW master
    thumbnails/   thumbnails
    metadata/     the volume's own manifest.jsonl, for captures made there

Units that captured before stems hold their files in the name-based layout,
`<project dir>/<secure volume name>/images/main/`, with each sidecar beside
its master, thumbnails in `images/thumbnails/` and one `metadata/manifest.jsonl`
per project. There two volumes of one name share a directory and nested
volumes sit beside their parents. This module moves each file a row
references into the stem layout of that row's record's volume, and rewrites
the row. A volume without a stem is left exactly where it is; once an
operator gives it one, the next run moves it. A run happens at every
startup, so a stem set while the backend runs takes effect at the next
restart; nothing moves when the stem is set.

What is moved, and how:

- The rows decide what to do. A row of a stemmed volume's record whose stored
  path is under the active projects root but not in the volume's `captures/`
  is out of place; nothing else is looked at. Files are attributed by the
  rows, never by the directory they are in, so each image of two same-named
  volumes sharing a directory goes to its own volume.
- A row whose stored path names its volume's `captures/` through another
  spelling (`<stem>/captures/../captures/x.jpg`, a symbolic link into it)
  has its file in place already. No file moves; its stored path is
  rewritten to the file's own path and reported under "paths_respelled".
- A row whose old path is gone but whose file is already in its volume's
  `captures/`, under its own name or under the name the migration gives a
  clashing file (`<stem>_img<image id>`), and that no other row names, is
  pointed at that file, but only when the file's sha256 matches the one its
  capture record in a capture manifest holds (the only checksum the system
  keeps for an image). This is the state after a database restored from
  before the migration (rollback-update.sh) on files the migration moved. A
  row with no such checksum, or whose candidate does not match, is reported
  as missing and the candidate as a file no row references.
- A JPEG master's `.raw` buffer (a multi-format capture, NEH-261) moves to
  the volume's `captures/` beside it, under the name its master's final
  name derives (raw_sidecar_of); one that cannot follow is retried as a
  preview is.
- A RAW master's `_preview.jpg` sidecar moves to the volume's `previews/`,
  under the name its master's final name derives (preview_sidecar_of). A
  sidecar that cannot follow is recorded in a second file in the data
  directory, retried at every run, and reported until it has moved.
- A thumbnail moves to the volume's `thumbnails/`. A thumbnail row naming a
  missing file is cleared, so the thumbnail endpoint regenerates it beside
  the moved master. A thumbnail whose name is taken in the target stays
  where it is, its row is cleared, and it is reported with the files no row
  references.
- File names are kept. No file is ever moved onto an existing one. Names are
  compared casefolded, because exFAT, vfat and APFS by default treat names
  differing only in case as one. A master whose name is taken in
  `captures/` (by a file on disk or by another planned move, or by a file of
  another record with the same stem, which would name the same sidecar), or
  whose sidecar's name is taken in `previews/`, is moved as
  `<stem>_img<image id>` (`_2`, `_3`... after that if that is taken too), and
  the row's filename follows when it held the stored file's name. The suffix
  comes from the image id, so a dry run and the run after it choose the same
  names. A renamed master with a capture id gets a relocation record in its
  volume's capture manifest before it moves, so the capture-time fixity
  check follows it to its new name. A move that keeps the name needs no
  record: the integrity check finds the file by name under its capture id,
  and the old per-project manifests stay where they are and are still read.
- A row whose master was freed from the card (app.core.offsite_free) and
  whose file is absent is never "missing": the file is stored offsite. No
  file moves for it. Its row is pointed at the name the master would have
  been moved to, by the same naming and collision rules, and reported under
  "freed_paths_moved"; a restore writes the file there. That name, and a
  freed RAW preview's, stays taken for every later move (_freed_paths),
  though nothing is on disk at it. The master's kept preview and its
  thumbnail move as usual.
- Only files under the active projects root move, and they stay on it. Files
  elsewhere (uploads under the data directory, files on another drive) are
  not looked at. Files no row references stay where they are and are
  reported.
- A volume whose `<stem>/`, or one of its four directories, resolves
  outside the projects root (a symbolic link) is not moved, and each of its
  images is reported as skipped with reason "stem_dir_outside_projects_root".
- A volume whose `<stem>/` is a live project tree (a project of that
  directory name, or a directory holding `images/`, `packages/` or
  `metadata/project_manifest.jsonl`) is not moved, and each of its images is
  reported as skipped with reason "stem_dir_is_project_tree".
- Before a volume's files move, its capture records and their relocation
  records are copied from every other manifest into
  `<stem>/metadata/manifest.jsonl`, marked `copied_from` and with their
  paths rebased onto `<stem>/`, so the volume carries its own fixity. The
  manifests they come from are left as they are; the index gets the same
  checksums from both (_volume_records_to_copy).
- A volume whose `<stem>/` already holds what is not its own (see
  _foreign_entries) is not moved, and each of its images is reported as
  skipped with reason "stem_dir_occupied" and the foreign entries. A file
  named exactly as a writer into those directories names its temporary
  file (_writer_temp) is not foreign: it is left where it is and listed
  under "temp_files_left"; nor is a generated thumbnail or reduced preview
  no row owns (`<uuid4 hex>_thumb.jpg`, `img<image id>_1600.jpg`), listed
  under "orphan_thumbnails_left". A
  volume's leftover `metadata/manifest.jsonl.part` is removed at the start
  of every run ("stale_parts_removed").
- Directories left empty by the moves are removed (rmdir only), never a
  project directory or a project's own `images/`, `metadata/` or `packages/`.

Crash safety. The work is done one volume at a time. Before a volume's files
move, the planned moves are written durably to a journal in the data
directory. After the moves, the source and target directories are fsynced,
then the rows are committed, then the journal is removed. A run that finds a
journal completes it first: each file is found at its old or new path, moved
if it has not been, and the rows are set to where the files are. A run is
idempotent: a second run finds no row out of place and moves nothing.

The projects root comes from storage_override.writable_projects_dir, so an
override root that cannot take writes raises StorageUnavailableError before
anything is read or created.

Triggered at every backend startup (migrate_volume_layout_at_startup, after
the project rename reconciliation). On a migrated unit that costs two
queries and a string comparison per image row, with no filesystem access per
row. Run by hand, with the backend stopped, as
`python -m app.core.volume_layout [--dry-run]`; a dry run reports what would
be done and writes nothing.

The migration is split by concern. This module holds the run
(migrate_volume_layout, migrate_volume_layout_at_startup, main), the moves
and their filesystem primitives (_move, _fsync_dir), the execution of a
batch and its commit, and the retry of sidecars that could not follow.
The rest is in sibling modules:

  volume_layout_journal      the journal and the pending sidecars in the data
                             directory, and VolumeLayoutError
  volume_layout_plan         which rows are out of place, and the plan
  volume_layout_taken_names  the names given to a master whose name is taken
  volume_layout_manifests    the capture records copied into a volume's own
                             manifest, and the repair of missing records

Its tests are in backend/tests/unit (test_volume_layout_*.py and the others
that import app.core.volume_layout); run them with pytest from backend/.

Version: 0.5.0
"""

import argparse
import errno
import json
import logging
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.core.paths import FileIdentities, is_raw_suffix, preview_sidecar_of, raw_sidecar_of, resolve_within_storage
from app.core.storage_override import StorageUnavailableError
from app.core.stored_names import JOURNAL_VOLUME_ID
from app.models.volume import Volume
from app.models.record import RecordImage
from app.core.volume_layout_journal import (
    JOURNAL_VERSION, VolumeLayoutError, _journal_file, _read_pending_sidecars, _write_pending_sidecars,
    clear_layout_journal, read_layout_journal, write_layout_journal,
)
from app.core.volume_layout_manifests import _repair_volume_manifests, _volume_records_to_copy
from app.core.volume_layout_plan import PROJECT_SUBDIRS, _masters, _out_of_place, _plan, _root_forms
from app.core.volume_layout_taken_names import _rename_taken, _reserved_now, _taken_in, _taken_late

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Filesystem primitives
# ---------------------------------------------------------------------------

def _fsync_dir(directory: Path) -> None:
    from capture.utils import _fsync_dir as fsync_dir

    fsync_dir(directory)


def _move(src: Path, dst: Path) -> None:
    """Move one file; callers check first that nothing is at `dst`.

    Inside one filesystem this is a rename, which moves the directory entry
    and not the bytes, so the file needs no fsync; the directories are
    fsynced by the caller before the rows are committed. Across filesystems
    (a projects root with a mount point inside it) the bytes are copied to a
    temporary name beside `dst`, fsynced, renamed into place and the
    directory fsynced, and only then is the source unlinked, so a crash never
    leaves the only copy unflushed.
    """
    try:
        os.rename(src, dst)
        return
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
    from capture.utils import _fsync_file

    tmp = dst.with_name(f".{dst.name}.part")
    shutil.copy2(src, tmp)
    _fsync_file(tmp)
    os.replace(tmp, dst)
    _fsync_dir(dst.parent)
    os.unlink(src)


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def _settle(src: Path, dst: Path) -> Optional[Path]:
    """Put a file at `dst` if it is still at `src`; return where it is.

    Returns `dst` once the file is there, `src` if `dst` is held by another
    file (nothing is overwritten), and None if the file is at neither. Raises
    what the move raises.
    """
    at_src, at_dst = src.exists(), dst.exists()
    if at_src and not at_dst:
        dst.parent.mkdir(parents=True, exist_ok=True)
        _move(src, dst)
        return dst
    if at_dst and not at_src:
        return dst
    if at_src:
        return src
    return None


def _record_relocation(root: Path, e: dict, src: Path, dst: Path) -> None:
    """Append a relocation record for a renamed master with a capture id to its volume's manifest.

    The manifest is the one under the top directory `dst` is in, which for a
    master moved to `<stem>/captures/` is the volume's own
    `<stem>/metadata/manifest.jsonl`, with both paths relative to `<stem>/`.

    The record carries the image id and the capture-time sha256 the
    manifests hold for the image now, before the move. With no such
    checksum there is nothing to carry: no record is written and a WARNING
    says so; the export fixity gate then refuses the image by name.
    """
    if not e.get("capture_id") or src.name == dst.name:
        return
    from app.core.integrity import build_fixity_index
    from capture.manifestHandler import append_relocation_record

    sha = build_fixity_index(root).expected(e["capture_id"], e["image_id"], src)
    if sha is None:
        logger.warning(f"Volume layout: no capture checksum is held for image {e['image_id']} at {src}; "
                       f"no relocation record is written for its move to {dst}")
        return
    top = root / dst.relative_to(root).parts[0]
    append_relocation_record(top, e["capture_id"],
                             os.path.relpath(src, top), os.path.relpath(dst, top),
                             image_id=e["image_id"], sha256=sha)


@dataclass
class _Settled:
    """What a batch's moves have done so far (_execute): the files' original paths, and the directories touched."""
    originals: List[Path] = field(default_factory=list)
    touched: Set[Path] = field(default_factory=set)

    def add(self, src: Path, dst: Path) -> None:
        self.originals.append(src)
        self.touched.update({src.parent, dst.parent})


def _execute(db: Session, root: Path, batch: dict, report: dict, pending_sidecars: List[dict]) -> Tuple[List[Path], Set[Path]]:
    """Carry out a batch's moves and set its rows. Does not commit.

    Returns the files' original paths (for removing emptied directories) and
    the directories touched (for fsyncing before the commit). Each entry is
    settled from where its files are now, so a batch interrupted at any point
    is completed by running it again. A master whose name was taken after
    planning gets the next suffixed name, written to the journal before it
    moves. A move that raises an OSError leaves that image's files and row
    as they were and is reported under "failed"; the other entries go on. A
    sidecar that cannot follow is added to `pending_sidecars`.

    Each entry is settled by _execute_entry, in the batch's order.
    """
    done = _Settled()
    cache: Dict[str, Set[str]] = {}
    for e in batch["entries"]:
        _execute_entry(db, root, batch, e, report, pending_sidecars, done, cache)
    return done.originals, done.touched


def _execute_entry(db: Session, root: Path, batch: dict, e: dict, report: dict, pending_sidecars: List[dict],
                   done: _Settled, cache: Dict[str, Set[str]]) -> None:
    """Settle one entry: its master (or adoption), then its preview, its raw buffer and its thumbnail."""
    src, dst = Path(e["from"]), Path(e["to"])
    img = db.get(RecordImage, e["image_id"])
    if img is None or img.file_path not in (e["file_path"], str(dst)):
        report["skipped"].append({"image_id": e["image_id"], "path": e["from"], "reason": "row_changed"})
        return

    # A version-1 journal has no "adopt" and no "capture_id": its entries
    # are all moves.
    if e.get("adopt", False):
        _settle_adoption(img, e, src, dst, report)
        return
    dst = _settle_master(db, root, batch, e, img, src, dst, report, done, cache)
    if dst is None:
        return
    if e.get("preview_freed", False):
        report["freed_paths_moved"].append({**_summary(e), "kind": "preview",
                                            "from": str(preview_sidecar_of(src)),
                                            "to": str(preview_sidecar_of(dst))})
    if e["sidecar_from"]:
        _settle_follower(e, ("sidecar_from", "sidecar_to"), "sidecar", None, src, dst, report, pending_sidecars, done)
    # A version-1 or -2 journal written before NEH-261 has no "raw_from".
    if e.get("raw_from"):
        _settle_follower(e, ("raw_from", "raw_to"), "raw buffer", "raw", src, dst, report, pending_sidecars, done)
    _settle_thumbnail(img, e, report, done)


def _settle_adoption(img, e: dict, src: Path, dst: Path, report: dict) -> None:
    """Point a row at the file already in its `captures/`, and its thumbnail at the planned one or nothing."""
    if not dst.is_file():
        report["skipped"].append({"image_id": e["image_id"], "path": e["from"], "reason": "missing"})
        return
    img.file_path = str(dst)
    if img.filename == src.name:
        img.filename = dst.name
    report["adopted"].append({"image_id": e["image_id"], "from": e["from"], "to": e["to"]})
    if e["thumb_to"] and Path(e["thumb_to"]).is_file():
        img.thumbnail_path = e["thumb_to"]
    elif e["thumb_clear"]:
        img.thumbnail_path = None
        report["thumbnails_cleared"].append({"image_id": e["image_id"], "reason": e["thumb_clear"]})


def _settle_master(db: Session, root: Path, batch: dict, e: dict, img, src: Path, dst: Path, report: dict,
                   done: _Settled, cache: Dict[str, Set[str]]) -> Optional[Path]:
    """Move an entry's master, or point a freed one's row; where it now is, or None when the entry goes no further.

    A name taken after planning is given up for the next free one first
    (_rename_taken).
    """
    freed = e.get("freed", False)
    if freed and src.exists():
        # Freed, yet a file is at its path again: not this run's to decide.
        report["skipped"].append({"image_id": e["image_id"], "path": e["from"], "reason": "freed_but_present"})
        return None
    if freed and img.file_path == str(dst):
        # A journal replayed after its batch committed: the row already
        # names the destination, which is this image's own reservation,
        # not another's, and its preview and thumbnail moved with that
        # commit (a preview that could not follow is in the pending list,
        # written before it). Nothing is left to do, as for a moved file
        # found at its destination.
        return None
    if (src.exists() and dst.exists()) or (freed and _taken_late(e, dst, _reserved_now(db, report, cache))):
        dst = _rename_taken(db, root, batch, e, src, dst, freed, report, cache)
    if freed:
        return dst if _point_freed(root, e, img, src, dst, report) else None
    return dst if _move_master(root, e, img, src, dst, report, done) else None


def _point_row(img, src: Path, dst: Path) -> None:
    """Point a row at `dst`; its filename follows when it held the stored file's name."""
    if img.file_path != str(dst):
        img.file_path = str(dst)
        if img.filename == src.name:
            img.filename = dst.name


def _point_freed(root: Path, e: dict, img, src: Path, dst: Path, report: dict) -> bool:
    """Point a freed master's row at its reserved name; False, reported under "failed", when its relocation cannot be recorded.

    No master moves: the capture checksum follows a renamed one
    (_record_relocation).
    """
    try:
        _record_relocation(root, e, src, dst)
    except OSError as err:
        logger.error(f"Volume layout: could not record the relocation of freed {src} to {dst}: {err}")
        report["failed"].append({"image_id": e["image_id"], "path": e["from"], "error": str(err)})
        return False
    _point_row(img, src, dst)
    report["freed_paths_moved"].append({**_summary(e), "kind": "capture"})
    return True


def _move_master(root: Path, e: dict, img, src: Path, dst: Path, report: dict, done: _Settled) -> bool:
    """Move a master to `dst` and point its row there; False when it failed ("failed") or is at neither path ("missing")."""
    try:
        if src.exists() and not dst.exists():
            _record_relocation(root, e, src, dst)
        at = _settle(src, dst)
    except OSError as err:
        logger.error(f"Volume layout: could not move {src} to {dst}; left at {src}: {err}")
        report["failed"].append({"image_id": e["image_id"], "path": e["from"], "error": str(err)})
        return False
    if at != dst:
        report["skipped"].append({"image_id": e["image_id"], "path": e["from"], "reason": "missing"})
        return False
    _point_row(img, src, dst)
    done.add(src, dst)
    report["moved"].append({"image_id": e["image_id"], "record_id": e["record_id"],
                            "volume_id": e[JOURNAL_VOLUME_ID], "from": e["from"], "to": e["to"]})
    return True


def _settle_follower(e: dict, keys: Tuple[str, str], what: str, kind: Optional[str], src: Path, dst: Path,
                     report: dict, pending_sidecars: List[dict], done: _Settled) -> None:
    """Move a master's preview or raw buffer after it; one that cannot follow is added to `pending_sidecars`.

    `keys` name the entry's from and to paths of the file, `what` names it
    in the log, and `kind` ("raw" for a buffer) goes into its pending entry.
    """
    frm_key, to_key = keys
    f_src, f_dst = Path(e[frm_key]), Path(e[to_key])
    try:
        f_at = _settle(f_src, f_dst)
    except OSError as err:
        logger.warning(f"Volume layout: moved {src} to {dst} but its {what} could not follow, left at {f_src}: {err}")
        f_at = f_src
    if f_at == f_dst:
        done.add(f_src, f_dst)
        report["sidecars_moved"].append({"from": e[frm_key], "to": e[to_key]})
    elif f_at == f_src:
        entry = {"image_id": e["image_id"], "master": str(dst)}
        if kind is not None:
            entry["kind"] = kind
        entry.update({"from": e[frm_key], "to": e[to_key]})
        pending_sidecars.append(entry)
        report["sidecars_not_moved"].append({"image_id": e["image_id"], "path": e[frm_key]})


def _settle_thumbnail(img, e: dict, report: dict, done: _Settled) -> None:
    """Clear a row's thumbnail as planned, or move it and point the row at where it is."""
    if e["thumb_clear"]:
        img.thumbnail_path = None
        report["thumbnails_cleared"].append({"image_id": e["image_id"], "reason": e["thumb_clear"]})
        return
    if not e["thumb_from"]:
        return
    t_src, t_dst = Path(e["thumb_from"]), Path(e["thumb_to"])
    try:
        t_at = _settle(t_src, t_dst)
    except OSError as err:
        logger.warning(f"Volume layout: thumbnail {t_src} could not be moved to {t_dst}: {err}")
        t_at = t_src
    if t_at == t_dst:
        img.thumbnail_path = str(t_dst)
        done.add(t_src, t_dst)
        report["thumbnails_moved"].append({"from": e["thumb_from"], "to": e["thumb_to"]})
    elif t_at is None:
        img.thumbnail_path = None
        report["thumbnails_cleared"].append({"image_id": e["image_id"], "reason": "missing"})
    else:
        # Left where it is; the row keeps naming it, and it still exists.
        report["thumbnails_not_moved"].append({"image_id": e["image_id"], "path": e["thumb_from"]})


def _remove_emptied_dirs(paths: Iterable[Path], root: Path) -> None:
    """rmdir each directory the moves left empty, up to (not including) the project directory."""
    for p in paths:
        d = p.parent
        while True:
            try:
                parts = d.relative_to(root).parts
            except ValueError:
                break
            if len(parts) < 2 or parts[1] in PROJECT_SUBDIRS:
                break
            try:
                d.rmdir()
            except OSError:
                break  # not empty, or already gone
            d = d.parent


def _commit(db: Session, what: str) -> None:
    try:
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            logger.exception("Volume layout: rollback after a failed commit failed")
        logger.exception(f"Volume layout: commit of {what} failed")
        raise


def _copy_volume_records(db: Session, root: Path, volume_id: int, report: dict) -> None:
    """Add the volume's records still missing from `<stem>/metadata/manifest.jsonl` to it (append_manifest_lines).

    Done before the batch's files move, so the volume carries its own
    fixity from the moment its files are in `<stem>/`. A copy that cannot
    be written is logged at ERROR and reported under "manifest_copy_failed";
    the records stay in the manifests they were copied from, which the
    index keeps reading, so the move goes on.
    """
    from capture.manifestHandler import append_manifest_lines

    vol, lines = _volume_records_to_copy(db, root, volume_id)
    if not lines:
        return
    try:
        append_manifest_lines(vol, lines)
        _fsync_dir(vol / "metadata")
    except OSError as e:
        logger.error(f"Volume layout: could not copy {len(lines)} record(s) of volume {volume_id} "
                     f"into {vol / 'metadata' / 'manifest.jsonl'}: {e}")
        report["manifest_copy_failed"].append({"volume_id": volume_id, "error": str(e)})
        return
    report["manifest_records_copied"] += len(lines)


def _commit_batch(db: Session, root: Path, batch: dict, report: dict) -> None:
    _copy_volume_records(db, root, batch[JOURNAL_VOLUME_ID], report)
    pending = _read_pending_sidecars()
    before = len(pending)
    originals, touched = _execute(db, root, batch, report, pending)
    # The renames are durable before the rows that name their results are.
    for d in sorted(touched):
        _fsync_dir(d)
    if len(pending) != before:
        _write_pending_sidecars(pending)
    _commit(db, f"the batch of volume {batch[JOURNAL_VOLUME_ID]} (the journal is kept for the next run)")
    clear_layout_journal()
    _remove_emptied_dirs(originals, root)


def _retry_sidecars(db: Session, root: Path, report: dict, dry_run: bool) -> None:
    """Move each sidecar a previous run could not move to where its master's current file names it.

    The sidecar's old and new paths were recorded when its move failed,
    because only then are both known: the capture manifest holds capture-time
    paths, which a later relocation makes stale, and a sidecar need not be in
    it. The entry is keyed by image id. When the master's row names another
    file than the one recorded (the master was renamed or moved while the
    sidecar waited), the sidecar goes where that file names it, under the name its
    stem derives (preview_sidecar_of), as relocate_image would have named it, and the
    entry is updated to match. An entry is dropped when the sidecar is at its
    destination and gone from its old path, when it is gone from both
    (logged), or when its image's row is gone: that is logged once, the file
    is left where it is and reported under "left_unreferenced" in that run.
    An entry whose master file is missing or is not RAW, whose destination is taken or outside the root, or
    whose move fails is kept, logged with both paths, and reported under
    "sidecars_pending"; nothing is dropped without a log line. A dry run
    moves nothing and leaves the list as it is; its log lines say which
    entries a run would drop (_dropped).

    Each entry is handled by _retry_sidecar; the list is written back, and
    the directories the moves emptied removed, once every entry is done.
    """
    entries = _read_pending_sidecars()
    if not entries:
        return
    keep: List[dict] = []
    originals: List[Path] = []
    cache: Dict[str, FileIdentities] = {}
    for s in entries:
        moved_from = _retry_sidecar(db, root, s, report, dry_run, keep, cache)
        if moved_from is not None:
            originals.append(moved_from)
    if not dry_run:
        _write_pending_sidecars(keep)
        _remove_emptied_dirs(originals, root)


def _retry_sidecar(db: Session, root: Path, s: dict, report: dict, dry_run: bool, keep: List[dict],
                   cache: Dict[str, FileIdentities]) -> Optional[Path]:
    """Retry one pending sidecar (_retry_sidecars); the path it moved from, or None.

    An entry kept for the next run is appended to `keep`; one dropped is
    not. `cache` holds the rows' masters once a raw buffer has needed them.
    """
    frm = Path(s["from"])
    img = db.get(RecordImage, s["image_id"])
    if img is None:
        # No row will name the sidecar again, so there is nothing to move
        # it beside. The file stays; the entry goes.
        logger.warning(f"Volume layout: pending sidecar {frm} of image {s['image_id']}: the image's row is gone; "
                       f"the file is left where it is and {_dropped(dry_run)}")
        if frm.exists():
            report["left_unreferenced"].append(str(frm.resolve()))
        return None
    master = resolve_within_storage(img.file_path)
    if master is None or not master.is_file():
        _keep_pending(s, f"its master is not at {img.file_path}", keep, report)
        return None
    if s.get("kind") == "raw" and frm.exists() and _is_a_rows_master(db, frm, cache):
        # A row has this `.raw` as its own master now: it is that row's
        # file, not a buffer to carry (raw_buffer_of). It stays.
        logger.warning(f"Volume layout: pending raw buffer {frm} of image {s['image_id']} is now another "
                       f"row's master; it is left where it is and {_dropped(dry_run)}")
        return None
    if img.file_path != s["master"]:
        s = _follow_renamed_master(s, img.file_path, master, keep, report)
        if s is None:
            return None
    return _move_pending_sidecar(root, s, master, report, dry_run, keep)


def _dropped(dry_run: bool) -> str:
    """How a log line ends for a pending entry taken off the list; a dry run leaves the list as it is, so it says what a run would do."""
    return "would no longer be retried (dry run: the list is unchanged)" if dry_run else "no longer retried"


def _keep_pending(s: dict, why: str, keep: List[dict], report: dict) -> None:
    """Keep a pending sidecar for the next run, logged with both paths and reported under "sidecars_pending"."""
    logger.warning(f"Volume layout: sidecar {s['from']} of image {s['image_id']} not moved to {s['to']}: {why}; "
                   "kept for the next run")
    keep.append(s)
    report["sidecars_pending"].append(s)


def _is_a_rows_master(db: Session, path: Path, cache: Dict[str, FileIdentities]) -> bool:
    if "masters" not in cache:
        cache["masters"] = _masters(db)
    return cache["masters"].holds(path)


def _follow_renamed_master(s: dict, file_path: str, master: Path, keep: List[dict], report: dict) -> Optional[dict]:
    """The pending entry pointed where its renamed master's file names its sidecar; None when kept as it is.

    A raw buffer (kind "raw", NEH-261) belongs to a JPEG master and a
    preview to a RAW one; a master renamed to the other kind keeps the
    entry pending.
    """
    is_buffer = s.get("kind") == "raw"
    if is_raw_suffix(master) == is_buffer:
        _keep_pending(s, f"its master's row now names {file_path}, which is not a "
                         f"{'JPEG' if is_buffer else 'RAW'} master", keep, report)
        return None
    logger.warning(f"Volume layout: the master of pending sidecar {Path(s['from'])} was renamed from {s['master']} "
                   f"to {file_path}; the sidecar follows it")
    follows = raw_sidecar_of(master) if is_buffer else preview_sidecar_of(master)
    return dict(s, master=file_path, to=str(follows))


def _move_pending_sidecar(root: Path, s: dict, master: Path, report: dict, dry_run: bool,
                          keep: List[dict]) -> Optional[Path]:
    """Move a pending sidecar to its destination; the path it moved from, or None when it was not moved.

    One gone from its old path is dropped, logged when it is not at its
    destination either. With dry_run it is kept and reported, not moved.
    """
    frm, to = Path(s["from"]), Path(s["to"])
    if not frm.exists():
        if not to.exists():
            logger.warning(f"Volume layout: the sidecar of {master} is gone from {frm} and is not at {to}; "
                           f"{_dropped(dry_run)}")
        return None
    if not to.is_relative_to(root):
        _keep_pending(s, f"{to} is outside the projects root {root}", keep, report)
        return None
    if dry_run:
        keep.append(s)
        report["sidecars_pending"].append(s)
        return None
    try:
        if _taken_in(to.parent, to.name):
            raise FileExistsError(errno.EEXIST, "name taken", str(to))
        to.parent.mkdir(parents=True, exist_ok=True)  # `previews/` may not exist yet
        _move(frm, to)
        _fsync_dir(frm.parent)
        _fsync_dir(to.parent)
    except OSError as err:
        _keep_pending(s, str(err), keep, report)
        return None
    report["sidecars_moved"].append({"from": s["from"], "to": s["to"]})
    return frm


def _new_report(root: Path, dry_run: bool) -> dict:
    return {
        "root": str(root),
        "dry_run": dry_run,
        "pending_journal": False,
        "completed_journal": False,
        "out_of_place": 0,
        "moved": [],
        "adopted": [],
        "freed_paths_moved": [],
        "sidecars_moved": [],
        "sidecars_not_moved": [],
        "sidecars_pending": [],
        "paths_respelled": [],
        "thumbnails_moved": [],
        "thumbnails_cleared": [],
        "thumbnails_not_moved": [],
        "failed": [],
        "skipped": [],
        "left_unreferenced": [],
        "manifest_records_copied": 0,
        "manifest_copy_failed": [],
        "manifests_repaired": {},
        "stale_parts_removed": 0,
        "temp_files_left": [],
        "orphan_thumbnails_left": [],
        "captures_without_record": {},
    }


def _summary(entry: dict) -> dict:
    return {"image_id": entry["image_id"], "record_id": entry["record_id"],
            "volume_id": entry[JOURNAL_VOLUME_ID], "from": entry["from"], "to": entry["to"]}


def migrate_volume_layout(db: Session, dry_run: bool = False) -> dict:
    """Move every stemmed volume's out-of-place files into its stem layout; return a report.

    In order: complete a pending journal, retry the sidecars that could not
    follow their masters, find the out-of-place rows, move their files a
    volume at a time, then check every migrated volume's own manifest and
    copy in the capture records it lacks (_repair_volume_manifests). With dry_run, nothing is moved, written or created:
    the report lists the moves and row updates a run would make now, and a
    pending journal's entries are listed under "pending_journal_entries"
    without being replayed. Raises StorageUnavailableError when the active
    projects root is an override that cannot take writes, VolumeLayoutError
    when a pending journal names another root or a journal or sidecar list
    cannot be read, and re-raises a failed commit, keeping the journal.
    """
    root, root_forms = _root_forms()
    report = _new_report(root, dry_run)

    _complete_pending_journal(db, root, report, dry_run)
    _remove_stale_parts(db, root, report, dry_run)
    _retry_sidecars(db, root, report, dry_run)

    out_of_place = _out_of_place(db, root_forms)
    report["out_of_place"] = len(out_of_place)
    if out_of_place:
        batches = _plan_into_report(db, root, out_of_place, report)
        if dry_run:
            _report_planned(db, root, batches, report)
            return report
        for b in batches:
            write_layout_journal({
                "version": JOURNAL_VERSION,
                "root": str(root),
                JOURNAL_VOLUME_ID: b[JOURNAL_VOLUME_ID],
                "entries": b["entries"],
            })
            _commit_batch(db, root, b, report)
        _respell_rows(db, report)

    _repair_volume_manifests(db, root, root_forms, report, dry_run)
    return report


def _respell_rows(db: Session, report: dict) -> None:
    """Point each row of "paths_respelled" at its file's own path, and commit; no file moves.

    A row whose stored path has changed since planning is left as it is,
    taken out of "paths_respelled" and reported as skipped ("row_changed").
    """
    done = []
    for r in report["paths_respelled"]:
        img = db.get(RecordImage, r["image_id"])
        if img is None or img.file_path != r["from"]:
            report["skipped"].append({"image_id": r["image_id"], "path": r["from"], "reason": "row_changed"})
            continue
        img.file_path = r["to"]
        done.append(r)
    report["paths_respelled"] = done
    if done:
        _commit(db, "the rows stored through another spelling of their captures/ directory")


def _complete_pending_journal(db: Session, root: Path, report: dict, dry_run: bool) -> None:
    """Complete the batch a pending journal records; with dry_run, list its entries instead.

    Raises VolumeLayoutError when the journal names another root.
    """
    pending = read_layout_journal()
    if pending is None:
        return
    report["pending_journal"] = True
    if pending.get("root") != str(root):
        raise VolumeLayoutError(
            f"A volume layout journal for {pending.get('root')} is pending, but the active projects root is {root}. "
            "Activate that storage again and restart, so the interrupted batch can be completed."
        )
    if dry_run:
        report["pending_journal_entries"] = [
            {"image_id": e["image_id"], "from": e["from"], "to": e["to"]} for e in pending.get("entries", [])
        ]
        return
    logger.warning(f"Volume layout: completing the interrupted batch of volume {pending.get(JOURNAL_VOLUME_ID)}")
    _commit_batch(db, root, pending, report)
    report["completed_journal"] = True


def _plan_into_report(db: Session, root: Path, out_of_place: List[Tuple[int, int]], report: dict) -> List[dict]:
    """Plan the out-of-place rows (_plan), put what is left alone into the report and the log, and return the batches."""
    batches, skipped, left, temps, orphan_thumbnails, respelled = _plan(db, root, out_of_place)
    report["paths_respelled"] = respelled
    report["temp_files_left"] = temps
    report["orphan_thumbnails_left"] = orphan_thumbnails
    for t in temps:
        logger.warning(f"Volume layout: temporary file of an interrupted write, left where it is: {t}")
    for t in orphan_thumbnails:
        logger.warning(f"Volume layout: generated thumbnail no row references, left where it is: {t}")
    report["skipped"].extend(skipped)
    report["left_unreferenced"] += [p for p in left if p not in report["left_unreferenced"]]
    return batches


def _report_planned(db: Session, root: Path, batches: List[dict], report: dict) -> None:
    """Report the planned batches as a dry run: the records each volume's manifest would get and each entry's move."""
    for b in batches:
        report["manifest_records_copied"] += len(_volume_records_to_copy(db, root, b[JOURNAL_VOLUME_ID])[1])
        for e in b["entries"]:
            if e.get("freed", False):
                report["freed_paths_moved"].append({**_summary(e), "kind": "capture"})
                continue
            (report["adopted"] if e["adopt"] else report["moved"]).append(
                {"image_id": e["image_id"], "from": e["from"], "to": e["to"]} if e["adopt"] else _summary(e))


def _remove_stale_parts(db: Session, root: Path, report: dict, dry_run: bool) -> None:
    """Remove each stemmed volume's leftover `metadata/manifest.jsonl.part`; count them.

    Nothing writes that name: append_manifest_lines appends to the manifest.
    A `.part` there is left on a unit by a crash of an earlier
    append_manifest_lines that wrote the manifest whole to that name and
    renamed it over the manifest, and the manifest it would have replaced is
    intact. With dry_run it is counted and kept.
    One query and one stat per stemmed volume.
    """
    from capture.manifestHandler import MANIFEST_PART_NAME

    for (stem,) in db.query(Volume.filename_stem).filter(Volume.filename_stem.isnot(None)).all():
        part = root / stem / "metadata" / MANIFEST_PART_NAME
        if not part.is_file():
            continue
        report["stale_parts_removed"] += 1
        if dry_run:
            continue
        try:
            part.unlink()
            logger.warning(f"Volume layout: removed {part}, left by an interrupted manifest copy")
        except OSError as e:
            logger.error(f"Volume layout: could not remove {part}: {e}")


def _log_report(report: dict) -> None:
    if report["moved"] or report["adopted"] or report["completed_journal"]:
        logger.warning(
            f"Volume layout: moved {len(report['moved'])} image(s) and pointed {len(report['adopted'])} row(s) at files "
            f"already in volume directories under {report['root']}"
        )
    for f in report["failed"]:
        logger.error(f"Volume layout: image {f['image_id']} not moved, left at {f['path']}: {f['error']}")
    if report["paths_respelled"]:
        logger.info(f"Volume layout: rewrote the stored path of {len(report['paths_respelled'])} image(s) already in "
                    "their volumes' captures/ under another spelling; nothing was moved for them")
    if report["freed_paths_moved"]:
        logger.info(f"Volume layout: pointed {len(report['freed_paths_moved'])} freed file(s) (stored offsite, "
                    "not on the card) at their names in their volumes' folders; nothing was moved for them")
    for s in report["skipped"]:
        logger.warning(f"Volume layout: image {s['image_id']} not moved ({s['reason']}): {s['path']}")
    for s in report["sidecars_pending"] + report["sidecars_not_moved"]:
        logger.warning(f"Volume layout: sidecar not yet beside its master, still at {s.get('from') or s.get('path')}")
    for p in report["left_unreferenced"]:
        logger.warning(f"Volume layout: file no record references, left where it is: {p}")


def migrate_volume_layout_at_startup(db: Session) -> None:
    """Run the migration at startup.

    An override root that cannot take writes is logged and the backend
    serves: the files under it cannot be reached either way. A journal that
    cannot be read or names another root, or a failure that leaves a journal,
    is re-raised, so the backend does not serve while some rows may name a
    file's old path when the file is at its new one. Any other failure is
    logged and the backend serves.
    """
    try:
        report = migrate_volume_layout(db)
    except StorageUnavailableError as e:
        logger.error(f"Volume layout: not run, the projects root is not usable: {e}")
        return
    except VolumeLayoutError:
        logger.exception("Volume layout: refusing to serve")
        raise
    except Exception:
        logger.exception("Volume layout: failed")
        if _journal_file().exists():
            raise
        return
    _log_report(report)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.core.volume_layout",
        description="Move the files of volumes with a file name stem into <stem>/{captures,previews,thumbnails}. "
                    "Run with the backend stopped.",
    )
    parser.add_argument("--dry-run", action="store_true", help="report what would be done; write nothing")
    args = parser.parse_args(argv)

    from app.core.db import SessionLocal, init_db

    # Run as `python -m`, nothing has imported app.main, which is what
    # registers the models for the backend; without them the first query
    # fails resolving relationship("Project") on Record.
    init_db()
    db = SessionLocal()
    try:
        report = migrate_volume_layout(db, dry_run=args.dry_run)
    except (StorageUnavailableError, VolumeLayoutError) as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 2
    finally:
        db.close()
    print(json.dumps(report, indent=2))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
