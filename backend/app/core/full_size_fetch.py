"""Showing a freed image at full size for a day: one file fetched from the offsite copy into a temporary place.

After a free (app.core.offsite_free) the unit shows an image by its reduced
preview (app.core.reduced_preview) or its thumbnail. An operator who needs
to look closer can have the full-size file of that one image fetched from
the offsite copy. It is the file the viewer shows at full size: the master
of a JPEG, PNG or WebP image, and the full-size `_preview.jpg` of a RAW
image. The RAW master itself is not fetched, since a browser cannot show
it; the restore of the volume brings it back.

Where it goes and how long it stays:

* In `<projects root>/.captua-full-size/` (app.core.paths.FULL_SIZE_TEMP_DIR),
  named `img<image id>-<kind>-<sha1><suffix>`, never in the volume's folder.
  The SHA1 is the one the image's verified offsite object records
  (`offsite_objects.local_sha1`), which the copy was checked against. The
  image's freed state, its row and its volume are not changed: the volume
  stays freed, and a free, a restore or an export reads nothing here.
* A file is shown only for the image whose offsite object records its SHA1.
  An id alone does not name one image for good: a database restored from an
  earlier dump (scripts/rollback-update.sh, or by hand) gives the ids taken
  since to the next images, while this directory stays as it was. A file of
  the image's id whose SHA1 is not the one its offsite object records now,
  or of an image with no verified offsite object (a testing image has none),
  is another image's: it is removed, and the image has no temporary file.
* For TTL_SECONDS after the fetch. The file's modification time is set to
  the moment it was put in place, and is the fetch time. A file older than
  that is not shown, and is removed by the next sweep: at every start of the
  backend, and every hour on the scheduler that removes expired testing
  material (app.core.testing_space_purge.TestingExpiryScheduler).
* Its bytes count in the storage figures (usage, GET /system/storage).

A fetch is refused (refusal) for a person who is neither an administrator
nor an operator (the restore of a volume is the administrator's; an
operator needs to look at a page closely while capturing and checking),
for an image whose shown file is on the card, for a format a browser
cannot show (TIFF), for an image with no verified object in the offsite
copy, on a unit that cannot read the offsite copy
(CAPTUA_OFFSITE_READ_REMOTE), in offline mode, where the unit keeps no
offsite copy, and while the offsite hold is in place. It is refused with
507 `storage_reserve` when the file would bring the free space of the
projects root below the storage reserve that captures keep
(app.core.storage_override.refuse_below_storage_reserve).

The copy is made in the background, one rclone transfer at a time under the
upload's transfer_lock and bandwidth cap (offsite_restore._copy_result), to a
staging name beside the final one. Its SHA1 is checked against the offsite
row's before it takes its final name; a copy that does not match is
removed and the fetch is reported failed. Each fetch is logged
(`image_full_size_fetched`).

Version: 0.5.0
"""

import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core import config
from app.core.paths import FULL_SIZE_TEMP_DIR, is_raw_suffix, resolve_within_storage

logger = logging.getLogger(__name__)

TTL_SECONDS = 24 * 3600
# Fetches queued or running at once; each waits for the one rclone transfer the unit runs at a time.
MAX_ACTIVE = 2
# How long a finished fetch's outcome stays readable by GET .../full-size.
FINISHED_TTL_SECONDS = 3600

FETCHED_ACTION = "image_full_size_fetched"
ROLES = ("admin", "operator")
_DISPLAYABLE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")

ROLE = "role"
NOT_DISPLAYABLE = "not_displayable"
ON_CARD = "on_card"
NOT_STORED_OFFSITE = "not_stored_offsite"
NO_READ_REMOTE = "no_read_remote"
OFF_IN_THIS_MODE = "off_in_this_mode"
OFFSITE_HELD = "offsite_held"
BUSY = "busy"
COPY_FAILED = "copy_failed"
SHA1_DIFFERS = "sha1_differs"
COULD_NOT_WRITE = "could_not_write"

MESSAGES = {
    ROLE: "Only an administrator or an operator can download an image again at full size.",
    NOT_DISPLAYABLE: "A browser cannot show this image's format, so it is not downloaded again at full size.",
    ON_CARD: "This image is on the SD card at full size.",
    NOT_STORED_OFFSITE: "This image has no verified copy in the offsite copy.",
    NO_READ_REMOTE: "This unit cannot read the offsite copy (CAPTUA_OFFSITE_READ_REMOTE is not configured).",
    OFF_IN_THIS_MODE: "In offline mode the unit keeps no offsite copy, so nothing is downloaded from it.",
    OFFSITE_HELD: "The offsite copy is on hold while the unit is upgraded. Try again once the upgrade has finished.",
    BUSY: "Other images are being downloaded at full size. Try again once they have finished.",
    COPY_FAILED: "The image could not be downloaded from the offsite copy. Try again later.",
    SHA1_DIFFERS: "The downloaded image did not match the checksum Captua recorded for it, so it was discarded.",
    COULD_NOT_WRITE: "The downloaded image could not be written to the unit's storage.",
}
_STATUS = {ROLE: 403, BUSY: 409}


class FetchRefused(Exception):
    def __init__(self, code: str, status_code: int = 409, message: Optional[str] = None,
                 detail: Optional[dict] = None):
        super().__init__(code)
        self.code = code
        self.status_code = status_code
        self.message = message or MESSAGES[code]
        self.detail = detail or {}

    def as_detail(self) -> dict:
        return {"code": self.code, "message": self.message, **self.detail}


# ---------------------------------------------------------------------------
# Where the files are
# ---------------------------------------------------------------------------

def temp_dir() -> Path:
    return config.settings.projects_dir.resolve() / FULL_SIZE_TEMP_DIR


def shown_kind(master: Path) -> Optional[str]:
    """The offsite kind of the file the viewer shows at full size: "preview" for a RAW master, "capture" for a displayable one."""
    if is_raw_suffix(master):
        return "preview"
    if master.suffix.lower() in _DISPLAYABLE_SUFFIXES:
        return "capture"
    return None


def _name(image_id: int, kind: str, master: Path, sha1: str) -> str:
    suffix = ".jpg" if kind == "preview" else master.suffix.lower()
    return f"img{int(image_id)}-{kind}-{sha1}{suffix}"


def files_of(image_id: int) -> list:
    """The temporary files of an image, of either kind, that are there; a delete of the image removes them."""
    directory = temp_dir()
    prefix = f"img{int(image_id)}-"
    try:
        return [p for p in directory.iterdir() if p.name.startswith(prefix) and p.is_file()]
    except OSError:
        return []


def _expires(mtime: float) -> datetime:
    return datetime.fromtimestamp(mtime + TTL_SECONDS, tz=timezone.utc)


def _remove_others(image_id: int, keep: Optional[Path]) -> None:
    """Remove the files of this id other than `keep`: they were fetched for another image that had the id."""
    for other in files_of(image_id):
        if keep is not None and other.name == keep.name:
            continue
        try:
            other.unlink()
            logger.warning("Removed the temporary full-size file %s: it is not image %s's", other.name, image_id)
        except OSError as exc:
            logger.warning("Could not remove the temporary full-size file %s: %s", other, exc)


def temporary_file(db: Session, image) -> Optional[tuple]:
    """(path, fetched at, expires at, bytes) of the image's temporary full-size file while it has not expired; else None.

    The file is the image's only when its name carries the SHA1 of the
    image's verified offsite object; any other file of the image's id is
    removed (module header).
    """
    master = resolve_within_storage(image.file_path)
    kind = shown_kind(master) if master is not None else None
    if kind is None:
        _remove_others(image.id, None)
        return None
    row = _offsite_row(db, image.id, kind)
    if row is None:
        _remove_others(image.id, None)
        return None
    path = resolve_within_storage(str(temp_dir() / _name(image.id, kind, master, row.local_sha1)))
    _remove_others(image.id, path)
    if path is None:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    if st.st_mtime + TTL_SECONDS <= time.time():
        return None
    return (path, datetime.fromtimestamp(st.st_mtime, tz=timezone.utc), _expires(st.st_mtime), st.st_size)


def usage() -> dict:
    """The files kept here and their bytes, for the storage figures; a file being written counts too."""
    files, size = 0, 0
    try:
        entries = list(temp_dir().iterdir())
    except OSError:
        return {"files": 0, "bytes": 0}
    for entry in entries:
        try:
            st = entry.stat()
        except OSError:
            continue
        if entry.is_file():
            files += 1
            size += st.st_size
    return {"files": files, "bytes": size}


def sweep(*, at_startup: bool = False, now: Optional[float] = None) -> int:
    """Remove the files whose day is over, and staging files left by a stopped fetch; how many were removed.

    At startup every staging file is left over, since no fetch runs yet;
    otherwise only one older than TTL_SECONDS is, so a fetch in progress
    keeps its own.
    """
    now = time.time() if now is None else now
    removed = 0
    try:
        entries = list(temp_dir().iterdir())
    except OSError:
        return 0
    for entry in entries:
        try:
            st = entry.lstat()
            if not entry.is_file() or entry.is_symlink():
                continue
            staging = entry.name.startswith(".") and entry.name.endswith(".part")
            if (staging and at_startup) or st.st_mtime + TTL_SECONDS <= now:
                entry.unlink()
                removed += 1
        except OSError as exc:
            logger.warning("Could not remove the temporary full-size file %s: %s", entry, exc)
    if removed:
        logger.info("Removed %d temporary full-size file(s)", removed)
    return removed


# ---------------------------------------------------------------------------
# What may be fetched
# ---------------------------------------------------------------------------

def _freed(image, kind: str) -> bool:
    return (image.master_freed_at if kind == "capture" else image.preview_freed_at) is not None


def _offsite_row(db: Session, image_id: int, kind: str):
    from app.models.offsite_object import OffsiteObject

    return (db.query(OffsiteObject)
            .filter(OffsiteObject.record_image_id == image_id, OffsiteObject.kind == kind,
                    OffsiteObject.verified_at.isnot(None))
            .one_or_none())


def refusal(db: Session, image, role: Optional[str]) -> Optional[str]:
    """The code a fetch of the image would be refused with now, or None; the storage reserve is checked only by start."""
    from app.core import offsite_hold, unit_mode
    from app.core.offsite_free import restore_available

    if role not in ROLES:
        return ROLE
    master = resolve_within_storage(image.file_path)
    kind = shown_kind(master) if master is not None else None
    if kind is None:
        return NOT_DISPLAYABLE
    if not _freed(image, kind):
        return ON_CARD
    if _offsite_row(db, image.id, kind) is None:
        return NOT_STORED_OFFSITE
    if not restore_available():
        return NO_READ_REMOTE
    if not unit_mode.offsite_on(db):
        return OFF_IN_THIS_MODE
    if offsite_hold.is_held():
        return OFFSITE_HELD
    return None


# ---------------------------------------------------------------------------
# Fetches in progress
# ---------------------------------------------------------------------------

@dataclass
class _Fetch:
    image_id: int
    state: str = "fetching"          # fetching | ready | failed
    code: Optional[str] = None
    finished_at: Optional[float] = None


class _Registry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fetches: dict = {}

    def _drop_finished(self) -> None:
        cutoff = time.time() - FINISHED_TTL_SECONDS
        for image_id in [i for i, f in self._fetches.items()
                         if f.finished_at is not None and f.finished_at < cutoff]:
            del self._fetches[image_id]

    def get(self, image_id: int) -> Optional[_Fetch]:
        with self._lock:
            self._drop_finished()
            return self._fetches.get(image_id)

    def reserve(self, image_id: int) -> Optional[_Fetch]:
        """A new fetch of the image; None when one is already running. Raises FetchRefused(BUSY) at MAX_ACTIVE."""
        from app.core import unit_activity

        with self._lock:
            self._drop_finished()
            current = self._fetches.get(image_id)
            if current is not None and current.state == "fetching":
                return None
            if sum(1 for f in self._fetches.values() if f.state == "fetching") >= MAX_ACTIVE:
                raise FetchRefused(BUSY)
            try:
                unit_activity.enter(unit_activity.OFFSITE_JOB)
            except unit_activity.Refused:
                raise FetchRefused(unit_activity.BACKEND_RESTARTING, status_code=503,
                                   message=unit_activity.REFUSAL_MESSAGE) from None
            fetch = _Fetch(image_id)
            self._fetches[image_id] = fetch
            return fetch

    def finish(self, fetch: _Fetch, code: Optional[str]) -> None:
        from app.core import unit_activity

        with self._lock:
            fetch.state = "failed" if code else "ready"
            fetch.code = code
            fetch.finished_at = time.time()
        unit_activity.leave(unit_activity.OFFSITE_JOB)

    def clear(self) -> None:
        with self._lock:
            self._fetches.clear()


fetches = _Registry()


def status(db: Session, image, role: Optional[str]) -> dict:
    """What GET /records/images/{id}/full-size answers: the temporary file, a fetch in progress or failed, and whether one may start."""
    present = temporary_file(db, image)
    fetch = fetches.get(image.id)
    code = refusal(db, image, role)
    image_id = image.id
    db.commit()
    out = {"image_id": image_id, "state": "none", "fetched_at": None, "expires_at": None, "bytes": None,
           "can_fetch": code is None, "refusal": code, "error": None}
    if present is not None:
        _, fetched_at, expires_at, size = present
        out.update(state="ready", fetched_at=fetched_at.isoformat(), expires_at=expires_at.isoformat(), bytes=size)
    elif fetch is not None and fetch.state == "fetching":
        out["state"] = "fetching"
    elif fetch is not None and fetch.state == "failed":
        out["state"] = "failed"
        out["error"] = {"code": fetch.code, "message": MESSAGES.get(fetch.code, fetch.code)}
    return out


def _refuse_below_reserve(directory: Path, needed: int) -> None:
    """507 `storage_reserve`, as captures are refused, when `needed` more bytes would leave less than the reserve free."""
    import shutil

    from fastapi import HTTPException

    from app.core.storage_override import STORAGE_RESERVE, STORAGE_RESERVE_MESSAGE, storage_reserve_bytes
    from app.core.testing_space import free_gb

    reserve = storage_reserve_bytes(config.settings)
    if reserve == 0:
        return
    try:
        free = shutil.disk_usage(directory).free
    except OSError:
        return
    if free - needed >= reserve:
        return
    raise HTTPException(status_code=507, detail={
        "code": STORAGE_RESERVE, "message": STORAGE_RESERVE_MESSAGE,
        "free_gb": free_gb(free, read=False), "reserve_gb": int(config.settings.STORAGE_RESERVE_GB),
    })


def start(db: Session, image, role: Optional[str], actor: Optional[str]) -> dict:
    """Start fetching the image's full-size file in the background; its status. Raises FetchRefused, or HTTPException 507/503."""
    from app.core.storage_override import refuse_writes_under_unusable_root

    if temporary_file(db, image) is not None:
        return status(db, image, role)
    code = refusal(db, image, role)
    if code is not None:
        db.commit()
        raise FetchRefused(code, _STATUS.get(code, 409))
    master = resolve_within_storage(image.file_path)
    kind = shown_kind(master)
    row = _offsite_row(db, image.id, kind)
    key, sha1 = row.object_key, row.local_sha1
    needed = int((image.master_freed_bytes if kind == "capture" else image.preview_freed_bytes) or 0)
    image_id = image.id
    db.commit()
    directory = temp_dir()
    refuse_writes_under_unusable_root([directory])
    _refuse_below_reserve(directory.parent, needed)
    fetch = fetches.reserve(image_id)
    if fetch is not None:
        target = directory / _name(image_id, kind, master, sha1)
        try:
            threading.Thread(target=_work, args=(fetch, kind, key, sha1, target, actor),
                             name="full-size-fetch", daemon=True).start()
        except BaseException:
            fetches.finish(fetch, COULD_NOT_WRITE)
            raise
    return status(db, image, role)


def _work(fetch: _Fetch, kind: str, key: str, sha1: str, target: Path, actor: Optional[str]) -> None:
    code = None
    try:
        code = _fetch_one(key, sha1, target)
    except Exception:
        logger.exception("Fetching image %s at full size failed", fetch.image_id)
        code = COULD_NOT_WRITE
    finally:
        _log(fetch.image_id, kind, key, target, actor, code)
        fetches.finish(fetch, code)


def _fetch_one(key: str, sha1: str, target: Path) -> Optional[str]:
    """Copy one object to `target` through a staging name, checked against `sha1`; None, or the failure's code."""
    from app.core.offsite_restore import _copy_result
    from app.core.offsite_freeing import _stable_sha1

    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(f".{target.name}.{secrets.token_hex(4)}.part")
    try:
        _, error = _copy_result(key, staging)
        if error is not None:
            logger.warning("Full-size fetch of %s failed: %s", key, error)
            return COPY_FAILED
        if _stable_sha1(staging) != sha1:
            logger.warning("Full-size fetch of %s: the copy's SHA1 differs from the recorded one", key)
            return SHA1_DIFFERS
        # rclone gives the copy the object's own modification time; the fetch time is what counts here.
        os.utime(staging, None)
        os.replace(staging, target)
        return None
    except OSError as exc:
        logger.warning("Full-size fetch of %s could not be written: %s", key, exc)
        return COULD_NOT_WRITE
    finally:
        try:
            staging.unlink(missing_ok=True)
        except OSError:
            pass


def _log(image_id: int, kind: str, key: str, target: Path, actor: Optional[str], code: Optional[str]) -> None:
    from app.core import audit
    from app.core.db import SessionLocal

    db = SessionLocal()
    try:
        size = target.stat().st_size if code is None and target.exists() else None
        audit.log_event(db, level="WARN" if code else "INFO", category="system", action=FETCHED_ACTION,
                        actor=actor, subject=f"image {image_id}",
                        detail=(f"kind={kind} key={key} " + (f"bytes={size}" if code is None else f"failed={code}"))[:500])
    except Exception:
        logger.exception("Could not log the full-size fetch of image %s", image_id)
    finally:
        db.close()
