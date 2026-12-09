"""
This module deals with bringing a CHDK body to record mode
(ChdkRecordModeMixin): ALT mode, the switch to record mode and its check,
what is settled on a body once it is there, and the camera's clock.

Its tests are in backend/tests/unit (test_chdk_record_mode.py,
test_chdk_alt_reassert.py, test_chdk_clock.py); run them with pytest from
backend/.

Version: 0.5.0
"""

import datetime

from . import chdk_wire
from .chdk_focus import _FOCUS_UNLOCK_LUA


# Record mode on a body that switch_mode_usb(1) left in playback. On
# 12 November 2026 two A2500 bodies under CHDK 1.5.1 accepted
# switch_mode_usb(1), extended the lens and went on reporting playback. A
# half-press of the shutter, click("shoot_half"), sent by hand completed the
# switch on those bodies without taking a picture. The condition was not tied
# to how the body was switched on, and the same bodies later hung and needed
# their batteries taken out, so it may belong to that fault. The half-press
# costs nothing on a body already in record mode. After it, get_mode() is
# polled every _RECORD_MODE_POLL_INTERVAL_S for up to
# _RECORD_MODE_HALF_PRESS_WAIT_S.
_RECORD_MODE_HALF_PRESS_WAIT_S = 4.0
_RECORD_MODE_POLL_INTERVAL_S = 0.5
_HALF_PRESS_LUA = 'click("shoot_half")'

# ALT mode is entered before the switch to record mode. Spreads, the earlier
# scanner software (spreadsplug/dev/chdkcamera.py), sends enter_alt() and then
# switch_mode('record') every time it prepares a camera, with the comment "Try
# to go into alt mode to prevent weird behaviour", and leaves the camera in
# ALT mode. CHDK's "Disable LCD Off" setting defaults to "Alt", which blocks
# the camera's power saving while ALT mode is on. On 12 November 2026 two
# A2500 bodies outside ALT mode, with Canon's "Auto Power Down" on, switched
# themselves off about three minutes after the last capture.
#
# Measured on the same day: with Canon's "Auto Power Down" on, two A2500
# bodies freshly put into ALT mode by enter_alt() stayed on through seven idle
# minutes with no USB traffic and then captured normally. The same bodies,
# after an operator had gone through the camera menus (which takes a body out
# of ALT mode; the backend had not sent enter_alt() again because
# in_record_mode was already set), behaved as follows about three minutes after
# the last capture: one switched itself off, and the other stayed attached to
# USB with its lens out and answered nothing until its battery was taken out.
# So ALT mode is asserted again during a session. Every still capture sends
# enter_alt() before the shot, except one that _ensure_record_mode has just
# sent it for. A preview sends it at most every _ALT_REASSERT_INTERVAL_S
# seconds per body, and a capture counts for that timer.
_ENTER_ALT_LUA = "enter_alt()"
_ALT_REASSERT_INTERVAL_S = 30.0


# The one-value read that confirms the switch to record mode. It is a separate
# script from the keep-alive read, and the trailing semicolon keeps the two
# distinguishable on the wire and in logs.
_MODE_LUA = "return (get_mode());"


# The camera's clock. A CHDK camera writes its own clock into each picture's
# EXIF, and on 12 November 2026 two A2500 bodies under CHDK 1.5.1 were about
# two minutes behind the unit. After record mode is confirmed the backend
# reads the clock with one script that returns one string, and sets it when
# it differs from the unit's local time by more than this many seconds.
# set_clock(year, month, day, hour, minute, second) is CHDK's documented
# signature; its duration and precision on this build have not been measured.
_CLOCK_TOLERANCE_S = 5.0
_READ_CLOCK_LUA = (
    'local t=os.date("*t"); '
    'return string.format("%04d-%02d-%02d %02d:%02d:%02d", '
    "t.year,t.month,t.day,t.hour,t.min,t.sec)"
)
_CLOCK_FORMAT = "%Y-%m-%d %H:%M:%S"


# How pychdk 0.1.3's switch_mode says the camera never reported record mode.
# It raises a plain RuntimeError, as it does for a script that would not
# start or one that failed, so the message is the only thing that tells this
# failure from the others.
_PYCHDK_DID_NOT_SWITCH = "The camera did not switch to record mode"


class ChdkRecordModeMixin:
    """ChdkBackend's methods that bring a body to record mode and set its clock."""

    def _assert_alt(self, body):
        """Send enter_alt() and note when. A failure propagates and notes nothing."""
        self._send_lua(body, _ENTER_ALT_LUA)
        body.alt_asserted_at = chdk_wire._monotonic()

    def _ensure_record_mode(self, body, restore_focus=True):
        """Put the body in record mode once, and confirm it got there.

        A viewport and a remote capture both need record mode, and the switch
        drives the lens, so it is done once per body rather than per frame -
        which is exactly why it has to be confirmed.

        On 12 November 2026 two A2500 bodies under CHDK 1.5.1 accepted
        switch_mode_usb(1), extended the lens and went on reporting playback.
        A half-press of the shutter (click("shoot_half")) sent by hand
        completed the switch on those bodies without taking a picture. The
        condition was not tied to how the body was switched on, and the same
        bodies later hung and needed their batteries taken out, so it may
        belong to that fault. A half-press sent to a body already in record
        mode costs nothing.

        So the switch is asked for first, and a half-press is sent only when
        it has not arrived. pychdk 0.1.3's switch_mode polls get_mode itself
        and raises a RuntimeError once its retries run out; that error, and
        only that one, is taken to mean the switch has not arrived. pychdk
        0.1.2 does not raise: its loop runs out and returns as it does on
        success, so the camera is asked directly afterwards as well. Any
        other failure of the switch - a transport error, a timeout, a script
        that would not run - propagates unchanged and no half-press is sent.

        After the half-press, get_mode is polled for a bounded time. If the
        body is still in playback at the end of it, the error tells the
        operator to switch the camera off and on again, and to take the
        battery out if it does not respond to its buttons.

        The question is Lua, not uBASIC, and the two read opposite ways
        round: CHDK's Lua get_mode() returns three values - is_record,
        is_video, mode - and the first of them is true in record and false in
        play. The library returns the script's first return value, so what
        comes back here is is_record, and a truthy answer is the camera
        confirming it arrived. The flag is set only on that answer, so a
        switch that did not arrive is tried again by the next capture instead
        of being remembered as done.

        Before the switch, enter_alt() is sent, as Spreads did (see
        _ENTER_ALT_LUA). With ALT mode on, two A2500 bodies with Canon's
        "Auto Power Down" on stayed on through seven idle minutes (measured
        on 12 November 2026). Returns True when this call sent enter_alt(),
        and False when the body was already in record mode and nothing was
        sent; the capture and preview paths use that to avoid sending it
        twice.

        Once record mode is confirmed, _settle_opened_body releases any
        focus lock, settles the zoom and restores the stored focus if it
        applies. A failure there is a failure of this method like any other.
        With restore_focus False the stored focus is not restored; a focus
        lock or unlock request passes it, since it replaces or removes the
        stored focus, and a restore that fails would drop the body before
        the request is sent. The body is in record mode afterwards either
        way, so the opening steps do not run again for it.
        _settle_clock then reads the camera's clock and sets it from the
        unit's when they differ by more than _CLOCK_TOLERANCE_S; a timeout or
        a wire failure there fails this method in the same way. Last,
        _settle_open_settings sets and reads back each of _OPEN_SETTINGS.

        Callers hold the body's lock, and call this inside their own failure
        handling: a mode switch that times out is a capture timeout, and one
        that fails on the wire drops the body like any other failed
        conversation.
        """
        if body.in_record_mode:
            return False
        # A failure here propagates like a failure of the switch, and no
        # switch is attempted after it.
        self._assert_alt(body)
        try:
            # pychdk's switch_mode() sends switch_mode_usb itself, without
            # the NOKILL flag, so the status check in _script is the only
            # guard on it.
            self._script(
                body, "switch_mode_usb(1)",
                lambda: body.device.switch_mode("record"),
            )
        except RuntimeError as exc:
            if not str(exc).startswith(_PYCHDK_DID_NOT_SWITCH):
                raise
            not_arrived = exc
        else:
            not_arrived = None
            if self._send_lua(body, _MODE_LUA):
                body.in_record_mode = True
                self.logger.info(f"[chdk] {body.port}: switched to record mode")
                self._settle_opened_body(body, restore_focus)
                self._settle_clock(body)
                self._settle_open_settings(body)
                return True

        self._send_lua(body, _HALF_PRESS_LUA)
        waited = 0.0
        while waited < _RECORD_MODE_HALF_PRESS_WAIT_S:
            chdk_wire._sleep(_RECORD_MODE_POLL_INTERVAL_S)
            waited += _RECORD_MODE_POLL_INTERVAL_S
            if self._send_lua(body, _MODE_LUA):
                body.in_record_mode = True
                self.logger.info(
                    f"[chdk] {body.port}: switched to record mode after a "
                    f"half-press of the shutter ({waited:.1f}s after it)"
                )
                self._settle_opened_body(body, restore_focus)
                self._settle_clock(body)
                self._settle_open_settings(body)
                return True

        raise RuntimeError(
            f"{body.port}: the camera did not enter shooting mode, so it can "
            "neither capture nor show a live view. Switch the camera off "
            "and on again. If it does not respond to its buttons, take the "
            "battery out and put it back."
        ) from not_arrived

    def _settle_opened_body(self, body, restore_focus=True):
        """Release the focus lock, then settle the zoom and the focus.

        Called by _ensure_record_mode once, when the body first reaches
        record mode after it was opened. set_aflock(0) is sent before any
        other zoom or focus script, so whatever lock the camera kept across
        the close is gone and focus_locked False is true of the camera.
        Then _settle_zoom moves the lens to its stored step and
        _settle_focus restores the stored focus if it was taken at the step
        the camera now reports; with restore_focus False, _settle_focus is
        not called and no focus script is sent after set_aflock(0). A
        failure of set_aflock(0) propagates before anything else is sent,
        and the caller drops the body.
        """
        self._send_lua(body, _FOCUS_UNLOCK_LUA)
        body.focus_locked = False
        self._settle_zoom(body)
        if restore_focus:
            self._settle_focus(body)

    # ------------------------------------------------------------------
    # The camera's clock
    # ------------------------------------------------------------------

    def _read_camera_clock(self, body):
        """Read the camera's clock; return (raw answer, datetime or None).

        The datetime is None when the answer is not a string in the format
        _READ_CLOCK_LUA returns, or names a date that does not exist.
        """
        raw = self._send_lua(body, _READ_CLOCK_LUA)
        if not isinstance(raw, str):
            return raw, None
        try:
            return raw, datetime.datetime.strptime(raw.strip(), _CLOCK_FORMAT)
        except ValueError:
            return raw, None

    def _settle_clock(self, body):
        """Read the camera's clock once per open body; set it when it is off.

        Called by _ensure_record_mode after the zoom is settled. The clock is
        read with one script and compared with the unit's local time taken
        as the answer arrives. A difference above _CLOCK_TOLERANCE_S is
        corrected with set_clock, using the unit's local time taken just
        before sending, and the clock is read back once. If the difference
        after setting is still above the tolerance, a warning gives both
        times; there is no retry. An answer that cannot be read as a date is
        logged with a warning, nothing is set, and the operation carries on.
        A timeout or a wire failure in either script propagates, as it does
        for the zoom. body.clock_offset_s holds the last difference measured.
        """
        if body.clock_checked:
            return
        raw, camera = self._read_camera_clock(body)
        unit = chdk_wire._now()
        body.clock_checked = True
        if camera is None:
            self.logger.warning(
                f"[chdk] {body.port}: the camera's clock answered {raw!r}, "
                "which is not a date; the clock is not set"
            )
            return
        offset = (camera - unit).total_seconds()
        body.clock_offset_s = offset
        if abs(offset) <= _CLOCK_TOLERANCE_S:
            return
        sent = chdk_wire._now()
        self._send_lua(
            body,
            f"set_clock({sent.year}, {sent.month}, {sent.day}, "
            f"{sent.hour}, {sent.minute}, {sent.second})",
        )
        raw_after, camera_after = self._read_camera_clock(body)
        unit_after = chdk_wire._now()
        if camera_after is None:
            body.clock_offset_s = None
            self.logger.warning(
                f"[chdk] {body.port}: the clock was {camera:%Y-%m-%d %H:%M:%S}, "
                f"{offset:+.1f}s from the unit, and was sent set_clock; the "
                f"read-back answered {raw_after!r}, which is not a date"
            )
            return
        after = (camera_after - unit_after).total_seconds()
        body.clock_offset_s = after
        self.logger.info(
            f"[chdk] {body.port}: the clock was {camera:%Y-%m-%d %H:%M:%S}, "
            f"{offset:+.1f}s from the unit; after set_clock it is "
            f"{after:+.1f}s from the unit"
        )
        if abs(after) > _CLOCK_TOLERANCE_S:
            self.logger.warning(
                f"[chdk] {body.port}: the clock reads "
                f"{camera_after:%Y-%m-%d %H:%M:%S} after set_clock, and the "
                f"unit's time is {unit_after:%Y-%m-%d %H:%M:%S}; the camera "
                "did not take the new time"
            )
