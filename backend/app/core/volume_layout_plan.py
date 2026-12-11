"""
The plan of the volume layout migration (app.core.volume_layout): which rows
are out of place, which files a row owns, whether a volume's `<stem>/` can
take its files (_volume_target, _foreign_entries), and the moves, adoptions
and names planned for each row (_plan). Nothing here moves a file or writes
a row; app.core.volume_layout carries out the plan.

Its tests are in backend/tests/unit (test_volume_layout_*.py and the others that import
app.core.volume_layout); run them with pytest from backend/.

Version: 0.5.0
"""

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from app.core import config
from app.core.paths import (
    CAPTURES_DIR, PREVIEW_SIDECAR_SUFFIX, PREVIEWS_DIR, QUICK_SCAN_DIR, RAW_SIDECAR_SUFFIX, THUMBNAILS_DIR, is_raw_suffix,
    FileIdentities, preview_sidecar_of, raw_buffer_of, raw_sidecar_of, resolve_within_storage,
)
from app.core.stored_names import JOURNAL_VOLUME_ID
from app.models.volume import Volume
from app.models.record import Record, RecordImage

logger = logging.getLogger("app.core.volume_layout")


# A project directory's own subdirectories; never a volume's directory.
PROJECT_SUBDIRS = frozenset({"images", "metadata", "packages"})


def _listdir(path: Path) -> List[Path]:
    try:
        return sorted(path.iterdir())
    except OSError:
        return []


# ---------------------------------------------------------------------------
# Which rows are out of place
# ---------------------------------------------------------------------------

def _root_forms() -> Tuple[Path, Set[str]]:
    """The active projects root, resolved, and the spellings stored paths may use for it."""
    from app.core.storage_override import writable_projects_dir

    raw = writable_projects_dir(config.settings)
    root = raw.resolve()
    return root, {str(raw), str(root)}


def _expected_dirs(db: Session, root_forms: Set[str]) -> Dict[int, Set[str]]:
    """Each stemmed volume's `<stem>/captures`, as the strings a stored path's directory may equal.

    One query; volumes without a stem are not in the result, so their rows
    are never out of place.
    """
    out: Dict[int, Set[str]] = {}
    for cid, stem in db.query(Volume.id, Volume.filename_stem).filter(
            Volume.filename_stem.isnot(None)).all():
        out[cid] = {os.path.join(r, stem, CAPTURES_DIR) for r in root_forms}
    return out


def _out_of_place(db: Session, root_forms: Set[str]) -> List[Tuple[int, int]]:
    """(image id, volume id) of every stemmed volume's image stored under the root but not in its `captures/`.

    One query over the image rows (id, file_path, volume_id) and a string
    comparison each; nothing on disk is touched.
    """
    expected = _expected_dirs(db, root_forms)
    if not expected:
        return []
    prefixes = tuple(r.rstrip(os.sep) + os.sep for r in root_forms)
    rows = (
        db.query(RecordImage.id, RecordImage.file_path, Record.volume_id)
        .join(Record, RecordImage.record_id == Record.id)
        .filter(Record.volume_id.isnot(None))
        .all()
    )
    out: List[Tuple[int, int]] = []
    for iid, fp, cid in rows:
        if cid not in expected or not fp or not fp.startswith(prefixes):
            continue
        if os.path.dirname(fp) in expected[cid]:
            continue
        out.append((iid, cid))
    return out


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------

class _Dir:
    """What a target directory holds, on disk and by planned moves: casefolded names and stems by owning record."""

    def __init__(self, path: Path, owners: Dict[Path, int], reserved: Optional[Dict[Path, int]] = None):
        self.names: Dict[str, Optional[int]] = {}
        self.stems: Dict[str, Set[Optional[int]]] = {}
        for p in _listdir(path):
            if p.is_file():
                self.add(p.name, owners.get(p.resolve()))
        # A freed file's name is taken though no file is there: its row
        # names it, and a restore will write it (_freed_paths).
        for p, record_id in (reserved or {}).items():
            if p.parent == path and not self.has(p.name):
                self.add(p.name, record_id)

    def add(self, name: str, record_id: Optional[int]) -> None:
        self.names[name.casefold()] = record_id
        self.stems.setdefault(Path(name).stem.casefold(), set()).add(record_id)

    def has(self, name: str) -> bool:
        return name.casefold() in self.names

    def master_taken(self, stem: str, suffix: str, record_id: int, previews: Optional["_Dir"]) -> bool:
        """Whether `<stem><suffix>` is taken here, or (`previews` given, for a RAW master) its sidecar's name there."""
        if self.has(f"{stem}{suffix}"):
            return True
        if previews is not None and previews.has(f"{stem}{PREVIEW_SIDECAR_SUFFIX}"):
            return True
        return bool(self.stems.get(stem.casefold(), set()) - {record_id})


def _clashing_files(target: Path, previews_dir: Optional[Path], stems: List[str],
                    owners: Dict[Path, int]) -> List[Path]:
    """The files on disk, no row's, that took the names a master was denied in `target` (resolved).

    `stems` are the stems passed over: the master's own, then each suffixed
    one (_suffixed_stems) that was taken, up to the one it is given. In
    `target`, a file whose stem casefolds to one of them (the name, or the
    same stem with another suffix, which would name the same sidecar); in
    `previews_dir` (for a RAW master), the `_preview.jpg` each derives.
    Files of other rows, whether on disk or planned, are not listed.
    """
    out: List[Path] = []
    folded = {s.casefold() for s in stems}
    for p in _listdir(target):
        if p.is_file() and Path(p.name).stem.casefold() in folded and p.resolve() not in owners:
            out.append(p.resolve())
    if previews_dir is not None:
        names = {f"{s}{PREVIEW_SIDECAR_SUFFIX}".casefold() for s in stems}
        for p in _listdir(previews_dir):
            if p.is_file() and p.name.casefold() in names and p.resolve() not in owners:
                out.append(p.resolve())
    return out


def _suffixed_stems(stem: str, image_id: int) -> Iterable[str]:
    """`<stem>_img<id>`, then `<stem>_img<id>_2`, `_3`, ...: the names a clashing master is given, in order."""
    base = f"{stem}_img{image_id}"
    yield base
    n = 2
    while True:
        yield f"{base}_{n}"
        n += 1


def _masters(db: Session) -> FileIdentities:
    """The files every row, in every volume, has as its master: what raw_buffer_of may never claim.

    Held by file identity (FileIdentities), so a `.raw` is matched to a row
    whatever spelling, case or directory symlink either path goes through.
    """
    return FileIdentities(fp for (fp,) in db.query(RecordImage.file_path).all() if fp)


def _owners(db: Session) -> Dict[Path, int]:
    """Every file a row references, by resolved path, with its record: masters, their sidecars, thumbnails."""
    owners: Dict[Path, int] = {}
    rows = db.query(RecordImage.record_id, RecordImage.file_path, RecordImage.thumbnail_path).all()
    masters = FileIdentities(fp for _record_id, fp, _tp in rows if fp)
    for record_id, fp, tp in rows:
        master = resolve_within_storage(fp)
        if master is not None:
            owners[master] = record_id
            if is_raw_suffix(master):
                owners[preview_sidecar_of(master)] = record_id
            else:
                # A multi-format capture's raw buffer, beside its JPEG (NEH-261),
                # unless another row has that `.raw` as its own master.
                buffer = raw_buffer_of(master, masters)
                if buffer is not None:
                    owners[buffer] = record_id
        thumb = resolve_within_storage(tp)
        if thumb is not None:
            owners[thumb] = record_id
    return owners


def _freed_paths(db: Session) -> Dict[Path, int]:
    """The paths of files freed from the card (app.core.offsite_free), resolved, with their record.

    A freed master's stored path, and the `_preview.jpg` a RAW master with a
    freed preview names. No file is at them, and each is reserved: a restore
    writes the file back there, so no move may give the name to another.
    """
    out: Dict[Path, int] = {}
    rows = (db.query(RecordImage.record_id, RecordImage.file_path,
                     RecordImage.master_freed_at, RecordImage.preview_freed_at)
            .filter((RecordImage.master_freed_at.isnot(None)) | (RecordImage.preview_freed_at.isnot(None)))
            .all())
    for record_id, fp, m_at, p_at in rows:
        master = resolve_within_storage(fp)
        if master is None:
            continue
        if m_at is not None:
            out[master] = record_id
        if p_at is not None and is_raw_suffix(master):
            out[preview_sidecar_of(master)] = record_id
    return out


def _capture_checksum(index, capture_id: Optional[str], image_id: int, src: Path) -> Optional[str]:
    """The capture-time sha256 the manifest holds for the image a row stored at `src`, or None.

    The capture manifest is the only checksum the system holds for an image
    (the image row has no checksum column), so a row with no capture id, or
    whose capture record does not list the file, has none. The lookup is
    app.core.integrity.FixityIndex.expected: a relocation record naming the
    image first, then the resolved path, then the file name.
    """
    return index.expected(capture_id, image_id, src)


def _adoptable(target: Path, src: Path, image_id: int, owners: Dict[Path, int],
               checksum: Optional[str]) -> Tuple[Optional[Path], List[Path]]:
    """The file in `target` a row whose old path is gone already has, and the candidates refused.

    A candidate is a file no row references under the row's own name or one
    of the names the migration gives a clashing master. It is adopted only
    when its bytes hash to `checksum`, the capture-time sha256 held for the
    row; with no checksum nothing is adopted, since a file of the same name
    may be another page. Returns (the adopted file or None, the candidates
    looked at and refused), the latter for reporting as unreferenced.
    """
    from app.core.integrity import _sha256

    names = [src.name]
    for i, stem in enumerate(_suffixed_stems(src.stem, image_id)):
        if i >= 20:
            break
        names.append(f"{stem}{src.suffix}")
    refused: List[Path] = []
    for name in names:
        cand = target / name
        if not cand.is_file() or cand.resolve() in owners:
            continue
        if checksum is not None:
            try:
                if _sha256(cand) == checksum:
                    return cand, refused
            except OSError as e:
                logger.warning(f"Volume layout: could not read {cand} to compare it with the capture checksum: {e}")
        refused.append(cand)
    return None, refused


# The target given to a volume whose `<stem>/` is a project's tree: nothing is moved.
PROJECT_TREE = object()


# The target given to a volume whose `<stem>/` holds what is not its own: nothing is moved.
OCCUPIED = object()

# The target given to a volume whose `<stem>/`, or one of its four
# directories, resolves outside the projects root (a symbolic link): nothing is moved.
OUTSIDE_ROOT = object()


def _volume_dirs_inside(root: Path, stem: str) -> bool:
    """Whether `<root>/<stem>/` and each of its four directories resolve inside `root` (resolved).

    A symbolic link at any of them pointing elsewhere would take the
    masters off the storage, where every reader refuses them.
    """
    from app.core.paths import VOLUME_SUBDIRS

    volume = root / stem
    for p in [volume] + [volume / d for d in VOLUME_SUBDIRS]:
        try:
            if not p.resolve().is_relative_to(root):
                return False
        except (OSError, RuntimeError):  # unreadable, or a symlink loop
            return False
    return True

# app.core.thumbnail.generate_thumbnail: `<uuid4().hex>_thumb.jpg`, in thumbnails/ only.
_GENERATED_THUMBNAIL = re.compile(r"^[0-9a-f]{32}_thumb\.jpg$")
# app.core.paths.reduced_preview_of: `img<image id>_1600.jpg`, in thumbnails/ only.
_REDUCED_PREVIEW = re.compile(r"^img[0-9]+_1600\.jpg$")

# `<shot stem>.part-<8 hex>.<ext>`, and its `_preview.jpg` or `.raw`: a colour card shot's temporary name;
# `<name stem>.old-<8 hex><suffix>`: an earlier shot's file while its replacement is saved.
_COLOUR_CARD_TEMP = re.compile(r"^.+\.(part|old)-[0-9a-f]{8}(\.[^./]+|_preview\.jpg)$")

# `.renumber_<uuid4().hex><suffix>`: the first-phase temporary name of a renumber that renamed files.
# Units in service may hold one left by such a renumber that was interrupted.
_RENUMBER_TEMP = re.compile(r"^\.renumber_[0-9a-f]{32}(\.[^./]+)?$")


def _atomic_write_temp(name: str) -> bool:
    """Whether `name` is the temporary name capture.utils.atomic_write gives some final file.

    atomic_write writes `<final stem>.part<final suffix>` beside the final
    file: `IMG.cr2` -> `IMG.part.cr2`, `IMG` -> `IMG.part`. True only when a
    final name exists that gives exactly `name`.
    """
    p = Path(name)
    if p.suffix == ".part":
        final = p.stem
        return bool(final) and Path(final).suffix == ""
    if p.stem.endswith(".part") and len(p.stem) > len(".part"):
        final_stem = p.stem[: -len(".part")]
        return Path(final_stem + p.suffix).stem == final_stem
    return False


def _move_temp(name: str) -> bool:
    """Whether `name` is the temporary name of this module's cross-filesystem _move: `.<final name>.part`."""
    return name.startswith(".") and name.endswith(".part") and len(name) > len("..part")


def _writer_temp(sub: str, name: str) -> bool:
    """Whether a file in `<stem>/<sub>/` is named exactly as a writer into that directory names its temporary file.

    captures/ and previews/: atomic_write (masters, the RAW preview, the EXIF
    rewrite), a file-renaming renumber's phase-1 name, and _move. thumbnails/: _move only
    (thumbnails are written directly under a uuid name, never through a
    temporary file).
    """
    from app.core.paths import CALIBRATION_DIR, CAPTURES_DIR, PREVIEWS_DIR, THUMBNAILS_DIR

    if sub in (CAPTURES_DIR, PREVIEWS_DIR):
        return _atomic_write_temp(name) or bool(_RENUMBER_TEMP.match(name)) or _move_temp(name)
    if sub == CALIBRATION_DIR:
        # A colour card shot is written under `<shot stem>.part-<8 hex>.<ext>` (app.core.colour_card_shot.take_shot).
        return bool(_COLOUR_CARD_TEMP.match(name)) or _atomic_write_temp(name)
    if sub == THUMBNAILS_DIR:
        return _move_temp(name)
    return False


def _foreign_entries(db: Session, volume_dir: Path, volume_id: int,
                     temps: Optional[List[str]] = None,
                     orphan_thumbnails: Optional[List[str]] = None) -> List[str]:
    """What `<stem>/` holds that is not the volume's, as paths relative to it; empty when nothing is.

    A file named as a writer names its temporary file (_writer_temp), the
    leftover of a write a power cut interrupted, is neither foreign nor
    owned: its resolved path is appended to `temps` and it is left where it
    is. A file in `thumbnails/` named as the thumbnail generator names its
    files (`<uuid4 hex>_thumb.jpg`), or as a reduced preview is named
    (`img<image id>_1600.jpg`), that no row owns is regenerable, so it is
    not foreign either: its resolved path is appended to `orphan_thumbnails`
    and it is left where it is.

    The volume's are, inside the four directories and `calibration/` only:
    - in `captures/`, a file named as one of its rows' masters is, or as the
      migration names a clashing one (`<stem>_img<image id>...`), so a
      restored row's moved file can still be adopted, and the `.raw` buffer
      of such a name when the master is not RAW (NEH-261);
    - in `previews/`, the `_preview.jpg` of such a name;
    - in `thumbnails/`, a row's thumbnail, or `<stem>_thumb.jpg` of such a name,
      and a row's reduced preview (`img<image id>_1600.jpg`);
    - in `calibration/`, a file one of its colour card shots names (the
      master, its preview, a JPEG master's `.raw` buffer);
    - in `metadata/`, `manifest.jsonl`, always (see owned()), the
      `manifest.jsonl.part` an earlier version's crashed copy left, the
      `offsite-freed-*.jsonl` / `offsite-restored-*.jsonl` run manifests, and
      the `.rebuild.lock` a killed rebuild left (app.core.rebuild_volume).
    Anything else is foreign: another entry at the top, a directory inside
    one of the four, or any other file. A directory is listed, not walked.
    Nothing when `<stem>/` does not exist.

    What the volume owns is decided by _VolumeNames; each file inside one
    of the directories is sorted by _sort_volume_file.
    """
    from app.core.paths import CALIBRATION_DIR, CAPTURES_DIR, METADATA_DIR, PREVIEWS_DIR, THUMBNAILS_DIR

    if not volume_dir.is_dir():
        return []
    names = _VolumeNames(db, volume_id)
    foreign: List[str] = []
    for entry in _listdir(volume_dir):
        if entry.name not in (CAPTURES_DIR, PREVIEWS_DIR, THUMBNAILS_DIR, METADATA_DIR,
                              CALIBRATION_DIR) or not entry.is_dir():
            foreign.append(entry.name)
            continue
        for f in _listdir(entry):
            kind = _sort_volume_file(names, entry.name, f)
            if kind == "foreign":
                foreign.append(f"{entry.name}/{f.name}")
            elif kind == "temp" and temps is not None:
                temps.append(str(f.resolve()))
            elif kind == "orphan_thumbnail" and orphan_thumbnails is not None:
                orphan_thumbnails.append(str(f.resolve()))
    return foreign


def _sort_volume_file(names: "_VolumeNames", sub: str, f: Path) -> Optional[str]:
    """What an entry of `<stem>/<sub>/` is to _foreign_entries: None (the volume's), "temp", "orphan_thumbnail" or "foreign".

    A directory is foreign. A file the volume does not own is a temp when
    a writer into `sub` names its temporary files so (_writer_temp), an
    orphan thumbnail when it is in `thumbnails/` and named as the thumbnail
    generator or a reduced preview names its files, and foreign otherwise.
    """
    from app.core.paths import THUMBNAILS_DIR

    if f.is_dir():
        return "foreign"
    if names.owns(sub, f):
        return None
    if f.is_file() and _writer_temp(sub, f.name):
        return "temp"
    if (f.is_file() and sub == THUMBNAILS_DIR
            and (_GENERATED_THUMBNAIL.match(f.name) or _REDUCED_PREVIEW.match(f.name))):
        return "orphan_thumbnail"
    return "foreign"


class _VolumeNames:
    """The names a volume owns in its `<stem>/` directories, from its rows and its colour card shots (_foreign_entries).

    Two queries when made; the rows' masters (_masters) are read once, and
    only when a `.raw` in `captures/` has to be told apart from another row's
    master.
    """

    def __init__(self, db: Session, volume_id: int):
        from app.models.colour_card import ColourCardSet, ColourCardShot

        self._db = db
        self._masters: Optional[FileIdentities] = None
        # The volume's colour card shots, by name: each master, its preview and a JPEG master's `.raw` buffer.
        self.card_names: Set[str] = set()
        for filename, preview in (db.query(ColourCardShot.filename, ColourCardShot.preview_filename)
                                  .join(ColourCardSet, ColourCardShot.set_id == ColourCardSet.id)
                                  .filter(ColourCardSet.volume_id == volume_id).all()):
            self.card_names.add(filename.casefold())
            if not is_raw_suffix(Path(filename)):
                self.card_names.add(Path(filename).with_suffix(RAW_SIDECAR_SUFFIX).name.casefold())
            if preview:
                self.card_names.add(preview.casefold())
        rows = (db.query(RecordImage.id, RecordImage.file_path, RecordImage.thumbnail_path, RecordImage.capture_id)
                .join(Record, RecordImage.record_id == Record.id)
                .filter(Record.volume_id == volume_id).all())
        self.stems: List[Tuple[str, str, str]] = []  # (exact stem, clash prefix, suffix), casefolded
        self.thumbs: Set[str] = set()
        for iid, fp, tp, _ in rows:
            self.thumbs.add(f"img{iid}_1600.jpg")
            if fp:
                p = Path(fp)
                self.stems.append((p.stem.casefold(), f"{p.stem}_img{iid}".casefold(), p.suffix.casefold()))
            if tp:
                self.thumbs.add(Path(tp).name.casefold())

    def stem_owned(self, stem: str) -> bool:
        """Whether `stem` is one of the rows' masters' stems, or starts with a clash name the migration gives one."""
        stem = stem.casefold()
        return any(stem == exact or stem.startswith(prefix) for exact, prefix, _ in self.stems)

    def another_rows_master(self, f: Path) -> bool:
        if self._masters is None:
            self._masters = _masters(self._db)
        return self._masters.holds(f)

    def owns(self, sub: str, f: Path) -> bool:
        """Whether the file `f` in `<stem>/<sub>/` is the volume's (_foreign_entries lists what is)."""
        from app.core.paths import CALIBRATION_DIR, CAPTURES_DIR, METADATA_DIR, PREVIEWS_DIR, THUMBNAILS_DIR

        name = f.name.casefold()
        if sub == CAPTURES_DIR:
            return self._owns_capture(f, name)
        if sub == PREVIEWS_DIR:
            return name.endswith(PREVIEW_SIDECAR_SUFFIX) and self.stem_owned(f.name[: -len(PREVIEW_SIDECAR_SUFFIX)])
        if sub == THUMBNAILS_DIR:
            return name in self.thumbs or (name.endswith("_thumb.jpg") and self.stem_owned(f.name[: -len("_thumb.jpg")]))
        if sub == CALIBRATION_DIR:
            return name in self.card_names
        return sub == METADATA_DIR and _metadata_file_owned(f.name)

    def _owns_capture(self, f: Path, name: str) -> bool:
        # A JPEG master's `.raw` buffer is its sidecar, under the master's
        # stem (NEH-261), unless a row has it as its own master
        # (raw_buffer_of): then only that row's own entry owns it.
        stem, suffix = Path(name).stem, Path(name).suffix
        if any((stem == exact or stem.startswith(prefix)) and suffix == own_suffix
               for exact, prefix, own_suffix in self.stems):
            return True
        return (suffix == RAW_SIDECAR_SUFFIX and not self.another_rows_master(f)
                and any((stem == exact or stem.startswith(prefix)) and not is_raw_suffix(Path(f"x{own_suffix}"))
                        for exact, prefix, own_suffix in self.stems))


def _metadata_file_owned(name: str) -> bool:
    """Whether a file of this name in a volume's `metadata/` is the volume's (_VolumeNames.owns)."""
    from app.core.offsite_free import RUN_MANIFEST_PATTERN
    from app.core.rebuild_volume import LOCK_NAME as REBUILD_LOCK_NAME
    from capture.manifestHandler import MANIFEST_PART_NAME

    if name == MANIFEST_PART_NAME:
        return True  # left by an earlier version's copy; removed at the start of a run
    if RUN_MANIFEST_PATTERN.match(name):
        return True  # a free's or a restore's record (app.core.offsite_free)
    if name == REBUILD_LOCK_NAME:
        return True  # a rebuild's lock file; a killed run leaves it, and the next run removes it
    # Never foreign: append-only, the manifest keeps records of deleted
    # captures, of records moved out and of copies naming other volumes'
    # directories; and a stray one does no harm, since the index, the
    # fixity gate and the bag select records by the volume's capture ids.
    return name == "manifest.jsonl"


def _project_dir_names(db: Session) -> Set[str]:
    from app.core.paths import project_dir_name
    from app.models.project import Project

    return {project_dir_name(name) for (name,) in db.query(Project.name).all()}


def _is_project_tree(volume_dir: Path, project_dirs: Set[str]) -> bool:
    """Whether `<stem>/` is a live project tree, so no volume's files may be moved into it.

    Live: a project in the database has that directory name (a collision
    written before the model refused it, app.models.volume), or the
    directory holds what only a project's tree holds: `images/`,
    `packages/` or `metadata/project_manifest.jsonl`, as a project no longer
    in the database can leave it.
    """
    if volume_dir.name in project_dirs:
        return True
    return ((volume_dir / "images").exists() or (volume_dir / "packages").exists()
            or (volume_dir / "metadata" / "project_manifest.jsonl").exists())


@dataclass
class _PlanState:
    """What _plan reads once before the rows, and gathers from them as it goes."""
    root: Path
    owners: Dict[Path, int]
    all_masters: FileIdentities
    project_dirs: Set[str]
    reserved: Dict[Path, int] = field(default_factory=dict)
    occupied: Dict[int, List[str]] = field(default_factory=dict)
    temps: List[str] = field(default_factory=list)
    orphan_thumbnails: List[str] = field(default_factory=list)
    fixity: Optional[object] = None  # a FixityIndex, built on the first row whose file is missing
    refused: Set[Path] = field(default_factory=set)
    clashing: Set[Path] = field(default_factory=set)
    targets: Dict[int, object] = field(default_factory=dict)
    dirs: Dict[Path, _Dir] = field(default_factory=dict)
    stem_for: Dict[Tuple[Path, int, str], str] = field(default_factory=dict)
    carried: Set[Path] = field(default_factory=set)
    batches: Dict[int, List[dict]] = field(default_factory=dict)
    skipped: List[dict] = field(default_factory=list)
    sources: Set[Path] = field(default_factory=set)
    respelled: List[dict] = field(default_factory=list)

    def dir_state(self, path: Path) -> _Dir:
        if path not in self.dirs:
            self.dirs[path] = _Dir(path, self.owners, self.reserved)
        return self.dirs[path]


def _plan(db: Session, root: Path, out_of_place: List[Tuple[int, int]]) -> Tuple[List[dict], List[dict], List[str], List[str], List[str], List[dict]]:
    """Plan the work for the out-of-place rows under `root` (resolved). Reads only.

    Returns (batches, skipped, left_unreferenced, temp_files_left, orphan_thumbnails_left, respelled). Each batch is
    {JOURNAL_VOLUME_ID, "entries"}; each entry names one image's master move to
    `<stem>/captures/` (or, with "adopt", the file its row is pointed at) and
    the moves to `<stem>/previews/` and `<stem>/thumbnails/` that go with it.
    Each of `respelled` is {"image_id", "from", "to"}: a row whose file is
    already in its `captures/` and whose stored path names that directory
    through another spelling, to be pointed at the file's own path
    (_respell_rows); no file moves for it.

    The rows are planned one by one (_plan_row), by volume and then by
    image id, against what _PlanState holds: what the rows own, the names
    taken in each target directory so far, and what has been found.
    """
    p = _PlanState(root=root, owners=_owners(db), all_masters=_masters(db), project_dirs=_project_dir_names(db))
    p.reserved = _freed_paths(db)
    for iid, cid in sorted(out_of_place, key=lambda r: (r[1], r[0])):
        _plan_row(db, p, iid, cid)
    left = _left_unreferenced(db, p)
    return ([{JOURNAL_VOLUME_ID: cid, "entries": e} for cid, e in p.batches.items()], p.skipped, left, p.temps,
            p.orphan_thumbnails, p.respelled)


def _plan_row(db: Session, p: _PlanState, iid: int, cid: int) -> None:
    """Plan one out-of-place row: skip it with a reason, point it at a file already moved, or plan its moves."""
    img = db.get(RecordImage, iid)
    src = resolve_within_storage(img.file_path)
    if src is None:
        p.skipped.append({"image_id": iid, "path": img.file_path, "reason": "outside_storage"})
        return
    if not src.is_relative_to(p.root):
        p.skipped.append({"image_id": iid, "path": str(src), "reason": "outside_projects_root"})
        return
    if cid not in p.targets:
        p.targets[cid] = _volume_target(db, p, cid)
    target = p.targets[cid]
    skip = _skip_for_target(target, iid, src, p.occupied.get(cid))
    if skip is not None:
        p.skipped.append(skip)
        return
    if src.parent == target:
        # Stored through another spelling of its `captures/`: the file is in
        # place, and only the stored path is rewritten, to the file's own.
        if img.file_path != str(src):
            p.respelled.append({"image_id": iid, "from": img.file_path, "to": str(src)})
        return
    # Stored offsite and freed from the card: not missing (NEH-248), and
    # nothing to move. Planned as a move, by the same naming and
    # collision rules, so the name it gets is reserved; _execute points
    # the row at it and moves no master, and a restore writes it there.
    freed = img.master_freed_at is not None and not src.is_file()
    entry = _new_entry(img, iid, cid, src, freed)
    thumb = resolve_within_storage(img.thumbnail_path) if img.thumbnail_path else None
    if not src.is_file() and not freed:
        _plan_adoption(p, img, entry, src, target, thumb)
        return
    _plan_moves(p, img, entry, src, target, thumb, freed)
    p.batches.setdefault(cid, []).append(entry)


def _volume_target(db: Session, p: _PlanState, cid: int):
    """A volume's `<stem>/captures/` (resolved), or why its files cannot go there.

    None for a volume with no stem or one the model's pattern would refuse;
    OUTSIDE_ROOT, PROJECT_TREE or OCCUPIED for a `<stem>/` that resolves
    outside the root, is a project's tree, or holds what is not the
    volume's (whose entries go into `p.occupied`). Logged as each is found.
    """
    from capture.project_manager import image_output_dir

    volume = db.get(Volume, cid)
    stem = volume.filename_stem if volume is not None else None
    try:
        target = image_output_dir("", stem=stem).resolve() if stem else None
    except ValueError:
        target = None  # a stem the model's pattern would refuse
    if target is None:
        return None
    if not _volume_dirs_inside(p.root, stem):
        logger.warning(f"Volume layout: {p.root / stem} or one of its directories resolves outside the "
                       f"projects root {p.root}; volume {cid}'s files are not moved there")
        return OUTSIDE_ROOT
    if _is_project_tree(target.parent, p.project_dirs):
        return PROJECT_TREE
    foreign = _foreign_entries(db, target.parent, cid, p.temps, p.orphan_thumbnails)
    if foreign:
        p.occupied[cid] = foreign
        logger.warning(f"Volume layout: {target.parent} already holds what is not volume {cid}'s, "
                       f"so its files are not moved there: {foreign}")
        return OCCUPIED
    return target


def _skip_for_target(target, iid: int, src: Path, foreign: Optional[List[str]]) -> Optional[dict]:
    """The skipped entry of a row whose volume's target cannot take files (_volume_target), or None."""
    if target is None:
        return {"image_id": iid, "path": str(src), "reason": "no_stem"}
    if target is OCCUPIED:
        return {"image_id": iid, "path": str(src), "reason": "stem_dir_occupied", "foreign": foreign}
    if target is OUTSIDE_ROOT:
        return {"image_id": iid, "path": str(src), "reason": "stem_dir_outside_projects_root"}
    if target is PROJECT_TREE:
        return {"image_id": iid, "path": str(src), "reason": "stem_dir_is_project_tree"}
    return None


def _new_entry(img, iid: int, cid: int, src: Path, freed: bool) -> dict:
    """A journal entry for one row, with no move planned yet."""
    return {
        "image_id": iid,
        "record_id": img.record_id,
        JOURNAL_VOLUME_ID: cid,
        "capture_id": img.capture_id,
        "file_path": img.file_path,
        "filename": img.filename,
        "adopt": False,
        "from": str(src),
        "to": None,
        "sidecar_from": None,
        "sidecar_to": None,
        "raw_from": None,
        "raw_to": None,
        "thumb_from": None,
        "thumb_to": None,
        "thumb_clear": None,
        "freed": freed,
        "preview_freed": False,
    }


def _plan_adoption(p: _PlanState, img, entry: dict, src: Path, target: Path, thumb: Optional[Path]) -> None:
    """Point a row whose file is gone at the file already in its `captures/`, when its capture checksum matches.

    A row with no match is skipped as "missing"; the candidates refused are
    kept in `p.refused` for the report. The row's thumbnail is pointed at
    the one in `thumbnails/` that no row owns, or cleared.
    """
    if p.fixity is None:
        from app.core.integrity import build_fixity_index
        p.fixity = build_fixity_index(p.root)
    iid = entry["image_id"]
    checksum = _capture_checksum(p.fixity, img.capture_id, iid, src)
    found, not_taken = _adoptable(target, src, iid, p.owners, checksum)
    p.refused.update(f.resolve() for f in not_taken)
    if found is None:
        p.skipped.append({"image_id": iid, "path": str(src), "reason": "missing"})
        return
    p.refused.discard(found.resolve())
    entry["adopt"], entry["to"] = True, str(found)
    p.owners[found.resolve()] = img.record_id
    if img.thumbnail_path and (thumb is None or not thumb.is_file()):
        cand = target.parent / THUMBNAILS_DIR / Path(img.thumbnail_path).name
        if cand.is_file() and cand.resolve() not in p.owners:
            entry["thumb_from"], entry["thumb_to"] = str(thumb or img.thumbnail_path), str(cand)
            p.owners[cand.resolve()] = img.record_id
        else:
            entry["thumb_clear"] = "missing"
    p.batches.setdefault(entry[JOURNAL_VOLUME_ID], []).append(entry)


def _plan_moves(p: _PlanState, img, entry: dict, src: Path, target: Path, thumb: Optional[Path], freed: bool) -> None:
    """Plan a master's move into `target` under a free name, and the moves of its sidecar or buffer and thumbnail."""
    previews_dir = target.parent / PREVIEWS_DIR
    state = p.dir_state(target)
    raw = is_raw_suffix(src)
    previews = p.dir_state(previews_dir) if raw else None
    stem = _master_stem(p, img, entry["image_id"], src, target, state, previews, previews_dir if raw else None)
    dst = target / f"{stem}{src.suffix}"
    state.add(dst.name, img.record_id)
    entry["to"] = str(dst)
    if not freed:
        p.sources.add(src)
    if raw:
        _plan_preview(p, img, entry, src, dst, previews)
    else:
        _plan_raw_buffer(p, img, entry, src, dst, state)
    if img.thumbnail_path:
        _plan_thumbnail(p, img, entry, thumb, target.parent / THUMBNAILS_DIR)


def _master_stem(p: _PlanState, img, iid: int, src: Path, target: Path, state: _Dir, previews: Optional[_Dir],
                 previews_dir: Optional[Path]) -> str:
    """The stem a master gets in `target`: its own, or the first suffixed one (_suffixed_stems) that is free.

    The stem chosen for a record's stem in a target is kept, so a RAW+JPEG
    pair of one stem gets one. The files no row owns that took the names
    passed over are logged once and kept in `p.clashing`.
    """
    key = (target, img.record_id, src.stem.casefold())
    if key in p.stem_for:
        return p.stem_for[key]
    stem = src.stem
    if state.master_taken(stem, src.suffix, img.record_id, previews):
        passed_over = [src.stem]
        for candidate in _suffixed_stems(src.stem, iid):
            if not state.master_taken(candidate, src.suffix, img.record_id, previews):
                stem = candidate
                break
            passed_over.append(candidate)
        _note_clashing(p, target, previews_dir, passed_over, iid, src, stem)
    p.stem_for[key] = stem
    return stem


def _note_clashing(p: _PlanState, target: Path, previews_dir: Optional[Path], passed_over: List[str], iid: int,
                   src: Path, stem: str) -> None:
    for f in _clashing_files(target, previews_dir, passed_over, p.owners):
        if f not in p.clashing:
            p.clashing.add(f)
            logger.warning(f"Volume layout: {f} is no row's and takes the name of image {iid}'s master "
                           f"{src.name}, which is moved as {stem}{src.suffix}; the file is left where "
                           "it is, and the volume will be skipped as stem_dir_occupied until it is removed")


def _plan_preview(p: _PlanState, img, entry: dict, src: Path, dst: Path, previews: _Dir) -> None:
    """A RAW master's `_preview.jpg` follows it into `previews/`; a freed preview's name is reserved there."""
    sidecar = preview_sidecar_of(src)
    if sidecar.is_file() and sidecar not in p.carried and resolve_within_storage(str(sidecar)) is not None:
        p.carried.add(sidecar)
        sidecar_dst = preview_sidecar_of(dst)  # in previews_dir
        entry["sidecar_from"], entry["sidecar_to"] = str(sidecar), str(sidecar_dst)
        previews.add(sidecar_dst.name, img.record_id)
    elif img.preview_freed_at is not None and not sidecar.is_file():
        # A freed preview follows its master's name; reserved like the master.
        entry["preview_freed"] = True
        previews.add(preview_sidecar_of(dst).name, img.record_id)


def _plan_raw_buffer(p: _PlanState, img, entry: dict, src: Path, dst: Path, state: _Dir) -> None:
    """A JPEG master's `.raw` buffer follows it into `captures/` under its final stem.

    A multi-format capture's raw buffer moves beside its JPEG under the
    master's final stem (raw_sidecar_of, NEH-261), when raw_buffer_of grants
    it: a `.raw` that any row, in any volume, has as its own master stays
    with that row. A `<stem>.raw` in the target that is no row's already
    made master_taken rename the master, so the buffer is never moved onto
    it.
    """
    buffer = raw_buffer_of(src, p.all_masters)
    if (buffer is not None and buffer.is_file() and buffer not in p.carried
            and resolve_within_storage(str(buffer)) is not None):
        p.carried.add(buffer)
        buffer_dst = raw_sidecar_of(dst)
        entry["raw_from"], entry["raw_to"] = str(buffer), str(buffer_dst)
        state.add(buffer_dst.name, img.record_id)


def _plan_thumbnail(p: _PlanState, img, entry: dict, thumb: Optional[Path], thumb_dir: Path) -> None:
    """A row's thumbnail moves into `thumbnails/`; one that is gone, or whose name is taken there, is cleared."""
    if thumb is None or not thumb.is_file():
        entry["thumb_clear"] = "missing"
        return
    if not (thumb.is_relative_to(p.root) and thumb.parent != thumb_dir):
        return
    tstate = p.dir_state(thumb_dir)
    p.sources.add(thumb)
    if tstate.has(thumb.name):
        # Left where it is with its row cleared, so no row names it any more.
        entry["thumb_clear"] = "name_taken"
        p.owners.pop(thumb, None)
    else:
        tstate.add(thumb.name, img.record_id)
        entry["thumb_from"], entry["thumb_to"] = str(thumb), str(thumb_dir / thumb.name)


def _left_unreferenced(db: Session, p: _PlanState) -> List[str]:
    """The files no row references that the plan leaves where they are, for the report."""
    left = _unreferenced_in_volume_dirs(db, p.root, p.owners, p.sources)
    # A refused candidate sits in a volume's `captures/`, which the scan above
    # does not walk, so it is added here unless a row has since claimed it.
    left += [str(f) for f in sorted(p.refused) if f not in p.owners and str(f) not in left]
    # So is a file that forced a rename on a clash: no row's, in a volume's
    # `captures/` or `previews/`, and foreign to the next run.
    left += [str(f) for f in sorted(p.clashing) if f not in p.owners and str(f) not in left]
    return left


def _volume_top(path: Path, root: Path) -> Optional[Path]:
    """`<root>/<project>/<top>` for a path under a name-based volume directory, or None."""
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return None
    if len(parts) < 3 or parts[1] in PROJECT_SUBDIRS:
        return None
    return root / parts[0] / parts[1]


def _unreferenced_in_volume_dirs(db: Session, root: Path, owners: Dict[Path, int], sources: Set[Path]) -> List[str]:
    """Files no row references, in the name-based volume directories and in those files move out of.

    A name-based directory is any directory directly under a project's that
    is not one of the project's own (images, metadata, packages). A
    directory directly under the root named by a volume's stem is a stem
    layout, not a project's, and is not walked; nor is the quick scan
    folder (app.core.paths.QUICK_SCAN_DIR), which holds no volume. The
    directories files move out of are scanned whatever their name
    (_directories_to_scan).
    """
    left: List[str] = []
    for top in sorted(_directories_to_scan(db, root, sources)):
        try:
            found = sorted(top.rglob("*"))
        except OSError as e:
            logger.warning(f"Volume layout: could not list {top}: {e}")
            continue
        for p in found:
            if p.is_file() and p.resolve() not in owners:
                left.append(str(p.resolve()))
    return left


def _directories_to_scan(db: Session, root: Path, sources: Set[Path]) -> Set[Path]:
    """The name-based volume directories under the root, and the ones files move out of (_unreferenced_in_volume_dirs).

    The quick scan folder (app.core.paths.QUICK_SCAN_DIR) is not a project
    and is passed over.
    """
    stems = {stem for (stem,) in db.query(Volume.filename_stem).filter(Volume.filename_stem.isnot(None)).all()}
    tops: Set[Path] = set()
    # A directory that cannot be listed (a drive's lost+found, say) is passed over.
    for project_dir in _listdir(root):
        if not project_dir.is_dir() or project_dir.name in stems or project_dir.name == QUICK_SCAN_DIR:
            continue
        for top in _listdir(project_dir):
            if top.is_dir() and top.name not in PROJECT_SUBDIRS:
                tops.add(top)
    for p in sources:
        top = _volume_top(p, root)
        if top is not None:
            tops.add(top)
    return tops
