"""This suite pins how a quick scan gets JPEG from a Canon body without changing what a volume capture produces.

A quick scan's configuration names JPEG and sets image_format_required
(app/api/quick_scan.py). Under the camera lock, GPhoto2Backend.capture_image
reads the camera's imageformat widget. When the camera holds "L" nothing is
written. Otherwise, before anything is written, the body must have an
identity and a stored format, the camera's value adopted first when the
existing adoption accepts it; else the quick scan is refused (409
`quick_scan_format_not_chosen`). Then "L" is written, the picture taken,
and the value read written back. A camera whose widget cannot be read, or
that refuses "L", refuses the quick scan (409
`quick_scan_format_unavailable`). A write-back that does not succeed, on any
path (a shutter whose session closed itself included), leaves the session
closed and dropped, so that the next open sets the stored format; a
`capture_format_restore_failed` row is written to the system log. No state
is kept in the process.

A. Alternations on one body, through a real _PTPSession against
   tests/unit/test_gphoto2_stored_format.py's fake libgphoto2: volume, quick,
   volume, with a stored format, with a value adopted at the quick scan, and
   with a body that holds JPEG; the bodies a quick scan refuses (no
   identity, a value Captua does not adopt) and their volume captures.
B. Failures: the widget cannot be read, the camera refuses JPEG, the value
   cannot be written back, a shutter that fails through the real
   _close_failed_capture, a restart after it, and a write the camera
   ignores.
C. capture.service.quick_scan_capture and the capture route map the refusals.

    python -m pytest tests/unit/test_gphoto2_quick_scan_format.py

Version: 0.5.0
"""

import logging
from pathlib import Path

import pytest

import capture.backends.gphoto2_backend as gb
from capture.backends import gphoto2_ptp_session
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


def test_a_value_changed_on_the_menu_with_nothing_stored_is_adopted_at_the_quick_scan(
        monkeypatch, tmp_path, rig, backend, registry, system_log):
    # "RAW + L" at open: nothing is adopted. Then "RAW" is set on the camera's menu.
    rig.add(PORT_A, SERIAL_A, imageformat="RAW + L")
    first = _volume(monkeypatch, backend, tmp_path, 1)
    rig.bodies[PORT_A]["imageformat"] = "RAW"

    quick = _quick(backend, tmp_path, 1)
    after = _volume(monkeypatch, backend, tmp_path, 2)

    assert (first, quick.suffix, after) == (".cr2", ".jpg", ".cr2")
    assert _stored(HW_A, registry.registry_path) == "RAW+JPEG"
    assert rig.formats_written(PORT_A) == ["L", "RAW"]
    assert system_log == []


@pytest.mark.parametrize("serial, held", [(SERIAL_A, "RAW + L"), (None, "RAW")])
def test_a_body_with_no_format_to_return_to_is_refused_before_any_write(
        monkeypatch, tmp_path, rig, backend, registry, system_log, serial, held):
    # "RAW + L" is a value Captua does not adopt; a body with no serial has no identity to store under.
    rig.add(PORT_A, serial, imageformat=held)

    first = _volume(monkeypatch, backend, tmp_path, 1)
    session = backend._sessions[0]
    with pytest.raises(CaptureFormatUnavailableError) as info:
        _quick(backend, tmp_path, 1)
    after = _volume(monkeypatch, backend, tmp_path, 2)

    assert info.value.reason == CaptureFormatUnavailableError.NOT_CHOSEN
    assert not list(tmp_path.glob("q1*"))
    assert (first, after) == (".cr2", ".cr2")
    assert rig.formats_written(PORT_A) == []
    assert rig.bodies[PORT_A]["imageformat"] == held
    assert backend._sessions[0] is session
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


def test_a_failed_write_back_closes_and_drops_the_session_and_the_next_open_sets_the_stored_format(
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


def _failing_shutter(monkeypatch):
    """The shutter fails inside the real _close_failed_capture, which closes the session itself."""

    @gphoto2_ptp_session._close_failed_capture
    def failing(self, outpath, retry=None, retry_delay=None, focus_check=False):
        raise gb.CaptureTimeoutError("no file in 30s")

    good = gphoto2_ptp_session._PTPSession.capture
    monkeypatch.setattr(gphoto2_ptp_session._PTPSession, "capture", failing)
    return lambda: monkeypatch.setattr(gphoto2_ptp_session._PTPSession, "capture", good)


# The verifier's bodies: a stored format; nothing stored and a value adopted at
# the quick scan (set on the menu after an open that adopted nothing).
FAILED_SHUTTER = [
    pytest.param("RAW", "RAW+JPEG", id="stored"),
    pytest.param("RAW + L", None, id="adopted-at-quick-scan"),
]


@pytest.mark.parametrize("held, stored", FAILED_SHUTTER)
def test_a_failed_shutter_raises_its_own_error_and_the_next_volume_capture_is_in_the_stored_format(
        monkeypatch, tmp_path, rig, backend, registry, system_log, held, stored):
    rig.add(PORT_A, SERIAL_A, imageformat=held)
    if stored:
        _store(registry, HW_A, stored)
    assert _volume(monkeypatch, backend, tmp_path, 1) == ".cr2"
    if not stored:
        rig.bodies[PORT_A]["imageformat"] = "RAW"
    restore = _failing_shutter(monkeypatch)

    with pytest.raises(RuntimeError) as info:
        _quick(backend, tmp_path, 1)
    restore()

    assert str(info.value) == "DSLR capture failed: no file in 30s"
    assert 0 not in backend._sessions
    assert rig.bodies[PORT_A]["imageformat"] == "L"
    assert [r["action"] for r in system_log] == ["capture_format_restore_failed"]
    assert _stored(HW_A, registry.registry_path) == "RAW+JPEG"
    assert [_volume(monkeypatch, backend, tmp_path, n) for n in (2, 3)] == [".cr2", ".cr2"]
    assert rig.bodies[PORT_A]["imageformat"] == "RAW"
    assert _stored(HW_A, registry.registry_path) == "RAW+JPEG"


@pytest.mark.parametrize("held, stored", FAILED_SHUTTER)
def test_a_restart_after_a_failed_shutter_opens_in_the_stored_format(
        monkeypatch, tmp_path, rig, backend, registry, system_log, held, stored):
    rig.add(PORT_A, SERIAL_A, imageformat=held)
    if stored:
        _store(registry, HW_A, stored)
    _volume(monkeypatch, backend, tmp_path, 1)
    if not stored:
        rig.bodies[PORT_A]["imageformat"] = "RAW"
    restore = _failing_shutter(monkeypatch)
    with pytest.raises(RuntimeError):
        _quick(backend, tmp_path, 1)
    restore()
    backend.cleanup()

    restarted = gb.GPhoto2Backend(logging.getLogger(LOGGER))
    restarted._registry_factory = backend._registry_factory
    restarted._system_log = backend._system_log
    try:
        # As on a unit, the restarted backend finds the pinned body before it captures.
        assert restarted.is_camera_connected(0)
        assert _volume(monkeypatch, restarted, tmp_path, 2) == ".cr2"
        assert _stored(HW_A, registry.registry_path) == "RAW+JPEG"
    finally:
        restarted.cleanup()


@pytest.mark.parametrize("serial, held", [(SERIAL_A, "RAW + L"), (None, "RAW")])
def test_a_body_a_quick_scan_refuses_never_reaches_the_failing_shutter(
        monkeypatch, tmp_path, rig, backend, registry, system_log, serial, held):
    rig.add(PORT_A, serial, imageformat=held)
    _volume(monkeypatch, backend, tmp_path, 1)
    restore = _failing_shutter(monkeypatch)
    with pytest.raises(CaptureFormatUnavailableError):
        _quick(backend, tmp_path, 1)
    restore()

    assert rig.bodies[PORT_A]["imageformat"] == held
    assert rig.formats_written(PORT_A) == []
    assert _volume(monkeypatch, backend, tmp_path, 2) == ".cr2"
    assert _stored(HW_A, registry.registry_path) is None
    assert system_log == []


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


def _refusing(cams, indices, reason=CaptureFormatUnavailableError.UNAVAILABLE):
    real = cams.capture_image

    def capture_image(output_path, camera_config, capture_output=False):
        if camera_config.camera_index in indices:
            cams.configs.append(camera_config)
            raise CaptureFormatUnavailableError("Camera: refused", reason=reason)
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


@pytest.mark.parametrize("reasons, expected", [
    ([CaptureFormatUnavailableError.NOT_CHOSEN], CaptureFormatUnavailableError.NOT_CHOSEN),
    ([CaptureFormatUnavailableError.UNAVAILABLE], CaptureFormatUnavailableError.UNAVAILABLE),
    ([CaptureFormatUnavailableError.UNAVAILABLE, CaptureFormatUnavailableError.NOT_CHOSEN],
     CaptureFormatUnavailableError.NOT_CHOSEN),
])
def test_quick_scan_capture_passes_on_the_reason(tmp_path, cams, reasons, expected):
    from capture.camera import CameraConfig
    from capture.service import quick_scan_capture

    real = cams.capture_image

    def capture_image(output_path, camera_config, capture_output=False):
        if camera_config.camera_index < len(reasons):
            raise CaptureFormatUnavailableError("refused", reason=reasons[camera_config.camera_index])
        return real(output_path, camera_config, capture_output)

    cams.capture_image = capture_image
    with pytest.raises(CaptureFormatUnavailableError) as info:
        quick_scan_capture([CameraConfig(camera_index=0), CameraConfig(camera_index=1)],
                           [tmp_path / "0001.jpg", tmp_path / "0002.jpg"])
    assert info.value.reason == expected
    assert list(tmp_path.iterdir()) == []


def test_the_route_answers_409_format_not_chosen(client, db_session, people, cams, override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    _refusing(cams, {1}, reason=CaptureFormatUnavailableError.NOT_CHOSEN)

    resp = _capture(client, h, sid)

    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "quick_scan_format_not_chosen"
    folder = override_projects_root / ".captua-quick-scan" / sid
    assert [p for p in folder.rglob("*") if p.is_file()] == []
