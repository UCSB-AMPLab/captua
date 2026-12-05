"""This suite pins how a quick scan gets JPEG from a Canon body without changing what a volume capture produces.

A quick scan's configuration names JPEG and sets image_format_required
(app/api/quick_scan.py). Under the camera lock, GPhoto2Backend.capture_image
reads the camera's imageformat widget, writes "L" when the camera holds
anything else, takes the picture, and writes the value it read back before
the lock is released. The stored format in cameras.json is never written. A
quick scan is refused before the shutter (CaptureFormatUnavailableError, 409
`quick_scan_format_unavailable`) when the widget cannot be read or the
camera refuses "L". When the value cannot be written back, the session is
closed, so that the next open reads the camera again and sets the stored
format when one is stored, and a `capture_format_restore_failed` row is
written to the system log.

A. Alternations on one body, through a real _PTPSession against
   tests/unit/test_gphoto2_stored_format.py's fake libgphoto2: volume, quick,
   volume, with a stored format, with none stored (a value Captua does not
   adopt, and a body with no identity), and with a body that holds JPEG.
B. Failures: the widget cannot be read, the camera refuses JPEG, the value
   cannot be written back (with a stored format and with none), and a write
   the camera ignores.
C. capture.service.quick_scan_capture and the capture route map the refusal.

    python -m pytest tests/unit/test_gphoto2_quick_scan_format.py

Version: 0.5.0
"""

import logging
from pathlib import Path

import pytest

from capture.backends.errors import CaptureFormatUnavailableError
from tests.unit.test_gphoto2_stored_format import (  # noqa: F401  (rig, registry, system_log, backend are fixtures)
    HW_A, LOGGER, PORT_A, SERIAL_A, _record_capture, _store, _stored, backend, registry, rig, system_log,
)
from tests.unit.test_quick_scan import _capture, _start, cams, people  # noqa: F401  (cams, people are fixtures)

pytestmark = pytest.mark.unit


def _quick_config(index=0):
    from capture.camera import CameraConfig

    config = CameraConfig(camera_index=index, image_format="JPEG", raw=False, encoding="jpg")
    config.image_format_required = True
    return config


def _quick(backend, tmp_path, n, index=0):
    path, _meta = backend.capture_image(tmp_path / f"q{n}.jpg", _quick_config(index))
    return Path(path)


def _volume(monkeypatch, backend, tmp_path, n):
    path = _record_capture(monkeypatch, backend, tmp_path / f"v{n}", 0)
    return path.suffix


# ---------------------------------------------------------------------------
# A. Alternations
# ---------------------------------------------------------------------------


def test_with_a_stored_format_volume_quick_volume(monkeypatch, tmp_path, rig, backend, registry, system_log):
    rig.add(PORT_A, SERIAL_A, imageformat="RAW")
    _store(registry, HW_A, "RAW+JPEG")

    first = _volume(monkeypatch, backend, tmp_path, 1)
    quick = _quick(backend, tmp_path, 1)
    after = _volume(monkeypatch, backend, tmp_path, 2)
    again = _quick(backend, tmp_path, 2)
    last = _volume(monkeypatch, backend, tmp_path, 3)

    assert (first, quick.suffix, after, again.suffix, last) == (".cr2", ".jpg", ".cr2", ".jpg", ".cr2")
    # Each quick scan writes "L" and the value it read; the volume captures write nothing more.
    assert rig.formats_written(PORT_A) == ["L", "RAW", "L", "RAW"]
    assert rig.bodies[PORT_A]["imageformat"] == "RAW"
    assert _stored(HW_A, registry.registry_path) == "RAW+JPEG"
    assert backend.capture_image_format(0) == "RAW+JPEG"
    assert system_log == []


def test_with_a_stored_format_a_quick_scan_first(monkeypatch, tmp_path, rig, backend, registry, system_log):
    """A quick scan that opens the session: the open sets the stored format, the quick scan JPEG, then back."""
    rig.add(PORT_A, SERIAL_A, imageformat="L")
    _store(registry, HW_A, "RAW+JPEG")

    quick = _quick(backend, tmp_path, 1)
    after = _volume(monkeypatch, backend, tmp_path, 1)

    assert (quick.suffix, after) == (".jpg", ".cr2")
    assert rig.formats_written(PORT_A) == ["RAW", "L", "RAW"]
    assert system_log == []


@pytest.mark.parametrize("serial, held", [(SERIAL_A, "RAW + L"), (None, "RAW")])
def test_with_nothing_stored_volume_quick_volume(monkeypatch, tmp_path, rig, backend, registry, system_log,
                                                 serial, held):
    # "RAW + L" is a value Captua does not adopt; a body with no serial has no identity to store under.
    rig.add(PORT_A, serial, imageformat=held)

    first = _volume(monkeypatch, backend, tmp_path, 1)
    quick = _quick(backend, tmp_path, 1)
    after = _volume(monkeypatch, backend, tmp_path, 2)

    assert (first, quick.suffix, after) == (".cr2", ".jpg", ".cr2")
    assert rig.formats_written(PORT_A) == ["L", held]
    assert rig.bodies[PORT_A]["imageformat"] == held
    assert backend.capture_image_format(0) is None
    assert _stored(HW_A, registry.registry_path) is None
    assert system_log == []


def test_a_body_that_holds_jpeg_is_not_written(monkeypatch, tmp_path, rig, backend, registry, system_log):
    rig.add(PORT_A, SERIAL_A, imageformat="L")  # adopted as JPEG at open

    first = _volume(monkeypatch, backend, tmp_path, 1)
    quick = _quick(backend, tmp_path, 1)
    after = _volume(monkeypatch, backend, tmp_path, 2)

    assert (first, quick.suffix, after) == (".jpg", ".jpg", ".jpg")
    assert rig.formats_written(PORT_A) == []
    assert system_log == []


# ---------------------------------------------------------------------------
# B. Failures
# ---------------------------------------------------------------------------


def test_an_unreadable_format_refuses_before_the_shutter(monkeypatch, tmp_path, rig, backend, registry,
                                                         system_log):
    rig.add(PORT_A, SERIAL_A, imageformat="RAW")
    _store(registry, HW_A, "RAW+JPEG")
    _volume(monkeypatch, backend, tmp_path, 1)
    session = backend._sessions[0]
    rig.unreadable.add((PORT_A, "imageformat"))

    with pytest.raises(CaptureFormatUnavailableError):
        _quick(backend, tmp_path, 1)

    assert not list(tmp_path.glob("q1*"))
    assert rig.formats_written(PORT_A) == []
    assert backend._sessions[0] is session
    assert system_log == []


def test_a_camera_that_refuses_jpeg_refuses_before_the_shutter_and_is_left_as_it_was(
        monkeypatch, tmp_path, rig, backend, registry, system_log):
    rig.add(PORT_A, SERIAL_A, imageformat="RAW")
    _store(registry, HW_A, "RAW+JPEG")
    _volume(monkeypatch, backend, tmp_path, 1)
    session = backend._sessions[0]
    rig.refused[(PORT_A, "imageformat")] = {"L"}

    with pytest.raises(CaptureFormatUnavailableError):
        _quick(backend, tmp_path, 1)

    assert not list(tmp_path.glob("q1*"))
    assert rig.formats_written(PORT_A) == ["RAW"]
    assert rig.bodies[PORT_A]["imageformat"] == "RAW"
    assert backend._sessions[0] is session
    assert _volume(monkeypatch, backend, tmp_path, 2) == ".cr2"
    assert system_log == []


def test_a_failed_write_back_with_a_stored_format_closes_the_session_and_the_next_open_sets_it(
        monkeypatch, tmp_path, caplog, rig, backend, registry, system_log):
    rig.add(PORT_A, SERIAL_A, imageformat="RAW")
    _store(registry, HW_A, "RAW+JPEG")
    _volume(monkeypatch, backend, tmp_path, 1)
    rig.refused[(PORT_A, "imageformat")] = {"RAW"}
    caplog.set_level(logging.ERROR, logger=LOGGER)

    quick = _quick(backend, tmp_path, 1)

    assert quick.suffix == ".jpg" and quick.exists()
    assert 0 not in backend._sessions
    assert rig.bodies[PORT_A]["imageformat"] == "L"
    [row] = system_log
    assert row["action"] == "capture_format_restore_failed" and row["level"] == "ERR"
    assert row["subject"] == "camera 0"
    assert "the next session open sets the stored format RAW+JPEG" in row["detail"]
    assert any("could not be set back" in r.getMessage() for r in caplog.records)

    del rig.refused[(PORT_A, "imageformat")]
    assert _volume(monkeypatch, backend, tmp_path, 2) == ".cr2"
    assert rig.formats_written(PORT_A) == ["L", "RAW"]
    assert _stored(HW_A, registry.registry_path) == "RAW+JPEG"


def test_a_failed_write_back_with_nothing_stored_closes_the_session_and_says_so(
        monkeypatch, tmp_path, rig, backend, registry, system_log):
    rig.add(PORT_A, None, imageformat="RAW")
    _volume(monkeypatch, backend, tmp_path, 1)
    rig.refused[(PORT_A, "imageformat")] = {"RAW"}

    assert _quick(backend, tmp_path, 1).suffix == ".jpg"

    assert 0 not in backend._sessions
    [row] = system_log
    assert row["action"] == "capture_format_restore_failed"
    assert "no format is stored for the body, so the camera can hold JPEG" in row["detail"]


def test_a_jpeg_write_the_camera_ignores_gives_a_raw_file_for_the_quick_scan_guard(
        monkeypatch, tmp_path, rig, backend, registry, system_log):
    """No read-back follows the write: the file is checked after the shutter (app.core.quick_scan)."""
    rig.add(PORT_A, SERIAL_A, imageformat="RAW")
    _store(registry, HW_A, "RAW+JPEG")
    _volume(monkeypatch, backend, tmp_path, 1)
    rig.ignored.add((PORT_A, "imageformat", "L"))

    assert _quick(backend, tmp_path, 1).suffix == ".cr2"
    [row] = system_log
    assert row["action"] == "capture_format_mismatch"
    assert _volume(monkeypatch, backend, tmp_path, 2) == ".cr2"


# ---------------------------------------------------------------------------
# C. The service and the route
# ---------------------------------------------------------------------------


def _refusing(cams, indices):
    real = cams.capture_image

    def capture_image(output_path, camera_config, capture_output=False):
        if camera_config.camera_index in indices:
            cams.configs.append(camera_config)
            raise CaptureFormatUnavailableError("Camera: the camera refused imageformat='L'")
        return real(output_path, camera_config, capture_output)

    cams.capture_image = capture_image


def test_quick_scan_capture_raises_the_refusal_and_removes_the_other_cameras_picture(tmp_path, cams):
    from capture.camera import CameraConfig
    from capture.service import quick_scan_capture

    _refusing(cams, {1})
    with pytest.raises(CaptureFormatUnavailableError):
        quick_scan_capture([CameraConfig(camera_index=0), CameraConfig(camera_index=1)],
                           [tmp_path / "0001.jpg", tmp_path / "0002.jpg"])
    assert list(tmp_path.iterdir()) == []


def test_quick_scan_capture_with_another_failure_beside_the_refusal_is_a_capture_failure(tmp_path, cams):
    from capture.camera import CameraConfig
    from capture.service import quick_scan_capture

    _refusing(cams, {1})
    cams.fail = {0}
    with pytest.raises(RuntimeError) as info:
        quick_scan_capture([CameraConfig(camera_index=0), CameraConfig(camera_index=1)],
                           [tmp_path / "0001.jpg", tmp_path / "0002.jpg"])
    assert not isinstance(info.value, CaptureFormatUnavailableError)
    assert list(tmp_path.iterdir()) == []


def test_the_route_answers_409_format_unavailable_and_keeps_nothing(client, db_session, people, cams,
                                                                    override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    _refusing(cams, {0})

    resp = _capture(client, h, sid)

    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "quick_scan_format_unavailable"
    folder = override_projects_root / ".captua-quick-scan" / sid
    assert [p for p in folder.rglob("*") if p.is_file()] == []
    assert client.get("/quick-scan/session", headers=h).json()["session"]["count"] == 0
    del cams.capture_image
    # The refused capture reserved 1 and 2 before the shutter; numbers are never given twice.
    assert [i["seq"] for i in _capture(client, h, sid).json()["images"]] == [3, 4]

