"""A camera that is not answering comes before the camera set-up (NEH-499).

A listed row with not_answering (a hung init, NEH-418, or a body whose USB
resets are used up, NEH-499) and no serial cached for its port has no
identity, so the set-up check reports identity_missing and pair_changed.
Camera set-up cannot help with a body that cannot be opened. While such a
row is listed and set-up would be needed:

- a page capture and a quick scan capture are refused 503
  `camera_not_answering`, naming that camera's index, the shape the open
  path gives, instead of 409 `camera_setup_needed`;
- GET /cameras/setup reports no set-up needed, so the capture screen does
  not open the camera step.

A not-answering row while set-up is not needed refuses nothing here: the
capture reaches the cameras, and the open of that camera answers.

    python -m pytest tests/unit/test_capture_refusal_not_answering.py

Version: 0.5.0
"""

import pytest

import capture.service as capture_service
from tests.unit.test_capture_refusals_set_up import (  # noqa: F401  (fixtures)
    _dual, _ok, _single, backend, lookups, rig, unit,
)
from tests.unit.test_camera_setup_route import (
    A, B, CONFIRMED, _FakeBackend, _client_as, _devices, _install, _record, _write_registry,
)
from tests.unit.test_quick_scan import (  # noqa: F401  (fixtures)
    _capture, _start, cams, people,
)

PLACEHOLDER = "canoneosrebelt7_idx1"


def _silent(row):
    """`row` as a body that is not answering and has no serial cached for its port."""
    return {**row, "hardware_id": PLACEHOLDER, "serial": None, "not_answering": True}


def _not_answering(resp, index):
    assert resp.status_code == 503, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "camera_not_answering", resp.text
    assert detail["camera_index"] == index, resp.text
    assert detail["message"], resp.text


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["single", "dual", "dual_retake"])
def test_a_page_capture_is_refused_naming_the_camera_not_answering(rig, kind):
    rig.backend.rows[1] = _silent(rig.backend.rows[1])
    shots = list(rig.backend.requested)

    resp = {
        "single": lambda: _single(rig, rig.real_volume.id),
        "dual": lambda: _dual(rig, rig.real_volume.id),
        "dual_retake": lambda: _dual(rig, rig.real_volume.id, record_id=rig.real_record_id),
    }[kind]()

    _not_answering(resp, 1)
    assert rig.backend.requested == shots, "a refused capture never reaches the camera"


@pytest.mark.unit
def test_a_not_answering_row_refuses_nothing_while_set_up_is_not_needed(rig):
    rig.backend.rows[1] = {**rig.backend.rows[1], "not_answering": True}
    _ok(_single(rig, rig.real_volume.id))


def _setup_registry():
    _write_registry(
        {A: _record("left", CONFIRMED, "1-1.2"), B: _record("right", CONFIRMED, "1-1.3")},
        confirmed_pair={"left": A, "right": B},
    )


@pytest.mark.unit
def test_setup_reports_no_set_up_needed_while_a_camera_is_not_answering(client, monkeypatch):
    rows = _devices()
    rows[1] = _silent(rows[1])
    _install(monkeypatch, _FakeBackend(rows))
    _setup_registry()

    body = _client_as(client, "op", "operator").get("/cameras/setup").json()

    assert body["needs_setup"] is False
    assert body["reasons"] == []


@pytest.mark.unit
def test_setup_still_reports_set_up_needed_without_a_camera_not_answering(client, monkeypatch):
    rows = _devices()
    rows[1] = {**rows[1], "hardware_id": PLACEHOLDER, "serial": None}
    _install(monkeypatch, _FakeBackend(rows))
    _setup_registry()

    body = _client_as(client, "op", "operator").get("/cameras/setup").json()

    assert body["needs_setup"] is True
    assert [r["code"] for r in body["reasons"]] == ["identity_missing", "pair_changed"]


@pytest.mark.unit
def test_a_quick_scan_capture_is_refused_naming_the_camera_not_answering(
        client, db_session, people, cams, monkeypatch):
    rows = [{"hardware_id": "hw-a", "index": 0, "usb_port": None},
            {"hardware_id": "canonx_idx1", "index": 1, "usb_port": None, "not_answering": True}]
    monkeypatch.setattr(cams, "list_devices", lambda: [dict(r) for r in rows])
    h = people["operator"][1]
    sid = _start(client, h)["id"]

    _not_answering(_capture(client, h, sid), 1)
    assert cams.configs == []
