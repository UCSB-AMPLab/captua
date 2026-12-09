"""
This module deals with how the CHDK backend talks to a body: the pychdk
library, the waits and clock reads every module of the backend makes, and
the Lua scripts it sends (ChdkWireMixin: _wait_for_no_script, _script,
_send_lua, _run_lua).

The names a test replaces live here and nowhere else: pychdk,
_PYCHDK_AVAILABLE, _sleep, _monotonic and _now. The other modules read them
as chdk_wire.<name> when they are called, so a test that replaces one here
replaces it for the whole backend.

Its tests are in backend/tests/unit (chdk_fakes.py,
test_chdk_whole_captures.py, test_chdk_wire_failures.py); run them with
pytest from backend/.

Version: 0.5.0
"""

import datetime
import time

# Imported as a module, never `from pychdk import ...`: every call goes
# through this name so a test can put a fake library in its place, the way
# the gphoto2 tests replace gp. The package resolves its own submodules
# lazily, so this import does not pull in pyusb until a device is opened.
try:
    import pychdk
    _PYCHDK_AVAILABLE = True
except ImportError:
    pychdk = None  # type: ignore[assignment]
    _PYCHDK_AVAILABLE = False

from .chdk_errors import _ScriptStillRunningError


# The start of the error _run_lua raises when the camera reports a script
# error: the camera answered, so the conversation is intact.
_SCRIPT_ERROR_PREFIX = "Script error in "

# One script at a time. CHDK runs one script at a time, and its ExecuteScript
# kills a running script unless the request carries PTP_CHDK_SCRIPT_FL_NOKILL
# (0x100 in CHDK's core/ptp.h; pychdk 0.1.3 names it ScriptFlag.NOKILL), in
# which case the camera refuses the new script instead.
#
# What happened on 12 November 2026, from a USB recording of an A2500 under
# CHDK 1.5.1 driven through pychdk 0.1.3: the capture script
# (init_usb_capture(1) ... shoot()) was still running on the camera for a
# short while after the host had received the picture's last chunk, and
# pychdk's shoot() returns as soon as the data is in. The backend sent its
# next script, enter_alt(), 0.2 s after the last chunk, while that capture
# script was still running, and CHDK killed it. The next shot's picture then
# arrived with the camera's per-shot remote-capture state not reset: its first
# chunk came flagged last (response parameters 1461760/0/17920, that is
# more=0 with a seek to offset 17920). pychdk stopped there, zero-filled the
# first 17920 bytes and returned 1,479,680 bytes, and the backend logged
# "remote capture ok". The next three captures each received one leftover
# chunk of that picture within 0.3 s, with no exposure, and were logged as ok
# too. Of 257 captures that day, the only ones affected were those where a
# running script was killed right after capture data; every healthy capture
# had at least 2.5 s before the next script.
#
# So every script the backend sends goes through _script, which reads the
# script status first and waits while a script is running, for up to
# _SCRIPT_END_WAIT_S. That check is the only place a script is waited for
# before another is sent. A whole capture returns as soon as its picture has
# passed the completeness check, without waiting for its script to end: on
# two A2500 bodies one camera's capture script ended about 0.5 s after its
# data and the other's at once, and waiting there made every pair about
# 0.5 s slower even when pairs were seconds apart. The next script sent to
# that body waits instead. Status reads are not scripts and are always
# allowed, as are RemoteCaptureIsReady and RemoteCaptureGetData.
_SCRIPT_NOKILL = 0x100
_SCRIPT_POLL_INTERVAL_S = 0.1
_SCRIPT_END_WAIT_S = 10.0
# A wait for a running script longer than this is logged as a warning.
_SCRIPT_SLOW_WAIT_S = 2.0
# How long a Lua script the backend sends is waited on, and how often its
# status is read meanwhile. These are pychdk 0.1.3's execute_lua_wait
# defaults, which the backend used before it sent scripts itself.
_LUA_TIMEOUT_S = 10.0
_LUA_POLL_INTERVAL_S = 0.05
# CHDK's script message types (ptp_chdk_script_msg_type, core/ptp.h).
_MSG_ERR = 1
_MSG_RET = 2


# Every wait in the CHDK backend goes through this name, so a test can
# record the waits instead of spending them.
_sleep = time.sleep
_monotonic = time.monotonic
# The unit's local wall-clock time. The camera keeps local time with no zone,
# so this is what its clock is compared with and set to. A test replaces it.
_now = datetime.datetime.now


class ChdkWireMixin:
    """ChdkBackend's Lua scripts: one at a time, each waited on."""

    # ------------------------------------------------------------------
    # Scripts
    # ------------------------------------------------------------------

    def _wait_for_no_script(self, body, limit=_SCRIPT_END_WAIT_S):
        """Read the script status until no script is running on the body.

        The status is read every _SCRIPT_POLL_INTERVAL_S for up to `limit`
        seconds. A read is not a script, so it never disturbs one. Callers
        hold the body's lock.

        Returns:
            (reads, seconds): how many status reads it took, and how long.

        Raises:
            _ScriptStillRunningError: A script is still running at the end.
        """
        chdk = body.device._chdk
        started = _monotonic()
        deadline = started + limit
        most = int(round(limit / _SCRIPT_POLL_INTERVAL_S)) + 1
        reads = 0
        while True:
            running, _ = chdk.get_script_status()
            reads += 1
            if not running:
                return reads, _monotonic() - started
            if reads >= most or _monotonic() >= deadline:
                raise _ScriptStillRunningError(
                    f"a script was still running on the camera after "
                    f"{limit:.1f}s"
                )
            _sleep(_SCRIPT_POLL_INTERVAL_S)

    def _script(self, body, what, send):
        """Send one script to the body, once no script is running on it.

        Every script the backend sends goes through here: the Lua it sends
        itself (by way of _send_lua) and the scripts pychdk's shoot() and
        switch_mode() send. `what` names the script for the log. The script
        status is read once, and while a script is running it is read again
        every _SCRIPT_POLL_INTERVAL_S for up to _SCRIPT_END_WAIT_S. A wait is
        logged at debug, or at warning when it took more than
        _SCRIPT_SLOW_WAIT_S. A script still running at the end fails the
        operation as a timeout does, and `send` is not called.

        This is where the capture script that a previous capture left
        running is waited for: a capture returns as soon as its picture is
        whole.

        Returns:
            Whatever `send` returns.
        """
        reads, waited = self._wait_for_no_script(body)
        if reads > 1:
            line = (
                f"[chdk] {body.port}: waited {waited:.2f}s ({reads} status "
                f"reads) for a running script to end before sending {what}"
            )
            if waited > _SCRIPT_SLOW_WAIT_S:
                self.logger.warning(line)
            else:
                self.logger.debug(line)
        try:
            return send()
        finally:
            self._note_traffic(body)

    def _send_lua(self, body, code, timeout=_LUA_TIMEOUT_S):
        """Run one Lua script with the NOKILL flag and return its result.

        This does what pychdk 0.1.3's lua_execute does (execute_lua_wait:
        clear stale messages, start the script, wait for its RET message),
        with two differences: the script is started with NOKILL, so a camera
        that is still running a script refuses this one instead of killing
        the other, and the waits go through _sleep and _monotonic.

        Returns:
            The script's first return value, or None when it ended without
            one.

        Raises:
            _ScriptStillRunningError: A script was running and did not end.
            RuntimeError: The camera refused the script or reported an error.
            TimeoutError: The script did not finish within `timeout`.
        """
        return self._script(
            body, code, lambda: self._run_lua(body, code, timeout)
        )

    def _run_lua(self, body, code, timeout):
        chdk = body.device._chdk
        chdk.drain_messages()
        script_id = chdk.execute_script(code, flags=_SCRIPT_NOKILL)
        deadline = _monotonic() + timeout
        # A bound on reads as well as on time, so a clock that does not move
        # cannot keep this loop going.
        most = int(round(timeout / _LUA_POLL_INTERVAL_S)) + 1
        reads = 0
        while True:
            running, has_messages = chdk.get_script_status()
            reads += 1
            if has_messages:
                message = chdk.read_script_message()
                if message.script_id == script_id:
                    if message.msg_type == _MSG_RET:
                        return message.value
                    if message.msg_type == _MSG_ERR:
                        raise RuntimeError(
                            f"Script error in {code!r}: {message.value}"
                        )
            elif not running:
                return None
            if reads >= most or _monotonic() >= deadline:
                raise TimeoutError(
                    f"Script {code!r} did not complete within {timeout}s"
                )
            if not has_messages:
                _sleep(_LUA_POLL_INTERVAL_S)
