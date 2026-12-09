"""Live preview with the gphoto2 backend (_PreviewMixin).

A preview frame comes from the open session; a failed frame is tried once
more, and a session whose frames have all failed for a run that spans
_ROUTINE_SCAN_MIN_S is closed (_due_preview_run). GPhoto2Backend inherits
these methods.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

import time

from .base import preview_request
from .errors import CameraNotConnectedError, PreviewFrameFailedError
from . import gphoto2_init, gphoto2_ports, gphoto2_ptp_session


# A failed live-preview frame is tried once more, after this pause with the
# camera lock released. The pause lets a capture already waiting on the lock
# take it first; a frame normally comes back in ~30 ms, so this is a few
# frames' worth of time, not a wait the operator sees.
_PREVIEW_RETRY_DELAY_S = 0.1

# Two failed preview polls belong to the same run of failures only when the
# second comes within this many seconds of the first. The capture screen polls
# every 2 s and the dashboard every 2.5 s, so a dead session polled by either
# fails well inside it; a poller as slow as once per _ROUTINE_SCAN_MIN_S still
# keeps its run together, with the rest of the bound as room for a poll
# delayed behind a capture on the lock. A failure after a longer silence
# starts a new run, so an old failure cannot close a session at once.
_PREVIEW_FAILURE_GAP_S = 2 * gphoto2_ports._ROUTINE_SCAN_MIN_S

# The one assumption the record of a session's failed preview attempts makes
# about timing: a failure whose record arrives after the record of a failure
# that started more than _PREVIEW_FAILURE_HORIZON_S after it may be dropped
# and then cannot join its run. Nothing between a failed frame call and its
# record takes that long. The poll pauses _PREVIEW_RETRY_DELAY_S before its
# retry and, when the port's device node has gone, re-detects the bus first;
# before recording it waits for _map_lock, which a bus scan holds for the
# length of the scan (gp.Camera.autodetect(), tens of milliseconds as
# measured on the bench, with no deadline of its own), and reads the device
# node.
_PREVIEW_FAILURE_HORIZON_S = 600.0

# The record keeps the failures that started no more than this long before
# the newest one. Once a run is found to span the window the record keeps it
# found (_note_preview_failure), so dropping a failure only matters to a run
# not yet found. Such a run has a stretch that spans the window and lasts less
# than _ROUTINE_SCAN_MIN_S + _PREVIEW_FAILURE_GAP_S: from its first failure
# to the first that is _ROUTINE_SCAN_MIN_S or more after it. When the last of
# that stretch's failures is recorded, every failure recorded before it
# started no more than _PREVIEW_FAILURE_HORIZON_S after it, unless the
# assumption above fails, so within this bound of every failure in the
# stretch: none of them has been dropped, and the stretch is found.
_PREVIEW_FAILURES_KEPT_S = (
    _PREVIEW_FAILURE_HORIZON_S + gphoto2_ports._ROUTINE_SCAN_MIN_S + _PREVIEW_FAILURE_GAP_S
)


# No ordering of two clients can close a session early or keep it open late:
# attempts and successes are numbered under the camera lock, the decision is
# made afresh each time from the failed attempts after the latest success,
# placed at their start times rather than when they were recorded, it holds
# when some chain of them spans the window, which adding a failure can only
# make true and dropping an old one does not undo, so the order in which they
# are recorded does not change it, and every acquisition for a preview
# attempt, the retry's included, closes a due session before using it.
def _due_preview_run(failures) -> "tuple[float, float] | None":
    """Start times of the first and last failure of a run that spans the window, or None.

    failures holds (attempt number, start time) pairs in any order. A run is
    a chain of failures, sorted by start time, each within
    _PREVIEW_FAILURE_GAP_S of the one before; the session is due to be
    closed when some run spans _ROUTINE_SCAN_MIN_S or more.
    """
    starts = sorted(start for _, start in failures)
    first = starts[0]
    for earlier, later in zip(starts, starts[1:]):
        if later - earlier > _PREVIEW_FAILURE_GAP_S:
            first = later
        elif later - first >= gphoto2_ports._ROUTINE_SCAN_MIN_S:
            return first, later
    return None


class _PreviewMixin:
    """GPhoto2Backend's live preview."""

    @preview_request()
    def capture_preview(self, camera_index: int) -> bytes:
        """Return a live-preview JPEG frame from the camera.

        Uses the same persistent PTP session as full captures so there is no
        reconnect overhead. The first frame takes ~1.3s (camera warms up video
        subsystem); subsequent frames are ~30ms at ~33 fps.

        The per-camera lock serialises preview and full-capture calls so they
        never interleave on the same session. Once a scan has completed, no
        bus scan is made while it is held: the session is resolved with
        _get_or_open_session(may_scan=False), against the published map only.

        A Canon body can fail one frame ([-1] Unspecified error) and serve the
        next, so a failed frame does not close the session. It is tried once
        more, after _PREVIEW_RETRY_DELAY_S with the lock released, and only if
        the lock is free then: a capture waiting on the lock goes first and
        this poll is reported as failed. Before the retry, a port whose usbfs
        node has gone (_port_node_exists) sends the map through a re-detect,
        as is_camera_connected() would, with the lock released; the session
        is then resolved again, which closes it if the published map no
        longer backs it and raises when the index is gone
        (CameraNotConnectedError) or holds another body (CameraIdentityError).

        Every exit at which no frame was obtained - a retry skipped for a
        busy lock, a re-detect that raised gp.GPhoto2Error, a retried frame
        that failed - goes through _raise_no_frame_or_not_connected, which
        decides between PreviewFrameFailedError and CameraNotConnectedError
        from the evidence the backend holds at that moment. A run of failed
        polls that lasts _ROUTINE_SCAN_MIN_S closes the session (see
        _note_preview_failure), at once when the camera lock is free and
        otherwise at the next acquisition here (_close_session_if_run_due),
        the retry's included.
        """
        lock = self._get_camera_lock(camera_index)
        with lock:
            self._close_session_if_run_due(camera_index)
            session = self._get_or_open_session(camera_index, False)
            attempt = self._preview_attempt()
            try:
                return self._preview_frame(camera_index, session, attempt)
            except gphoto2_init.gp.GPhoto2Error as exc:
                first_exc = exc
                self.logger.warning(
                    f"[gphoto2] Camera {camera_index}: preview capture failed: "
                    f"{exc}; trying once more"
                )

        with gphoto2_init._wait_log(camera_index, "preview retry pause"):
            time.sleep(_PREVIEW_RETRY_DELAY_S)
        if not gphoto2_ports._port_node_exists(session.port):
            try:
                self._refresh_port_map()
            except gphoto2_init.gp.GPhoto2Error as exc:
                self.logger.warning(
                    f"[gphoto2] Camera {camera_index}: re-detect before the "
                    f"preview retry failed: {exc}"
                )
                self._raise_no_frame_or_not_connected(
                    camera_index, session, attempt, first_exc,
                    f"re-detect failed: {exc}; not retried",
                )

        if not lock.acquire(blocking=False):
            self._raise_no_frame_or_not_connected(
                camera_index, session, attempt, first_exc,
                "camera busy; not retried",
            )
        try:
            self._close_session_if_run_due(camera_index)
            session = self._get_or_open_session(camera_index, False)
            attempt = self._preview_attempt()
            try:
                return self._preview_frame(camera_index, session, attempt)
            except gphoto2_init.gp.GPhoto2Error as exc:
                self.logger.error(
                    f"[gphoto2] Camera {camera_index}: preview capture failed: {exc}"
                )
                failed = exc
        finally:
            lock.release()
        self._raise_no_frame_or_not_connected(camera_index, session, attempt, failed)

    def _raise_no_frame_or_not_connected(
        self,
        camera_index: int,
        session: "gphoto2_ptp_session._PTPSession",
        attempt: tuple[int, float],
        cause: Exception,
        note: str = "",
    ):
        """Raise for a preview poll that got no frame on session: "no frame" or "not connected".

        Raises CameraNotConnectedError, after closing session through
        _close_gone_session, when the backend's current evidence says the
        body is not there: the map as published now (read under _map_lock;
        no bus scan is made) has no entry at camera_index, or has an entry
        other than session's own model and port, or session's port has no
        usbfs node (_port_node_exists). Otherwise records the failure of the
        poll's last attempt (attempt, from _preview_attempt) in the run
        (_record_preview_failure) and raises PreviewFrameFailedError.
        This is the only place in the backend that raises
        PreviewFrameFailedError. The caller must not hold the camera lock.
        """
        with self._map_lock:
            entry = self._port_map.get(camera_index)
        if entry is None:
            reason = f"the port map has no camera at index {camera_index}"
        elif entry != (session.model, session.port):
            reason = f"the port map has {entry[0]} on {entry[1]} at this index"
        elif not gphoto2_ports._port_node_exists(session.port):
            reason = f"the device node for {session.port} is gone"
        else:
            self._record_preview_failure(camera_index, session, attempt)
            raise PreviewFrameFailedError(
                f"DSLR preview capture failed: {cause}"
                + (f" ({note})" if note else "")
            ) from cause
        self._close_gone_session(camera_index, session, reason)
        raise CameraNotConnectedError(
            f"Camera {camera_index} is not connected: {reason} "
            f"(preview capture failed: {cause}"
            + (f"; {note})" if note else ")")
        ) from cause

    def _close_gone_session(
        self, camera_index: int, session: "gphoto2_ptp_session._PTPSession", reason: str
    ):
        """Close session, whose body is not there (reason), if it is still the cached one.

        Takes the camera lock, waiting for it, then _close_session takes
        _map_lock inside it; no bus scan is made under the camera lock. A
        session already replaced or closed by someone else is left alone.
        """
        with self._get_camera_lock(camera_index):
            if self._sessions.get(camera_index) is not session:
                return
            self._end_preview_failure_run(camera_index, session)
            self.logger.info(
                f"[gphoto2] Camera {camera_index}: {reason}; closing the session"
            )
            self._close_session(camera_index)

    def _preview_attempt(self) -> tuple[int, float]:
        """Number and start time (_monotonic()) of an attempt about to be made on a session.

        Caller holds the camera lock and makes the attempt before releasing
        it, so at one index the numbers order the attempts as they used the
        session, whenever each is later recorded.
        """
        with self._preview_record_lock:
            self._preview_attempts += 1
            return self._preview_attempts, gphoto2_init._monotonic()

    def _preview_frame(
        self,
        camera_index: int,
        session: "gphoto2_ptp_session._PTPSession",
        attempt: tuple[int, float],
    ) -> bytes:
        """One capture_preview() on session; a good frame ends the run of failures.

        Caller holds the camera lock; attempt is from _preview_attempt.
        """
        camera_file = session._cam.capture_preview()
        data = bytes(camera_file.get_data_and_size())
        self._end_preview_failure_run_at(camera_index, attempt[0])
        return data

    def _end_preview_failure_run_at(self, camera_index: int, number: int):
        """End the run of failed polls at camera_index with a good attempt numbered number.

        Caller holds the camera lock. A failed attempt numbered below the
        latest good one is not counted in any run (_note_preview_failure).
        """
        with self._preview_record_lock:
            if number > self._preview_good_attempt.get(camera_index, 0):
                self._preview_good_attempt[camera_index] = number
            recorded = self._preview_failures.get(camera_index)
            if recorded is not None and max(n for n, _ in recorded[1]) < number:
                del self._preview_failures[camera_index]

    def _end_preview_failure_run(
        self, camera_index: int, session: "gphoto2_ptp_session._PTPSession | None" = None
    ):
        """Forget the run of failed polls at camera_index (only session's, if given)."""
        with self._preview_record_lock:
            recorded = self._preview_failures.get(camera_index)
            if recorded is not None and (session is None or recorded[0] is session):
                del self._preview_failures[camera_index]

    def _note_preview_failure(
        self,
        camera_index: int,
        session: "gphoto2_ptp_session._PTPSession",
        attempt: tuple[int, float],
    ) -> bool:
        """Record a failed poll; True once the run of failures spans the scan interval.

        Takes _preview_record_lock and nothing else, so it may be called with
        or without the camera lock. A run is a sequence of failed polls on
        one session, each within _PREVIEW_FAILURE_GAP_S of the one before,
        with no good frame and no successful capture on that session in
        between; a failure after a longer gap, or on another session, starts
        a new run. A failure is placed by its attempt (number and start time
        from _preview_attempt), not by when it is recorded, and the record
        keeps the failed attempts themselves, so a failure recorded late can
        still join failures on either side of it into one run
        (_due_preview_run). A failure numbered below the latest good attempt
        at the index, or below the newest failure recorded on another
        session, is not counted. The runs are looked for with the new
        failure added and before failures that started more than
        _PREVIEW_FAILURES_KEPT_S before the newest are dropped; once a run
        spans the window the record keeps it found, whatever is recorded or
        dropped after it, until a good attempt at the index ends the run
        (_end_preview_failure_run_at), the session is closed, or failures on
        a newer session replace the record. The window
        is _ROUTINE_SCAN_MIN_S because the capture service asks
        is_camera_connected() before every poll and that re-detects the bus
        at least that often: once a run has lasted that long, the body has
        been seen on the bus again during it and the session is what is
        failing, so it is to be closed and the next poll re-opens it. A run
        of one poll never spans the window, so a single failed poll never
        closes the session. The record stays in place until the session is
        closed (_close_session_if_run_due) or the run ends.
        """
        number, started = attempt
        with self._preview_record_lock:
            if number < self._preview_good_attempt.get(camera_index, 0):
                return False
            recorded = self._preview_failures.get(camera_index)
            if recorded is not None and recorded[0] is session:
                failures, due = recorded[1], recorded[2]
            elif recorded is not None and number < max(n for n, _ in recorded[1]):
                return False
            else:
                failures, due = [], None
            failures.append((number, started))
            if due is None:
                due = _due_preview_run(failures)
            newest = max(start for _, start in failures)
            failures = [
                failure for failure in failures
                if newest - failure[1] <= _PREVIEW_FAILURES_KEPT_S
            ]
            self._preview_failures[camera_index] = (session, failures, due)
            return due is not None

    def _record_preview_failure(
        self,
        camera_index: int,
        session: "gphoto2_ptp_session._PTPSession",
        attempt: tuple[int, float],
    ):
        """Record a failed poll in the run, closing session if the run now spans the window.

        Called with the camera lock not held, and never waits for it: the
        record has its own lock (_preview_record_lock), and the close is made
        here only if the camera lock can be taken at once. When it cannot,
        the record is left spanning the window and whoever next takes the
        lock in capture_preview() closes the session
        (_close_session_if_run_due).
        """
        if not self._note_preview_failure(camera_index, session, attempt):
            return
        lock = self._get_camera_lock(camera_index)
        if not lock.acquire(blocking=False):
            return
        try:
            self._close_session_if_run_due(camera_index)
        finally:
            lock.release()

    def _close_session_if_run_due(self, camera_index: int):
        """Close the cached session if a recorded run of its failed polls spans the window.

        Caller holds the camera lock. A record in which a run has been found
        to span the window (_note_preview_failure) closes the session at the
        next acquisition, unless a good attempt at the index has ended the
        run since (_end_preview_failure_run_at); nothing else expires it. A
        record for a session that is no longer the cached one closes nothing.
        """
        with self._preview_record_lock:
            recorded = self._preview_failures.get(camera_index)
            if recorded is None:
                return
            session, _failures, due = recorded
            if self._sessions.get(camera_index) is not session or due is None:
                return
            del self._preview_failures[camera_index]
        first, last = due
        self.logger.error(
            f"[gphoto2] Camera {camera_index}: every preview frame has failed "
            f"for {last - first:.0f}s; closing the session"
        )
        self._close_session(camera_index)
