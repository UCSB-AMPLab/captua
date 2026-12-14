"""
This module deals with a still capture on a CHDK body (ChdkCaptureMixin): the
shot, the JPEG or the DNG and its JPEG written to disk, the checks a picture
must pass before it is kept, and the drain that follows a refused picture.

Its tests are in backend/tests/unit (test_chdk_capture.py,
test_chdk_raw_capture.py, test_chdk_capture_once_lines.py); run them with
pytest from backend/.

Version: 0.5.0
"""

import contextlib
import inspect
import io
import struct
import time
from pathlib import Path
from typing import NamedTuple

from .base import (
    CaptureResult, IMAGE_FORMATS, normalise_camera_model,
    normalise_image_format,
)
from .errors import CaptureTimeoutError
from ..utils import atomic_write
from . import chdk_wire
from .chdk_errors import (
    _BodyGoneError, IncompleteCaptureError, _is_gone_from_the_bus,
    _name_failure,
)
from .chdk_open_settings import _record_held_exposure


# What remote capture returns, and so the only output name this backend can
# honour. The capture service picks the name and guarantees it is free; a
# name that would have to be changed here is refused rather than written
# somewhere nothing checked.
_CAPTURE_SUFFIXES = (".jpg", ".jpeg")

# The capture formats are base.IMAGE_FORMATS, where the rule is stated. On a
# CHDK body JPEG is remote capture's JPEG, and RAW+JPEG (or its old name RAW)
# is the DNG pychdk assembles from the camera's DNG header and raw data,
# saved as `<name>.dng` in place of the `.jpg` name the capture service chose
# (as the gphoto2 backend saves a `.cr2`), with the camera's own JPEG of the
# same exposure as its `_preview.jpg`. A CHDK DNG carries only a 128x96
# thumbnail, so the preview cannot come from the DNG. Any other value is
# refused, never taken as one of the two.
#
# The format is a choice per capture, not a setting on the camera. The
# settings route stores it per body here (apply_dslr_settings), and the record
# capture routes put it in the capture's CameraConfig. A CameraConfig without
# one captures a JPEG.
_IMAGE_FORMATS = IMAGE_FORMATS
_DNG_SUFFIX = ".dng"

# The first pychdk release whose shoot() takes jpeg=True, which returns the
# DNG and the JPEG of one exposure from one capture script. 0.1.3 has dng
# but not jpeg, and a unit not yet updated may still have it. Whether the installed library has it is read from the
# signature of shoot() on the body's device, which costs nothing on the wire.
_PYCHDK_DNG_VERSION = "0.1.4"

# A DNG is a TIFF file and begins with a TIFF byte-order mark and the number
# 42. pychdk refuses raw data whose length differs from the header's byte
# count; a file under _DNG_MIN_BYTES is refused here as well. A CHDK DNG
# header (1,344 bytes on an A2500) and its 128x96 RGB thumbnail come to about
# 38 KB, and the raw data of an A2500 is 24,724,224 bytes, so the limit
# refuses a file that is little more than a header and is far below any raw
# data.
_TIFF_SIGNATURES = (b"II*\x00", b"MM\x00*")
_DNG_MIN_BYTES = 1024 * 1024


# A refused picture leaves the camera's capture state unknown, so before the
# body is used again the backend drains it: it waits for any script to end,
# reads and discards remote-capture data while the camera offers any (at most
# _DRAIN_MAX_CHUNKS chunks and _DRAIN_WAIT_S seconds), and then sends
# init_usb_capture(0) to clear the camera's capture state. A body that cannot
# be drained is dropped.
_DRAIN_MAX_CHUNKS = 8
_DRAIN_WAIT_S = 10.0
_REMOTE_CAP_JPEG = 0x01
_CLEAR_CAPTURE_LUA = "init_usb_capture(0)"

# A JPEG begins with the start-of-image marker and ends with the end-of-image
# marker. The 16:53 picture began with 17920 zero bytes.
_JPEG_START = b"\xff\xd8"
_JPEG_END = b"\xff\xd9"
# The Canon maker note (EXIF tag 0x927C) carries the image file number as tag
# 0x0008, a LONG; on 12 November 2026 two consecutive A2500 pictures carried
# 1490830 and 1490831.
_EXIF_IFD = 0x8769
_EXIF_MAKE = 0x010F
_EXIF_MAKER_NOTE = 0x927C
_CANON_FILE_NUMBER = 0x0008


def _shoot_takes_jpeg(shoot):
    """True when this shoot() takes dng and jpeg, as pychdk 0.1.4 and later do."""
    try:
        parameters = inspect.signature(shoot).parameters
    except (TypeError, ValueError):
        return False
    return "dng" in parameters and "jpeg" in parameters


def _is_dng_error(exc):
    """True when exc is pychdk's DngError: the DNG parts could not be assembled.

    Looked up on the module at the time of the call, because pychdk 0.1.3 has
    no such class and the backend imports no name from the library.
    """
    dng_error = getattr(chdk_wire.pychdk, "DngError", None)
    return isinstance(dng_error, type) and isinstance(exc, dng_error)


def _dng_problem(dng):
    """Say what is wrong with a DNG from the camera, or None when it is whole."""
    if dng[:4] not in _TIFF_SIGNATURES:
        return (
            "the DNG does not begin with a TIFF signature (it begins with "
            f"{bytes(dng[:4]).hex(' ').upper()})"
        )
    if len(dng) < _DNG_MIN_BYTES:
        return (
            f"the DNG is {len(dng)} bytes, too small to hold raw data"
        )
    return None


def _canon_file_number(image):
    """The Canon image file number in a JPEG's EXIF maker note, or None.

    Pillow opens the JPEG lazily and reads only its header segments, so this
    does not decode the picture. A picture with no EXIF, one that is not from
    a Canon camera, or one whose maker note has no tag 0x0008 of type LONG
    gives None.
    """
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image)) as picture:
            exif = picture.getexif()
            make = exif.get(_EXIF_MAKE)
            note = exif.get_ifd(_EXIF_IFD).get(_EXIF_MAKER_NOTE)
            endian = getattr(exif, "endian", None) or "<"
    except Exception:
        return None
    if isinstance(make, bytes):
        make = make.decode("ascii", errors="ignore")
    if not isinstance(make, str) or not make.strip().lower().startswith("canon"):
        return None
    if not isinstance(note, bytes) or len(note) < 2:
        return None
    try:
        (count,) = struct.unpack_from(endian + "H", note, 0)
        for entry in range(count):
            offset = 2 + 12 * entry
            if offset + 12 > len(note):
                return None
            tag, kind, number, value = struct.unpack_from(
                endian + "HHII", note, offset
            )
            if tag == _CANON_FILE_NUMBER and kind == 4 and number == 1:
                return value
    except struct.error:
        return None
    return None


def _shutter_seconds(value):
    """Read a CameraConfig shutter speed as seconds, or None if it says nothing.

    CameraConfig carries the DSLR's own string ("1/250", "0.8", "30"), while
    pychdk's shoot() takes seconds and converts them to CHDK's TV96. A value
    that names no duration - "auto", "bulb", empty, unparseable, zero or
    negative - returns None, which leaves the camera on whatever it is set to
    rather than inventing an exposure for it.

    Args:
        value: CameraConfig.shutter_speed, or None.

    Returns:
        Float seconds, or None.
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in ("auto", "bulb"):
        return None
    try:
        if "/" in text:
            numerator, _, denominator = text.partition("/")
            seconds = float(numerator) / float(denominator)
        else:
            seconds = float(text)
    except (ValueError, ZeroDivisionError):
        return None
    return seconds if seconds > 0 else None


class _CaptureAsk(NamedTuple):
    """What one capture asks of a body, read from its CameraConfig and output path."""

    camera_index: int
    shutter: "float | None"
    raw: bool
    destination: Path


def _chdk_capture_ask(output_path, camera_config):
    """Read a capture's request, refusing a format or an output name CHDK cannot honour.

    Raises RuntimeError, before any body is touched, for an image_format
    that is not one of _IMAGE_FORMATS and for an output name that is not a
    JPEG's (see ChdkBackend._capture_image_once).
    """
    camera_index = getattr(camera_config, "camera_index", 0)
    shutter = _shutter_seconds(getattr(camera_config, "shutter_speed", None))
    asked = getattr(camera_config, "image_format", None)
    image_format = normalise_image_format(asked)
    if asked is not None and image_format is None:
        raise RuntimeError(
            f"A CHDK camera captures {' or '.join(_IMAGE_FORMATS)}, not "
            f"{asked}. Choose one of those for this camera."
        )
    destination = Path(output_path)
    if destination.suffix.lower() not in _CAPTURE_SUFFIXES:
        raise RuntimeError(
            f"CHDK remote capture returns a JPEG, so it cannot be saved "
            f"as {destination.suffix or 'a file with no suffix'} "
            f"({destination.name}). The camera's configured encoding and "
            "the name the capture service chose have to agree, and this "
            "backend must not choose a different one: the service checks "
            "that the name it picked is free, and a name chosen here "
            "would not have been checked."
        )
    return _CaptureAsk(
        camera_index, shutter, image_format == "RAW+JPEG", destination
    )


class ChdkCaptureMixin:
    """ChdkBackend's still capture."""

    def capture_image(
        self,
        output_path: Path,
        camera_config,
        capture_output: bool = False,
        body_identified=None,
    ) -> CaptureResult:
        """Capture one still over USB; see _capture_image_once.

        A body that has left the bus is replaced and the capture retried
        once, by _retry_once_if_gone; body_identified is then called again,
        for the body the retry holds.

        The caller's camera_config is marked awb_ignored: a CHDK body takes
        no `awb` (the Pi cameras' white balance mode), so the image's
        camera_settings row records no white balance from it
        (app.core.unit_exposure.camera_settings_columns); its white balance
        is the unit's, as the body confirmed it (_record_held_exposure). Not
        a dataclass field, so never in the manifest.
        """
        camera_config.awb_ignored = True
        camera_index = getattr(camera_config, "camera_index", 0)
        return self._retry_once_if_gone(
            camera_index, "capture",
            lambda expect: self._capture_image_once(
                output_path, camera_config, capture_output, expect,
                body_identified,
            ),
        )

    def _capture_image_once(
        self,
        output_path: Path,
        camera_config,
        capture_output: bool = False,
        expect_identity=None,
        body_identified=None,
    ) -> CaptureResult:
        """Capture one still over USB and write it to output_path.

        The picture never touches the card: CHDK's remote capture hands the
        JPEG straight down the wire (pychdk's shoot(stream=True)), which is
        both faster and one less thing to go wrong in the field. The body has
        to be in record mode for that, which is done once and remembered.

        Two fields of CameraConfig are read here: shutter speed, which may
        be left alone, and image_format (see _IMAGE_FORMATS). The white
        balance and ISO are the unit's, set on the body when it opened; after
        the shot they are written on camera_config as the body confirmed
        them (_record_held_exposure). Everything else is picamera2's and is
        ignored.

        With image_format "RAW+JPEG" the DNG is written as `<name>.dng` beside the
        name given, and the camera's JPEG of the same exposure as its
        `_preview.jpg` (app.core.paths.preview_sidecar_of), preview first;
        see _write_raw_capture.

        Args:
            output_path: Destination for the JPEG, written exactly as given,
                or the name whose suffix a DNG replaces. A name that is not
                a JPEG is refused: the capture service names a capture
                `.jpg`, and checks that name for a collision under every
                suffix (capture_name_taken).
            camera_config: CameraConfig; camera_index routes it.
            capture_output: Unused - kept for interface compatibility.
            expect_identity: See _in_use.
            body_identified: Called under the body's lock, before the
                shutter, with the hardware id of the body held; when it has
                none or another body answers to it, with None and the
                positional id _row gives it. capture.service reads the
                rotation there (project_manager.body_rotation).

        Returns:
            Tuple of (path string, None), the shape the capture service
            reads. The path is the DNG's for a RAW capture.

        Raises:
            CaptureTimeoutError: The camera never delivered the bytes.
            IncompleteCaptureError: The camera delivered a picture, or a DNG
                and its JPEG, that is not whole; nothing was written.
            RuntimeError: Anything else - a body that is refused, an output
                name or a format this backend cannot honour, or RAW asked of
                a pychdk older than _PYCHDK_DNG_VERSION.
        """
        ask = _chdk_capture_ask(output_path, camera_config)
        camera_index = ask.camera_index

        with self._in_use(
            camera_index, "capture", refuse_unusable=True,
            expect_identity=expect_identity,
        ) as body:
            if body_identified is not None:
                if body.hardware_id is not None and not body.identity_clash:
                    body_identified(body.hardware_id)
                else:
                    # The id _row gives a body with no identity of its own.
                    body_identified(None, f"{body.slug}_idx{camera_index}")
            if ask.raw and not _shoot_takes_jpeg(body.device.shoot):
                # Refused before anything is sent: the body is untouched and
                # stays open for a JPEG capture.
                raise RuntimeError(
                    f"RAW capture on {body.port} needs pychdk "
                    f"{_PYCHDK_DNG_VERSION} or later, whose shoot() returns "
                    "the DNG and the JPEG of one exposure. The installed "
                    "pychdk does not have it. Capture in JPEG, or update "
                    "pychdk."
                )
            started = time.perf_counter()
            dng, image = self._shoot_locked(body, ask, started)
            if not image or (ask.raw and not dng):
                elapsed = time.perf_counter() - started
                self.logger.error(
                    f"[chdk] body {camera_index} ({body.port}): remote capture "
                    f"returned no bytes after {elapsed:.2f}s"
                )
                # The call returned, so nothing says where the conversation
                # ended - only that a shutter was asked for and nothing came
                # back. That is the same unknown camera state as any other
                # post-wire failure, and keeping the session would hand the
                # next capture a body whose CHDK capture state nobody has
                # established. The body is dropped and the next scan opens it
                # again.
                self._evict(body, "remote capture returned no bytes")
                raise RuntimeError(
                    f"CHDK capture on {body.port} returned no image data"
                )
            master = self._save_shot_locked(body, ask, dng, image, started)
            _record_held_exposure(camera_config, body)
            return str(master), None

    def _shoot_locked(self, body, ask, started):
        """Put the body in record mode and take the picture; return (DNG or None, JPEG). Called with the body's lock held.

        A failure at any stage evicts the body and is raised: a timeout as
        CaptureTimeoutError, a DNG the library could not assemble as
        IncompleteCaptureError (_refuse_picture), a body gone from the bus
        as _BodyGoneError, anything else as RuntimeError, each naming the
        stage it happened at. `started` is the perf_counter reading the
        durations in the log lines and errors are measured from.
        """
        # The mode switch is part of the capture and fails the same way:
        # on a cold start it is the likeliest thing to time out, and it
        # has to reach the operator as a timeout rather than as a
        # generic failure.
        stage = "switching to record mode"
        try:
            just_sent = self._ensure_record_mode(body)
            if not just_sent:
                stage = "entering ALT mode"
                self._assert_alt(body)
            stage = "remote capture"
            # pychdk's shoot() sends the capture script itself, without
            # the NOKILL flag, so the status check in _script is the only
            # guard on it. shoot() returns once the data is in, and the
            # capture script can still be running then; the next script
            # sent to this body waits for it in _script.
            # A RAW capture returns a DngCapture of two bytes objects;
            # it is read by attribute, so no pychdk name is imported.
            if ask.raw:
                shot = self._script(
                    body, "the capture script",
                    lambda: body.device.shoot(
                        stream=True, dng=True, jpeg=True,
                        shutter_speed=ask.shutter,
                    ),
                )
                body.shot_at = chdk_wire._monotonic()
                return shot.dng, shot.jpeg
            jpeg = self._script(
                body, "the capture script",
                lambda: body.device.shoot(
                    stream=True, shutter_speed=ask.shutter
                ),
            )
            body.shot_at = chdk_wire._monotonic()
            return None, jpeg
        except TimeoutError as exc:
            elapsed = time.perf_counter() - started
            self.logger.error(
                f"[chdk] body {ask.camera_index} ({body.port}): {stage} timed "
                f"out after {elapsed:.2f}s ({exc})"
            )
            self._evict(body, f"{stage} timed out")
            raise CaptureTimeoutError(
                f"{body.port}: {stage} timed out after {elapsed:.1f}s"
            ) from exc
        except Exception as exc:
            raise self._shot_error_locked(
                body, ask.camera_index, stage, exc, started
            ) from exc

    def _shot_error_locked(self, body, camera_index, stage, exc, started):
        """Log and evict for a capture that failed at `stage` with anything but a timeout; return the error to raise.

        Called with the body's lock held. A DNG the library could not
        assemble is refused here instead (_refuse_picture raises).
        """
        if stage == "remote capture" and _is_dng_error(exc):
            # Every part arrived and the DNG could not be assembled
            # from them: the same state as a picture that is not
            # whole, and cleared the same way.
            self._refuse_picture(
                camera_index, body, None,
                f"its raw data could not be assembled into a DNG "
                f"({exc})",
            )
        elapsed = time.perf_counter() - started
        named = _name_failure(exc)
        self.logger.error(
            f"[chdk] body {camera_index} ({body.port}): {stage} failed "
            f"with {named} after {elapsed:.2f}s: {exc}"
        )
        # Whatever the class - a PTP response code, a pyusb transport
        # error, anything else - the conversation broke in the middle
        # and what the camera is doing now is unknown. The body is
        # dropped and the next scan opens it again.
        identity = body.hardware_id
        self._evict(body, f"{stage} failed with {named}")
        error = (
            _BodyGoneError if _is_gone_from_the_bus(exc) else RuntimeError
        )(
            f"CHDK capture failed on {body.port} during {stage} with "
            f"{named}: {exc}"
        )
        if isinstance(error, _BodyGoneError):
            error.identity = identity
        return error

    def _save_shot_locked(self, body, ask, dng, image, started):
        """Check the picture is whole, write it, and return the master's path. Called with the body's lock held.

        A DNG or a JPEG that is not whole is refused (_refuse_picture) and
        nothing is written. A RAW capture writes the JPEG as the DNG's
        preview, then the DNG (_write_raw_capture); a JPEG capture writes
        the JPEG under the name given. The time logged runs from `started`,
        the perf_counter reading taken before the shutter, until the last
        file is written.
        """
        camera_index = ask.camera_index
        problem = _dng_problem(dng) if ask.raw else None
        if problem is not None:
            self._refuse_picture(camera_index, body, dng, problem)
        problem, file_number = self._picture_problem(body, image)
        if problem is not None:
            self._refuse_picture(camera_index, body, image, problem)

        destination = ask.destination
        if ask.raw:
            master = destination.with_suffix(_DNG_SUFFIX)
            picture_path = self._write_raw_capture(master, dng, image)
            elapsed = time.perf_counter() - started
            self.logger.info(
                f"[chdk] body {camera_index} ({body.port}): remote capture "
                f"ok, DNG of {len(dng)} bytes and JPEG of {len(image)} "
                f"bytes in {elapsed:.2f}s from shutter to disk, saved as "
                f"{master.name} with {picture_path.name}"
            )
        else:
            master = picture_path = destination
            atomic_write(
                destination, lambda tmp: Path(tmp).write_bytes(bytes(image))
            )
            elapsed = time.perf_counter() - started
            self.logger.info(
                f"[chdk] body {camera_index} ({body.port}): remote capture "
                f"ok, {len(image)} bytes in {elapsed:.2f}s from shutter to "
                f"disk, saved as {destination.name}"
            )
        body.last_file_number = file_number
        self._take_model_from_picture(body, picture_path)
        return master

    def _write_raw_capture(self, master, dng, jpeg):
        """Write a RAW capture's preview and then its DNG master. Returns the preview's path.

        Each file is written atomically. The preview goes first. A failure
        writing the DNG removes the preview again and propagates, so a
        failure leaves neither file. A crash between the two leaves a lone
        `_preview.jpg`: a derived file in the sidecar directory, which
        capture_name_taken counts (so its name is not given out again) and
        the integrity check reports as a preview whose master is gone. The
        other order would leave a lone `.dng` among the masters, where it
        reads as a capture whose preview is missing, and a CHDK DNG has no
        preview of its own to make one from.
        """
        # Function-local, as in the gphoto2 backend: a module-level app
        # import from here is circular through capture.service.
        from app.core.paths import preview_sidecar_of

        preview = preview_sidecar_of(master)
        atomic_write(preview, lambda tmp: Path(tmp).write_bytes(bytes(jpeg)))
        try:
            atomic_write(master, lambda tmp: Path(tmp).write_bytes(bytes(dng)))
        except BaseException:
            with contextlib.suppress(OSError):
                preview.unlink()
            raise
        return preview

    def _picture_problem(self, body, image):
        """Say what is wrong with a picture, or None when it is whole.

        Returns (problem, file_number). problem is a plain sentence fragment
        or None; file_number is the Canon image file number read from the
        picture's EXIF, or None when it cannot be read.

        pychdk 0.1.3 keeps only a count of the chunks a capture arrived in
        (last_capture_chunks), not their sizes, seek positions or "more"
        flags, so the backend cannot check that the chunks covered the whole
        file. A picture assembled around a hole at its start begins with the
        zero bytes pychdk filled the hole with, so the start marker check
        refuses it. A hole further in, between a whole header and a whole
        tail, is not detected here.
        """
        if image[:2] != _JPEG_START:
            return (
                "it does not begin with the JPEG start marker FF D8 (it "
                f"begins with {image[:2].hex(' ').upper()}), so the camera "
                "sent it without its beginning",
                None,
            )
        if image[-2:] != _JPEG_END:
            return (
                "it does not end with the JPEG end marker FF D9, so the "
                "camera sent it without its end",
                None,
            )
        file_number = _canon_file_number(image)
        if (
            file_number is not None
            and body.last_file_number is not None
            and file_number == body.last_file_number
        ):
            return (
                f"it carries the same image file number, {file_number}, as "
                "the previous picture from this camera",
                file_number,
            )
        return None, file_number

    def _refuse_picture(self, camera_index, body, image, problem):
        """Log a picture that is not whole, drain the body, and raise.

        `image` is the refused file's bytes (a JPEG, or the DNG of a RAW
        capture), or None when the library could not assemble one. Nothing
        is written. The body is drained so that the next capture
        starts clean, or dropped when it cannot be drained. The capture is
        not retried.

        Raises:
            IncompleteCaptureError: Always.
        """
        chunks = getattr(body.device, "last_capture_chunks", None)
        received = "no file" if image is None else f"{len(image)} bytes"
        self.logger.error(
            f"[chdk] body {camera_index} ({body.port}): remote capture "
            f"refused, {problem}: {received} in {chunks} chunk(s) "
            "(pychdk 0.1.3 reports only the number of chunks); nothing was "
            "saved"
        )
        drained = self._drain_capture(camera_index, body)
        message = (
            f"The picture from {body.port} is not whole: {problem}. It was "
            "not saved. Take the picture again."
        )
        if not drained:
            message += (
                " The camera's capture state could not be cleared, so the "
                "camera was disconnected; it is opened again on the next scan."
            )
        raise IncompleteCaptureError(message)

    def _drain_capture(self, camera_index, body):
        """Clear what a refused capture left on the camera. False if it could not.

        Only requests that are not scripts are used until no script is
        running: the script status is read until no script runs (for up to
        _SCRIPT_END_WAIT_S), and remote-capture data is read and discarded
        while the camera reports any ready, at most _DRAIN_MAX_CHUNKS chunks
        and for at most _DRAIN_WAIT_S seconds. Then init_usb_capture(0) is sent through
        _script to clear the camera's capture state. A failure of any step
        drops the body.
        """
        discarded = []
        try:
            self._wait_for_no_script(body)
            chdk = body.device._chdk
            started = chdk_wire._monotonic()
            while True:
                ready, status = chdk.remote_capture_is_ready()
                if not ready:
                    break
                if (
                    len(discarded) >= _DRAIN_MAX_CHUNKS
                    or chdk_wire._monotonic() - started >= _DRAIN_WAIT_S
                ):
                    raise RuntimeError(
                        "the camera still offered capture data after "
                        f"{len(discarded)} chunks had been discarded"
                    )
                wanted = (
                    _REMOTE_CAP_JPEG if status & _REMOTE_CAP_JPEG
                    else status & -status
                )
                data, more, position = chdk.remote_capture_get_chunk(wanted)
                discarded.append((len(data), more, position))
            self._send_lua(body, _CLEAR_CAPTURE_LUA)
        except Exception as exc:
            named = _name_failure(exc)
            self.logger.error(
                f"[chdk] body {camera_index} ({body.port}): clearing the "
                f"camera's capture state failed with {named}: {exc}; "
                f"discarded chunks (size, more, seek): {discarded}"
            )
            self._evict(body, f"clearing the capture state failed with {named}")
            return False
        self.logger.warning(
            f"[chdk] body {camera_index} ({body.port}): capture state cleared; "
            f"discarded chunks (size, more, seek): {discarded}"
        )
        return True

    def _take_model_from_picture(self, body, path):
        """Set the body's model from the EXIF Model tag of the picture just saved.

        The picture names the camera better than the USB descriptors do: the
        A2500's USB product string is the generic "Canon Digital Camera". The
        tag is cleaned and passed through normalise_camera_model; a file with
        no EXIF, an unreadable file or a placeholder value changes nothing.
        The capture service reads camera_model after capture_image returns,
        so the first picture's recorded model is this one. Nothing here may
        fail the capture.
        """
        try:
            from PIL import Image

            with Image.open(path) as picture:
                raw = picture.getexif().get(0x0110)
        except Exception as exc:
            self.logger.debug(
                f"[chdk] {body.port}: no EXIF model read from {path.name}: "
                f"{exc!r}"
            )
            return
        if isinstance(raw, bytes):
            raw = raw.decode("ascii", errors="ignore")
        if not isinstance(raw, str):
            return
        model = normalise_camera_model(raw.replace("\x00", "").strip())
        if model is None:
            self.logger.debug(
                f"[chdk] {body.port}: EXIF model of {path.name} names no camera"
            )
            return
        if model != body.model:
            self.logger.info(
                f"[chdk] {body.port}: model is {model!r} by the EXIF of "
                f"{path.name} (was {body.model!r})"
            )
            body.model = model
