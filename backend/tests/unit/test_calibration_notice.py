"""capture.project_manager: the notice that a camera has no focus calibration.

A capture's camera configuration comes from default_camera_config_from_registry.
When the body has no stored focus calibration it logs that autofocus will be
used and that calibration would help. Only a backend that can run autofocus
calibration (capabilities["autofocus_calibration"]) logs it; a DSLR or CHDK
body has no such calibration to run.

Version: 0.5.0
"""

import types

import pytest

from capture import project_manager
from capture import service


def _registry():
    return types.SimpleNamespace(
        get_camera_by_index=lambda idx: ("hw", {"orientation": 90, "calibration": {}})
    )


def _backend(calibrates):
    return types.SimpleNamespace(
        get_capabilities=lambda: {"autofocus_calibration": calibrates}
    )


def _notices(monkeypatch):
    seen = []
    monkeypatch.setattr(project_manager.subprocess_logger, "warning",
                        lambda message, *a, **k: seen.append(str(message)))
    return [seen]


@pytest.mark.unit
def test_a_backend_without_focus_calibration_logs_no_notice(monkeypatch):
    monkeypatch.setattr(service, "_backend", _backend(False))
    seen, = _notices(monkeypatch)

    config, hw_id = project_manager.default_camera_config_from_registry(0, registry=_registry())

    assert not [m for m in seen if "no calibration data" in m]
    assert config["autofocus_on_capture"] is True


@pytest.mark.unit
def test_a_backend_with_focus_calibration_logs_the_notice(monkeypatch):
    monkeypatch.setattr(service, "_backend", _backend(True))
    seen, = _notices(monkeypatch)

    project_manager.default_camera_config_from_registry(0, registry=_registry())

    assert [m for m in seen if "no calibration data" in m]


@pytest.mark.unit
def test_the_notice_never_builds_a_backend(monkeypatch):
    monkeypatch.setattr(service, "_backend", None)
    monkeypatch.setattr(service, "get_backend",
                        lambda: pytest.fail("the notice built a backend"))
    seen, = _notices(monkeypatch)

    project_manager.default_camera_config_from_registry(0, registry=_registry())

    assert not [m for m in seen if "no calibration data" in m]
