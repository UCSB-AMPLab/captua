"""
Path containment helpers for safely handling file paths stored in the database.

File paths persisted on records (file_path, thumbnail_path) must only ever
point inside the application's storage roots. A database row that points
elsewhere (e.g. /etc/passwd, ~/.ssh/id_rsa, the project .env) must never be
served, unlinked, or otherwise acted upon.

Version: 0.5.0
"""

import os
from pathlib import Path
from typing import Optional

# Import the module (not the settings object) so that test fixtures which reload app.core.config are still picked up here
from app.core import config

# Masters a browser cannot display. A RAW capture from the gphoto2 backend has
# a JPEG copy of its embedded preview, named and placed by preview_sidecar_of
# (capture/backends/gphoto2_formats.py, _write_raw_preview). Capture writes
# only .cr2 among these today; the rest are recognised so that a RAW master
# of another make is never treated as displayable.
#
# The same list as Fisqua's RAW_EXTENSIONS (fisqua app/lib/capture/manifest.ts),
# copied exactly: Fisqua decides from a capture's filename whether its page
# needs a preview, and a capture Fisqua counts as RAW must be counted so here
# too, or a volume the unit sends without a preview is refused by Fisqua
# (preview-missing) rather than here. Keep the two lists the same.
RAW_SUFFIXES = frozenset(f".{ext}" for ext in (
    "3fr", "arw", "cr2", "cr3", "crw", "dcr", "dng", "erf", "iiq", "kdc", "mef", "mos", "mrw",
    "nef", "nrw", "orf", "pef", "raf", "raw", "rw2", "rwl", "sr2", "srf", "srw", "x3f",
))

# The media type of a RAW master, in a capture record and in the answer that
# serves the file. Capture writes .cr2 (gphoto2) and .dng (CHDK) among the
# RAW formats, so those carry their conventional types; the other RAW
# suffixes have no registered type and are application/octet-stream.
RAW_MEDIA_TYPES = {".cr2": "image/x-canon-cr2", ".dng": "image/x-adobe-dng"}


def raw_media_type(path: Path) -> Optional[str]:
    """The media type of a RAW master by its suffix, in either case (RAW_MEDIA_TYPES); None when `path` is not RAW."""
    suffix = Path(path).suffix.lower()
    if suffix not in RAW_SUFFIXES:
        return None
    return RAW_MEDIA_TYPES.get(suffix, "application/octet-stream")


# What the RAW backend appends to a master's stem to name its preview sidecar.
PREVIEW_SIDECAR_SUFFIX = "_preview.jpg"

# The suffix of the raw sensor buffer Picamera2Backend writes beside a JPEG
# master when a raw stream is requested (NEH-261).
RAW_SIDECAR_SUFFIX = ".raw"

# A volume with a file name stem keeps its files in `<projects root>/<stem>/`,
# in these four directories, and its colour card shots in CALIBRATION_DIR (capture.project_manager.volume_root). A volume
# without one keeps the name-based layout, `<project>/<name>/images/main/`,
# with each sidecar beside its master and thumbnails in `images/thumbnails/`.
CAPTURES_DIR = "captures"      # masters: CR2, or JPEG/TIFF
PREVIEWS_DIR = "previews"      # the `_preview.jpg` extracted from a RAW master
THUMBNAILS_DIR = "thumbnails"
METADATA_DIR = "metadata"      # the volume's manifest.jsonl
VOLUME_SUBDIRS = (CAPTURES_DIR, PREVIEWS_DIR, THUMBNAILS_DIR, METADATA_DIR)
# A volume's colour card shots (app.core.colour_card): `<stem>-cal_<nn>_c<n>.<ext>`
# and, for a RAW master, its `_preview.jpg` beside it, never in previews/.
# Created by the first shot, not with the four above; nothing else is kept in it.
CALIBRATION_DIR = "calibration"

# Directly under the projects root: the hard links the offsite upload copies
# from (app.core.image_upload). Each is another name for an image already
# under a volume, so the integrity check does not count it as a file.
OFFSITE_STAGING_DIR = ".captua-offsite-staging"

# Directly under the projects root, flat: the files a repair of an unfinished
# adoption fetches or derives before it renames them into their volumes
# (app.core.adopt_repair). Removed whole by every repair and at every start.
# A volume's stem cannot begin with a dot (FILENAME_STEM_PATTERN) and a
# project's directory has its leading dots stripped (project_dir_name), so
# no volume or project is ever given this name.
ADOPTION_REPAIR_STAGING_DIR = ".captua-adoption-repair"

# Directly under the projects root, flat: the files fetched from the offsite
# copy to show a freed image at full size for a day (app.core.full_size_fetch).
# Never a volume's folder, so fetching one changes nothing about the volume's
# freed state. Named with a leading dot for the reason given above.
FULL_SIZE_TEMP_DIR = ".captua-full-size"

# Directly under the projects root: one folder per quick scan session,
# `<session id>/` holding `<nnnn>.jpg` and `thumbnails/<nnnn>.jpg`
# (app.core.quick_scan). No database row of a volume, record or image names
# these files, so the offsite upload, freeing and the volume figures never
# read them, and the integrity check skips the folder. Named with a leading
# dot for the reason given above.
QUICK_SCAN_DIR = ".captua-quick-scan"

# The reduced preview of an image (app.core.reduced_preview): a JPEG whose
# longer side is REDUCED_PREVIEW_PX, kept in the volume's `thumbnails/` with
# the other derivatives that a free leaves on the card, and named after the
# image's row, `img<image id>_1600.jpg`, so a renumber or a rename of the
# master does not separate the two. Image ids are never reused.
REDUCED_PREVIEW_PX = 1600
REDUCED_PREVIEW_SUFFIX = f"_{REDUCED_PREVIEW_PX}.jpg"


def project_dir_name(project_name: str) -> str:
    """The name of a project's directory under the projects root.

    ASCII-folded, every character outside [a-zA-Z0-9._-] replaced by `_`,
    leading dots stripped, lowercased. capture.project_manager's
    secure_project_filename is this function. A volume's stem names a
    directory in the same place, so the two are compared with
    app.models.volume's StemDirectoryCollisionError check.
    """
    import re
    import unicodedata

    name = unicodedata.normalize('NFKD', project_name).encode('ascii', 'ignore').decode('ascii')
    name = re.sub(r'[^a-zA-Z0-9._-]', '_', name)
    return name.lstrip('.').lower()


def is_raw_suffix(path: Path) -> bool:
    """True if `path` has a RAW master's suffix, in either case (`.CR2`, `.cr2`)."""
    return path.suffix.lower() in RAW_SUFFIXES


def preview_sidecar_of(master: Path) -> Path:
    """The `<stem>_preview.jpg` sidecar a master names.

    A master in a `captures/` directory is in a volume's stem layout, and its
    sidecar is in the volume's `previews/`, a sibling of `captures/`:
    `<volume>/captures/folio.CR2` names `<volume>/previews/folio_preview.jpg`.
    Any other master (the name-based layout, a project-level capture, a test
    capture in a temporary directory) names the sidecar in its own directory.
    No master of the name-based layout sits directly in a directory named
    `captures`: those masters are always in `images/main/`.

    Pure path arithmetic: nothing is resolved or checked on disk, and the
    master's suffix is not consulted, so `folio.CR2` and `folio.jpg` name the
    same `folio_preview.jpg`. Callers decide whether the sidecar applies to the
    master they hold and confine the result to storage themselves.
    """
    name = master.stem + PREVIEW_SIDECAR_SUFFIX
    if master.parent.name == CAPTURES_DIR:
        return master.parent.parent / PREVIEWS_DIR / name
    return master.with_name(name)


def reduced_preview_of(master: Path, image_id: int) -> Optional[Path]:
    """Where the reduced preview of image `image_id`, whose master is `master`, is kept; None when it has none.

    Only an image in a volume's stem layout (a master in `captures/`) has
    one, in the volume's `thumbnails/`; only such a volume can be freed. Pure
    path arithmetic, as preview_sidecar_of is: callers confine the result to
    storage and check it on disk.
    """
    if master.parent.name != CAPTURES_DIR:
        return None
    return master.parent.parent / THUMBNAILS_DIR / f"img{int(image_id)}{REDUCED_PREVIEW_SUFFIX}"


def raw_sidecar_of(master: Path) -> Path:
    """The `<stem>.raw` sidecar a JPEG master names (NEH-261).

    A multi-format capture (Picamera2Backend with raw) writes the JPEG master
    and its raw sensor buffer in the same directory, under the same stem. The
    JPEG is the record's image; the raw file has no row of its own and is
    found from the master by this name. Pure path arithmetic, as
    preview_sidecar_of is: nothing is checked on disk, and a master that is
    itself a `.raw` file names itself.
    """
    return master.with_suffix(RAW_SIDECAR_SUFFIX)


def _identity(path) -> "tuple | None":
    """A file's (device, inode), following symlinks, or None when it cannot be stat'ed."""
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return (st.st_dev, st.st_ino)


def same_file(a, b) -> bool:
    """os.path.samefile, with any OSError (a missing file, a broken link) read as not the same."""
    try:
        return os.path.samefile(a, b)
    except (OSError, ValueError):
        return False


class FileIdentities:
    """The identities of many files, for asking whether a path is one of them as same_file would answer.

    Built once from a full row set (the layout migration, the integrity
    scan), so that each question costs one stat rather than one per row. The
    identity is the (st_dev, st_ino) pair os.path.samefile compares; a path
    that cannot be stat'ed has none and is held by nothing.
    """

    def __init__(self, paths):
        self._ids = {i for i in (_identity(p) for p in paths) if i is not None}

    def holds(self, path) -> bool:
        i = _identity(path)
        return i is not None and i in self._ids


def raw_buffer_of(master: Path, row_masters) -> "Path | None":
    """The `.raw` sidecar `master` may claim, or None (NEH-261).

    A `<stem>.raw` beside `master` is a multi-format capture's raw buffer,
    and so a sidecar of `master`, only when all of these hold:

    - `master` is not itself a RAW master. `.raw` is also a RAW master's
      suffix, so `f.CR2` claims no `f.raw`.
    - The `.raw` exists. One that does not is nothing to carry or delete.
    - No row has it as its own master, whatever record or volume the row
      is in. This is decided by file identity, as os.path.samefile decides
      it, never by comparing path strings: a case-insensitive volume (an
      exFAT drive, APFS by default) makes `F.RAW` and `f.raw` one file, a
      case-sensitive one (ext4) keeps them two, and a directory symlink in
      either path changes the string but not the file.

    `row_masters` is the stored master paths of the rows that could own the
    `.raw` (FileIdentities, or any iterable of paths). A caller that cannot
    pass every row passes at least the record's siblings and every row whose
    stored file name is the `.raw`'s name, or the name its symlink points
    at, compared case-insensitively (app.core.storage_ops.rows_master_paths_named).
    That set is complete for every master path the app writes: masters are
    files the app created under its own names, so a row that owns this file
    stores it under one of those names. A row whose stored master is a
    file-level symlink to the `.raw` under some other name is not found;
    the app never writes such a path, and no provision is made for one.

    Returns the `.raw` path beside `master`, not resolved: a caller that
    moves or unlinks it acts on that entry, never on what a symlink there
    points at.
    """
    if is_raw_suffix(master):
        return None
    buffer = raw_sidecar_of(master)
    if _identity(buffer) is None:
        return None
    if isinstance(row_masters, FileIdentities):
        if row_masters.holds(buffer):
            return None
    elif any(same_file(buffer, m) for m in row_masters):
        return None
    return buffer


def storage_roots() -> list[Path]:
    """Return the resolved directories that may contain record files."""
    roots = [config.settings.projects_dir, config.settings.data_dir]
    return [root.resolve() for root in roots]


def resolve_within_storage(raw_path: Optional[str], roots: Optional[list[Path]] = None) -> Optional[Path]:
    """
    Resolve a stored file path and return it only if it is contained in one
    of the allowed storage roots.

    Returns None when the path is empty, cannot be resolved, or escapes the
    storage roots (via absolute path, ../ traversal, or symlink).

    `roots` is storage_roots() as a caller read it once for many paths, so
    that the storage override file is not read again for each one; None
    reads them here.
    """
    if not raw_path:
        return None
    try:
        # strict=False: the file may legitimately not exist yet (e.g. a
        # thumbnail that will be generated on demand); existence is checked
        # by callers. resolve() still normalizes ../ and follows symlinks.
        resolved = Path(raw_path).resolve(strict=False)
    except (OSError, ValueError):
        return None

    for root in (storage_roots() if roots is None else roots):
        if resolved.is_relative_to(root):
            return resolved
    return None
