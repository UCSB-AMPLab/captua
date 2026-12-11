"""A Canon body whose init never returns (NEH-418).

The native init() is a fake that blocks on an Event, and the init gate's
clock (_init_wait_clock) is the real monotonic clock plus an offset the test
moves, so 30 seconds pass without waiting for them. Nothing restarts and no
init is abandoned: once the gate has been held for _INIT_HUNG_S, the backend
says which camera is not answering instead of making every caller wait.

    python -m pytest tests/unit/test_gphoto2_hung_init.py

Version: 0.5.0
"""

import logging
import threading
import time

import pytest

import capture.backends.gphoto2_backend as gb
from capture.backends import gphoto2_init, gphoto2_ports
from app.core import unit_activity
from capture.backends.errors import CameraNotAnsweringError
from tests.unit.test_gphoto2_recovery import rig, recovery_state  # noqa: F401
from tests.unit.test_gphoto2_capture_timeout import MODEL, PORT

OTHER = "usb:003,002"


class _GateClock:
    """time.monotonic plus an offset the test moves forward."""

    def __init__(self):
        self.offset = 0.0

    def __call__(self):
        return time.monotonic() + self.offset

    def pass_hung_limit(self):
        self.offset += gphoto2_init._INIT_HUNG_S + 1


@pytest.fixture
def gate_clock(monkeypatch):
    clock = _GateClock()
    monkeypatch.setattr(gphoto2_init, "_init_wait_clock", clock)
    return clock


@pytest.fixture
def two_bodies(rig):
    rig.ports[OTHER] = ("3-1", 2, 456)
    backend = gb.GPhoto2Backend(logging.getLogger("test"))
    backend._port_map = {0: (MODEL, PORT), 1: (MODEL, OTHER)}
    backend._last_detected = [(MODEL, PORT), (MODEL, OTHER)]
    backend._serial_by_port[PORT] = "A"
    backend._pins[0] = "A"
    backend._serial_by_port[OTHER] = "B"
    backend._pins[1] = "B"
    # The published map is current: no scan, whose fake would be the rig's.
    backend._port_map_is_current = lambda index: True
    return backend


class _Hang:
    """A native init on PORT that blocks until released."""

    def __init__(self, rig):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.rig = rig
        rig.init_hook = self._hook

    def _hook(self, port):
        # Each body answers its own serial.
        self.rig.script.settings["serialnumber"] = "A" if port == PORT else "B"
        if port == PORT:
            self.entered.set()
            assert self.release.wait(10)


def _in_thread(target, *args):
    errors = []

    def run():
        try:
            target(*args)
        except BaseException as exc:
            errors.append(exc)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    return worker, errors


def test_the_constant_is_thirty_seconds():
    assert gphoto2_init._INIT_HUNG_S == 30.0


def test_a_waiter_names_the_camera_whose_init_has_not_returned(two_bodies, rig, gate_clock, monkeypatch):
    hang = _Hang(rig)
    monkeypatch.setattr(gphoto2_init, "_INIT_LOCK_WAIT_S", .01)
    worker, _ = _in_thread(lambda: backend_open(two_bodies, 0))
    try:
        assert hang.entered.wait(2)
        # Before 30 seconds: the message of a camera still starting.
        with pytest.raises(RuntimeError) as early:
            two_bodies._brief_camera(1, MODEL, OTHER)
        assert not isinstance(early.value, CameraNotAnsweringError)
        assert "is waiting for" in str(early.value)
        two_bodies._release_port(1, OTHER)

        gate_clock.pass_hung_limit()
        with pytest.raises(CameraNotAnsweringError) as late:
            two_bodies._brief_camera(1, MODEL, OTHER)
        assert late.value.camera_index == 0
    finally:
        hang.release.set()
        worker.join(5)
    assert not worker.is_alive()


def backend_open(backend, index):
    with backend._get_camera_lock(index):
        backend._get_or_open_session(index)


def test_a_wait_for_the_camera_lock_ends_once_its_holder_init_is_hung(two_bodies, rig, gate_clock):
    hang = _Hang(rig)
    worker, _ = _in_thread(backend_open, two_bodies, 0)
    try:
        assert hang.entered.wait(2)
        gate_clock.pass_hung_limit()
        started = time.monotonic()
        with pytest.raises(CameraNotAnsweringError) as caught:
            two_bodies.capture_preview(0)
        assert caught.value.camera_index == 0
        assert time.monotonic() - started < 3
    finally:
        hang.release.set()
        worker.join(5)
    assert not worker.is_alive()


def test_a_lock_wait_that_starts_early_ends_when_the_limit_passes(two_bodies, rig, gate_clock):
    hang = _Hang(rig)
    worker, _ = _in_thread(backend_open, two_bodies, 0)
    try:
        assert hang.entered.wait(2)
        waiter, errors = _in_thread(two_bodies.capture_preview, 0)
        time.sleep(.2)
        assert waiter.is_alive()
        gate_clock.pass_hung_limit()
        waiter.join(gphoto2_init._HUNG_LOCK_CHECK_S + 3)
        assert not waiter.is_alive()
        assert len(errors) == 1 and isinstance(errors[0], CameraNotAnsweringError)
    finally:
        hang.release.set()
        worker.join(5)


def test_the_device_rows_say_which_camera_is_not_answering(two_bodies, rig, gate_clock):
    hang = _Hang(rig)
    # The other body's session is open before the hang.
    backend_open(two_bodies, 1)
    worker, _ = _in_thread(backend_open, two_bodies, 0)
    try:
        assert hang.entered.wait(2)
        gate_clock.pass_hung_limit()
        rows = {row["index"]: row for row in two_bodies.list_devices()}
        assert rows[0]["not_answering"] is True
        assert rows[0]["serial"] == "A"
        assert rows[0]["hardware_id"] == gphoto2_ports._hardware_id(MODEL, "A")
        assert rows[1]["not_answering"] is False
        assert rows[1]["serial"] == "B"
        # The other body's open session keeps working.
        assert two_bodies._get_or_open_session(1, False) is two_bodies._sessions[1]
    finally:
        hang.release.set()
        worker.join(5)


def test_a_counted_hung_init_does_not_block_a_restart(two_bodies, rig, gate_clock):
    hang = _Hang(rig)

    def counted_open():
        unit_activity._camera_request.set(True)
        with unit_activity.tracking(unit_activity.CAMERA):
            backend_open(two_bodies, 0)

    worker, errors = _in_thread(counted_open)
    try:
        assert hang.entered.wait(2)
        # Before 30 seconds it is camera work like any other.
        assert unit_activity.in_progress(unit_activity.CAMERA)
        assert not unit_activity.reserve_restart()
        gate_clock.pass_hung_limit()
        assert not unit_activity.in_progress(unit_activity.CAMERA)
        assert unit_activity.reserve_restart()
    finally:
        hang.release.set()
        worker.join(5)
    # The init returned while the restart was pending: the session is not
    # handed back, so nothing is captured.
    assert len(errors) == 1 and unit_activity.REFUSAL_MESSAGE in str(errors[0])
    assert 0 not in two_bodies._sessions
    unit_activity.release_restart()


def test_other_camera_work_still_blocks_the_restart(two_bodies, rig, gate_clock):
    hang = _Hang(rig)

    def counted_open():
        unit_activity._camera_request.set(True)
        with unit_activity.tracking(unit_activity.CAMERA):
            backend_open(two_bodies, 0)

    worker, _ = _in_thread(counted_open)
    try:
        assert hang.entered.wait(2)
        gate_clock.pass_hung_limit()
        with unit_activity.tracking(unit_activity.CAMERA):
            assert unit_activity.in_progress(unit_activity.CAMERA)
            assert not unit_activity.reserve_restart()
    finally:
        hang.release.set()
        worker.join(5)


def test_an_uncounted_hung_init_discounts_nothing(two_bodies, rig, gate_clock):
    # A live preview is not counted, so its hung init must not let a
    # capture's count go unseen.
    hang = _Hang(rig)
    worker, _ = _in_thread(backend_open, two_bodies, 0)
    try:
        assert hang.entered.wait(2)
        gate_clock.pass_hung_limit()
        with unit_activity.tracking(unit_activity.CAMERA):
            assert not unit_activity.reserve_restart()
        assert unit_activity.reserve_restart()
        unit_activity.release_restart()
    finally:
        hang.release.set()
        worker.join(5)
