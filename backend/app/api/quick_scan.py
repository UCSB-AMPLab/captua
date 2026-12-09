"""The quick scan routes, mounted at /quick-scan: a person's own session, its capture, its pictures and their volume.

Every route is an administrator's or an operator's, and a quick-scan-only
account's (role `quick_scan`, admitted by app.core.space_routes). Starting
a session and a capture also need an administrator's or operator's quick
scan switch (RoleChecker with needs_quick_scan); a quick-scan-only account
needs none, its role being the capability; the owner reads, deletes, downloads, collects and
discards the pictures they took whether or not the switch is on now. Every route that names a session answers 404
unless the session is the caller's own (app.core.quick_scan.owned_session).
Pictures are read and removed through the session's folder opened once
with O_NOFOLLOW (app.core.quick_scan._Folder), never by a path checked
beforehand. Nothing here reads or
writes a project, volume, record, image or manifest.

* GET /session: the caller's open session, or {"session": null}.
* POST /session: start one on the active projects root; 409
  `quick_scan_session_open` while the caller has one, and the camera hold's
  refusals (app.core.camera_hold): `quick_scan_holds_cameras` while another
  person's session holds the cameras, `cameras_in_use` while another person
  did camera work in the last few minutes. Starting a session takes no
  hold: its first picture does.
* POST /session/finish: the caller finished taking pictures; their session
  no longer holds the cameras, and the pictures stay. Their next capture
  takes the hold again.
* POST /hold/release: an administrator releases whoever holds the cameras;
  the pictures stay. Answers the usernames released.
* POST /sessions/{session_id}/capture: one picture with the left or the
  right camera, or one with each ("both": numbered in reading order, the
  right camera's picture of the even/verso page first, then the left
  camera's of the odd/recto page). Which body is which camera is read from
  the roles confirmed in the camera set-up, never from the client. A repeated client_capture_id is answered from the
  pictures it stored. Carries the camera routes' activity dependencies,
  so Captua does not restart during it. Refused as a start is while
  another person holds the cameras or did camera work lately.
* GET /sessions/{session_id}/images/{seq}/thumbnail and /file.
* DELETE /sessions/{session_id}/images/{seq}: one picture.
* GET /sessions/{session_id}/download: the pictures as a ZIP, streamed.
* POST /sessions/{session_id}/collected: after a complete download only
  (409 `quick_scan_not_downloaded`); removes the pictures from the unit.
* POST /sessions/{session_id}/discard: removes them without collecting.
* GET /usb-drives: the USB drives a copy may go to, the caller's own copy
  running now, if any, and whether the unit's one copy slot is taken.
* POST /sessions/{session_id}/usb-copy: copy the pictures to a USB drive
  plugged into the unit; once every picture was written, read back with
  its stored digest and the drive unmounted, they are removed from the
  unit (app.core.usb_copy, app.core.quick_scan_usb.UsbSource).
* GET /sessions/{session_id}/usb-copy/status/{job_id}: that copy's status,
  for the person who started it only.

Where the person is. The copy writes to whatever drive is in the unit and
then removes the pictures from it, so the drive list and the start of a
copy answer only a request from the unit's own screen
(app.api.auth.request_is_local: a loopback socket peer, no forwarding
header, a loopback Host) and refuse every other with 403
`quick_scan_usb_unit_only`. A request through nginx, from any device, the
kiosk included, reaches the backend from the Docker bridge with X-Real-IP
and X-Forwarded-For set, so no header a client adds makes it local. The
kiosk's page therefore sends these two requests to the backend's loopback
address directly, with its session cookie (app.core.kiosk_cors). The
status of a copy stays readable from anywhere by the person who started
it. The download is allowed to every caller; the screen offers it on
other devices only.

Version: 0.5.0
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth import RoleChecker
from app.api.deps import get_db_dependency
from app.core import camera_hold
from app.core import quick_scan as qs, quick_scan_download, quick_scan_removal, quick_scan_usb
from app.core import unit_activity
from app.models.quick_scan import QuickScanImage
from app.models.user import User

router = APIRouter()
logger = logging.getLogger(__name__)

# Starting a session and a capture need the account's quick scan switch.
# Reading, deleting, downloading, collecting and discarding the pictures one
# already took need the role only (and the session to be one's own), so a
# switch turned off never strands them.
# The camera hold reads this check's roles and switch in SQL (app.core.camera_hold.may_take_pictures);
# tests/unit/test_camera_hold.py fails if the two disagree.
allow_quick_scan = RoleChecker(["admin", "operator"], needs_quick_scan=True)
allow_own_quick_scan = RoleChecker(["admin", "operator"])
allow_admin = RoleChecker(["admin"])
# As on the camera routes (app.api.cameras): the capture is counted as camera
# work, so a restart waits for it, and its context is marked as a camera request.
_CAMERA_BUSY = [Depends(unit_activity.tracked), Depends(unit_activity.camera_request)]

_CLIENT_CAPTURE_ID = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
# The resolution preset a quick scan asks for, as a dual page capture does by default.
RESOLUTION = "medium"


class UsbCopyBody(BaseModel):
    """The body of POST /quick-scan/sessions/{session_id}/usb-copy: a drive's name as GET /quick-scan/usb-drives gives it."""
    model_config = ConfigDict(extra="forbid")

    device: str


class CaptureBody(BaseModel):
    """The body of POST /quick-scan/sessions/{session_id}/capture."""
    model_config = ConfigDict(extra="forbid")

    cameras: Literal["both", "left", "right"] = "both"
    client_capture_id: Optional[str] = Field(default=None, pattern=_CLIENT_CAPTURE_ID)


@contextmanager
def _refusals():
    """A QuickScanRefused raised inside is answered with its status and {code, message}."""
    try:
        yield
    except qs.QuickScanRefused as refused:
        raise HTTPException(status_code=refused.status, detail=refused.detail()) from None


def _active_root():
    from capture.project_manager import projects_root
    return projects_root()


@router.get("/session")
def get_session(current_user: User = Depends(allow_own_quick_scan), db: Session = Depends(get_db_dependency)):
    session = qs.open_session_of(db, current_user)
    return {"session": qs.session_summary(db, session) if session is not None else None}


@router.post("/session", status_code=201)
def start_session(current_user: User = Depends(allow_quick_scan), db: Session = Depends(get_db_dependency)):
    camera_hold.refuse_a_quick_scan(db, current_user)
    with _refusals():
        session = qs.start_session(db, current_user, _active_root())
    return qs.session_summary(db, session)


@router.post("/session/finish")
def finish_session(current_user: User = Depends(allow_own_quick_scan), db: Session = Depends(get_db_dependency)):
    """The caller finished taking pictures: the session no longer holds the cameras; 404 without an open session."""
    session = qs.open_session_of(db, current_user)
    if session is None:
        raise HTTPException(status_code=404, detail={"code": qs.NOT_FOUND, "message": qs.NOT_FOUND_MESSAGE})
    camera_hold.finish(db, session)
    return qs.session_summary(db, session)


@router.post("/hold/release")
def release_hold(current_user: User = Depends(allow_admin), db: Session = Depends(get_db_dependency)):
    """An administrator releases the cameras held by a quick scan; the pictures stay. {"released": [usernames]}."""
    return {"released": camera_hold.release(db, current_user.username)}


# A camera's confirmed role names the page it photographs (capture.camera_roles):
# the left camera photographs the odd/recto page, role "right", and the right
# camera the even/verso page, role "left".
_ROLE_OF_CAMERA = {"left": "right", "right": "left"}


def _sides_and_indices(raw_devices: list, cameras: str) -> list:
    """[(camera, camera index)] in reading order, from the roles confirmed in the camera set-up.

    For both cameras the right camera comes first: it photographs the
    even/verso page, which is read before the odd/recto page the left
    camera photographs.

    409 `quick_scan_camera_missing` when a camera asked for has no connected
    body holding its confirmed role, or is not connected.
    """
    from app.api.cameras_devices import _get_camera_registry
    from capture.camera_roles import confirmed_role, has_identity
    from capture.service import is_camera_connected

    registry = _get_camera_registry()
    identified = [d for d in raw_devices or [] if has_identity(d)]
    records = registry.get_role_records([d["hardware_id"] for d in identified]) if registry else {}
    index_of = {}
    for device in identified:
        role = confirmed_role(records.get(device["hardware_id"]))
        if role is not None:
            index_of[role] = device.get("index")
    wanted = ("right", "left") if cameras == "both" else (cameras,)
    out = []
    for side in wanted:
        index = index_of.get(_ROLE_OF_CAMERA[side])
        if index is None or not is_camera_connected(index):
            raise qs.QuickScanRefused(409, qs.CAMERA_MISSING, qs.CAMERA_MISSING_MESSAGE)
        out.append((side, index))
    return out


def _config(camera_index: int):
    """A quick scan's configuration for one camera: the unit's settings for the body, in JPEG, with no raw."""
    from capture.camera import CameraConfig
    from capture.project_manager import default_camera_config_from_registry

    config_dict, _ = default_camera_config_from_registry(camera_index, RESOLUTION)
    config_dict.update(image_format="JPEG", raw=False, encoding="jpg")
    config = CameraConfig(**config_dict)
    config.image_format_required = True
    config.rotation_from_body = True
    return config


def _answer(db: Session, session, images: list) -> dict:
    return {"images": [qs.image_summary(i) for i in images], "session": qs.session_summary(db, session)}


@router.post("/sessions/{session_id}/capture", dependencies=_CAMERA_BUSY)
def capture(
    session_id: str,
    body: CaptureBody,
    current_user: User = Depends(allow_quick_scan),
    db: Session = Depends(get_db_dependency),
):
    """Take one picture with each camera asked for, into the caller's session.

    In order: the session is the caller's (404); a repeated
    client_capture_id is answered from its pictures; no one else holds the
    cameras (409 `quick_scan_holds_cameras`) or did camera work lately (409
    `cameras_in_use`); the active root is the
    session's (409 `quick_scan_root_changed`); the camera set-up is done
    (409 `camera_setup_needed`, as for a page) and the sides asked for have
    a camera (409 `quick_scan_camera_missing`); the session is marked as
    having a capture in flight, so volume and discard wait for it; the
    capture takes the camera hold (a finished session too); the
    numbers are reserved in a commit of their own (409 `quick_scan_full`,
    `quick_scan_removing` for a session being removed, or 404 for one a
    removal deleted), so a capture that fails or stops after the shutter
    leaves them used; the session's folder opens through the descriptor
    chain, made where missing (409 `quick_scan_root_unknown`,
    `quick_scan_folder_refused`); the storage reserve holds
    (507 `storage_reserve`). Then the shutter. A camera that could not be
    set to JPEG before its shutter refuses the capture (409
    `quick_scan_format_unavailable`, or `quick_scan_format_not_chosen` for a
    camera with no capture format to return to); a camera that fails leaves no file
    (500 `quick_scan_capture_failed`, whose `cameras` names each camera that
    failed, "left" or "right"); a file that is not the one JPEG
    asked for refuses the capture and is removed (409 `quick_scan_not_jpeg`);
    a picture whose file is gone before its row is stored fails the capture
    (500 `quick_scan_capture_failed`). Every refusal from the reservation on
    clears the in-flight mark.
    """
    from app.api.cameras_devices import _refuse_a_capture_while_camera_setup_is_needed

    with _refusals():
        session = qs.owned_session(db, current_user, session_id)
        stored = qs.stored_for_request(db, session, body.client_capture_id)
        if stored:
            return _answer(db, session, stored)
        camera_hold.refuse_a_quick_scan(db, current_user)
        qs.refuse_a_changed_root(session, _active_root())
        raw_devices = _refuse_a_capture_while_camera_setup_is_needed()
        sides = _sides_and_indices(raw_devices, body.cameras)
    # In flight from before the reservation until the pictures are stored
    # or the capture's files removed: a removal refuses the session meanwhile.
    qs.capture_started(session_id)
    try:
        # The reservation comes before the folder is opened with create, so
        # a session a removal deleted meanwhile is answered 404 and no folder
        # is made again for it. A folder refused after the reservation leaves
        # the reserved numbers used.
        with _refusals():
            # The checks that can refuse with no picture taken have passed:
            # the capture takes the camera hold (app.core.camera_hold).
            camera_hold.take(db, session)
            seqs, capture_no = qs.reserve_numbers(db, session, len(sides))
            folder = qs.capture_folder(session)
        with folder:
            return _take(db, current_user, session_id, session, sides, folder, body, seqs, capture_no)
    finally:
        qs.capture_ended(session_id)


def _take(db: Session, current_user: User, session_id: str, session, sides: list, folder, body: CaptureBody,
          seqs: list, capture_no: int):
    """The capture from the reservation on, with its numbers reserved and the session's folder opened."""
    from app.core.storage_override import refuse_below_storage_reserve
    from capture.backends.errors import CaptureFormatUnavailableError
    from capture.service import QuickScanCaptureFailed, quick_scan_capture

    directory = qs.session_dir(session)
    refuse_below_storage_reserve(directory)
    outputs = [directory / qs.picture_name(seq) for seq in seqs]
    try:
        masters = quick_scan_capture([_config(index) for _, index in sides], outputs)
    except CaptureFormatUnavailableError as exc:
        db.rollback()
        logger.warning(f"Quick scan capture refused in {session_id}: {exc}")
        raise HTTPException(status_code=409, detail=qs.format_refusal(exc.reason))
    except Exception as exc:
        db.rollback()
        logger.exception(f"Quick scan capture failed in {session_id}: {exc}")
        detail = {"code": qs.CAPTURE_FAILED, "message": qs.CAPTURE_FAILED_MESSAGE}
        if isinstance(exc, QuickScanCaptureFailed):
            # The cameras that failed, by name ("left", "right"), in reading order.
            detail["cameras"] = [sides[n][0] for n in exc.failed]
        raise HTTPException(status_code=500, detail=detail)
    with _refusals():
        qs.refuse_what_is_not_jpeg(folder, masters, outputs)
    try:
        images = [qs.store_picture(db, session, seq, capture_no, side, master, body.client_capture_id)
                  for seq, (side, _), master in zip(seqs, sides, masters)]
    except OSError as exc:
        # A picture's file was gone, or could not be read, before its row was stored.
        db.rollback()
        qs.unlink_capture(folder, outputs)
        logger.warning(f"Quick scan capture in {session_id}: a picture could not be stored: {exc!r}")
        raise HTTPException(status_code=500, detail={"code": qs.CAPTURE_FAILED, "message": qs.CAPTURE_FAILED_MESSAGE})
    qs.touch(db, session)
    try:
        db.commit()
    except IntegrityError:
        # Another request with the same client_capture_id stored its pictures first.
        db.rollback()
        qs.unlink_capture(folder, outputs)
        with _refusals():
            session = qs.owned_session(db, current_user, session_id)
        stored = qs.stored_for_request(db, session, body.client_capture_id)
        if not stored:
            raise
        return _answer(db, session, stored)
    for image in images:
        db.refresh(image)
    return _answer(db, session, images)


def _image(db: Session, user: User, session_id: str, seq: int):
    with _refusals():
        session = qs.owned_session(db, user, session_id)
    image = (db.query(QuickScanImage)
               .filter(QuickScanImage.session_id == session.id, QuickScanImage.seq == seq).first())
    if image is None:
        raise HTTPException(status_code=404, detail={"code": qs.NOT_FOUND, "message": qs.NOT_FOUND_MESSAGE})
    return session, image


def _file(session, image, thumbnail: bool = False) -> StreamingResponse:
    """The picture or its thumbnail, opened through the session's folder with O_NOFOLLOW (qs.open_picture); 404 otherwise."""
    opened = qs.open_picture(session, image, thumbnail=thumbnail)
    if opened is None:
        raise HTTPException(status_code=404, detail={"code": qs.NOT_FOUND, "message": qs.NOT_FOUND_MESSAGE})
    source, size = opened

    def chunks():
        with source:
            for chunk in iter(lambda: source.read(qs.ZIP_CHUNK), b""):
                yield chunk

    return StreamingResponse(chunks(), media_type="image/jpeg",
                             headers={"Content-Length": str(size), "Cache-Control": "no-store"})


@router.get("/sessions/{session_id}/images/{seq}/thumbnail")
def get_thumbnail(session_id: str, seq: int, current_user: User = Depends(allow_own_quick_scan),
                  db: Session = Depends(get_db_dependency)):
    session, image = _image(db, current_user, session_id, seq)
    return _file(session, image, thumbnail=True)


@router.get("/sessions/{session_id}/images/{seq}/file")
def get_file(session_id: str, seq: int, current_user: User = Depends(allow_own_quick_scan),
             db: Session = Depends(get_db_dependency)):
    session, image = _image(db, current_user, session_id, seq)
    return _file(session, image)


@router.delete("/sessions/{session_id}/images/{seq}")
def delete_image(session_id: str, seq: int, current_user: User = Depends(allow_own_quick_scan),
                 db: Session = Depends(get_db_dependency)):
    with _refusals():
        session = qs.owned_session(db, current_user, session_id, lock=True)
        quick_scan_removal.remove_picture(db, session, seq, current_user.username)
    return qs.session_summary(db, session)


@router.get("/sessions/{session_id}/download")
def download(session_id: str, current_user: User = Depends(allow_own_quick_scan),
             db: Session = Depends(get_db_dependency)):
    """The session's pictures as a ZIP, streamed; downloaded_at is set once the last byte has been handed on."""
    with _refusals():
        session = qs.owned_session(db, current_user, session_id)
        chunks = quick_scan_download.zip_stream(session)
    name = quick_scan_download.download_name(session)
    return StreamingResponse(quick_scan_download.counted_stream(session_id, chunks), media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{name}"',
                                      "Cache-Control": "no-store"})


@router.post("/sessions/{session_id}/collected")
def collected(session_id: str, current_user: User = Depends(allow_own_quick_scan),
              db: Session = Depends(get_db_dependency)):
    """The person confirms that the downloaded ZIP holds every picture: they are removed from the unit."""
    with _refusals():
        session = qs.owned_session(db, current_user, session_id, lock=True)
        if session.downloaded_at is None:
            raise qs.QuickScanRefused(409, qs.NOT_DOWNLOADED, qs.NOT_DOWNLOADED_MESSAGE)
        removed = quick_scan_removal.remove_session(db, session, "download", current_user.username)
    return {"removed": removed}


@router.post("/sessions/{session_id}/discard")
def discard(session_id: str, current_user: User = Depends(allow_own_quick_scan),
            db: Session = Depends(get_db_dependency)):
    """The pictures are removed from the unit without being collected."""
    with _refusals():
        session = qs.owned_session(db, current_user, session_id, lock=True)
        removed = quick_scan_removal.remove_session(db, session, "discard", current_user.username)
    return {"removed": removed}


def _drive(entry: dict) -> dict:
    """One offered drive, with named fields only."""
    return {"name": entry["name"], "label": entry["label"], "size": entry["size"], "fstype": entry["fstype"],
            "free_bytes": entry["free_bytes"]}


USB_UNIT_ONLY = "quick_scan_usb_unit_only"
USB_UNIT_ONLY_MESSAGE = ("Pictures are copied to a USB drive only at the unit's own screen, with the drive "
                         "plugged into the unit.")


def _refuse_unless_on_the_unit(request: Request) -> None:
    """403 `quick_scan_usb_unit_only` unless the request comes from the unit's own screen (request_is_local)."""
    from app.api.auth import request_is_local

    if not request_is_local(request):
        raise HTTPException(status_code=403, detail={"code": USB_UNIT_ONLY, "message": USB_UNIT_ONLY_MESSAGE})


def _own_copy(job, user: User) -> bool:
    from app.core.quick_scan_usb import UsbSource
    return isinstance(job.source, UsbSource) and job.source.owner_id == user.id


@router.get("/usb-drives")
def usb_drives(request: Request, current_user: User = Depends(allow_own_quick_scan)):
    """The USB drives a copy may go to (app.core.usb_drives.eligible_drives), with named fields only.

    {drives: [{name, label, size, fstype, free_bytes}], active: {session_id,
    job_id} of the caller's own copy while it holds the unit's one copy
    slot, or null, busy: whether any copy, of anyone's pictures or of a
    testing volume, holds the slot}. Nothing else about another person's
    copy is given. 403 `quick_scan_usb_unit_only` for a request that is not
    from the unit's own screen, before any drive is read.
    """
    from app.core import usb_copy_registry, usb_drives

    _refuse_unless_on_the_unit(request)

    job = usb_copy_registry.usb_copies.running()
    active = ({"session_id": job.source.session_id, "job_id": job.id}
              if job is not None and _own_copy(job, current_user) else None)
    return {"drives": [_drive(d) for d in usb_drives.eligible_drives()], "active": active, "busy": job is not None}


@router.post("/sessions/{session_id}/usb-copy", status_code=202)
def start_usb_copy(session_id: str, body: UsbCopyBody, request: Request,
                   current_user: User = Depends(allow_own_quick_scan), db: Session = Depends(get_db_dependency)):
    """Copy the caller's pictures to a USB drive on the unit, in the background; {job_id}.

    403 `quick_scan_usb_unit_only` for a request that is not from the unit's
    own screen; 404 for a session that is not the caller's, 409 `quick_scan_removing`
    while it is removed, 409 `usb_empty` for a session with no pictures;
    then app.core.usb_copy's refusals: 409 `usb_copy_busy` while another
    copy runs on the unit, 422 `usb_not_eligible` for a device not offered,
    503 `backend_restarting` while a restart is pending. The copy reports
    its result in the status; the pictures are removed only after a copy
    that wrote, verified and unmounted, and only while the session holds
    the pictures copied.
    """
    from app.core import usb_copy, usb_copy_registry

    _refuse_unless_on_the_unit(request)
    with _refusals():
        session = qs.owned_session(db, current_user, session_id)
    if db.query(QuickScanImage).filter(QuickScanImage.session_id == session.id).first() is None:
        raise HTTPException(status_code=409, detail={"code": usb_copy.USB_EMPTY,
                                                     "message": usb_copy.MESSAGES[usb_copy.USB_EMPTY]})
    source = quick_scan_usb.UsbSource(session, current_user.id)
    try:
        job = usb_copy_registry.usb_copies.start_source(db, source, body.device, current_user.username, source.folder)
    except usb_copy.UsbRefused as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail())
    return {"job_id": job.id}


@router.get("/sessions/{session_id}/usb-copy/status/{job_id}")
def usb_copy_status(session_id: str, job_id: str, current_user: User = Depends(allow_own_quick_scan)):
    """The copy's status, with named fields only (app.core.quick_scan_usb.UsbSource.answer).

    {job_id, state (queued, running, done, failed), done, total (pictures),
    bytes_done, bytes_total, error (a failure code or null), folder (the
    folder written on the drive), drive, unmounted, verified (every picture
    read back from the drive with its stored digest), removed (the pictures
    removed from the unit, or null), kept (why nothing was removed after a
    complete copy: `quick_scan_changed_during_copy`,
    `quick_scan_capture_running`, or a removal's refusal; or null)}. 404
    unless the copy is of this session and was started by the caller,
    whether or not the session still exists. The unit keeps the 20 most
    recent finished copies.
    """
    from app.core import usb_copy_registry

    job = usb_copy_registry.usb_copies.get(job_id)
    if job is None or not _own_copy(job, current_user) or job.source.session_id != session_id:
        raise HTTPException(status_code=404, detail={"code": qs.NOT_FOUND, "message": qs.NOT_FOUND_MESSAGE})
    return job.to_dict()
