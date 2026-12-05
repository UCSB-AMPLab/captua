"""Quick scan: JPEG pictures taken with the unit's cameras outside every project and volume.

This module deals with a quick scan session's files and rows, apart from
the camera itself (app.api.quick_scan takes the pictures through
capture.service.quick_scan_capture).

* Where the files are. A session's pictures are kept in
  `<root>/.captua-quick-scan/<session id>/` (app.core.paths.QUICK_SCAN_DIR),
  as `<nnnn>.jpg`, with a thumbnail of each in `thumbnails/<nnnn>.jpg`.
  `root` is the projects root the session was started on; a capture is
  refused once the active root differs (`quick_scan_root_changed`), and the
  pictures are still read from the stored root.
* Numbers. Each capture takes the session's next number, or two for a
  capture with both cameras (in reading order: the right camera's picture
  of the even/verso page, then the left camera's of the odd/recto page),
  under a lock on the session's row, in the transaction that stores the
  pictures. A number is
  never given twice; a session holds at most MAX_PICTURES
  (`quick_scan_full`).
* What is checked after the shutter. Every file the camera wrote must be
  the one JPEG asked for: a RAW master, a `.raw` buffer or a `_preview.jpg`
  sidecar means the camera did not take a JPEG, and every file of the
  capture is removed (`quick_scan_not_jpeg`).
* What is stored. The master's size and SHA-256 when it is stored, and its
  thumbnail. No record, image, volume, offsite or manifest row or line is
  written.
* The download. A ZIP with no compression, streamed from the stored files
  (zip_stream), holding one folder named after the session's start in the
  unit's time zone, `quick-scan_<YYYYMMDD-HHMMSS>/`, with the pictures
  renumbered from 0001 in their order. `downloaded_at` is set only once the
  last byte has been handed on, and only while the session holds the
  pictures the ZIP was built from; a capture or a deletion afterwards
  clears it.
* Removal. Only the files the session's rows name are removed, each only
  when it is a regular file directly in the session's folder or its
  `thumbnails/`, reached through no symlink. Then the two folders are
  removed if they are empty, and the session's rows are deleted. Removal is
  logged with the owner, the number of pictures, their size and how they
  left the unit.

Version: 0.5.0
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import stat
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_event
from app.core.capture_naming import files_carrying
from app.core.paths import QUICK_SCAN_DIR, THUMBNAILS_DIR
from app.models.quick_scan import QuickScanImage, QuickScanSession
from app.models.user import User

logger = logging.getLogger(__name__)

MAX_PICTURES = 9999
OUTPUT_PREFIX = "quick-scan"
ZIP_CHUNK = 1024 * 1024
_PICTURE_NAME = re.compile(r"\d{4}\.jpg")
_JPEG_SUFFIXES = (".jpg", ".jpeg")

NOT_FOUND = "not_found"
NOT_FOUND_MESSAGE = "No quick scan of yours has this id."
SESSION_OPEN = "quick_scan_session_open"
SESSION_OPEN_MESSAGE = "You already have quick-scan pictures on this unit. Collect or remove them first."
REMOVING = "quick_scan_removing"
REMOVING_MESSAGE = "These pictures are being removed from the unit."
ROOT_CHANGED = "quick_scan_root_changed"
ROOT_CHANGED_MESSAGE = ("Captua now stores captures on another drive. Collect these pictures, then start "
                        "a new quick scan.")
FULL = "quick_scan_full"
FULL_MESSAGE = f"A quick scan holds at most {MAX_PICTURES} pictures. Collect these pictures, then start a new one."
NOT_JPEG = "quick_scan_not_jpeg"
NOT_JPEG_MESSAGE = ("The camera did not take a JPEG picture, so the picture was removed. Set the camera to JPEG, "
                    "then take the picture again.")
NOT_DOWNLOADED = "quick_scan_not_downloaded"
NOT_DOWNLOADED_MESSAGE = "Download the pictures before you confirm that you have them."
CAPTURE_FAILED = "quick_scan_capture_failed"
CAPTURE_FAILED_MESSAGE = "The picture could not be taken. Check the cameras, then take the picture again."
CAMERA_MISSING = "quick_scan_camera_missing"
CAMERA_MISSING_MESSAGE = "This camera is not connected, or Captua does not know which side it is."
REMOVE_FAILED = "quick_scan_remove_failed"
REMOVE_FAILED_MESSAGE = "Captua could not remove every picture from the unit. Try again."


class QuickScanRefused(Exception):
    """A refusal with a status, a code and a message; app.api.quick_scan answers it as {"detail": {code, message}}."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

    def detail(self) -> dict:
        return {"code": self.code, "message": self.message}


def utcnow() -> datetime:
    """Now, naive UTC, as every timestamp of the tables is stored."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def unit_zone():
    """The unit's time zone (app.core.timezone.current_zone), or UTC when it cannot be read."""
    from zoneinfo import ZoneInfo
    from app.core import timezone as unit_timezone

    try:
        name = unit_timezone.current_zone()
        return ZoneInfo(name) if name else timezone.utc
    except Exception:
        return timezone.utc


def picture_name(seq: int) -> str:
    """A picture's file name in its session's folder, and its thumbnail's in `thumbnails/`."""
    return f"{seq:04d}.jpg"


def session_dir(session: QuickScanSession) -> Path:
    """`<stored root>/.captua-quick-scan/<session id>/`."""
    return Path(session.root) / QUICK_SCAN_DIR / session.id


def folder_name(session: QuickScanSession) -> str:
    """`quick-scan_<YYYYMMDD-HHMMSS>`, from the session's start in the unit's time zone."""
    started = session.started_at.replace(tzinfo=timezone.utc).astimezone(unit_zone())
    return f"{OUTPUT_PREFIX}_{started:%Y%m%d-%H%M%S}"


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

def open_session_of(db: Session, user: User) -> Optional[QuickScanSession]:
    """The user's open session, read afresh, or None."""
    return (db.query(QuickScanSession)
              .filter(QuickScanSession.owner_id == user.id, QuickScanSession.state == "open")
              .populate_existing()
              .first())


def start_session(db: Session, user: User, root: Path) -> QuickScanSession:
    """A new open session for `user` on `root`; 409 `quick_scan_session_open` while they have one."""
    if open_session_of(db, user) is not None:
        raise QuickScanRefused(409, SESSION_OPEN, SESSION_OPEN_MESSAGE)
    now = utcnow()
    session = QuickScanSession(id=uuid.uuid4().hex, owner_id=user.id, owner_username=user.username,
                               root=str(root), started_at=now, last_activity_at=now, next_seq=1, state="open")
    db.add(session)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise QuickScanRefused(409, SESSION_OPEN, SESSION_OPEN_MESSAGE)
    db.refresh(session)
    return session


def owned_session(db: Session, user: User, session_id: str, *, lock: bool = False) -> QuickScanSession:
    """The caller's own open session of this id; 404 for any other, 409 `quick_scan_removing` while it is removed.

    With `lock`, the row is locked until the transaction ends, so the
    numbers and the pictures of one capture or deletion are decided alone.
    """
    query = db.query(QuickScanSession).filter(QuickScanSession.id == session_id,
                                              QuickScanSession.owner_id == user.id)
    if lock:
        query = query.with_for_update()
    session = query.populate_existing().first()
    if session is None:
        raise QuickScanRefused(404, NOT_FOUND, NOT_FOUND_MESSAGE)
    if session.state != "open":
        raise QuickScanRefused(409, REMOVING, REMOVING_MESSAGE)
    return session


def refuse_a_changed_root(session: QuickScanSession, root: Path) -> None:
    """409 `quick_scan_root_changed` when the active projects root is not the one the session was started on."""
    if os.path.normpath(str(root)) != os.path.normpath(session.root):
        raise QuickScanRefused(409, ROOT_CHANGED, ROOT_CHANGED_MESSAGE)


def take_numbers(db: Session, session: QuickScanSession, count: int) -> tuple[list[int], int]:
    """The next `count` numbers and the capture's number, raised on the (locked) session; 409 `quick_scan_full`.

    Nothing is committed here: a capture that fails is rolled back with
    its numbers.
    """
    first = session.next_seq
    if first + count - 1 > MAX_PICTURES:
        raise QuickScanRefused(409, FULL, FULL_MESSAGE)
    last_capture = (db.query(func.max(QuickScanImage.capture_no))
                      .filter(QuickScanImage.session_id == session.id).scalar())
    session.next_seq = first + count
    db.flush()
    return list(range(first, first + count)), (last_capture or 0) + 1


def stored_for_request(db: Session, session: QuickScanSession, client_capture_id: Optional[str]) -> list:
    """The pictures a capture request with this client id already stored in the session, in number order."""
    if not client_capture_id:
        return []
    return (db.query(QuickScanImage)
              .filter(QuickScanImage.session_id == session.id,
                      QuickScanImage.client_capture_id == client_capture_id)
              .order_by(QuickScanImage.seq).all())


# ---------------------------------------------------------------------------
# After the shutter
# ---------------------------------------------------------------------------

def _carrying(path: Path) -> list:
    return files_carrying(path.parent, path.stem)


def unlink_capture(output_paths: list) -> None:
    """Remove every file carrying the stem of one of these output paths, in its folder; nothing else."""
    for path in output_paths:
        for target in _carrying(Path(path)):
            try:
                target.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning(f"Could not remove {target} after a refused quick scan capture: {exc}")


def refuse_what_is_not_jpeg(masters: list, output_paths: list) -> None:
    """409 `quick_scan_not_jpeg`, with every file of the capture removed, unless each camera wrote its one JPEG.

    `masters` are the paths the backend reported, `output_paths` the names
    asked for. A master with another suffix (a `.cr2`, a `.dng`), or any
    other file carrying the asked name (a `.raw` buffer, a `_preview.jpg`),
    refuses the whole capture.
    """
    for master, asked in zip(masters, output_paths):
        master, asked = Path(master), Path(asked)
        written = {p.name.casefold() for p in _carrying(asked)}
        if (master.suffix.lower() not in _JPEG_SUFFIXES or master.parent != asked.parent
                or written != {master.name.casefold()}):
            unlink_capture(output_paths)
            raise QuickScanRefused(409, NOT_JPEG, NOT_JPEG_MESSAGE)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(ZIP_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _thumbnail(master: Path, seq: int) -> Optional[str]:
    """`thumbnails/<nnnn>.jpg` made from the master, or None when it cannot be made."""
    from app.core.thumbnail import generate_thumbnail

    folder = master.parent / THUMBNAILS_DIR
    try:
        made = generate_thumbnail(master, folder)
        if made is None:
            return None
        os.replace(made, folder / picture_name(seq))
        return picture_name(seq)
    except Exception as exc:
        logger.warning(f"No thumbnail for quick scan picture {master}: {exc}")
        return None


def store_picture(db: Session, session: QuickScanSession, seq: int, capture_no: int, side: str, master: Path,
                  client_capture_id: Optional[str]) -> QuickScanImage:
    """The row of one picture just taken, with its size, digest and thumbnail; added, not committed."""
    master = Path(master)
    image = QuickScanImage(session_id=session.id, seq=seq, capture_no=capture_no, side=side, filename=master.name,
                           thumbnail=_thumbnail(master, seq), size=master.stat().st_size, sha256=_sha256(master),
                           client_capture_id=client_capture_id, created_at=utcnow())
    db.add(image)
    return image


def touch(session: QuickScanSession) -> None:
    """A capture or a deletion: the session's last activity is now, and downloaded_at is cleared.

    A download made before holds other pictures than the session now does,
    so it cannot be confirmed.
    """
    session.last_activity_at = utcnow()
    session.downloaded_at = None


# ---------------------------------------------------------------------------
# What the routes return
# ---------------------------------------------------------------------------

def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def image_summary(image: QuickScanImage) -> dict:
    return {"seq": image.seq, "capture_no": image.capture_no, "side": image.side, "size": image.size,
            "has_thumbnail": bool(image.thumbnail), "created_at": _iso(image.created_at)}


def session_summary(db: Session, session: QuickScanSession) -> dict:
    """The session as GET /quick-scan/session answers it: its dates, its pictures in order, their count and size."""
    images = (db.query(QuickScanImage).filter(QuickScanImage.session_id == session.id)
                .order_by(QuickScanImage.seq).all())
    return {
        "id": session.id,
        "started_at": _iso(session.started_at),
        "last_activity_at": _iso(session.last_activity_at),
        "downloaded_at": _iso(session.downloaded_at),
        "folder": folder_name(session),
        "count": len(images),
        "bytes": sum(i.size for i in images),
        "images": [image_summary(i) for i in images],
    }


def picture_path(session: QuickScanSession, image: QuickScanImage, thumbnail: bool = False) -> Optional[Path]:
    """The file of a picture or its thumbnail in the session's folder; None when the row names none."""
    name = image.thumbnail if thumbnail else image.filename
    if not name or not _PICTURE_NAME.fullmatch(name):
        return None
    folder = session_dir(session)
    return folder / THUMBNAILS_DIR / name if thumbnail else folder / name


# ---------------------------------------------------------------------------
# The download
# ---------------------------------------------------------------------------

class _Sink:
    """A write-only stream that keeps what is written until it is taken; zipfile treats it as not seekable."""

    def __init__(self):
        self._parts: list = []
        self._written = 0

    def write(self, data) -> int:
        self._parts.append(bytes(data))
        self._written += len(data)
        return len(data)

    def tell(self) -> int:
        return self._written

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        data = b"".join(self._parts)
        self._parts = []
        return data


def _mark_downloaded(session_id: str, as_of: datetime) -> None:
    """Set downloaded_at, in a session of its own, when the session still holds what the ZIP was built from."""
    from app.core.db import SessionLocal

    db = SessionLocal()
    try:
        (db.query(QuickScanSession)
           .filter(QuickScanSession.id == session_id, QuickScanSession.state == "open",
                   QuickScanSession.last_activity_at == as_of)
           .update({QuickScanSession.downloaded_at: utcnow()}, synchronize_session=False))
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning(f"Could not record the download of quick scan {session_id}: {exc}")
    finally:
        db.close()


def zip_stream(session: QuickScanSession, chunk_size: int = ZIP_CHUNK) -> Iterator[bytes]:
    """The session's pictures as a ZIP with no compression, in chunks; downloaded_at is set after the last one.

    The pictures, their names and the session's last activity are read
    here, from the session's database session, before the stream starts.
    Each picture is read from its file as it is written into the ZIP;
    nothing is staged. When the stream is closed before its end (the
    connection dropped, the unit restarted), downloaded_at is left as it was.
    """
    from sqlalchemy.orm import object_session

    db = object_session(session)
    images = (db.query(QuickScanImage).filter(QuickScanImage.session_id == session.id)
                .order_by(QuickScanImage.seq).all())
    folder = folder_name(session)
    files = [(picture_path(session, image), f"{folder}/{folder}_{n:04d}.jpg")
             for n, image in enumerate(images, start=1)]
    return _zip_chunks(files, session.id, session.last_activity_at, chunk_size)


def _zip_chunks(files: list, session_id: str, as_of: datetime, chunk_size: int) -> Iterator[bytes]:
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        for path, arcname in files:
            info = zipfile.ZipInfo.from_file(path, arcname)
            info.compress_type = zipfile.ZIP_STORED
            with open(path, "rb") as source, archive.open(info, "w") as target:
                for chunk in iter(lambda: source.read(chunk_size), b""):
                    target.write(chunk)
                    data = sink.take()
                    if data:
                        yield data
            data = sink.take()
            if data:
                yield data
    yield sink.take()
    _mark_downloaded(session_id, as_of)


def download_name(session: QuickScanSession) -> str:
    return f"{folder_name(session)}.zip"


# ---------------------------------------------------------------------------
# Removal
# ---------------------------------------------------------------------------

def _unlink_named(path: Path, expected_parent: str, left: list) -> None:
    """Unlink one picture or thumbnail when it is a regular file whose folder, resolved, is `expected_parent`."""
    norm = os.path.normpath(os.path.abspath(str(path)))
    try:
        st = os.lstat(norm)
    except FileNotFoundError:
        return
    if os.path.realpath(os.path.dirname(norm)) != expected_parent:
        left.append(f"{norm}: outside the session's folder")
        return
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        left.append(f"{norm}: not a regular file")
        return
    os.unlink(norm)


def _expected_folder(session: QuickScanSession) -> str:
    """The session's folder as it must resolve: the stored root, resolved, joined with the two fixed names."""
    return os.path.join(os.path.realpath(session.root), QUICK_SCAN_DIR, session.id)


def _remove_files(session: QuickScanSession, image: QuickScanImage, left: list) -> None:
    folder = _expected_folder(session)
    for thumbnail, parent in ((False, folder), (True, os.path.join(folder, THUMBNAILS_DIR))):
        path = picture_path(session, image, thumbnail=thumbnail)
        if path is not None:
            _unlink_named(path, parent, left)


def _remove_empty_folders(session: QuickScanSession) -> None:
    folder = session_dir(session)
    for target in (folder / THUMBNAILS_DIR, folder):
        try:
            if not target.is_symlink():
                target.rmdir()
        except OSError:
            pass


def remove_picture(db: Session, session: QuickScanSession, seq: int) -> None:
    """Remove one picture's files and row; 404 when the session has no picture of this number. Commits."""
    image = (db.query(QuickScanImage)
               .filter(QuickScanImage.session_id == session.id, QuickScanImage.seq == seq).first())
    if image is None:
        raise QuickScanRefused(404, NOT_FOUND, "This quick scan has no picture with this number.")
    left: list = []
    try:
        _remove_files(session, image, left)
    except OSError as exc:
        db.rollback()
        logger.warning(f"Could not remove quick scan picture {seq} of {session.id}: {exc}")
        raise QuickScanRefused(500, REMOVE_FAILED, REMOVE_FAILED_MESSAGE)
    for entry in left:
        logger.warning(f"Quick scan picture left on the unit: {entry}")
    db.delete(image)
    touch(session)
    db.commit()


def remove_session(db: Session, session: QuickScanSession, how: str, actor: str) -> int:
    """Remove every picture of the session and its rows, log it, and return how many pictures there were.

    The session is marked `removing` first, so no capture or deletion runs
    beside the removal. A file that cannot be removed stops the removal:
    the pictures still there keep their rows, the session is open again,
    and 500 `quick_scan_remove_failed` is raised. `how` is `download` (a
    confirmed download, `quick_scan_collected`) or `discard`
    (`quick_scan_discarded`).
    """
    session.state = "removing"
    db.commit()
    images = (db.query(QuickScanImage).filter(QuickScanImage.session_id == session.id)
                .order_by(QuickScanImage.seq).all())
    count, size, left = len(images), sum(i.size for i in images), []
    for image in images:
        try:
            _remove_files(session, image, left)
        except OSError as exc:
            logger.warning(f"Could not remove quick scan picture {image.seq} of {session.id}: {exc}")
            session.state = "open"
            db.commit()
            raise QuickScanRefused(500, REMOVE_FAILED, REMOVE_FAILED_MESSAGE)
        db.delete(image)
        db.flush()
    for entry in left:
        logger.warning(f"Quick scan file left on the unit: {entry}")
    _remove_empty_folders(session)
    owner = session.owner_username
    db.delete(session)
    db.commit()
    action = "quick_scan_collected" if how == "download" else "quick_scan_discarded"
    detail = f"{count} pictures, {size} bytes, {how}"
    if left:
        detail += f"; {len(left)} file(s) left on the unit"
    log_event(db, level="INFO", category="capture", action=action, actor=actor, subject=owner, detail=detail)
    return count
