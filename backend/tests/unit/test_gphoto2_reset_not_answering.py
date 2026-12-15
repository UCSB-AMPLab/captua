"""A Canon body that Captua will not reset again is reported as not answering (NEH-499).

The body stays listed on USB, and its init fails with a transport error
(-1, -7 or -10) after the resets _init_camera allows for its USB socket
(_RESET_LIMIT) are used up. Its device row then carries not_answering, as
a hung init's does (NEH-418), and an open of it raises
CameraNotAnsweringError naming its index. A body that Captua will still
reset, a body that fails in another way, and a body that opens again after
it is switched off and on, or plugged into another socket, are not marked.

    python -m pytest tests/unit/test_gphoto2_reset_not_answering.py

Version: 0.5.0
"""

import logging

import pytest

import capture.backends.gphoto2_backend as gb
from capture.backends import gphoto2_init
from capture.backends.errors import CameraNotAnsweringError
from tests.unit.test_gphoto2_recovery import rig, recovery_state  # noqa: F401
from tests.unit.test_gphoto2_capture_timeout import PORT


def _always_failing(rig, code=-1):
    """Every init on PORT fails with `code`, a reset included."""
    rig.wedged[PORT] = code
    rig.init_hook = lambda port: rig.wedged.__setitem__(PORT, code) if port == PORT else None


def _used_up(rig, backend):
    """Two listings, each with a reset that does not recover the body; the rows of the second."""
    backend.list_devices()
    rig.clock.advance(21)
    rows = backend.list_devices()
    assert len(rig.resets) == 2
    return rows


def test_a_body_whose_resets_are_used_up_is_not_answering(rig):
    _always_failing(rig)
    backend = gb.GPhoto2Backend(logging.getLogger("test"))
    first = backend.list_devices()
    # One reset done: Captua resets the body again after the cooldown.
    assert [r["not_answering"] for r in first] == [False]
    rig.clock.advance(21)
    second = backend.list_devices()
    assert len(rig.resets) == 2
    assert [r["not_answering"] for r in second] == [True]
    rig.clock.advance(21)
    third = backend.list_devices()
    assert len(rig.resets) == 2
    assert [r["not_answering"] for r in third] == [True]


@pytest.mark.parametrize("code", [-1, -7, -10])
def test_every_transport_error_counts(rig, code):
    _always_failing(rig, code)
    backend = gb.GPhoto2Backend(logging.getLogger("test"))
    rows = _used_up(rig, backend)
    assert [r["not_answering"] for r in rows] == [True]


def test_the_row_keeps_the_serial_read_before(rig):
    backend = gb.GPhoto2Backend(logging.getLogger("test"))
    backend.list_devices()
    _always_failing(rig)
    rows = _used_up(rig, backend)
    assert rows[0]["serial"] == "A"
    assert rows[0]["not_answering"] is True


def test_a_body_that_fails_in_another_way_is_not_marked(rig):
    gphoto2_init._reset_attempts["1-1"] = gphoto2_init._RESET_LIMIT
    rig.wedged[PORT] = -105
    backend = gb.GPhoto2Backend(logging.getLogger("test"))
    rows = backend.list_devices()
    assert [r["not_answering"] for r in rows] == [False]


def test_an_open_of_the_body_raises_camera_not_answering(rig):
    _always_failing(rig)
    backend = gb.GPhoto2Backend(logging.getLogger("test"))
    _used_up(rig, backend)
    rig.clock.advance(21)
    with pytest.raises(CameraNotAnsweringError) as raised:
        backend._get_or_open_session(0)
    assert raised.value.camera_index == 0
    with pytest.raises(CameraNotAnsweringError):
        backend._get_or_open_session(0, may_scan=False)
    assert len(rig.resets) == 2
    assert not backend._claimed_ports


def test_an_open_before_the_resets_are_used_up_keeps_the_init_error(rig):
    _always_failing(rig)
    backend = gb.GPhoto2Backend(logging.getLogger("test"))
    backend.list_devices()
    with pytest.raises(rig.gp.GPhoto2Error):
        backend._get_or_open_session(0)


def test_the_mark_clears_once_the_body_opens_again(rig):
    _always_failing(rig)
    backend = gb.GPhoto2Backend(logging.getLogger("test"))
    _used_up(rig, backend)
    # Switched off and on: the body answers on the same socket.
    rig.init_hook = None
    rig.wedged.clear()
    rows = backend.list_devices()
    assert [r["not_answering"] for r in rows] == [False]
    assert "1-1" not in gphoto2_init._reset_attempts


def test_the_mark_clears_after_off_and_on_at_a_new_address(rig):
    _always_failing(rig)
    backend = gb.GPhoto2Backend(logging.getLogger("test"))
    _used_up(rig, backend)
    rig.init_hook = None
    rig.wedged.clear()
    del rig.ports[PORT]
    rig.ports["usb:001,011"] = ("1-1", 11, 124)
    rows = backend.rescan()
    assert [(r["port"], r["not_answering"]) for r in rows] == [("usb:001,011", False)]
    assert "1-1" not in gphoto2_init._reset_attempts


def test_a_body_moved_to_another_socket_is_not_marked(rig):
    _always_failing(rig)
    backend = gb.GPhoto2Backend(logging.getLogger("test"))
    _used_up(rig, backend)
    rig.init_hook = None
    rig.wedged.clear()
    del rig.ports[PORT]
    other = "usb:002,003"
    rig.ports[other] = ("2-1", 3, 999)
    # Wedged at the new socket: it gets a reset of its own first.
    rig.wedged[other] = -1
    rig.clock.advance(21)
    rows = backend.rescan()
    assert [(r["port"], r["not_answering"]) for r in rows] == [(other, False)]
    assert len(rig.resets) == 3
