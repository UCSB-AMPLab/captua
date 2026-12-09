"""The camera routes' answer for a camera that is not answering (NEH-418).

The backend is a fake that raises CameraNotAnsweringError, or reports a
device row with not_answering. A counted camera route also marks its
context (unit_activity.camera_request), which the backend reads to tell a
stuck init inside counted work from one in a live preview.

    python -m pytest tests/unit/test_camera_not_answering_routes.py

Version: 0.5.0
"""

import pytest

import capture.service as capture_service
import capture.service_preview as service_preview
from app.core import unit_activity
from capture.backends.errors import CameraNotAnsweringError
from tests.unit.test_test_capture_route import _client_as, _install_default_config


class _NotAnswering:
    def capture_image(self, path, camera_config, capture_output=False):
        raise CameraNotAnsweringError(1)

    def list_devices(self):
        return [
            {"index": 0, "model": "Canon EOS 1500D", "hardware_id": "canon_a", "serial": "A",
             "not_answering": True},
            {"index": 1, "model": "Canon EOS 1500D", "hardware_id": "canon_b", "serial": "B"},
        ]


@pytest.fixture
def not_answering(monkeypatch):
    backend = _NotAnswering()
    monkeypatch.setattr(capture_service, "is_camera_connected", lambda idx: True)
    monkeypatch.setattr(capture_service, "get_backend", lambda: backend)
    return backend


def _expect_not_answering(resp, index):
    assert resp.status_code == 503, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "camera_not_answering"
    assert detail["camera_index"] == index


@pytest.mark.unit
def test_preview_answers_camera_not_answering(client, monkeypatch, not_answering):
    def preview(index, resolution="medium"):
        raise CameraNotAnsweringError(index)

    monkeypatch.setattr(service_preview, "capture_preview_frame", preview)
    _expect_not_answering(_client_as(client, "op", "operator").get("/cameras/preview/0"), 0)


@pytest.mark.unit
def test_test_capture_answers_camera_not_answering(client, monkeypatch, not_answering):
    _install_default_config(monkeypatch)
    _expect_not_answering(_client_as(client, "op", "operator").post("/cameras/test-capture/1"), 1)


@pytest.mark.unit
def test_device_rows_carry_not_answering(client, not_answering):
    resp = _client_as(client, "op", "operator").get("/cameras/devices")
    assert resp.status_code == 200, resp.text
    rows = {row["index"]: row for row in resp.json()}
    assert rows[0]["not_answering"] is True
    assert rows[1]["not_answering"] is False


@pytest.mark.unit
def test_a_counted_camera_route_runs_in_a_marked_context(client, monkeypatch):
    seen = {}

    class Backend:
        def capture_image(self, path, camera_config, capture_output=False):
            seen["counted"] = unit_activity.in_camera_request()
            raise RuntimeError("stop here")

    monkeypatch.setattr(capture_service, "is_camera_connected", lambda idx: True)
    monkeypatch.setattr(capture_service, "get_backend", lambda: Backend())
    _install_default_config(monkeypatch)
    _client_as(client, "op", "operator").post("/cameras/test-capture/0")
    assert seen == {"counted": True}


@pytest.mark.unit
def test_the_preview_route_is_not_marked(client, monkeypatch):
    seen = {}

    def preview(index, resolution="medium"):
        seen["counted"] = unit_activity.in_camera_request()
        return b"\xff\xd8"

    monkeypatch.setattr(service_preview, "capture_preview_frame", preview)
    assert _client_as(client, "op", "operator").get("/cameras/preview/0").status_code == 200
    assert seen == {"counted": False}
