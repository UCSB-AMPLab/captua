"""Every path through the bounded USB reset of a failed init (_init_with_reset).

Each test drives _init_with_reset or _init_camera with the fakes of
test_gphoto2_recovery and checks what reaches the USB layer (descriptor
opens, reads, the reset ioctl, closes), the sleeps, the counts in
_reset_attempts and _recent_resets, the exception raised and the journal
lines written.
"""
import logging

import pytest

import capture.backends.gphoto2_backend as gb
from capture.backends import gphoto2_init
from tests.unit.test_gphoto2_capture_timeout import MODEL, PORT
from tests.unit.test_gphoto2_recovery import recovery_state, rig  # noqa: F401

NODE = "/dev/bus/usb/001/005"


def _messages(caplog):
    return [r.getMessage() for r in caplog.records if r.name == gb.__name__]


def test_a_successful_init_clears_the_sockets_count_and_closes_the_descriptor(rig):
    expected = rig.attachment(PORT)
    gphoto2_init._reset_attempts["1-1"] = 1
    cam = gphoto2_init._init_with_reset(MODEL, PORT, expected, True)
    assert cam is not None
    assert "1-1" not in gphoto2_init._reset_attempts
    assert rig.closed == [NODE]
    assert not rig.resets


def test_a_body_from_another_vendor_opens_no_descriptor(rig, monkeypatch):
    opened = []
    monkeypatch.setattr(gphoto2_init, "_usb_open", lambda node, flags: opened.append(node) or node)
    expected = rig.attachment(PORT)[:3] + (0x04b0, 0x32e1)
    rig.wedged[PORT] = -10
    with pytest.raises(rig.gp.GPhoto2Error, match="-10"):
        gphoto2_init._init_with_reset(MODEL, PORT, expected, True)
    assert opened == [] and rig.closed == [] and not rig.resets


def test_a_descriptor_read_error_closes_it_and_keeps_the_init_error(rig, monkeypatch, caplog):
    def unreadable(fd, size):
        raise OSError("unreadable")

    monkeypatch.setattr(gphoto2_init, "_usb_read", unreadable)
    rig.wedged[PORT] = -7
    with caplog.at_level(logging.INFO, logger=gb.__name__):
        with pytest.raises(rig.gp.GPhoto2Error, match="-7"):
            gphoto2_init._init_with_reset(MODEL, PORT, rig.attachment(PORT), True)
    assert rig.closed == [NODE]
    assert not rig.resets
    assert any("USB reset unavailable; no validated descriptor for init error -7" in m
               for m in _messages(caplog))


def test_a_refused_ioctl_raises_the_init_error_from_the_refusal(rig, caplog):
    rig.wedged[PORT] = -10
    rig.reset_error = OSError("refused")
    with caplog.at_level(logging.INFO, logger=gb.__name__):
        with pytest.raises(rig.gp.GPhoto2Error, match="-10") as raised:
            gphoto2_init._init_with_reset(MODEL, PORT, rig.attachment(PORT), True)
    assert raised.value.__cause__ is rig.reset_error
    assert rig.resets == [NODE]
    assert rig.closed == [NODE]
    assert gphoto2_init._reset_attempts == {"1-1": 1}
    assert gphoto2_init._recent_resets == {"1-1": rig.clock.now}
    assert rig.clock.now == 1000
    messages = _messages(caplog)
    assert any("USB reset reason=init error -10 socket=1-1" in m for m in messages)
    assert any("USB reset refused: refused" in m for m in messages)


def test_a_reset_body_that_answers_again_is_returned(rig, caplog):
    rig.wedged[PORT] = -10
    with caplog.at_level(logging.INFO, logger=gb.__name__):
        cam = gphoto2_init._init_with_reset(MODEL, PORT, rig.attachment(PORT), True)
    assert cam is not None
    assert rig.resets == [NODE]
    assert rig.inits[PORT] == 2
    assert rig.clock.now == 1002
    assert "1-1" not in gphoto2_init._reset_attempts
    assert rig.closed == [NODE]
    assert any("USB reset recovered body" in m for m in _messages(caplog))


def test_a_retry_that_fails_raises_its_own_error_after_the_whole_wait(rig, monkeypatch):
    rig.wedged[PORT] = -10
    monkeypatch.setattr(gphoto2_init, "_usb_ioctl", lambda fd, request, arg: rig.resets.append(fd))
    first = []
    original = rig.gp.Camera.init

    def init(cam):
        try:
            original(cam)
        except rig.gp.GPhoto2Error as exc:
            first.append(exc)
            raise

    monkeypatch.setattr(rig.gp.Camera, "init", init)
    with pytest.raises(rig.gp.GPhoto2Error) as raised:
        gphoto2_init._init_with_reset(MODEL, PORT, rig.attachment(PORT), True)
    assert len(first) == 2
    assert raised.value is first[1]
    assert rig.inits[PORT] == 2
    # 2 s of settle and 16 half-second waits between 17 looks at the socket.
    assert rig.clock.now == 1000 + 2.0 + 16 * 0.5
    assert gphoto2_init._reset_attempts == {"1-1": 1}
    assert rig.closed == [NODE]


def test_a_body_that_moves_raises_port_moved_with_its_new_address(rig):
    rig.wedged[PORT] = -10
    rig.moved = "usb:001,009"
    with pytest.raises(gphoto2_init._PortMoved) as raised:
        gphoto2_init._init_with_reset(MODEL, PORT, rig.attachment(PORT), True)
    assert raised.value.new_port == "usb:001,009"
    assert rig.inits[PORT] == 1
    assert rig.clock.now == 1002
    assert rig.closed == [NODE]


@pytest.mark.parametrize("state, reason", [
    ({"attempts": 2}, "two-attempt limit"),
    ({"recent": True}, "call/cooldown"),
    ({"in_call": True}, "call/cooldown"),
])
def test_a_refused_reset_is_logged_and_keeps_the_init_error(rig, caplog, state, reason):
    rig.wedged[PORT] = -10
    if "attempts" in state:
        gphoto2_init._reset_attempts["1-1"] = state["attempts"]
    if state.get("recent"):
        gphoto2_init._recent_resets["1-1"] = rig.clock.now - 1
    gphoto2_init._recent_resets["9-9"] = rig.clock.now - gphoto2_init._RESET_INTERVAL_S
    token = gphoto2_init._RESET_CALL.set({"1-1"} if state.get("in_call") else None)
    try:
        with caplog.at_level(logging.INFO, logger=gb.__name__):
            with pytest.raises(rig.gp.GPhoto2Error, match="-10"):
                gphoto2_init._init_with_reset(MODEL, PORT, rig.attachment(PORT), True)
    finally:
        gphoto2_init._RESET_CALL.reset(token)
    assert not rig.resets
    assert rig.closed == [NODE]
    # An expired entry of another socket is pruned under the lock.
    assert "9-9" not in gphoto2_init._recent_resets
    assert any(f"USB reset suppressed reason={reason}" in m for m in _messages(caplog))


def test_a_reset_records_the_socket_in_the_calls_set(rig):
    rig.wedged[PORT] = -10
    in_call = set()
    token = gphoto2_init._RESET_CALL.set(in_call)
    try:
        gphoto2_init._init_with_reset(MODEL, PORT, rig.attachment(PORT), True)
    finally:
        gphoto2_init._RESET_CALL.reset(token)
    assert in_call == {"1-1"}
    assert rig.resets == [NODE]


def test_a_descriptor_close_failure_is_logged_and_the_camera_returned(rig, monkeypatch, caplog):
    def close(fd):
        raise OSError("close failed")

    monkeypatch.setattr(gphoto2_init, "_usb_close", close)
    with caplog.at_level(logging.INFO, logger=gb.__name__):
        cam = gphoto2_init._init_with_reset(MODEL, PORT, rig.attachment(PORT), True)
    assert cam is not None
    assert any("USB descriptor close failed: close failed" in m for m in _messages(caplog))


def test_an_init_without_reset_opens_no_descriptor(rig, monkeypatch):
    opened = []
    monkeypatch.setattr(gphoto2_init, "_usb_open", lambda node, flags: opened.append(node) or node)
    rig.wedged[PORT] = -10
    with pytest.raises(rig.gp.GPhoto2Error, match="-10"):
        gphoto2_init._init_with_reset(MODEL, PORT, rig.attachment(PORT), False)
    assert opened == [] and not rig.resets
