"""Capturing an image with the gphoto2 backend (_CaptureMixin).

capture_image resolves the capture format under the camera lock, names the
body, holds the unit's exposure and triggers the shutter; a capture that
must be JPEG sets the format back afterwards. GPhoto2Backend inherits these
methods.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

import copy
from pathlib import Path

from .base import CaptureResult, normalise_image_format
from .errors import (
    CameraNotConnectedError,
    CaptureFormatNotSetError,
    CaptureFormatUnavailableError,
    CaptureTimeoutError,
)
from .gphoto2_formats import _ptp_image_format, _set_imageformat
from .gphoto2_exposure import (
    _exposure_set_back_row,
    _exposure_targets,
    _record_held_exposure,
)
from .gphoto2_ports import _hardware_id
from .gphoto2_init import CaptureAttributionError
from . import gphoto2_init


class _CaptureMixin:
    """GPhoto2Backend's capture_image and its capture format."""

    # capture_image() takes focus_check (NEH-339); capture.service passes it
    # only to a backend class that sets this.
    supports_focus_check = True
    # capture_image() takes body_identified (NEH-404); capture.service passes
    # it only to a backend class that sets this.
    identifies_bodies_at_capture = True

    def capture_image(
        self,
        output_path: Path,
        camera_config,
        capture_output: bool = False,
        focus_check: bool = False,
        body_identified=None,
    ) -> CaptureResult:
        """Capture one image to output_path. Returns (path as str, None).

        Most CameraConfig fields (awb, vflip, lens_position, etc.) are
        picamera2-specific and are silently ignored here. The DSLR fields
        (iso, shutter_speed, aperture, image_format) are applied through
        _PTPSession.apply_dslr_config before the shutter fires.

        The capture's format, resolved under the camera lock: a format the
        configuration names, when the session holds a stored format for the
        body (session.stored_format, for a body whose identity is known); the
        stored format, when the configuration names none; otherwise none, and
        the camera's own format is left as it is. A named format is written
        only when a stored one is held, because only then does the next
        capture without a named format set the camera back. When none is
        held the named format is not written, one line is logged at INFO,
        and the capture is taken in whatever the camera holds, with nothing
        checked (_check_produced_format gets no intended format).

        A configuration with image_format_required set (a quick scan) is
        taken in its named format: after the body is identified, the
        camera's imageformat is read. When the camera holds the required
        value nothing is written. Otherwise the body must have an identity
        and a stored format, the camera's value adopted first when
        _adopt_format accepts it (_require_stored_format_locked); then the
        required value is written (_require_format_locked) and, once the
        capture is over, on every path, the value read is written back
        (_set_format_back_locked). CaptureFormatUnavailableError is raised
        before the shutter, with nothing written, when the value cannot be
        read or the body has no stored format to return to, and after
        writing the value read back when the camera refuses the required
        one. A capture without the flag runs none of this.

        Why a volume capture cannot silently come out in the required
        format: the camera holds it where the registry stores another only
        between a write-back that did not succeed and the next session open.
        Every such write-back, a shutter whose session closed itself
        included, leaves the session closed and dropped, so the next capture
        opens a new one, and every open sets the stored format
        (_set_stored_format_at_open), which the precondition guarantees
        exists. The row capture_format_restore_failed is written to the
        system log once the lock is released. Nothing is kept in the
        process, so a restart changes none of this. When the camera refuses
        the stored value at that open, _set_stored_format_at_open logs a
        warning and leaves imageformat_set at None, so the next capture
        writes the stored format again.

        A configuration with stored_format_required set (a page, a retake, a
        colour card shot) is taken only in the format stored for the body
        (_resolve_format_locked): a body whose identity is ambiguous is
        refused (one that answered no serial is taken in the format the
        camera holds), a body identified since its session opened has its
        stored format read, and the stored format is written when the
        session has not set it; a camera that refuses it refuses the
        capture. CaptureFormatNotSetError is raised then, before the
        shutter, with nothing written to disk. A capture without the flag
        (a test capture, the focus check) goes on after a refused write,
        which apply_dslr_config logs, and _check_produced_format logs the
        other file type as a capture_format_mismatch and keeps the file, as
        for a body whose format was changed on its own menu.

        When some exposure setting has a target (_exposure_targets: the
        value camera_config carries, else the unit's choice the session took
        at open), the camera's exposure is read once more after
        apply_dslr_config and before the shutter
        (_PTPSession.hold_unit_exposure), so a value changed on the body's
        own dial or menu while the session stayed open is set back. That is
        one more settings fetch per such capture; a capture with no target
        makes none. The values the camera
        held then are put on the caller's camera_config, for the image's
        camera_settings row and the manifest, None for a setting whose value
        on the camera is not known, which is also named in the caller's
        camera_config.exposure_unread. The caller's camera_config is also
        marked awb_ignored, on every capture. When something was found
        changed, one system log row (capture_exposure_set_back, or
        capture_exposure_not_set_back when a value could not be set back
        and the capture went on with the camera's own) is written once the
        lock is released, whether or not the capture then succeeded.

        Args:
            output_path: Destination path for the captured JPEG.
            camera_config: CameraConfig (camera_index used for routing).
            capture_output: Unused - kept for interface compatibility.
            focus_check: One trigger attempt and a _FOCUS_CHECK_DEADLINE_S
                deadline after an accepted trigger
                (see _PTPSession.capture). False uses the exposure-sized deadline.
            body_identified: Called once under the camera lock, before the
                shutter, with the hardware id of the body the open session
                holds (_body_hardware_id); when that identity is unknown or
                ambiguous, with None and the positional id the device rows
                give such a body at this index. capture.service reads the
                rotation there (project_manager.body_rotation).

        Returns:
            (path, None): the saved image file's path as a string (`.cr2`
            when the body shoots RAW), and no metadata.

        Raises:
            RuntimeError: If the capture fails, a timeout included.
            CaptureFormatUnavailableError: For a required format that could
                not be set, or with no stored format to return to (its
                `reason`); nothing was captured.
            CaptureFormatNotSetError: For a capture that requires its stored
                format, on a body whose identity is ambiguous or a camera that
                refuses the format (its `code`); nothing was captured.
        """
        camera_index = getattr(camera_config, "camera_index", 0)
        lock = self._get_camera_lock(camera_index)
        # The system log row for a format that was not set back, written
        # once the lock is released, whether or not the capture succeeded.
        not_set_back = []
        # The same for an exposure found changed on the camera.
        exposure_rows = []
        requested = camera_config
        # A DSLR takes no `awb` (the Pi cameras' white balance mode), so its
        # default is not what this capture was taken with: the image's
        # camera_settings row records no white balance from it
        # (app.core.unit_exposure.camera_settings_columns). Not a dataclass
        # field, so never in the manifest.
        requested.awb_ignored = True
        # Set by this capture's exposure check, when it makes one.
        requested.exposure_unread = []

        try:
            with lock:
                session = self._open_session_for_capture_locked(camera_index)
                self._identify_body_locked(camera_index, session, body_identified)
                if getattr(session, "_exposure_unread", False) is True:
                    self._settle_exposure_at_open(camera_index, session, fresh=True)
                camera_config, intended, stored = self._resolve_format_locked(
                    camera_index, session, camera_config
                )
                set_back = None
                if getattr(camera_config, "image_format_required", False) is True:
                    set_back = self._require_format_locked(
                        camera_index, session, intended, not_set_back
                    )
                try:
                    result, mismatch = self._shoot_locked(
                        camera_index, session, camera_config, stored, intended,
                        requested, exposure_rows, output_path, focus_check,
                    )
                except BaseException as exc:
                    self._abandon_capture_locked(camera_index, session, exc, set_back, not_set_back)
                    raise
                if set_back is not None:
                    interrupted = self._set_format_back_locked(
                        camera_index, session, set_back, not_set_back
                    )
                    if interrupted is not None:
                        raise interrupted
        finally:
            for row in not_set_back:
                self._record_format_not_set_back(camera_index, row)
            for row in exposure_rows:
                self._record_exposure_set_back(camera_index, row)
        if mismatch is not None:
            self._record_format_mismatch(camera_index, lock, session, mismatch)
        return result

    def _open_session_for_capture_locked(self, camera_index: int):
        """The session capture_image takes its picture with. Called with the camera lock held.

        CameraNotConnectedError is raised as it is; any other Exception
        has its camera log lines written first.
        """
        try:
            return self._get_or_open_session(camera_index)
        except CameraNotConnectedError:
            raise
        except Exception as exc:
            self._write_camera_log_lines(camera_index, None, exc)
            raise

    def _shoot_locked(self, camera_index: int, session, camera_config, stored, intended,
                      requested, exposure_rows, output_path, focus_check):
        """Apply the configuration and fire the shutter for capture_image; return (result, mismatch).

        Called with the camera lock held. result is capture_image's return
        value; mismatch is _check_produced_format's finding.
        """
        if stored is None:
            session.apply_dslr_config(camera_config)
        else:
            session.apply_dslr_config(camera_config, image_format=stored)
        if _exposure_targets(camera_config, getattr(session, "exposure_wanted", None)):
            self._hold_unit_exposure_locked(
                camera_index, session, camera_config, requested, exposure_rows
            )
        if focus_check:
            elapsed, actual_path = session.capture(output_path, focus_check=True)
        else:
            elapsed, actual_path = session.capture(output_path)
        self.logger.info(
            f"[gphoto2] Camera {camera_index}: captured {actual_path.name} "
            f"in {elapsed:.2f}s"
        )
        # The session works, so any run of failed preview polls at
        # this index is over.
        self._end_preview_failure_run_at(
            camera_index, self._preview_attempt()[0]
        )
        mismatch = self._check_produced_format(
            camera_index, session, intended, actual_path
        )
        return (str(actual_path), None), mismatch

    def _abandon_capture_locked(self, camera_index: int, session, exc, set_back, not_set_back) -> None:
        """Close the session after capture_image's shot raised exc. Called with the camera lock held.

        The camera log lines of an Exception are written before the close,
        while the session's identity is at hand, and a required format is
        set back. A libgphoto2 error, a timeout or an attribution error is
        raised as _raise_capture_failure's error; otherwise this returns and
        the caller raises exc.
        """
        if isinstance(exc, Exception):
            self._write_camera_log_lines(camera_index, session, exc)
        if set_back is not None:
            # Never raises: the capture's own error is the one raised.
            self._set_format_back_locked(
                camera_index, session, set_back, not_set_back, close=False
            )
        try:
            self._close_session(camera_index)
        except BaseException:
            pass
        if isinstance(exc, (gphoto2_init.gp.GPhoto2Error, CaptureTimeoutError, CaptureAttributionError)):
            self._raise_capture_failure(camera_index, exc)

    def _hold_unit_exposure_locked(self, camera_index: int, session, applied, requested, rows) -> None:
        """Set back an exposure changed on the camera and record what the camera holds. Called with the camera lock held.

        `applied` is the configuration apply_dslr_config took (a copy when
        _capture_format_locked cleared its format), `requested` the caller's,
        which gets the values held (_record_held_exposure). The system log row
        for a change found is added to `rows`, for the caller to write once the
        lock is released.
        """
        found = session.hold_unit_exposure(applied)
        _record_held_exposure(requested, found.held)
        # The same values, by setting, for a caller that keeps its own record
        # of the camera's settings (a colour card shot, app.core.colour_card).
        # Not a dataclass field, so never in the manifest.
        requested.exposure_held = dict(found.held)
        if found.changed:
            rows.append(_exposure_set_back_row(camera_index, found))

    def _record_exposure_set_back(self, camera_index: int, row) -> None:
        """Write the system log row for an exposure found changed on the camera; called after the camera lock is released.

        The values were set back, or named unconfirmed, before the shutter,
        so a row that cannot be written changes nothing on the camera: an
        Exception is logged as a warning, and anything else is raised.
        """
        try:
            self._system_log(**row)
        except Exception as exc:
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: the system log row for an exposure "
                f"changed on the camera was not written ({exc!r})"
            )

    def _identify_body_locked(self, camera_index: int, session, body_identified) -> None:
        """Hand body_identified the hardware id of the body the session holds. Called with the camera lock held.

        When that identity is unknown or ambiguous, it is called with None
        and the positional id the device rows give such a body.
        """
        if body_identified is None:
            return
        identity = self._body_hardware_id(camera_index, session)
        if identity is not None:
            body_identified(identity)
        else:
            # The id the device rows give a body with no usable identity.
            body_identified(
                None, _hardware_id(session.model, f"idx{camera_index}")
            )

    def _resolve_format_locked(self, camera_index: int, session, camera_config):
        """_capture_format_locked's result, with a capture that requires its stored format refused when it cannot have it.

        Called with the camera lock held, before the shutter. A
        configuration with stored_format_required set (a page, a retake, a
        colour card shot) is refused on a body whose identity is ambiguous;
        a body's stored format is read when the session has not read it for
        that identity
        (_read_stored_format_for_capture_locked), and then the camera set to
        the intended format (_set_required_format_locked). Either raises
        CaptureFormatNotSetError, with nothing written to disk.
        """
        required = getattr(camera_config, "stored_format_required", False) is True
        if required:
            self._read_stored_format_for_capture_locked(camera_index, session)
        resolved = self._capture_format_locked(camera_index, session, camera_config)
        if required:
            self._set_required_format_locked(camera_index, session, resolved[1])
        return resolved

    def _read_stored_format_for_capture_locked(self, camera_index: int, session) -> None:
        """Make sure the session holds the stored format of the body it has now; refuse a body whose identity is ambiguous.

        Called with the camera lock held. A body that answered a serial but
        has no identity (its serial is pinned at another index, cached for
        another port, or not the one pinned here) has a stored format that
        cannot be read, so the capture is refused (CaptureFormatNotSetError,
        BODY_UNKNOWN). A body that answered no serial has nothing stored
        under it and is taken in the format the camera holds, as before. A
        body identified after its session opened has its stored format read
        and set now, as list_devices does when it learns a serial
        (_set_stored_format_when_identified).
        """
        hardware_id = self._body_hardware_id(camera_index, session)
        if hardware_id is None:
            if not (getattr(session, "serial", "") or ""):
                return
            reason = "the body's identity is ambiguous, so its stored capture format cannot be read"
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: a capture that must be in its stored format "
                f"was refused before the shutter: {reason}"
            )
            raise CaptureFormatNotSetError(CaptureFormatNotSetError.BODY_UNKNOWN, camera_index, reason)
        if getattr(session, "stored_format_of", None) != hardware_id:
            self._set_stored_format_when_identified(camera_index, session)

    def _set_required_format_locked(self, camera_index: int, session, intended) -> None:
        """Set the camera to the format a capture must have; refuse the capture when the camera refuses it.

        Called with the camera lock held, before apply_dslr_config, which
        then finds the format set and writes nothing. With no intended
        format (nothing stored for the body and none the camera's value
        adopted) nothing is set and nothing is refused. The format is
        written only when the session has not set it already; a camera that
        refuses it refuses the capture (CaptureFormatNotSetError, NOT_SET),
        and the next capture writes it again.
        """
        if intended is None:
            return
        widget = _ptp_image_format(intended)
        if getattr(session, "imageformat_set", None) == widget:
            return
        name = normalise_image_format(intended) or intended
        if _set_imageformat(session, widget):
            self.logger.info(f"[gphoto2] Camera {camera_index}: capture format {name} set before the capture")
            return
        reason = f"the camera refused imageformat={widget!r}"
        self.logger.warning(
            f"[gphoto2] Camera {camera_index}: a capture that must be {name} was refused "
            f"before the shutter: {reason}"
        )
        raise CaptureFormatNotSetError(CaptureFormatNotSetError.NOT_SET, camera_index, reason)

    def _capture_format_locked(self, camera_index: int, session, camera_config):
        """Resolve a capture's format; return (the config to apply, the intended format, the stored format).

        Called with the camera lock held. The intended format is the one
        the configuration names, else the one stored for the body the open
        session holds. A named format with none stored is not applied: it
        is logged, and a copy of the configuration without it is returned,
        with no intended format. A configuration with image_format_required
        set keeps its format either way (_require_format_locked).
        """
        intended = getattr(camera_config, "image_format", None)
        stored = None
        if self._body_hardware_id(camera_index, session):
            stored = getattr(session, "stored_format", None)
        if intended is None:
            return camera_config, stored, stored
        if stored is None and getattr(camera_config, "image_format_required", False) is not True:
            # Nothing would set the camera back after this capture, so the
            # explicit format is not written and nothing is checked.
            self.logger.info(
                f"[gphoto2] Camera {camera_index}: the capture's format "
                f"{normalise_image_format(intended) or intended} was not applied: "
                "the session holds no stored format for this body, so the "
                "capture is taken in the format the camera holds"
            )
            camera_config = copy.copy(camera_config)
            camera_config.image_format = None
            return camera_config, None, None
        return camera_config, intended, stored

    def _require_format_locked(self, camera_index: int, session, intended, not_set_back):
        """Set the camera to a capture's required format before the shutter; return the value to set back, or None.

        Called with the camera lock held, for a configuration with
        image_format_required set (a quick scan, in JPEG). The camera's
        imageformat widget is read; when it already holds the required
        value nothing is written and None is returned. Otherwise, before
        anything is written, the body must have a stored format to return
        to (_require_stored_format_locked); then the required value is
        written and the value read is returned, for _set_format_back_locked
        to write once the capture is over. Nothing is written to the stored
        format here.

        CaptureFormatUnavailableError is raised, before the shutter, when
        the widget cannot be read (UNAVAILABLE), when the body has no stored
        format to return to (NOT_CHOSEN), and when the camera refuses the
        required value (UNAVAILABLE); in the last case the value read is
        written back first (_set_format_back_locked, which closes and drops
        the session when that write does not succeed).
        """
        widget = _ptp_image_format(intended)
        name = normalise_image_format(intended) or intended
        held = session._get_config("imageformat")
        if held is None:
            self._refuse_format(camera_index, name, "the camera's imageformat could not be read")
        if held == widget:
            # The camera holds it, so apply_dslr_config need not write it.
            session.imageformat_set = widget
            return None
        self._require_stored_format_locked(camera_index, session, name, held)
        if not _set_imageformat(session, widget):
            self._refuse_format(
                camera_index, name, f"the camera refused imageformat={widget!r}",
                lambda: self._set_format_back_locked(camera_index, session, held, not_set_back),
            )
        self.logger.info(
            f"[gphoto2] Camera {camera_index}: imageformat set to {widget!r} for a capture "
            f"that must be {name}; the camera held {held!r}"
        )
        return held

    def _require_stored_format_locked(self, camera_index: int, session, name, held) -> None:
        """Make sure the body has a stored format before a required one is written; refuse otherwise.

        Called with the camera lock held, with `held` the imageformat value
        just read. The stored format is what every session open sets on the
        camera (_set_stored_format_at_open), so it is what puts the camera
        back when a write-back after the capture does not succeed. A body
        with an identity and nothing stored has the value it holds adopted
        first, through _adopt_format, as its next open would have done.
        CaptureFormatUnavailableError (NOT_CHOSEN) is raised for a body with
        no identity, and for one whose value is not adopted.
        """
        hardware_id = self._body_hardware_id(camera_index, session)
        if hardware_id is None:
            self._refuse_format(
                camera_index, name,
                "the body has no identity, so no capture format can be stored for it",
                reason=CaptureFormatUnavailableError.NOT_CHOSEN,
            )
        if getattr(session, "stored_format", None) is not None:
            return
        # _adopt_format adopts the value read at open; the value now is the one to adopt.
        session.opened_imageformat = held
        adopted = self._adopt_format(camera_index, session, hardware_id)
        if adopted is None:
            self._refuse_format(
                camera_index, name,
                f"no capture format is stored for the body and the camera's imageformat={held!r} "
                "is not one Captua adopts",
                reason=CaptureFormatUnavailableError.NOT_CHOSEN,
            )
        session.stored_format = adopted
        if _ptp_image_format(adopted) == held:
            session.imageformat_set = held

    def _refuse_format(self, camera_index: int, name, problem: str, before_raising=None,
                       reason=CaptureFormatUnavailableError.UNAVAILABLE):
        """Log and raise CaptureFormatUnavailableError for a required format; before_raising runs between the two."""
        self.logger.warning(
            f"[gphoto2] Camera {camera_index}: a capture that must be {name} was refused "
            f"before the shutter: {problem}"
        )
        if before_raising is not None:
            before_raising()
        raise CaptureFormatUnavailableError(f"Camera {camera_index}: {problem}", reason=reason)

    def _set_format_back_locked(self, camera_index: int, session, held, not_set_back, close: bool = True):
        """Write back the imageformat value the camera held before a capture that required another.

        Called with the camera lock held, on every path once the required
        value was written. Never raises. The write is tried only on a live
        session (one that _close_failed_capture has not closed). When it
        does not succeed, for whatever reason, the session is closed and
        dropped from the cache with its port claim released
        (_close_session; a caller passing close=False does that itself), so
        that the next open sets the stored format, an error is logged, and
        the system log row is added to `not_set_back`, for the caller to
        write once the lock is released.

        Returns a BaseException that is not an Exception (an interrupt)
        raised by the write, for a caller with no error of its own to raise
        it once the session is closed; otherwise None.
        """
        done, interrupted = False, None
        if getattr(session, "_cam", None) is not None:
            try:
                done = _set_imageformat(session, held)
            except Exception as exc:
                self.logger.warning(
                    f"[gphoto2] Camera {camera_index}: writing imageformat={held!r} back raised {exc!r}"
                )
            except BaseException as exc:
                interrupted = exc
        if done:
            self.logger.info(f"[gphoto2] Camera {camera_index}: imageformat set back to {held!r}")
            return None
        stored = getattr(session, "stored_format", None)
        detail = (
            f"camera {camera_index} held imageformat={held!r} before a capture that had to be "
            "JPEG and could not be set back to it; the session was closed and dropped, so the "
            f"next session open sets the stored format {stored}"
        )
        if close:
            try:
                self._close_session(camera_index)
            except BaseException:
                pass
        self.logger.error(f"[gphoto2] Camera {camera_index}: {detail}")
        not_set_back.append({
            "level": "ERR",
            "action": "capture_format_restore_failed",
            "subject": f"camera {camera_index}",
            "detail": detail,
        })
        return interrupted

    def _record_format_not_set_back(self, camera_index: int, row) -> None:
        """Write the system log row for a format that was not set back; called after the camera lock is released.

        The session is closed already. When the row cannot be written, an
        Exception is logged as a warning, and anything else is raised.
        """
        try:
            self._system_log(**row)
        except Exception as exc:
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: the system log row for a capture "
                f"format that was not set back was not written ({exc!r})"
            )

    def _record_format_mismatch(self, camera_index: int, lock, session, mismatch) -> None:
        """Write the system log row for a capture whose format was not the one intended.

        Called after the camera lock is released. When the row cannot be
        written, the session the capture used is closed under the lock if
        it is still the one at the index; an Exception is then logged as a
        warning, and anything else is raised.
        """
        try:
            self._system_log(**mismatch)
        except BaseException as exc:
            with lock:
                if self._sessions.get(camera_index) is session:
                    try:
                        self._close_session(camera_index)
                    except BaseException:
                        pass
            if not isinstance(exc, Exception):
                raise
            self.logger.warning(
                f"[gphoto2] Camera {camera_index}: the system log row for a "
                f"capture format mismatch was not written ({exc!r})"
            )

    def _raise_capture_failure(self, camera_index: int, exc: Exception):
        """Report a typed capture failure after its session and claim are closed."""
        reason = "capture timed out" if isinstance(exc, CaptureTimeoutError) else "capture failed"
        self.logger.error(f"[gphoto2] Camera {camera_index}: {reason}: {exc}; session closed")
        if isinstance(exc, CaptureAttributionError):
            raise RuntimeError(str(exc)) from exc
        raise RuntimeError(f"DSLR capture failed: {exc}") from exc
