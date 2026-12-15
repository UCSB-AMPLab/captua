"""The configuration, keys, listing and single-file upload of the offsite image
upload (app.core.image_upload): the tenant prefix (configured_tenant), the
key of each object (capture_key, preview_key, remote_path), the listing that
answers whether an object is at a key (listed_object), the staging of a file
and its digests (_stage, stable_digests), the copy of one file
(upload_file), and the work list of pending objects (pending_work,
local_file).

Its tests are in backend/tests/unit (test_image_upload.py and the others that import
app.core.image_upload or this module); run them with pytest from backend/.

Version: 0.5.0
"""

import hashlib
import logging
import os
import re
import secrets
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session, aliased

from app.core import config
from app.core.catalogue_backup import (
    BackupError,
    VerificationUnavailable,
    _rclone_argv,
    lsjson_rows,
    row_sha1,
    transfer_lock,
)
from app.core.paths import (
    CAPTURES_DIR,
    OFFSITE_STAGING_DIR,
    PREVIEWS_DIR,
    RAW_SUFFIXES,
    is_raw_suffix,
    preview_sidecar_of,
    resolve_within_storage,
)

logger = logging.getLogger("app.core.image_upload")


CATEGORY = "system"
REFUSED_ACTION = "image_upload_refused"
RUN_ACTION = "image_upload_run"
ADOPT_ACTION = "image_upload_adopted"

# A tenant prefix is Fisqua's tenant slug: 1 to 63 lowercase letters, digits
# and single hyphens, starting with a letter and not ending with a hyphen
# ("sbmal", "ahr", "captua-test"), and none of TENANT_RESERVED. The same rule
# as valid_tenant in the superproject's scripts/provision-rclone.sh.
TENANT_PATTERN = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
TENANT_RESERVED = frozenset({"platform", "www", "api", "admin", "app"})
# The tenant is also the capture manifest's generatedBy.instance, which
# Fisqua caps at 256 characters, and a host label in Fisqua's
# <tenant>.fisqua.org, which DNS caps at 63.
TENANT_MAX_LENGTH = 63

# Under the projects root, so that a hard link to an image is on the image's
# file system in the usual case. Removed after each object and swept at start.
# The integrity check skips it (app.core.integrity._iter_image_files).
STAGING_DIR_NAME = OFFSITE_STAGING_DIR

_UPLOAD_TIMEOUT_SECONDS = 60 * 60
_SHA_CHUNK = 1024 * 1024


class ImageUploadMisconfigured(BackupError):
    """OFFSITE_TENANT is set to something that is not a tenant prefix."""


class UploadFailed(BackupError):
    """The copy command failed or timed out; the run stops and the next tick retries."""


# ---------------------------------------------------------------------------
# Configuration and keys
# ---------------------------------------------------------------------------

def configured_tenant() -> Optional[str]:
    """The tenant prefix, or None when image upload is disabled.

    Raises ImageUploadMisconfigured for a value that is not Fisqua's tenant
    slug (TENANT_PATTERN, at most TENANT_MAX_LENGTH, none of TENANT_RESERVED),
    so a mistyped prefix never becomes a key.
    """
    value = config.settings.OFFSITE_TENANT.strip().strip("/")
    if not value:
        return None
    if not TENANT_PATTERN.match(value):
        raise ImageUploadMisconfigured(
            f"CAPTUA_OFFSITE_TENANT={value!r} is not a tenant prefix "
            "(lowercase letters, digits and single hyphens, starting with a letter)"
        )
    if value in TENANT_RESERVED:
        raise ImageUploadMisconfigured(
            f"CAPTUA_OFFSITE_TENANT={value!r} is reserved by Fisqua and cannot be a tenant prefix"
        )
    if len(value) > TENANT_MAX_LENGTH:
        raise ImageUploadMisconfigured(
            f"CAPTUA_OFFSITE_TENANT is {len(value)} characters long; a tenant prefix is at most "
            f"{TENANT_MAX_LENGTH}"
        )
    return value


def is_enabled() -> bool:
    """Whether a remote and a valid tenant are configured."""
    if not config.settings.OFFSITE_REMOTE.strip():
        return False
    try:
        return configured_tenant() is not None
    except ImageUploadMisconfigured:
        return False


def capture_key(tenant: str, stem: str, file_name: str) -> str:
    return f"{tenant}/{stem}/{CAPTURES_DIR}/{file_name}"


def preview_key(tenant: str, stem: str, file_name: str) -> str:
    return f"{tenant}/{stem}/{PREVIEWS_DIR}/{file_name}"


def disambiguated_key(key: str, image_id: int) -> str:
    """`key` with `_img<image id>` before its suffix, in the same directory."""
    parent, name = key.rsplit("/", 1)
    p = Path(name)
    return f"{parent}/{p.stem}_img{image_id}{p.suffix}"


def remote_path(key: str) -> str:
    """`key` under OFFSITE_REMOTE, as rclone addresses it."""
    return f"{config.settings.OFFSITE_REMOTE.rstrip('/')}/{key.strip('/')}"


# ---------------------------------------------------------------------------
# Listing
# ---------------------------------------------------------------------------

@dataclass
class Listed:
    present: bool
    sha1: Optional[str] = None


def _entries(rel_dir: str, tenant: str) -> Optional[dict]:
    """Name -> listing row for the directory `rel_dir` under the remote, or None if it is absent.

    Nothing above `<remote>/<tenant>/` is ever listed: the appliance key may
    list only under its tenant's prefix. Below the tenant, None only on
    positive evidence: rclone said "directory not found", and the parent's
    listing answered and does not show `rel_dir`. A parent that shows it
    means the two listings disagree, which is not an answer. The tenant
    prefix itself counts as absent when its own listing reports "directory
    not found" (nothing uploaded yet), and any other failure is an error.

    To confirm on B2 with the real appliance key: that listing an empty
    tenant prefix answers with an empty list or "directory not found"
    (exit 3), never a refusal that exits 3.
    """
    rel_dir = rel_dir.strip("/")
    if rel_dir != tenant and not rel_dir.startswith(tenant + "/"):
        raise VerificationUnavailable(
            f"{rel_dir} is not under the tenant prefix {tenant}/, and nothing above it is listed"
        )
    rows = lsjson_rows(remote_path(rel_dir) + "/", absent_ok=True)
    if rows is None:
        if rel_dir == tenant:
            return None
        parent, leaf = rel_dir.rsplit("/", 1)
        parent_entries = _entries(parent, tenant)
        if parent_entries is not None and leaf in parent_entries:
            raise VerificationUnavailable(
                f"rclone reported {rel_dir} as not found, but its parent's listing shows it"
            )
        return None
    return {r.get("Name"): r for r in rows}


def listed_object(key: str) -> Listed:
    """What the listing of `key`'s directory reports at `key`.

    The directory is listed, not the key. `rclone lsjson` on a file path
    answers the same way on the local backend, but on B2 it first looks the
    path up as an object (NewFs calls NewObject, which in rclone 1.70.2
    issues a HEAD on /file/<bucket>/<key>). That needs readFiles, which the
    appliance key withholds, and when the lookup fails rclone treats the
    path as a directory and lists under it, where the object is not: a
    refused lookup then reads as an absent object, which would let an upload
    overwrite it. (Read from rclone's source, not tried against B2.)

    Raises VerificationUnavailable when a listing does not answer.
    """
    parent, name = key.strip("/").rsplit("/", 1)
    tenant = configured_tenant()
    if tenant is None:
        raise VerificationUnavailable("no tenant prefix is configured, so nothing is listed")
    entries = _entries(parent, tenant)
    if entries is None or name not in entries:
        return Listed(present=False)
    row = entries[name]
    if row.get("IsDir"):
        # Something is at the key, and it carries no checksum.
        return Listed(present=True, sha1=None)
    return Listed(present=True, sha1=row_sha1(row))


# ---------------------------------------------------------------------------
# Local files
# ---------------------------------------------------------------------------

def _staging_dir() -> Path:
    return config.settings.projects_dir / STAGING_DIR_NAME


def sweep_staging() -> None:
    """Remove the staging directory and any link a killed run left in it."""
    path = _staging_dir()
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
    except OSError:
        logger.exception("Could not remove the offsite staging directory %s", path)


@dataclass
class Staged:
    """A private name for an image's bytes in the staging directory: a hard link, or a copy."""
    path: Path
    linked: bool  # a hard link to the image's file; False for a copy

    def release(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
            self.path.parent.rmdir()
        except OSError:
            # Another file still in it, or a failed unlink; the sweep at the
            # next start clears it.
            pass


def _stage(path: Path) -> Optional[Staged]:
    """A hard link to `path` in the staging directory, or a copy of it where no link can be made.

    A copy where the projects root is on a file system without hard links
    (an exFAT or FAT override drive), so the upload never reads the image by
    its own name. None, with the copy removed, when neither can be made.
    """
    staging = _staging_dir()
    target = staging / f"{secrets.token_hex(6)}{path.suffix}"
    try:
        staging.mkdir(mode=0o700, exist_ok=True)
        os.link(path, target)
        return Staged(target, True)
    except OSError as exc:
        link_error = exc
    try:
        shutil.copyfile(path, target)
    except OSError as exc:
        logger.warning("Could not stage %s for upload (no hard link: %s; no copy: %s)",
                       path, link_error, exc)
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return None
    logger.info("Staged a copy of %s for upload (no hard link: %s)", path, link_error)
    return Staged(target, False)


def stable_digests(path: Path) -> Optional[tuple]:
    """(sha1, sha256) of the file, or None when its size or modification time changed while it was read."""
    try:
        before = path.stat()
        sha1, sha256 = hashlib.sha1(), hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(_SHA_CHUNK), b""):
                sha1.update(chunk)
                sha256.update(chunk)
        after = path.stat()
    except OSError as exc:
        logger.warning("Could not read %s for upload: %s", path, exc)
        return None
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        return None
    return sha1.hexdigest(), sha256.hexdigest()


def stable_sha1(path: Path) -> Optional[str]:
    """The file's SHA1, or None when its size or modification time changed while it was read."""
    digests = stable_digests(path)
    return digests[0] if digests else None


def upload_file(local: Path, key: str) -> None:
    """`rclone copyto` one file to `key`. Copy only; nothing here can remove.

    --no-check-dest because the appliance key cannot read, so rclone's
    destination check answers 401. The listing check before the
    upload is what keeps this from overwriting.
    """
    argv = _rclone_argv(
        "copyto", str(local), remote_path(key),
        "--no-check-dest",
        "--bwlimit", config.settings.OFFSITE_BWLIMIT,
    )
    try:
        with transfer_lock:
            result = subprocess.run(
                argv, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                timeout=_UPLOAD_TIMEOUT_SECONDS,
            )
    except subprocess.TimeoutExpired as exc:
        raise UploadFailed(f"the upload of {key} did not finish within {_UPLOAD_TIMEOUT_SECONDS}s") from exc
    except OSError as exc:
        raise UploadFailed(f"rclone could not be started ({argv[0]}): {exc}") from exc
    if result.returncode != 0:
        stderr = (result.stderr or result.stdout or "").strip()
        raise UploadFailed(f"the upload of {key} failed (rc={result.returncode}): {stderr[:300]}")


# ---------------------------------------------------------------------------
# Which objects
# ---------------------------------------------------------------------------

def _raw_path_condition(column):
    lowered = func.lower(column)
    return or_(*[lowered.like(f"%{suffix}") for suffix in sorted(RAW_SUFFIXES)])


def _pending(row) -> bool:
    return row is None or (row.verified_at is None and row.refused_at is None)


@dataclass
class Work:
    image_id: int
    kind: str
    stem: str
    master_path: str

    def ident(self) -> dict:
        return {"image_id": self.image_id, "kind": self.kind}


def pending_work(db: Session) -> list:
    """The objects of stemmed volumes that have no verified or refused row, in volume and image order.

    A RAW master's preview is listed whether or not its file exists; the run
    skips one that is not on disk. A volume Captua keeps on the unit
    (kept_on_unit, app.core.kept_volumes) is left out.
    """
    from app.models.volume import Volume
    from app.models.offsite_object import OffsiteObject
    from app.models.record import Record, RecordImage

    cap = aliased(OffsiteObject)
    prev = aliased(OffsiteObject)
    rows = (
        db.query(RecordImage.id, RecordImage.file_path, Volume.filename_stem, cap, prev)
        .join(Record, RecordImage.record_id == Record.id)
        .join(Volume, Record.volume_id == Volume.id)
        .outerjoin(cap, and_(cap.record_image_id == RecordImage.id, cap.kind == "capture"))
        .outerjoin(prev, and_(prev.record_image_id == RecordImage.id, prev.kind == "preview"))
        .filter(Volume.filename_stem.isnot(None))
        .filter(Volume.kept_on_unit.is_(False))
        .filter(or_(
            cap.id.is_(None),
            and_(cap.verified_at.is_(None), cap.refused_at.is_(None)),
            and_(prev.id.is_(None), _raw_path_condition(RecordImage.file_path)),
            and_(prev.id.isnot(None), prev.verified_at.is_(None), prev.refused_at.is_(None)),
        ))
        .order_by(Volume.id, RecordImage.id)
        .all()
    )
    work = []
    for image_id, file_path, stem, cap_row, prev_row in rows:
        if _pending(cap_row):
            work.append(Work(image_id, "capture", stem, file_path))
        if is_raw_suffix(Path(file_path)) and _pending(prev_row):
            work.append(Work(image_id, "preview", stem, file_path))
    return work


def local_file(kind: str, master_path: str, roots: Optional[list] = None) -> Optional[Path]:
    """The file on disk an object is read from, confined to storage, or None.

    `roots` is storage_roots() read once by a caller that asks for many
    files; None reads them for this call (paths.resolve_within_storage).
    """
    master = resolve_within_storage(master_path, roots)
    if master is None:
        return None
    if kind == "capture":
        return master
    if not is_raw_suffix(master):
        return None
    return resolve_within_storage(str(preview_sidecar_of(master)), roots)
