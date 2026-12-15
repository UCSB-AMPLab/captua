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
  reserved under a lock on the session's row in a commit of their own
  before the shutter (reserve_numbers). A number is never given twice; a
  session holds at most MAX_PICTURES (`quick_scan_full`).
* Captures in flight. The capture route marks its session while it runs
  (capture_started, capture_ended), from before its reservation until its
  pictures are stored or its files removed. Volume and discard refuse
  a marked session (`quick_scan_capture_running`), and a reservation
  refuses a session being removed (`quick_scan_removing`), so a capture
  and a removal never overlap. The mark is kept in this process's memory:
  the backend runs as one process (one uvicorn worker), so every request
  sees it. If the backend ever runs as several processes, the mark has to
  move to the database (a column on the session, set and cleared under
  its row lock), or a removal in one process would not see a capture in
  another.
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
* The copy to a USB drive. app.core.usb_copy copies the pictures, named
  as in the ZIP, to a folder on a drive plugged into the unit, reads each
  back from the drive and compares its SHA-256 with the one stored here,
  and only then, with the drive unmounted, are they removed
  (remove_after_usb_copy).
* Expiry. Pictures nobody collected are removed once Captua has kept
  them 7 days since the session's last capture, or 24 hours since a
  download that was not confirmed, measured as kept time, not as dates of
  the unit's clock, by the hourly run of app.core.quick_scan_expiry. The
  start of a session, store_picture and the download's mark set the
  counters; a deletion that clears a download sets the floor
  (remove_picture). session_summary gives the earliest date
  (expiry_summary).
* An administrator lists every session (sessions_list), reads any one's
  pictures and deletes it (any_session); app.api.quick_scan_admin.
* Removal. Only the files the session's rows name are removed, each only
  when it is a regular file directly in the session's folder or its
  `thumbnails/`, reached through no symlink. Then the two folders are
  removed if they are empty, and the session's rows are deleted. Removal is
  logged with the owner, the number of pictures, their size and how they
  left the unit.

What protects each path. A new path that reads or changes a session, its
rows or its files must rest on one of these, or say what it rests on
instead:

* The session's row lock. Numbers and capture numbers are reserved, a
  session's state is read and set, and a picture's row is deleted under
  it (reserve_numbers, owned_session with `lock`), so two of these never
  decide on the same row at once.
* The in-flight mark. A capture is marked from before its reservation
  until its pictures are stored or its files removed; a removal refuses a
  marked session, and a reservation refuses a session a removal has set
  `removing` or deleted. A capture and a removal never overlap.
* The stream count. Each ZIP being sent, the owner's or an
  administrator's, is counted for its session from its first chunk until
  it ends, fails or is abandoned (counted_stream); the count is held in
  this process's memory, like the in-flight mark. The expiry run leaves a
  session with a stream in progress for its next run. The owner's own
  discard and an administrator's deletion do not wait for it: the person
  or the administrator chose to remove the pictures, and the stream then
  stops at the first picture it cannot open. The count starts with the
  first chunk, not with the request: a stream whose response was never
  started is never counted, so a session cannot stay counted forever, and
  between the request and the first chunk (the time Starlette takes to
  start the response) the run can remove the session, which ends the
  stream there.
* The copy count. A copy to a USB drive is counted for its session from
  the moment its job takes the unit's copy slot until its thread ends, its
  own removal included (UsbSource.begin and end, called by
  app.core.usb_copy); the count is held in this process's memory, like the
  in-flight mark. The expiry run leaves a session being copied for its
  next run. The owner's own discard and an administrator's deletion do
  not wait for it, as they do not wait for a ZIP: the person or the
  administrator chose to remove the pictures, and the copy then fails at
  the first picture it cannot open, or finds nothing left to remove.
* The revision counter. Every capture and deletion raises it (touch); the
  download is recorded only while it is the value read when the ZIP
  began, so a recorded download holds every picture the session has.
* The descriptor chain (_Folder). Removal, the reading of a picture or a
  thumbnail, the ZIP, and the cleanup of a refused capture open the
  session's folder level by level with O_NOFOLLOW and name every file
  through its folder's descriptor, so no request makes Captua delete or
  serve a file outside the session's folder.
* The USB copy (UsbSource, app.core.usb_copy) rests on three of these.
  It reads the rows and the revision under the session's row lock, and
  each picture through the descriptor chain (a picture that does not open
  there fails the copy). It removes only through remove_after_usb_copy,
  which takes the row lock again and removes nothing unless the revision
  is the one read when the copy began and the rows are the ones copied
  (the revision counter: a capture or deletion during the copy prevents
  the removal), and then through remove_session, whose in-flight check
  refuses a capture still running. It never takes the in-flight mark or
  the camera hold: it drives no camera, and a capture during the copy is
  allowed.
* The orphan sweep (_remove_orphans) removes a file named like a picture
  only when no row names it and no capture is running: it runs after
  every row's files are removed, in a removal that refused a session with
  a capture in flight.
* Expiry and an administrator's deletion (app.core.quick_scan_expiry,
  app.api.quick_scan_admin) remove a session through remove_session, with
  the session's row lock taken first (any_session with `lock`, or the
  expiry run's own locked read), so they rest on the row lock and the
  in-flight mark as a person's own removal does. An administrator's
  reading of another person's pictures goes through open_picture, so it
  rests on the descriptor chain.
* The sweep of folders no row names (quick_scan_expiry.remove_unnamed_folders)
  removes only regular files named like a picture, in a folder named like
  a session id that no row names and whose newest file is more than 7 days
  old, through the descriptor chain. No capture can write there: a capture
  needs its session's row, and a row made after the names were read is
  found by the check made just before the folder's files are removed.

The stated limit. The camera backend and the thumbnail maker write into
the session's folder by path, after the descriptor chain has been opened
and checked. A local process that can write on the projects drive, and
that replaces the session's folder with a symlink at that moment, can make
the camera write a file named `NNNN.jpg` somewhere else. Such a process
can already write any file on that drive itself, so this gives it nothing
it does not have. The chain is there so that a request cannot make Captua
delete or serve outside the folder, and that holds.

Vers

The quick scan is split by concern. This module holds the codes and
messages, the in-flight, stream and copy counts, the sessions, what is
checked after the shutter, what the routes return, and the session's
folder (_Folder, open_picture, _unlink_in). The rest is in sibling modules:

  quick_scan_download  the ZIP download (zip_stream, counted_stream)
  quick_scan_removal   removal (remove_picture, remove_session) and the
                       removals reopened at start (reopen_interrupted_removals)
  quick_scan_usb       the copy to a USB drive (UsbSource, remove_after_usb_copy)

Every part logs under the name app.core.quick_scan.

Its tests are in backend/tests/unit (test_quick_scan*.py,
test_camera_hold.py); run them with pytest from backend/.

Version: 0.5.0
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import stat
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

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
FORMAT_UNAVAILABLE = "quick_scan_format_unavailable"
FORMAT_UNAVAILABLE_MESSAGE = ("Captua could not set the camera to JPEG, so no picture was taken. Check the camera, "
                              "then take the picture again.")
FORMAT_NOT_CHOSEN = "quick_scan_format_not_chosen"
FORMAT_NOT_CHOSEN_MESSAGE = ("Captua cannot take quick scan pictures with this camera until a capture format is "
                             "chosen for it. Only an operator or an administrator can choose it, under Format in "
                             "the camera controls of the capture screen.")


def format_refusal(reason: str) -> dict:
    """The 409 detail for a quick scan refused before the shutter for its format (CaptureFormatUnavailableError.reason)."""
    from capture.backends.errors import CaptureFormatUnavailableError

    if reason == CaptureFormatUnavailableError.NOT_CHOSEN:
        return {"code": FORMAT_NOT_CHOSEN, "message": FORMAT_NOT_CHOSEN_MESSAGE}
    return {"code": FORMAT_UNAVAILABLE, "message": FORMAT_UNAVAILABLE_MESSAGE}


NOT_DOWNLOADED = "quick_scan_not_downloaded"
NOT_DOWNLOADED_MESSAGE = "Download the pictures before you confirm that you have them."
CAPTURE_FAILED = "quick_scan_capture_failed"
CAPTURE_FAILED_MESSAGE = "The picture could not be taken. Check the cameras, then take the picture again."
CAMERA_MISSING = "quick_scan_camera_missing"
CAMERA_MISSING_MESSAGE = "This camera is not connected, or Captua does not know which side it is."
REMOVE_FAILED = "quick_scan_remove_failed"
REMOVE_FAILED_MESSAGE = "Captua could not remove every picture from the unit. Try again."
ROOT_UNKNOWN = "quick_scan_root_unknown"
ROOT_UNKNOWN_MESSAGE = ("These pictures are on a drive the unit does not use for captures now. Captua removed "
                        "nothing; ask an administrator.")
FOLDER_REFUSED = "quick_scan_folder_refused"
FOLDER_REFUSED_MESSAGE = ("The folder of these pictures is not where Captua keeps it, or cannot be read. Captua "
                          "removed nothing; ask an administrator.")
PICTURE_UNREADABLE = "quick_scan_picture_unreadable"
PICTURE_UNREADABLE_MESSAGE = "A picture of this quick scan cannot be read, so Captua cannot download them all."
CAPTURE_RUNNING = "quick_scan_capture_running"
CAPTURE_RUNNING_MESSAGE = "Captua is still taking a picture. Wait for it, then try again."

# The sessions with a capture in flight, and how many (see the module header).
_in_flight: dict = {}
_in_flight_lock = threading.Lock()


def capture_started(session_id: str) -> None:
    """Mark a capture of this session as in flight; called by the capture route before its reservation."""
    with _in_flight_lock:
        _in_flight[session_id] = _in_flight.get(session_id, 0) + 1


def capture_ended(session_id: str) -> None:
    """Clear one capture's mark; called in a `finally` once its pictures are stored or its files removed."""
    with _in_flight_lock:
        left = _in_flight.get(session_id, 0) - 1
        if left > 0:
            _in_flight[session_id] = left
        else:
            _in_flight.pop(session_id, None)


# The sessions with a ZIP stream being sent, the owner's or an administrator's, and how many (see the module header).
_streams: dict = {}
_streams_lock = threading.Lock()


def stream_started(session_id: str) -> None:
    with _streams_lock:
        _streams[session_id] = _streams.get(session_id, 0) + 1


def stream_ended(session_id: str) -> None:
    with _streams_lock:
        left = _streams.get(session_id, 0) - 1
        if left > 0:
            _streams[session_id] = left
        else:
            _streams.pop(session_id, None)


def streaming(session_id: str) -> bool:
    """Whether a ZIP of this session is being sent in this process."""
    with _streams_lock:
        return _streams.get(session_id, 0) > 0


# The sessions being copied to a USB drive, and how many copies (see the module header).
_copies: dict = {}
_copies_lock = threading.Lock()


def copy_started(session_id: str) -> None:
    with _copies_lock:
        _copies[session_id] = _copies.get(session_id, 0) + 1


def copy_ended(session_id: str) -> None:
    with _copies_lock:
        left = _copies.get(session_id, 0) - 1
        if left > 0:
            _copies[session_id] = left
        else:
            _copies.pop(session_id, None)


def copying(session_id: str) -> bool:
    """Whether a copy of this session to a USB drive holds the unit's copy slot in this process."""
    with _copies_lock:
        return _copies.get(session_id, 0) > 0


def capture_running(session_id: str) -> bool:
    """Whether a capture of this session is in flight in this process."""
    with _in_flight_lock:
        return _in_flight.get(session_id, 0) > 0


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
    from app.core.quick_scan_expiry import pending

    session = QuickScanSession(id=uuid.uuid4().hex, owner_id=user.id, owner_username=user.username,
                               root=str(root), started_at=now, last_activity_at=now, next_seq=1,
                               state="open", kept_since_capture=-pending())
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


def reserve_numbers(db: Session, session: QuickScanSession, count: int) -> tuple[list[int], int]:
    """The next `count` numbers and the capture's number, reserved in a commit of their own; 409 `quick_scan_full`.

    The session's row is locked, next_seq raised past the numbers and
    next_capture_no past the capture's number, then committed before the
    shutter. Two captures therefore never share a capture number, and
    next_seq is always past every file a capture can have written: a capture
    that fails, or a process that stops after the shutter, leaves its
    numbers used and never blocks the next capture. Numbers are never given
    twice. A session that is not open (a removal has set it `removing`) is
    refused 409 `quick_scan_removing`: the state is read under the same
    lock under which a removal sets it, so a capture that marked itself in
    flight either sees the removal here or is seen by it. A session a
    removal has already deleted is answered 404 `not_found`, as a session
    that is not the caller's is.
    """
    locked = (db.query(QuickScanSession).filter(QuickScanSession.id == session.id)
                .with_for_update().populate_existing().first())
    if locked is None:
        db.rollback()
        raise QuickScanRefused(404, NOT_FOUND, NOT_FOUND_MESSAGE)
    if locked.state != "open":
        db.rollback()
        raise QuickScanRefused(409, REMOVING, REMOVING_MESSAGE)
    first = locked.next_seq
    if first + count - 1 > MAX_PICTURES:
        db.rollback()
        raise QuickScanRefused(409, FULL, FULL_MESSAGE)
    capture_no = locked.next_capture_no
    locked.next_seq = first + count
    locked.next_capture_no = capture_no + 1
    db.commit()
    return list(range(first, first + count)), capture_no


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

def capture_folder(session: QuickScanSession) -> "_Folder":
    """The session's folder for a capture, opened (and made where missing) through the descriptor chain.

    Called before the shutter: 409 `quick_scan_root_unknown` or
    `quick_scan_folder_refused` refuses the capture with no picture taken.
    The caller closes it once the capture's files are stored or removed.
    """
    return _Folder(session, create=True)


def _carries(name: str, stem: str) -> bool:
    """Whether a file name carries a capture's stem, as app.core.capture_naming.files_carrying decides it."""
    name, stem = name.casefold(), stem.casefold()
    if not name.startswith(stem):
        return False
    rest = name[len(stem):]
    return rest.startswith(".") or rest.startswith("_c") or rest.startswith("_preview.jpg")


def _carrying_in(folder: "_Folder", path: Path) -> list:
    """The names in the session's folder that carry the stem of `path`, read through its descriptor."""
    if folder.session is None:
        return []
    stem = Path(path).stem
    return [name for name in os.listdir(folder.session)
            if name != THUMBNAILS_DIR and _carries(name, stem)]


def unlink_capture(folder: "_Folder", output_paths: list) -> None:
    """Remove, through the folder's descriptors, every file carrying the stem of one of these output paths, and its thumbnail."""
    left: list = []
    for path in output_paths:
        names = _carrying_in(folder, path)
        for name in names:
            try:
                _unlink_in(folder.session, name, left, "")
            except OSError as exc:
                logger.warning(f"Could not remove {name} after a refused quick scan capture: {exc}")
        try:
            _unlink_in(folder.thumbnails, picture_name(int(Path(path).stem)), left, THUMBNAILS_DIR)
        except (OSError, ValueError) as exc:
            logger.warning(f"Could not remove the thumbnail of {Path(path).name} after a refused capture: {exc}")
    for entry in left:
        logger.warning(f"Quick scan capture: left on the unit: {entry}")


def refuse_what_is_not_jpeg(folder: "_Folder", masters: list, output_paths: list) -> None:
    """409 `quick_scan_not_jpeg`, with every file of the capture removed, unless each camera wrote its one JPEG.

    `masters` are the paths the backend reported, `output_paths` the names
    asked for. A master with another suffix (a `.cr2`, a `.dng`), or any
    other file carrying the asked name (a `.raw` buffer, a `_preview.jpg`),
    refuses the whole capture.
    """
    for master, asked in zip(masters, output_paths):
        master, asked = Path(master), Path(asked)
        written = {name.casefold() for name in _carrying_in(folder, asked)}
        if (master.suffix.lower() not in _JPEG_SUFFIXES or master.parent != asked.parent
                or written != {master.name.casefold()}):
            unlink_capture(folder, output_paths)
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
    # The 7 days start again (app.core.quick_scan_expiry), in the transaction
    # that stores the row: the kept time since the capture starts at minus the
    # time already passed since the last accounting, and a capture clears the
    # floor a deletion left. last_capture_at is a fact for the screen.
    from app.core.quick_scan_expiry import pending

    (db.query(QuickScanSession).filter(QuickScanSession.id == session.id)
       .update({QuickScanSession.last_capture_at: image.created_at,
                QuickScanSession.kept_since_capture: -pending(), QuickScanSession.keep_floor: 0.0},
               synchronize_session=False))
    return image


def touch(db: Session, session: QuickScanSession) -> None:
    """A capture or a deletion: an UPDATE that raises the revision, sets the last activity to now and clears downloaded_at.

    Written as an explicit UPDATE, in the transaction that stores or removes
    the pictures, so it is sent whatever the row held when it was loaded.
    The collected guard rests on two statements and no lock: this UPDATE,
    and the download's mark (_mark_downloaded), which sets downloaded_at
    only while the revision is still the one read when the ZIP started. A
    capture or deletion that commits before the mark raises the revision,
    so the mark sets nothing; one that commits after the mark clears it.
    Either way a recorded download holds every picture the session has. The
    revision is a counter, so two activities within one clock tick still
    differ.
    """
    (db.query(QuickScanSession).filter(QuickScanSession.id == session.id)
       .update({QuickScanSession.revision: QuickScanSession.revision + 1,
                QuickScanSession.last_activity_at: utcnow(), QuickScanSession.downloaded_at: None},
               synchronize_session=False))
    db.expire(session)


# ---------------------------------------------------------------------------
# What the routes return
# ---------------------------------------------------------------------------

def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def image_summary(image: QuickScanImage) -> dict:
    return {"seq": image.seq, "capture_no": image.capture_no, "side": image.side, "size": image.size,
            "has_thumbnail": bool(image.thumbnail), "created_at": _iso(image.created_at)}


def session_summary(db: Session, session: QuickScanSession) -> dict:
    """The session as GET /quick-scan/session answers it: its dates, its pictures in order, their count and size.

    With `finished_at` (app.core.camera_hold.hold_summary).
    """
    from app.core.camera_hold import hold_summary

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
        **hold_summary(session),
        **expiry_summary(session),
    }


def expiry_summary(session: QuickScanSession) -> dict:
    """`expires_at` (naive UTC), `expires_after` (`capture` or `download`) and the unit's `time_zone` to show it in.

    `expires_at` is the unit's clock now plus the kept time left
    (app.core.quick_scan_expiry.time_left): the earliest the pictures can
    be removed, which the screens word as "kept at least until".

    The time zone is the unit's (app.core.timezone), named here because a
    quick-scan-only account reads no other route that gives it.
    """
    from app.core.quick_scan_expiry import expires_at

    when, after = expires_at(session)
    zone = unit_zone()
    return {"last_capture_at": _iso(session.last_capture_at), "expires_at": _iso(when), "expires_after": after,
            "time_zone": getattr(zone, "key", "UTC")}


def sessions_list(db: Session) -> dict:
    """Every session on the unit, as an administrator's list shows it: owner, dates, pictures, size, state, expiry.

    No picture is named. `owner_id` is null once the owner's account was
    deleted; `owner_username` stays. With the totals, and the unit's time
    zone to show the dates in.
    """
    from sqlalchemy import func

    figures = dict((sid, (count, size)) for sid, count, size in
                   db.query(QuickScanImage.session_id, func.count(QuickScanImage.id),
                            func.coalesce(func.sum(QuickScanImage.size), 0))
                     .group_by(QuickScanImage.session_id).all())
    sessions = db.query(QuickScanSession).order_by(QuickScanSession.started_at).all()
    rows = []
    for session in sessions:
        count, size = figures.get(session.id, (0, 0))
        rows.append({
            "id": session.id,
            "owner_id": session.owner_id,
            "owner_username": session.owner_username,
            "started_at": _iso(session.started_at),
            "downloaded_at": _iso(session.downloaded_at),
            "state": session.state,
            "count": int(count),
            "bytes": int(size),
            **expiry_summary(session),
        })
    return {"sessions": rows, "count": sum(r["count"] for r in rows), "bytes": sum(r["bytes"] for r in rows),
            "time_zone": getattr(unit_zone(), "key", "UTC")}


def any_session(db: Session, session_id: str, *, lock: bool = False) -> QuickScanSession:
    """An administrator's reading of a session of any owner: 404 when none has this id, 409 while it is removed.

    With `lock`, the row is locked until the transaction ends, as
    owned_session locks it for its owner's removals.
    """
    query = db.query(QuickScanSession).filter(QuickScanSession.id == session_id)
    if lock:
        query = query.with_for_update()
    session = query.populate_existing().first()
    if session is None:
        raise QuickScanRefused(404, NOT_FOUND, "No quick scan on this unit has this id.")
    if session.state != "open":
        raise QuickScanRefused(409, REMOVING, REMOVING_MESSAGE)
    return session


def picture_name_of(image: QuickScanImage, thumbnail: bool = False) -> Optional[str]:
    """The file name a row gives its picture or its thumbnail; None when it names none, or a name of no picture."""
    name = image.thumbnail if thumbnail else image.filename
    return name if name and _PICTURE_NAME.fullmatch(name) else None


# ---------------------------------------------------------------------------
# The session's folder, opened once and read or changed through it
# ---------------------------------------------------------------------------

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY
_NOFOLLOW_DIR = _DIR_FLAGS | os.O_NOFOLLOW


def _known_root(session: QuickScanSession) -> Optional[str]:
    """The configured projects root the session's stored root is, resolved; None when it is none of them.

    The roots are those the unit knows now (app.core.testing_space's
    _known_roots: the default root, and the storage override's when it is
    set and usable).
    """
    from app.core.testing_space_files import _known_roots

    stored = os.path.realpath(session.root)
    for root, problem in _known_roots():
        if problem is None and os.path.realpath(str(root)) == stored:
            return stored
    return None


class _Folder:
    """Descriptors of the session's folder and its thumbnails folder, each opened through the one before it.

    The stored root must be a configured root (409 `quick_scan_root_unknown`).
    It is opened as a directory; `.captua-quick-scan`, the session's folder
    and `thumbnails` are each opened relative to the one before with
    O_NOFOLLOW, so a symlink in their place is never followed (409
    `quick_scan_folder_refused`). A folder that does not exist reads as
    holding nothing: `session` or `thumbnails` is None; with `create` (a
    capture) it is made, each through its parent's descriptor. Every read and
    unlink then names a file by its descriptor, never by a path checked
    earlier.
    """

    def __init__(self, session: QuickScanSession, create: bool = False):
        root = _known_root(session)
        if root is None:
            raise QuickScanRefused(409, ROOT_UNKNOWN, ROOT_UNKNOWN_MESSAGE)
        self.root = self.base = self.session = self.thumbnails = None
        try:
            self.root = os.open(root, _DIR_FLAGS)
            self.base = self._open(QUICK_SCAN_DIR, self.root, create)
            self.session = self._open(session.id, self.base, create)
            self.thumbnails = self._open(THUMBNAILS_DIR, self.session, create)
        except OSError as exc:
            self.close()
            logger.warning(f"Quick scan {session.id}: its folder is refused ({exc!r})")
            raise QuickScanRefused(409, FOLDER_REFUSED, FOLDER_REFUSED_MESSAGE) from None

    @staticmethod
    def _open(name: str, parent: Optional[int], create: bool = False) -> Optional[int]:
        """The folder `name` in `parent`, opened with O_NOFOLLOW; with `create`, made first when it is missing."""
        if parent is None:
            return None
        try:
            return os.open(name, _NOFOLLOW_DIR, dir_fd=parent)
        except FileNotFoundError:
            if not create:
                return None
        try:
            os.mkdir(name, 0o755, dir_fd=parent)
        except FileExistsError:
            pass
        return os.open(name, _NOFOLLOW_DIR, dir_fd=parent)

    def dir_of(self, thumbnail: bool) -> Optional[int]:
        return self.thumbnails if thumbnail else self.session

    def close(self) -> None:
        for fd in (self.thumbnails, self.session, self.base, self.root):
            if fd is not None:
                os.close(fd)
        self.root = self.base = self.session = self.thumbnails = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _open_file(folder: _Folder, name: Optional[str], thumbnail: bool) -> Optional[int]:
    """A descriptor of a regular file of the folder, opened with O_NOFOLLOW; None for anything else or nothing.

    Opened with O_NONBLOCK too, so a FIFO in a picture's place cannot block
    the request in open(); fstat then refuses anything but a regular file,
    and the flag is cleared on a regular file, which is read as usual.
    """
    parent = folder.dir_of(thumbnail)
    if name is None or parent is None:
        return None
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    except OSError:
        return None
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None
    os.set_blocking(fd, True)
    return fd


def open_picture(session: QuickScanSession, image: QuickScanImage, thumbnail: bool = False):
    """The picture's or thumbnail's file, opened for reading, with its size; None when it cannot be read safely."""
    try:
        with _Folder(session) as folder:
            fd = _open_file(folder, picture_name_of(image, thumbnail), thumbnail)
    except QuickScanRefused:
        return None
    if fd is None:
        return None
    return os.fdopen(fd, "rb"), os.fstat(fd).st_size


def _unlink_in(parent: Optional[int], name: Optional[str], left: list, where: str) -> str:
    """Unlink one named regular file through its folder's descriptor: `removed`, `missing` or `left`."""
    if parent is None or name is None:
        return "missing"
    try:
        st = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return "missing"
    if not stat.S_ISREG(st.st_mode):
        left.append(f"{where}/{name}: not a regular file")
        return "left"
    os.unlink(name, dir_fd=parent)
    return "removed"
