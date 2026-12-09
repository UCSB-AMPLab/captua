"""
This module deals with the optical zoom of a CHDK body (ChdkZoomMixin): the
step read and set on the camera, and the step stored for each body in the
camera registry.

Its tests are in backend/tests/unit (test_chdk_zoom.py); run them with
pytest from backend/.

Version: 0.5.0
"""

from .chdk_errors import (
    _BodyGoneError, _is_gone_from_the_bus, _name_failure, ZoomFailedError,
    _ZoomNotConfirmedError,
)


# Optical zoom. Measured on 12 November 2026 on an A2500 under CHDK 1.5.1:
# get_zoom_steps() returns 64, get_zoom() returns 0 at the widest, and
# set_zoom(n) moves the lens and takes one to a few seconds. Spreads, the
# earlier scanner software (spreadsplug/dev/chdkcamera.py, _set_zoom), set the
# zoom once per start with set_zoom(level) after the switch to record mode and
# refused a level at or above get_zoom_steps(). Here the step is stored per
# body in the camera registry and applied each time a body enters record mode.
#
# On the same day a second Lua script sent while an earlier one was still
# running, and commands sent to a body that had just timed out, knocked a
# camera off USB. Every zoom script runs under the body's lock and waits for
# its result before the next is sent, set_zoom has a timeout long enough for
# the lens to travel, and after a timeout or an error nothing more is sent to
# that body in the same operation.
_GET_ZOOM_STEPS_LUA = "return get_zoom_steps()"
_GET_ZOOM_LUA = "return get_zoom()"
_SET_ZOOM_TIMEOUT_S = 15.0


class ChdkZoomMixin:
    """ChdkBackend's optical zoom."""

    # ------------------------------------------------------------------
    # Optical zoom
    # ------------------------------------------------------------------

    def _read_zoom(self, body):
        """Ask the camera for its zoom step; record and return it.

        The answer is recorded as body.zoom_step when it is an int, and as
        None otherwise. Callers hold the body's lock.
        """
        answer = self._send_lua(body, _GET_ZOOM_LUA)
        body.zoom_step = answer if type(answer) is int else None
        return body.zoom_step

    def _move_zoom(self, body, step):
        """Send set_zoom(step), then read the step back.

        _send_lua waits for set_zoom to finish before it returns, and _script
        reads the script status before the read-back, so the read-back is
        never sent while set_zoom is still running. A timeout
        or an error from either script propagates and nothing more is sent.

        Raises:
            _ZoomNotConfirmedError: The camera reports another step.
        """
        self._send_lua(body, f"set_zoom({step})", timeout=_SET_ZOOM_TIMEOUT_S)
        reported = self._read_zoom(body)
        if reported != step:
            raise _ZoomNotConfirmedError(
                f"{body.port}: the lens was sent to zoom step {step} and the "
                f"camera reports step {reported}"
            )
        self.logger.info(f"[chdk] {body.port}: zoom step {step} confirmed")

    def _stored_zoom_step(self, body):
        """The zoom step stored for this body, or None.

        A body with no identity has nothing stored, and an ambiguous one has
        an identity that another body answers to, so neither is looked up. A
        registry that cannot be opened or read is logged and treated as
        holding nothing: the camera is left where its lens is.
        """
        hardware_id = body.hardware_id
        if hardware_id is None or body.identity_clash:
            return None
        try:
            registry = self._registry_factory()
            entry = registry.get_camera_by_id(hardware_id) if registry else None
        except Exception as exc:
            self.logger.warning(
                f"[chdk] {body.port}: could not read the stored zoom step "
                f"({exc!r}); the lens is left where it is"
            )
            return None
        return entry.get("zoom_step") if entry else None

    def _settle_zoom(self, body):
        """Read the zoom steps and step, and apply the stored step if any.

        Called by _settle_opened_body, after the focus lock has been
        released. The number of steps is read once per body. A camera that
        does not answer it with a positive integer gets no further zoom
        scripts, and body.zoom_step stays None. A stored step outside
        0..steps-1 is ignored with a warning. A stored step that differs
        from the current one is sent and read back; a camera that reports
        another step is logged with a warning and the operation carries on
        at the step it reports. A timeout or a wire failure propagates.

        No lock is held during the move, so none is released here. The
        stored focus is not cleared: this move restores the stored step and
        is not a zoom change, and _settle_focus compares the focus's own
        step with the step the camera reports.
        """
        stored = self._stored_zoom_step(body)
        if body.zoom_steps is None:
            answer = self._send_lua(body, _GET_ZOOM_STEPS_LUA)
            if type(answer) is not int or answer <= 0:
                self.logger.warning(
                    f"[chdk] {body.port}: get_zoom_steps() answered "
                    f"{answer!r}, not a positive integer; the zoom is not "
                    "read or set on this body"
                )
                return
            body.zoom_steps = answer
            self.logger.info(f"[chdk] {body.port}: {answer} zoom steps")
        current = self._read_zoom(body)
        if stored is None:
            return
        if type(stored) is not int or not 0 <= stored < body.zoom_steps:
            self.logger.warning(
                f"[chdk] {body.port}: the stored zoom step {stored!r} is not "
                f"between 0 and {body.zoom_steps - 1}; it is ignored and the "
                "lens is left where it is"
            )
            return
        if stored == current:
            return
        try:
            self._move_zoom(body, stored)
        except _ZoomNotConfirmedError:
            # The camera answered, so the body is in a known state; the
            # capture or preview goes on at the step it reports. A wire
            # failure or a timeout is not caught here.
            self.logger.warning(
                f"[chdk] {body.port}: the stored zoom step is {stored} and "
                f"the camera reports step {body.zoom_step} after set_zoom; "
                "carrying on at the reported step"
            )

    def set_zoom_step(self, camera_index: int, step: int) -> int:
        """Move the lens of the body at this index to a zoom step; see
        _set_zoom_step_once.

        A body that has left the bus is replaced and the request retried
        once, by _retry_once_if_gone, as for a capture and a preview: a
        camera that has just restarted is when an operator adjusts its zoom.
        A body that left the bus and was not retried, or failed again, is
        reported as a ZoomFailedError like any other failed conversation.
        """
        try:
            return self._retry_once_if_gone(
                camera_index, "zoom",
                lambda expect: self._set_zoom_step_once(camera_index, step, expect),
            )
        except _BodyGoneError as gone:
            raise ZoomFailedError(str(gone)) from gone

    def _set_zoom_step_once(self, camera_index, step, expect_identity=None):
        """Move the lens of the body at this index to a zoom step, and store it.

        The body is put in record mode first, which reads its zoom steps and
        applies any step already stored. The step is then checked against
        the range the camera reported, sent, and read back. The registry
        stores it under the body's hardware id only after the camera has
        confirmed it. A body with no identity, or an ambiguous one, is
        zoomed and nothing is stored.

        A failure on the wire - a timeout, a transport error, a script error
        - drops the body like a failed capture, and nothing more is sent to
        it. A camera that answers with another step is not dropped; the step
        it reports is recorded on the body.

        When the step the camera reports differs from the step the body had
        before, confirmed or not, the lens moved and any focus is out of
        date: _drop_focus_after_zoom sends set_aflock(0) whatever the body's
        flags say, and the stored focus is cleared, so reopening after a
        zoom change restores nothing. An unconfirmed step is then raised and
        not stored. A failure of set_aflock(0) is a failure of this method:
        the body is dropped and nothing is written to the registry. A
        registry write that fails propagates.

        Args:
            camera_index: Which body, as the device list numbers them.
            step: The zoom step, 0 at the widest.
            expect_identity: Set only for a retry; see _in_use.

        Returns:
            The step the camera confirmed.

        Raises:
            ValueError: The step is not an int in 0..zoom_steps-1. The
                message names the valid range.
            ZoomFailedError: The body has no zoom steps, the conversation
                failed, or the camera did not confirm.
            _BodyGoneError: The body left the bus; set_zoom_step retries.
            RuntimeError: No body at the index.
        """
        with self._in_use(
            camera_index, "zoom", refuse_unusable=False,
            expect_identity=expect_identity,
        ) as body:
            try:
                self._ensure_record_mode(body)
            except Exception as exc:
                self._zoom_failed(body, camera_index, "switching to record mode", exc)
            steps = body.zoom_steps
            if steps is None:
                raise ZoomFailedError(
                    f"Camera {camera_index} ({body.port}) did not report how "
                    "many zoom steps it has, so no zoom step can be set on it"
                )
            if type(step) is not int or not 0 <= step < steps:
                raise ValueError(
                    f"zoom step must be an integer from 0 to {steps - 1} on "
                    f"camera {camera_index}; got {step!r}"
                )
            previous = body.zoom_step
            not_confirmed = None
            try:
                self._move_zoom(body, step)
            except _ZoomNotConfirmedError as exc:
                not_confirmed = exc
            except Exception as exc:
                self._zoom_failed(body, camera_index, "setting the zoom", exc)
            # A focus lock taken at another step no longer holds. That is so
            # whenever the camera reports a step other than the one before,
            # whether or not it is the step asked for. A lens that stayed
            # where it was leaves the lock and the stored focus alone.
            if body.zoom_step != previous:
                try:
                    self._drop_focus_after_zoom(body)
                except Exception as exc:
                    self._zoom_failed(
                        body, camera_index, "unlocking the focus after the zoom",
                        exc,
                    )
                self._clear_stored_focus(body)
            if not_confirmed is None:
                self._store_zoom_step(body, camera_index, step)
            if not_confirmed is not None:
                raise not_confirmed
            return step

    def _zoom_failed(self, body, camera_index, stage, exc):
        """Log a failed zoom conversation, drop the body, and raise.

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
            _BodyGoneError if _is_gone_from_the_bus(exc) else ZoomFailedError
        )(
            f"CHDK zoom failed on {body.port} during {stage} with {named}: {exc}"
        )
        if isinstance(error, _BodyGoneError):
            error.identity = identity
        raise error from exc

    def _store_zoom_step(self, body, camera_index, step):
        """Write a confirmed step to the registry under the body's identity.

        A body that is not yet registered is registered first, as the
        orientation route does. A registry write that fails propagates.
        """
        hardware_id = body.hardware_id
        if hardware_id is None or body.identity_clash:
            self.logger.info(
                f"[chdk] {body.port}: zoom step {step} set and not stored; "
                "this body has no identity of its own to store it under"
            )
            return
        registry = self._registry_factory()
        if registry is None:
            self.logger.warning(
                f"[chdk] {body.port}: zoom step {step} set and not stored; "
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
        registry.update_zoom_step(hardware_id, step)
        self.logger.info(
            f"[chdk] {body.port}: zoom step {step} stored for {hardware_id}"
        )
