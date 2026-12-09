"""
This module deals with the CHDK backend's idle keep-alive (ChdkKeepaliveMixin):
the thread that sends a body one short read a minute while nothing else is
using it, so the camera's power-down timer is reset, and that opens bodies
that are attached but not yet open.

Its tests are in backend/tests/unit (test_chdk_keepalive.py); run them with
pytest from backend/.

Version: 0.5.0
"""

import threading

from . import chdk_wire
from .chdk_errors import _name_failure


# Idle keep-alive. Measured on 14 November 2026 on an A2500 under CHDK with
# Canon's "Auto Power Down" on: a body switched on and left alone in playback
# mode, never opened by the backend, left USB exactly five minutes after
# power-on, twice (19:34:20 to 19:39:19, and 19:47:00 to 19:52:00), and the
# USB recording shows no traffic to it in either window. The same body in the
# same state, sent one Lua read a minute (get_mode() and get_vbatt()), was
# still answering after twelve minutes, with its lens retracted. So USB
# traffic resets the camera's power-down timer.
#
# A thread of the backend's own wakes every _KEEPALIVE_INTERVAL_S and sends
# _KEEPALIVE_LUA to each open body that has had no traffic for at least that
# long. The read switches no mode, sends no enter_alt() and changes no
# setting. Any request to a body counts as traffic, so a body in use gets no
# keep-alive. A body whose lock is held is skipped for that tick and never
# waited on. A read that fails or times out evicts the body as a failed
# capture does, and nothing more is sent to it until a scan opens it again.
#
# A body attached but never opened is opened by the keep-alive. Each tick
# first reads which CHDK bodies are attached from the USB descriptors the
# host already holds (_attached_usb_keys), which sends nothing to any camera.
# On 14 November 2026 the USB recording of an open body on bus 1 showed 24
# packets a minute to it with the presence scan and 24 without it.
# When a body is attached and not open, and every open body has been idle for
# _KEEPALIVE_INTERVAL_S, the tick runs one enumeration, the same one a device
# listing runs, layout and all. A body with recent traffic means the scanner
# is in use, and the next device listing will open the new body. Before the
# enumeration every open body's lock is tried without waiting; if one is
# held, the scan is left to the next tick and the address is not marked. A
# request that starts between that probe and the enumeration still makes the
# enumeration wait for it, as a device listing would. Each (bus, device
# number) is tried once, whatever the outcome, and the address of a body
# closed after any failure, by the keep-alive, by a request or by an
# enumeration's checks, is marked as tried too; an operator's listing or
# rescan still reopens it. On 14 November 2026 a body whose
# card read timed out at opening (21:19:35) switched itself off at 21:23:57,
# five minutes after the last request it answered (21:18:57), so a request
# that times out does not reset the camera's timer and trying it every minute
# keeps nothing alive. A body that leaves and comes back has a new device
# number and is tried again.
#
# The rule: the keep-alive opens only the addresses it chose this tick, and
# sends PTP commands only to bodies that are open. Every PTP command goes
# through a body's ChdkDevice, a ChdkDevice is made only in _open_body, and
# _open_body is called only from _enumerate, for a body that is not open.
# The keep-alive's read goes only to open bodies. Its enumeration is given
# `only`, the addresses its presence scan found attached, not open and not
# tried, and opens an address only if it is in `only` and, read under
# _map_lock at the moment of opening, still not in _keepalive_tried. The
# chosen addresses are marked tried only after the enumeration, so an
# address in `only` is in the tried set at that moment only if a failure
# closed it in between: an operator's listing opened it and a request
# evicted it. A body evicted at any time, or closed by this enumeration's
# get_version check, is open or tried when the tick chooses, and so is not
# in `only`, or is caught by the check at opening. The rest of the
# enumeration touches only open bodies: a body that left the bus is closed,
# an open one is checked with get_version (_still_answering) and has its card
# read only if it has not been read, and the layout is published under the
# locks of open bodies. What the enumeration does send to every attached
# device, a tried one included, is pychdk.list_devices' read of the USB
# serial, a string-descriptor request outside PTP.
#
# The parentheses keep the script to one return value, so the camera posts
# one answer and _run_lua reads it; Lua's get_mode() returns three.
#
# A body in record mode with ALT on left USB about 35 minutes after its last
# capture on the same day, with no traffic. That case is not explained, and
# whether this keep-alive prevents it has not been measured.
_KEEPALIVE_INTERVAL_S = 60.0
_KEEPALIVE_LUA = "return (get_mode())"


# How long cleanup waits for the keep-alive thread to end. A tick in progress
# finishes the read it is on, which takes at most _SCRIPT_END_WAIT_S for a
# running script and _LUA_TIMEOUT_S for the read, and sends nothing after the
# stop is set.
_KEEPALIVE_JOIN_S = 25.0


class ChdkKeepaliveMixin:
    """ChdkBackend's idle keep-alive."""

    # ------------------------------------------------------------------
    # Idle keep-alive
    # ------------------------------------------------------------------

    def _keepalive_loop(self):
        """The keep-alive thread: one tick per _KEEPALIVE_INTERVAL_S until stopped.

        An exception from a tick is logged and the loop goes on to the next
        one, so one bad tick never ends the keep-alive for the rest of the
        session.
        """
        while not self._keepalive_stop.wait(_KEEPALIVE_INTERVAL_S):
            try:
                self._keepalive_tick()
            except Exception as exc:
                self.logger.error(f"[chdk] keep-alive tick failed: {exc!r}")

    def _keepalive_tick(self):
        """Open an attached body that is not open, then read every idle body.

        See _open_unopened_bodies for the first part. The reads stop before
        the next body once cleanup has asked the thread to stop.
        """
        try:
            self._open_unopened_bodies()
        except Exception as exc:
            self.logger.error(
                f"[chdk] keep-alive: opening an unopened body failed: {exc!r}"
            )
        with self._map_lock:
            bodies = [self._bodies[key] for key in sorted(self._bodies)]
        for body in bodies:
            if self._keepalive_stop.is_set():
                return
            self._keep_alive(body)

    def _open_unopened_bodies(self):
        """Run one enumeration for a body that is attached and not open.

        Only when the presence scan finds such a body at an address the
        keep-alive has not tried, and every open body is idle. The address
        is marked tried before the enumeration, whatever comes of it. The
        enumeration runs under the layout lock with the stop checked inside
        it, so none starts once cleanup has begun.
        """
        try:
            attached = set(self._presence_scan())
        except Exception as exc:
            if not self._presence_failing:
                self._presence_failing = True
                self.logger.warning(
                    f"[chdk] keep-alive: could not read which cameras are "
                    f"attached ({exc!r}); open cameras are still kept awake"
                )
            return
        self._presence_failing = False
        with self._map_lock:
            self._keepalive_tried &= attached
            bodies = [self._bodies[key] for key in sorted(self._bodies)]
            untried = sorted(
                attached - set(self._bodies) - self._keepalive_tried
            )
        if not untried:
            return
        if not all(self._is_idle(body) for body in bodies):
            return
        with self._layout_lock:
            if self._keepalive_stop.is_set():
                return
            if not self._no_body_in_use(bodies):
                return
            ports = ", ".join(
                f"usb:{bus:03d},{address:03d}" for bus, address in untried
            )
            self.logger.info(
                f"[chdk] keep-alive: {ports} attached and not open; "
                "enumerating to open it"
            )
            try:
                self._enumerate(reread=False, only=frozenset(untried))
            finally:
                # Marked whatever the outcome, and only now: an address in
                # the tried set during the enumeration is one a failure
                # closed after this tick chose it.
                with self._map_lock:
                    self._keepalive_tried.update(untried)

    def _no_body_in_use(self, bodies):
        """True when every one of these bodies' locks is free right now.

        Each lock is tried without waiting and released again at once. A
        held lock is a request in progress, and an enumeration would wait
        for it.
        """
        for body in bodies:
            lock = body.lock
            if not lock.acquire(blocking=False):
                return False
            lock.release()
        return True

    def _is_idle(self, body):
        """True when nothing has been sent to the body for an interval."""
        last = body.last_traffic_at
        return last is None or chdk_wire._monotonic() - last >= _KEEPALIVE_INTERVAL_S

    def _keep_alive(self, body):
        """Send one read to this body if it is idle and nobody is using it.

        The body's lock is tried without waiting: a body whose lock is held
        is in use, and is skipped until the next tick. With the lock held the
        body is checked again - still in the map, still connected, still
        idle - because a request or a close can finish between the snapshot
        and the lock. A read that fails or times out is logged once at
        WARNING and the body is evicted, as a failed capture's is; nothing
        more is sent to it.
        """
        if not self._is_idle(body):
            return
        if not body.lock.acquire(blocking=False):
            return
        try:
            with self._map_lock:
                current = self._bodies.get(body.key) is body
            if not current or not body.device.is_connected:
                return
            if not self._is_idle(body):
                return
            try:
                self._send_lua(body, _KEEPALIVE_LUA)
            except Exception as exc:
                failure = (
                    "timed out" if isinstance(exc, TimeoutError)
                    else f"failed with {_name_failure(exc)}"
                )
                self.logger.warning(
                    f"[chdk] {body.port}: keep-alive read {failure} ({exc}); "
                    "the body is closed until a scan opens it again"
                )
                self._evict(body, f"keep-alive read {failure}")
        finally:
            body.lock.release()

    def _stop_keepalive(self):
        """Stop the keep-alive thread and wait up to _KEEPALIVE_JOIN_S for it."""
        self._keepalive_stop.set()
        thread = self._keepalive_thread
        if thread is None or thread is threading.current_thread():
            return
        thread.join(_KEEPALIVE_JOIN_S)
        if thread.is_alive():
            self.logger.warning(
                f"[chdk] the keep-alive thread had not ended "
                f"{_KEEPALIVE_JOIN_S:.0f}s after it was stopped"
            )
