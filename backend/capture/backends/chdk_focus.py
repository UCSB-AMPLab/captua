"""
This module deals with the focus lock of a CHDK body (ChdkFocusMixin): the
lock, its release, and the distance stored for each body in the camera
registry and restored when the body is opened again.

Its tests are in backend/tests/unit (test_chdk_focus.py); run them with
pytest from backend/.

Version: 0.5.0
"""

from . import chdk_wire
from .chdk_errors import (
    _BodyGoneError, FocusFailedError, _is_gone_from_the_bus, _name_failure,
)


# Focus lock. An A2500 has no AF/MF switch, so it autofocuses on every
# picture, and on a blank page it focuses on the scanner's glass. Spreads
# (spreadsplug/dev/chdkcamera.py, _set_focus) locked the focus with one
# script: a half-press held for a second, which focuses, then set_aflock(1).
# It set a fixed distance with a second script, which holds the half-press,
# presses the left key and sets the lock, followed 0.25 s later by
# set_focus(distance). It unlocked with set_aflock(0). The backend sends the
# same scripts.
#
# Measured on 12 November 2026 on an A2500 under CHDK 1.5.1: set_aflock,
# get_focus and get_focus_mode exist, and get_focus() answered 1489 and 1557,
# a distance in mm. At zoom step 30 the lock script took 1.4 s, get_focus()
# then answered 813, and it still answered 813 after five remote captures. A
# capture with the lock held took 3.0 s, against 3.5 s without it. Not
# measured: whether set_focus moves the lens on this model, so whether a
# restore after a restart works, and what get_focus_mode() answers. So the
# backend reads get_focus() after every lock and restore and counts the focus
# as locked only on the answer it gets.
#
# Every focus script goes through _send_lua, so it is sent only once no other
# script is running, and the backend waits for it to end before it sends the
# next. The lock and restore scripts run for over a second on the camera, so
# they have the same 15 s timeout as set_zoom. After a timeout or an error
# nothing more is sent to the body in the same operation.
_FOCUS_LOCK_LUA = (
    "press('shoot_half'); sleep(1000); release('shoot_half'); set_aflock(1);"
)
_FOCUS_RESTORE_LUA = (
    "press('shoot_half'); sleep(1000); click('left'); set_aflock(1); "
    "release('shoot_half');"
)
_FOCUS_UNLOCK_LUA = "set_aflock(0)"
_GET_FOCUS_LUA = "return get_focus()"
_FOCUS_SCRIPT_TIMEOUT_S = 15.0
# Spreads waited this long between the restore script and set_focus.
_FOCUS_RESTORE_PAUSE_S = 0.25
# How far, as a fraction of the stored distance, the distance get_focus()
# reports after a restore may differ from it and still count as restored.
# This is a first value. It has not been measured on hardware.
_FOCUS_RESTORE_TOLERANCE = 0.05


def _is_focus_distance(value):
    """True for a positive int that is not a bool: a distance in mm."""
    return type(value) is int and value > 0


def _is_stored_focus(value):
    """True for a stored focus: {"distance": mm, "zoom_step": step}.

    The same rule as CameraRegistry.is_valid_focus, which writes it; kept
    here so reading needs no registry import.
    """
    return (
        type(value) is dict
        and set(value) == {"distance", "zoom_step"}
        and _is_focus_distance(value["distance"])
        and type(value["zoom_step"]) is int
        and value["zoom_step"] >= 0
    )


class ChdkFocusMixin:
    """ChdkBackend's focus lock."""

    # ------------------------------------------------------------------
    # Focus lock
    # ------------------------------------------------------------------

    def _read_focus(self, body):
        """Ask the camera for its focus distance and return the answer as given."""
        return self._send_lua(body, _GET_FOCUS_LUA)

    def _stored_focus(self, body):
        """The focus stored for this body, as (distance, zoom_step), or None.

        A body with no identity has nothing stored, and an ambiguous one has
        an identity that another body answers to, so neither is looked up. A
        registry that cannot be opened or read is logged and treated as
        holding nothing: the camera autofocuses on every picture. A stored
        value that is not a distance and a zoom step - among them a bare
        distance, which earlier builds of this branch wrote under another
        key and which no release wrote - is ignored with a warning and
        treated as absent.
        """
        hardware_id = body.hardware_id
        if hardware_id is None or body.identity_clash:
            return None
        try:
            registry = self._registry_factory()
            entry = registry.get_camera_by_id(hardware_id) if registry else None
        except Exception as exc:
            self.logger.warning(
                f"[chdk] {body.port}: could not read the stored focus "
                f"({exc!r}); the camera autofocuses on every picture"
            )
            return None
        stored = entry.get("focus") if entry else None
        if stored is None:
            return None
        if not _is_stored_focus(stored):
            self.logger.warning(
                f"[chdk] {body.port}: the stored focus {stored!r} is not a "
                "distance and a zoom step; it is ignored and the camera "
                "autofocuses on every picture"
            )
            return None
        return stored["distance"], stored["zoom_step"]

    def _settle_focus(self, body):
        """Restore the body's stored focus, if it applies at this step.

        Called by _settle_opened_body once the lock has been released and
        the zoom settled. With nothing stored, no script is sent and the
        camera autofocuses on every picture.

        A stored focus is restored only when the camera has reported a zoom
        step (body.zoom_step, from get_zoom()) equal to the step stored with
        the distance. Otherwise nothing is sent, the focus is marked stale,
        and the stored focus is kept for an opening at that step.

        Otherwise the restore script is sent, then set_focus(distance) once
        it has returned, then get_focus(). When the camera reports a distance
        within _FOCUS_RESTORE_TOLERANCE of the stored one, the focus counts
        as locked. When it does not, or reports no positive integer, a
        warning is logged, set_aflock(0) is sent so the camera does not shoot
        at a focus nobody confirmed, focus_restore_failed is set, and the
        operation carries on; the stored focus is kept. A timeout or a wire
        failure propagates.
        """
        stored = self._stored_focus(body)
        if stored is None:
            return
        distance, step = stored
        if body.zoom_step != step:
            body.focus_stale = True
            self.logger.warning(
                f"[chdk] {body.port}: the stored focus {distance} mm was taken "
                f"at zoom step {step} and the camera reports step "
                f"{body.zoom_step}; it is not restored and the camera "
                "autofocuses on every picture"
            )
            return
        self._send_lua(body, _FOCUS_RESTORE_LUA, timeout=_FOCUS_SCRIPT_TIMEOUT_S)
        chdk_wire._sleep(_FOCUS_RESTORE_PAUSE_S)
        self._send_lua(
            body, f"set_focus({distance})", timeout=_FOCUS_SCRIPT_TIMEOUT_S
        )
        reported = self._read_focus(body)
        if (
            _is_focus_distance(reported)
            and abs(reported - distance) <= _FOCUS_RESTORE_TOLERANCE * distance
        ):
            body.focus_locked = True
            body.focus_distance = reported
            body.focus_restore_failed = False
            self.logger.info(
                f"[chdk] {body.port}: focus restored at {reported} mm "
                f"(stored {distance} mm at zoom step {step})"
            )
            return
        self.logger.warning(
            f"[chdk] {body.port}: the stored focus distance is {distance} mm "
            f"and the camera reports {reported!r} after set_focus; the lock "
            "is released and the camera autofocuses on every picture"
        )
        self._send_lua(body, _FOCUS_UNLOCK_LUA)
        body.focus_distance = None
        body.focus_restore_failed = True

    def _drop_focus_after_zoom(self, body):
        """Release the focus lock after the camera reported a new zoom step.

        Called by _set_zoom_step_once once the camera has reported a step
        other than the one before. set_aflock(0) is sent whatever the
        body's flags say, since the camera may hold a lock the backend did
        not take. The focus is marked stale when the body had a focus to
        lose: a confirmed lock, a failed restore, a focus already stale, or
        a stored focus. A body that never had one is not marked stale.
        The caller clears the stored focus. A failure of set_aflock(0)
        propagates and changes nothing on the body.
        """
        had_focus = (
            body.focus_locked is True
            or body.focus_restore_failed
            or body.focus_stale
            or self._stored_focus(body) is not None
        )
        self._send_lua(body, _FOCUS_UNLOCK_LUA)
        body.focus_locked = False
        body.focus_distance = None
        body.focus_stale = bool(had_focus)
        body.focus_restore_failed = False
        self.logger.info(
            f"[chdk] {body.port}: the zoom moved, so the focus lock is "
            "released and the stored focus cleared"
        )

    def lock_focus(self, camera_index: int) -> int:
        """Autofocus the body at this index once and lock it; see
        _lock_focus_once.

        A body that has left the bus is replaced and the request retried
        once, by _retry_once_if_gone, as for set_zoom_step. A body that left
        the bus and was not retried, or failed again, is reported as a
        FocusFailedError.
        """
        try:
            return self._retry_once_if_gone(
                camera_index, "focus lock",
                lambda expect: self._lock_focus_once(camera_index, expect),
            )
        except _BodyGoneError as gone:
            raise FocusFailedError(str(gone)) from gone

    def _lock_focus_once(self, camera_index, expect_identity=None):
        """Autofocus the body at this index once, lock it, and store the distance.

        The body is put in record mode first, which settles its zoom; the
        stored focus is not restored, since this lock replaces it. ALT mode is then asserted as a capture
        asserts it, set_aflock(0) is sent, then the lock script, and
        get_focus() is read. The lock counts only when the camera answers a
        positive integer. The registry stores the distance together with
        the zoom step the camera last reported, under the body's hardware
        id; a body with no identity, or an ambiguous one, is locked and
        nothing is stored. A body whose camera has reported no zoom step
        (body.zoom_step None) is locked and reported, and nothing is stored,
        since a restore needs the step.

        A timeout or a wire failure drops the body, and nothing more is sent
        to it. A camera that answers get_focus() with no positive integer
        ran set_aflock(1) and answered, so it is sent set_aflock(0) at once
        and holds no lock; a failure of that release drops the body. The
        body then reports no lock and no distance, and the stored focus is
        kept.

        Args:
            camera_index: Which body, as the device list numbers them.
            expect_identity: Set only for a retry; see _in_use.

        Returns:
            The distance get_focus() answered, in mm.

        Raises:
            FocusFailedError: The conversation failed, or the camera did not
                report a distance.
            _BodyGoneError: The body left the bus; lock_focus retries.
            RuntimeError: No body at the index.
        """
        with self._in_use(
            camera_index, "focus lock", refuse_unusable=False,
            expect_identity=expect_identity,
        ) as body:
            stage = "switching to record mode"
            try:
                just_sent = self._ensure_record_mode(body, restore_focus=False)
                if not just_sent:
                    stage = "entering ALT mode"
                    self._assert_alt(body)
                # A half-press while the lock is held does not focus again,
                # so any lock is released first: an earlier lock, one
                # restored by an earlier operation, or one left by a readback that failed on the wire. It
                # is sent whatever the flags say.
                stage = "releasing the focus lock"
                self._send_lua(body, _FOCUS_UNLOCK_LUA)
                stage = "locking the focus"
                self._send_lua(
                    body, _FOCUS_LOCK_LUA, timeout=_FOCUS_SCRIPT_TIMEOUT_S
                )
                stage = "reading the focus"
                reported = self._read_focus(body)
            except Exception as exc:
                self._focus_failed(body, camera_index, stage, exc)
            if not _is_focus_distance(reported):
                # The lock script ran and the camera answered, so the lock
                # nobody confirmed is released now. The stored focus is
                # kept, as when a restore fails, and focus_stale is left as
                # it was.
                self.logger.error(
                    f"[chdk] body {camera_index} ({body.port}): get_focus() "
                    f"answered {reported!r} after the lock script; the lock "
                    "is released"
                )
                try:
                    self._send_lua(body, _FOCUS_UNLOCK_LUA)
                except Exception as exc:
                    self._focus_failed(
                        body, camera_index,
                        "releasing the unconfirmed focus lock", exc,
                    )
                body.focus_locked = False
                body.focus_distance = None
                raise FocusFailedError(
                    f"{body.port}: the camera ran the focus lock script and "
                    f"answered get_focus() with {reported!r}, not a distance, "
                    "so the lock was not confirmed and has been released. "
                    "The camera autofocuses on every picture."
                )
            body.focus_locked = True
            body.focus_distance = reported
            body.focus_stale = False
            body.focus_restore_failed = False
            self.logger.info(
                f"[chdk] {body.port}: focus locked at {reported} mm"
            )
            if body.zoom_step is None:
                self.logger.info(
                    f"[chdk] {body.port}: focus distance {reported} not "
                    "stored; the camera has reported no zoom step to store "
                    "it with"
                )
            else:
                self._store_focus(body, reported, body.zoom_step, camera_index)
            return reported

    def unlock_focus(self, camera_index: int) -> None:
        """Release the focus lock of the body at this index; see
        _unlock_focus_once. Retried once for a body that left the bus, as
        lock_focus is.
        """
        try:
            return self._retry_once_if_gone(
                camera_index, "focus unlock",
                lambda expect: self._unlock_focus_once(camera_index, expect),
            )
        except _BodyGoneError as gone:
            raise FocusFailedError(str(gone)) from gone

    def _unlock_focus_once(self, camera_index, expect_identity=None):
        """Send set_aflock(0) to the body at this index and clear its focus.

        The body is put in record mode first, as for a lock, without
        restoring the stored focus. A restore that fails drops the body and
        keeps the stored focus, and a capture on that body fails the same
        way, so the unlock is how the operator removes it. Afterwards the
        camera autofocuses on every picture. The flags are cleared and the
        stored focus removed once the camera has taken set_aflock(0). A
        timeout or a wire failure drops the body and keeps the stored
        focus.

        Raises:
            FocusFailedError: The conversation failed.
            _BodyGoneError: The body left the bus; unlock_focus retries.
            RuntimeError: No body at the index.
        """
        with self._in_use(
            camera_index, "focus unlock", refuse_unusable=False,
            expect_identity=expect_identity,
        ) as body:
            stage = "switching to record mode"
            try:
                self._ensure_record_mode(body, restore_focus=False)
                stage = "unlocking the focus"
                self._send_lua(body, _FOCUS_UNLOCK_LUA)
            except Exception as exc:
                self._focus_failed(body, camera_index, stage, exc)
            body.focus_locked = False
            body.focus_distance = None
            body.focus_stale = False
            body.focus_restore_failed = False
            self.logger.info(f"[chdk] {body.port}: focus unlocked")
            self._clear_stored_focus(body)

    def _focus_failed(self, body, camera_index, stage, exc):
        """Log a failed focus conversation, drop the body, and raise.

        The conversation broke and the camera's state is unknown, so the body
        is evicted and the next scan opens it again; nothing more is sent to
        it here.
        """
        named = _name_failure(exc)
        self.logger.error(
            f"[chdk] body {camera_index} ({body.port}): {stage} failed with "
            f"{named}: {exc}"
        )
        identity = body.hardware_id
        self._evict(body, f"{stage} failed with {named}")
        error = (
            _BodyGoneError if _is_gone_from_the_bus(exc) else FocusFailedError
        )(
            f"CHDK focus lock failed on {body.port} during {stage} with "
            f"{named}: {exc}"
        )
        if isinstance(error, _BodyGoneError):
            error.identity = identity
        raise error from exc

    def _store_focus(self, body, distance, zoom_step, camera_index):
        """Write a confirmed distance and its zoom step to the registry.

        The two are written as one value, so neither is stored without the
        other. A body that is not yet registered is registered first, as for
        a zoom step. A body with no identity, or an ambiguous one, has
        nothing stored. A registry write that fails propagates.
        """
        hardware_id = body.hardware_id
        if hardware_id is None or body.identity_clash:
            self.logger.info(
                f"[chdk] {body.port}: focus distance {distance} not stored; "
                "this body has no identity of its own to store it under"
            )
            return
        registry = self._registry_factory()
        if registry is None:
            self.logger.warning(
                f"[chdk] {body.port}: focus distance {distance} not stored; "
                "the camera registry is not available"
            )
            return
        if registry.get_camera_by_id(hardware_id) is None:
            registry.register_resolved(
                hardware_id,
                {
                    "model": body.model,
                    "serial": body.serial,
                    "location": f"USB {body.port}",
                    "id": body.port,
                    "index": camera_index,
                },
                camera_index,
            )
        registry.update_focus(hardware_id, distance, zoom_step)
        self.logger.info(
            f"[chdk] {body.port}: focus {distance} mm at zoom step {zoom_step} "
            f"stored for {hardware_id}"
        )

    def _clear_stored_focus(self, body):
        """Remove the stored focus of this body from the registry.

        A body with no identity, or an ambiguous one, has nothing stored,
        and a body the registry does not know has nothing to remove; nothing
        is written for either. A registry write that fails propagates.
        """
        hardware_id = body.hardware_id
        if hardware_id is None or body.identity_clash:
            return
        registry = self._registry_factory()
        if registry is None:
            self.logger.warning(
                f"[chdk] {body.port}: stored focus not cleared; the camera "
                "registry is not available"
            )
            return
        if registry.get_camera_by_id(hardware_id) is None:
            return
        registry.clear_focus(hardware_id)
        self.logger.info(
            f"[chdk] {body.port}: stored focus cleared for {hardware_id}"
        )
