"""The camera check's layout analysis uses the rotation of the body that took the test capture (NEH-435).

A test capture applies the rotation of the body that took the picture,
reported by the gphoto2 and CHDK backends under the camera lock
(test_rotation_of_the_body_used.py). The page-layout analysis of POST
/cameras/test-capture (X-Page-Layout) is run with that rotation, which
test_capture_bytes reports beside the picture, not with one read again
from the registry after the picture was taken. The colour card half of the
issue is in test_colour_card_body_used.py.

The cases run the real GPhoto2Backend against the fake libgphoto2 of
test_gphoto2_stored_format.py.

    python -m pytest tests/unit/test_layout_check_body_used.py

Version: 0.5.0
"""

import pytest

import capture.service as capture_service

from .test_rotation_of_the_body_used import (  # noqa: F401 (fixtures)
    HW_A, HW_C, PORT_A, PORT_B, SERIAL_A, SERIAL_B,
    _replace_a_by_c, _resolve_then, _save, api, backend, registry, rig, system_log,
)


# --- the camera check's layout analysis -----------------------------------------


def _record_analyser(monkeypatch):
    import capture.page_layout as page_layout

    calls = []

    def fake_analyse_page(jpeg_bytes, *, rotation_deg, page_side):
        calls.append(rotation_deg)
        return {"found": False, "reason": "no_page_sized_region", "analysis_ms": 1.0}

    monkeypatch.setattr(page_layout, "analyse_page", fake_analyse_page)
    return calls


@pytest.mark.unit
def test_the_layout_check_uses_the_rotation_of_the_body_that_took_the_test_capture(
    api, monkeypatch, rig, backend, registry,
):
    """A saved at 270, C at 90; C replaces A at position 0 after the request
    resolved A's 270. The picture is C's, so the analysis is run at 90."""
    rig.add(PORT_A, SERIAL_A)
    rig.add(PORT_B, SERIAL_B)
    _save(registry, HW_A, 270, 0)
    _save(registry, HW_C, 90, 2)
    backend.list_devices()
    _resolve_then(monkeypatch, {0: 270}, lambda: _replace_a_by_c(rig, backend))
    calls = _record_analyser(monkeypatch)

    resp = api.post("/cameras/test-capture/0?layout=true&page_side=left")

    assert resp.status_code == 200, resp.text
    assert "X-Page-Layout" in resp.headers
    assert calls == [90]


@pytest.mark.unit
def test_the_layout_check_of_a_body_left_in_place_uses_its_saved_rotation(
    api, monkeypatch, rig, backend, registry,
):
    rig.add(PORT_A, SERIAL_A)
    rig.add(PORT_B, SERIAL_B)
    _save(registry, HW_A, 270, 0)
    backend.list_devices()
    _resolve_then(monkeypatch, {0: 270})
    calls = _record_analyser(monkeypatch)

    resp = api.post("/cameras/test-capture/0?layout=true&page_side=left")

    assert resp.status_code == 200, resp.text
    assert calls == [270]


@pytest.mark.unit
def test_a_test_capture_reports_the_rotation_it_applied(monkeypatch, rig, backend, registry):
    rig.add(PORT_A, SERIAL_A)
    rig.add(PORT_B, SERIAL_B)
    _save(registry, HW_A, 270, 0)
    _save(registry, HW_C, 90, 2)
    backend.list_devices()
    monkeypatch.setattr(capture_service, "get_backend", lambda: backend)
    monkeypatch.setattr(capture_service, "is_camera_connected", lambda idx: True)
    _resolve_then(monkeypatch, {0: 270}, lambda: _replace_a_by_c(rig, backend))

    result = capture_service.test_capture_bytes(0)
    image, _elapsed = result

    assert image
    assert result.rotate_deg == 90


