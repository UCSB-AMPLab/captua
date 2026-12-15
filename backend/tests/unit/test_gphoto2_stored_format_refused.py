"""A page capture whose stored format the camera does not take is refused before the shutter (NEH-475).

A capture with stored_format_required set (a page, a retake, a colour card
shot: app/api/cameras_capture_records.py and app/core/colour_card.py set it) is taken only
in the format stored for the body. Under the camera lock,
GPhoto2Backend.capture_image:

- refuses with CaptureFormatNotSetError (BODY_UNKNOWN) a body that
  answered a serial but whose identity is ambiguous, since the format stored
  for it cannot be read; a body that answered no serial, under which nothing
  can be stored, is taken as before, and its open logs a warning;
- reads the stored format for a body identified after its session opened,
  as list_devices does when it learns a serial;
- writes the stored format when the session has not set it, and refuses
  with CaptureFormatNotSetError (NOT_SET) when the camera refuses it.

Nothing is written to disk and the shutter is never fired for a refused
capture. A camera that takes the format captures as before; a capture
without the flag (a test capture, the focus check) captures as before, with
the failed write logged as a warning. The real _PTPSession runs against the
fake libgphoto2 of tests/unit/test_gphoto2_stored_format.py.

    python -m pytest tests/unit/test_gphoto2_stored_format_refused.py

Version: 0.5.0
"""

import logging
import types
from pathlib import Path

import pytest

from capture.backends import gphoto2_ptp_session
from capture.backends.errors import CaptureFormatNotSetError
from tests.unit.test_gphoto2_stored_format import (  # noqa: F401  (rig, registry, system_log, backend are fixtures)
    HW_A, LOGGER, PORT_A, SERIAL_A, _store, backend, registry, rig, system_log,
)
from tests.unit.test_gphoto2_quick_scan_format import _quick

pytestmark = pytest.mark.unit


@pytest.fixture
def shutter(monkeypatch):
    """Every shutter fired, by port."""
    fired = []
    real = gphoto2_ptp_session._PTPSession.capture

    def counting(self, outpath, *args, **kwargs):
        fired.append(self.port)
        return real(self, outpath, *args, **kwargs)

    monkeypatch.setattr(gphoto2_ptp_session._PTPSession, "capture", counting)
    return fired


def _page_config(index=0):
    config = types.SimpleNamespace(camera_index=index)
    config.stored_format_required = True
    return config


def _page(backend, tmp_path, name, index=0):
    path, _meta = backend.capture_image(tmp_path / f"{name}.jpg", _page_config(index))
    return Path(path)


def _files(tmp_path, name):
    return list(tmp_path.glob(f"{name}*"))


def _refused(backend, tmp_path, name, code, index=0):
    with pytest.raises(CaptureFormatNotSetError) as info:
        _page(backend, tmp_path, name, index)
    assert info.value.code == code
    assert info.value.camera_index == index
    assert not _files(tmp_path, name)
    return info.value


def test_a_camera_that_refuses_the_stored_format_at_open_and_at_capture_refuses_the_page(
        tmp_path, rig, backend, registry, system_log, shutter):
    rig.add(PORT_A, SERIAL_A, imageformat="L")
    _store(registry, HW_A, "RAW+JPEG")
    rig.refused[(PORT_A, "imageformat")] = {"RAW"}

    error = _refused(backend, tmp_path, "p1", CaptureFormatNotSetError.NOT_SET)

    assert shutter == []
    assert "RAW" in error.reason
    assert rig.bodies[PORT_A]["imageformat"] == "L"
    assert system_log == []


def test_a_refused_page_is_taken_once_the_camera_takes_the_format(
        tmp_path, rig, backend, registry, shutter):
    rig.add(PORT_A, SERIAL_A, imageformat="L")
    _store(registry, HW_A, "RAW+JPEG")
    rig.refused[(PORT_A, "imageformat")] = {"RAW"}
    _refused(backend, tmp_path, "p1", CaptureFormatNotSetError.NOT_SET)

    del rig.refused[(PORT_A, "imageformat")]

    assert _page(backend, tmp_path, "p2").suffix == ".cr2"
    assert rig.formats_written(PORT_A) == ["RAW"]
    assert shutter == [PORT_A]


def test_a_camera_that_takes_the_format_captures_as_before(tmp_path, rig, backend, registry, system_log,
                                                          shutter):
    rig.add(PORT_A, SERIAL_A, imageformat="L")
    _store(registry, HW_A, "RAW+JPEG")

    first = _page(backend, tmp_path, "p1")
    second = _page(backend, tmp_path, "p2")

    assert (first.suffix, second.suffix) == (".cr2", ".cr2")
    assert rig.formats_written(PORT_A) == ["RAW"]  # the open's; nothing more
    assert shutter == [PORT_A, PORT_A]
    assert system_log == []


def test_a_body_with_nothing_stored_and_nothing_adopted_captures_as_before(tmp_path, rig, backend, shutter):
    rig.add(PORT_A, SERIAL_A, imageformat="RAW + L")  # not a value Captua adopts

    assert _page(backend, tmp_path, "p1").suffix == ".cr2"
    assert rig.formats_written(PORT_A) == []


def test_a_body_that_answers_no_serial_captures_as_before_and_the_open_says_so(
        tmp_path, caplog, rig, backend, registry, shutter):
    """Nothing can be stored under a body with no serial; it is taken in the format the camera holds."""
    rig.add(PORT_A, None, imageformat="L")
    caplog.set_level(logging.WARNING, logger=LOGGER)

    assert _page(backend, tmp_path, "p1").suffix == ".jpg"

    assert shutter == [PORT_A]
    assert any("no stored capture format can be read" in r.getMessage()
               for r in caplog.records if r.levelno == logging.WARNING)


def test_a_body_whose_identity_is_ambiguous_is_refused(tmp_path, rig, backend, registry, shutter):
    rig.add(PORT_A, SERIAL_A, imageformat="L")
    _store(registry, HW_A, "RAW+JPEG")
    backend.get_dslr_settings(0)
    rig.bodies[PORT_A]["imageformat"] = "L"
    backend._pins[1] = SERIAL_A  # the body's serial is now pinned at another index

    _refused(backend, tmp_path, "p1", CaptureFormatNotSetError.BODY_UNKNOWN)

    assert shutter == []
    assert rig.formats_written(PORT_A) == ["RAW"]  # the open alone


def test_a_body_identified_after_an_ambiguous_open_has_its_stored_format_read_and_set(
        tmp_path, rig, backend, registry, shutter):
    """The open finds the identity ambiguous (stood in for here); by the next page it is not."""
    rig.add(PORT_A, SERIAL_A, imageformat="L")
    _store(registry, HW_A, "RAW+JPEG")
    backend._body_hardware_id = lambda index, session: None
    _refused(backend, tmp_path, "p1", CaptureFormatNotSetError.BODY_UNKNOWN)
    assert backend._sessions[0].stored_format is None
    assert rig.formats_written(PORT_A) == []

    del backend._body_hardware_id  # the class's own again

    assert _page(backend, tmp_path, "p2").suffix == ".cr2"
    assert rig.formats_written(PORT_A) == ["RAW"]
    assert shutter == [PORT_A]


def test_a_quick_scan_whose_write_back_is_refused_is_followed_by_a_refused_page(
        monkeypatch, tmp_path, rig, backend, registry, system_log, shutter):
    rig.add(PORT_A, SERIAL_A, imageformat="RAW")
    _store(registry, HW_A, "RAW+JPEG")
    assert _page(backend, tmp_path, "p1").suffix == ".cr2"
    rig.refused[(PORT_A, "imageformat")] = {"RAW"}

    quick = _quick(backend, tmp_path, 1)
    assert quick.suffix == ".jpg"
    assert [r["action"] for r in system_log] == ["capture_format_restore_failed"]
    assert rig.bodies[PORT_A]["imageformat"] == "L"

    _refused(backend, tmp_path, "p2", CaptureFormatNotSetError.NOT_SET)

    assert shutter == [PORT_A, PORT_A]  # the first page and the quick scan
    assert [r["action"] for r in system_log] == ["capture_format_restore_failed"]


def test_a_capture_without_the_flag_goes_on_and_the_failed_write_is_logged(
        tmp_path, caplog, rig, backend, registry, system_log, shutter):
    """A test capture or the focus check: taken in what the camera holds, the file checked afterwards."""
    rig.add(PORT_A, SERIAL_A, imageformat="L")
    _store(registry, HW_A, "RAW+JPEG")
    rig.refused[(PORT_A, "imageformat")] = {"RAW"}
    caplog.set_level(logging.WARNING, logger=LOGGER)

    path, _meta = backend.capture_image(tmp_path / "t1.jpg", types.SimpleNamespace(camera_index=0))

    assert Path(path).suffix == ".jpg"
    assert shutter == [PORT_A]
    assert [r["action"] for r in system_log] == ["capture_format_mismatch"]
    assert any("imageformat" in r.getMessage() and "refused" in r.getMessage()
               for r in caplog.records if r.levelno == logging.WARNING and "session open" not in r.getMessage())
