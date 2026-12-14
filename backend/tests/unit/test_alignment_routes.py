"""The alignment card's routes, the recorded alignment and the capture refusal it sets (NEH-462).

- GET /cameras/alignment reports, per page role, the body of the pair
  confirmed now and its recorded alignment: missing, stale (recorded with
  another pair or role) or recorded, with its band, and whether the step is
  due. It reads the registry only.
- POST /cameras/alignment-check/{i}, the camera check's "Check alignment
  with the card", takes a test capture and reads the card for anyone who may
  take test captures, and records nothing. It reads the camera's own card
  when the camera's page is known, either card otherwise.
- POST /cameras/alignment/{i}, the camera set-up's step, is an
  administrator's: it records the reading on the body's registry record with
  the time, the username, the role and the pair. A camera that holds no
  role in the pair confirmed now is refused 409 alignment_role_unknown
  before the camera is touched; a picture without the card records nothing.
  The camera reads only its own card: the even/verso page's camera (role
  left) the right camera's card, the odd/recto page's camera (role right)
  the left camera's card.
- POST /cameras/alignment-live/{i} reads the card in one preview frame for
  anyone who may take test captures, and records nothing. The frame is
  turned by the rotation a capture by the body at that index is given. A
  photograph of the card read with a known focal length calibrates the
  camera's live readings (the focal length scaled by the frame's width)
  while the frame has the photograph's aspect ratio, until the camera's
  zoom is changed through Captua or another body is listed at its index.
  The camera's page role is listed once in ten seconds. A preview failure
  is answered as GET /cameras/preview/{i} answers it. The live reading
  does not judge the yaw (judge_yaw false); the photographs do. Both
  readings carry the bands' limits: the aim's good and acceptable, and the
  yaw's limit for a photograph.
- An alignment recorded with another version of the card than version 3
  is stale. One recorded with version 3 before the aim was read (no
  aim_mm or aim_band, a position_band) is read with its stored band.
- Every reading answers 503 alignment_unavailable, before any camera is
  touched, where OpenCV cannot be imported.
- A capture into a real volume is refused 409 camera_alignment_adjust while
  a camera it would trigger is recorded in the band "adjust" for the pair
  confirmed now; never into a testing volume, never for a step not done or
  stale, and never because of a camera check's reading. An administrator's
  allow_misaligned_camera takes it; anyone else's is refused 403.

The reader itself is stood in for here, so these tests run without OpenCV;
tests/unit/test_alignment_card.py reads real synthetic pictures. The unit
and the fake cameras are those of test_capture_refusals_set_up.py: body A
at index 0 holds role left (the even/verso page) and body B at index 1
role right.

    python -m pytest tests/unit/test_alignment_routes.py

Version: 0.5.0
"""

import json

import pytest

import capture.service as capture_service
from capture import alignment_card
from capture.camera_alignment import evaluate
from tests.unit.test_capture_refusals_set_up import (  # noqa: F401  (fixture)
    A, B, _counts, _dual, _ok, _refused, _single, _write_roles, rig,
)
from tests.unit.test_testing_space_capture import (  # noqa: F401  (fixtures)
    _testing_volume, backend, lookups, unit,
)

pytestmark = pytest.mark.unit


def _stub_capture(monkeypatch, jpeg_bytes=b"\xff\xd8fake", rotate_deg=0):
    """test_capture_bytes answers with these bytes; returns the list of cameras it was asked for."""
    asked = []

    def taken(camera_index, resolution="medium", focus_check=False):
        asked.append((camera_index, resolution))
        return capture_service.TakenTestCapture(jpeg_bytes, 0.1, rotate_deg)

    monkeypatch.setattr(capture_service, "test_capture_bytes", taken)
    return asked


def _jpeg(width, height):
    """A plain grey JPEG of this size, as a camera's preview frame."""
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("L", (width, height), 128).save(buf, format="JPEG")
    return buf.getvalue()


def _stub_preview(monkeypatch, frame=None, error=None):
    """capture_preview_frame answers with this frame, or raises `error`; returns the list of (camera,
    resolution) it was asked for."""
    import capture.service_preview as service_preview

    asked = []

    def preview(camera_index, resolution="medium"):
        asked.append((camera_index, resolution))
        if error is not None:
            raise error
        return frame if frame is not None else _jpeg(960, 640)

    monkeypatch.setattr(service_preview, "capture_preview_frame", preview)
    return asked


def _reading(band="good", read=True):
    if not read:
        return {"read": False, "why": "no_markers", "card_version": "v3", "card": "left_camera",
                "markers_found": []}
    return {
        "read": True, "card_version": "v3", "card": "left_camera",
        "aim_mm": 1.5, "aim_band": band, "yaw_deg": 0.2, "yaw_band": "good", "position_mm": 1.0,
        "front_stop_to_centre_mm": 256.0, "band": band,
        "rotation_deg": 0.2, "tilt_deg": 0.3, "tilt_about_gutter_deg": 0.3,
        "gutter": {"picture_edge": "left", "inside": True, "distance_mm": 3.0, "signed_mm": 3.0,
                   "front_end_signed_mm": 3.1, "back_end_signed_mm": 2.9, "outside_beyond_tolerance": False},
        "dpi_along_gutter": 331.0, "dpi_across_gutter": 330.0, "card_fill_fraction": 0.4,
        "markers_found": [0, 1, 2, 4], "markers_expected_in_view": [0, 1, 2, 4], "markers_dropped": 0,
        "reprojection_error_px": 0.1, "focal_mm": 24.0,
        "focal_source": "exif_model", "focal_assumed": False, "distortion": "fitted",
        "card_outline_px": [[0.0, 0.0]],
    }


@pytest.fixture(autouse=True)
def _no_live_state():
    """The live reading's process memory (calibrations and page roles) starts empty in every test."""
    from app.api import cameras_alignment

    cameras_alignment.forget_alignment_live_state()
    yield
    cameras_alignment.forget_alignment_live_state()


@pytest.fixture
def reader(monkeypatch):
    """The card reader stood in for: `result` is what the next read answers; `reads` lists each read's
    rotation, `cards` the card each read expected and `options` the options each read was given."""
    state = {"result": _reading(), "available": True, "reads": [], "cards": [], "options": []}

    def read_jpeg(jpeg_bytes, *, rotation_deg=0, expect_card=None, **options):
        state["reads"].append(rotation_deg)
        state["cards"].append(expect_card)
        state["options"].append(options)
        return dict(state["result"]), object()

    monkeypatch.setattr(alignment_card, "available", lambda: state["available"])
    monkeypatch.setattr(alignment_card, "read_jpeg", read_jpeg)
    monkeypatch.setattr(alignment_card, "overlay_jpeg", lambda gray, result: b"overlay")
    return state


def _registry():
    from capture.camera_registry import CameraRegistry
    return CameraRegistry()


def _record(hw, band, role, pair=None):
    """An alignment recorded straight into the registry."""
    _registry().set_alignment(hw, alignment_card.summary(_reading(band)), role=role,
                              pair=pair or {"left": A, "right": B}, recorded_by="u-admin")


def _status(unit, caller="operator"):
    resp = unit.get(caller, "/cameras/alignment")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    return body, {c["role"]: c for c in body["cameras"]}


# ---------------------------------------------------------------------------
# The recorded alignment
# ---------------------------------------------------------------------------

def test_with_nothing_recorded_the_step_is_due_for_both_cameras(rig, reader):
    body, cams = _status(rig)

    assert body["step_due"] is True and body["available"] is True
    assert cams["left"]["state"] == cams["right"]["state"] == "missing"
    assert cams["left"]["hardware_id"] == A and cams["right"]["hardware_id"] == B


def test_the_status_says_when_the_card_cannot_be_read_here(rig, reader):
    reader["available"] = False
    assert _status(rig)[0]["available"] is False


def test_recorded_with_the_pair_confirmed_now_both_cameras_are_recorded(rig, reader):
    _record(A, "good", "left")
    _record(B, "acceptable", "right")

    body, cams = _status(rig, "reviewer")

    assert body["step_due"] is False
    assert (cams["left"]["state"], cams["left"]["band"]) == ("recorded", "good")
    assert (cams["right"]["state"], cams["right"]["band"]) == ("recorded", "acceptable")
    assert cams["left"]["alignment"]["recorded_by"] == "u-admin"


def test_confirming_the_pages_again_as_another_pair_makes_the_alignment_stale(rig, reader):
    _record(A, "good", "left")
    _record(B, "good", "right")

    # The bodies exchanged: B now photographs the even/verso page, as
    # PUT /cameras/roles stores it.
    _registry().set_roles(B, A, ports={}, backend="gphoto2", confirmed_by="u-operator")
    body, cams = _status(rig)

    assert body["step_due"] is True
    assert cams["left"]["state"] == cams["right"]["state"] == "stale"
    assert cams["left"]["band"] is None


def test_evaluate_reads_a_record_of_another_role_or_pair_as_stale():
    pair = {"left": A, "right": B}
    rec = {"role": "left", "pair": dict(pair), "readings": {"band": "adjust", "card_version": "v3"}}

    assert evaluate({A: rec}, pair)["cameras"]["left"]["state"] == "recorded"
    assert evaluate({A: {**rec, "role": "right"}}, pair)["cameras"]["left"]["state"] == "stale"
    assert evaluate({A: {**rec, "pair": {"left": A, "right": "other"}}}, pair)["cameras"]["left"]["state"] == "stale"
    # A reading of another version of the card, or of none, is stale too.
    for version in ("v1", "v2", None):
        old = {**rec, "readings": {"band": "adjust", "card_version": version}}
        assert evaluate({A: old}, pair)["cameras"]["left"]["state"] == "stale"
    none = evaluate({A: rec}, None)
    assert none["step_due"] is True and none["cameras"]["left"] == {
        "role": "left", "hardware_id": None, "state": "missing", "band": None, "alignment": None,
        "stale_reason": None}


def test_a_stale_alignment_says_whether_the_pair_or_the_card_made_it_stale():
    pair = {"left": A, "right": B}
    rec = {"role": "left", "pair": dict(pair), "readings": {"band": "good", "card_version": "v3"}}
    old_card = {**rec, "readings": {"band": "good", "card_version": "v1"}}

    def left(stored, confirmed=pair):
        return evaluate({A: stored}, confirmed)["cameras"]["left"]

    assert left({**rec, "role": "right"})["stale_reason"] == "pair"
    assert left({**rec, "pair": {"left": A, "right": "other"}})["stale_reason"] == "pair"
    assert left(old_card)["stale_reason"] == "card"
    # Both at once: the pair comes first.
    assert left({**old_card, "role": "right"})["stale_reason"] == "pair"
    assert left(rec)["state"] == "recorded" and left(rec)["stale_reason"] is None
    assert left(rec, None)["state"] == "missing" and left(rec, None)["stale_reason"] is None


def test_an_alignment_recorded_with_the_first_card_is_stale_and_refuses_nothing(rig, reader):
    stored = {**alignment_card.summary(_reading("adjust")), "card_version": "v1"}
    for hw, role in ((A, "left"), (B, "right")):
        _registry().set_alignment(hw, stored, role=role, pair={"left": A, "right": B}, recorded_by="u-admin")

    body, cams = _status(rig)

    assert body["step_due"] is True
    assert cams["left"]["state"] == cams["right"]["state"] == "stale"
    _ok(_dual(rig, rig.real_volume.id))


def _record_before_the_aim(hw, band, role):
    """An alignment as recorded before the aim was read: no aim_mm or aim_band, a position_band."""
    readings = {key: value for key, value in alignment_card.summary(_reading(band)).items()
                if key not in ("aim_mm", "aim_band")}
    readings.update(yaw_band=band, position_band="good")
    _registry().set_alignment(hw, readings, role=role, pair={"left": A, "right": B}, recorded_by="u-admin")


def test_an_alignment_recorded_before_the_aim_is_read_with_its_stored_band(rig, reader):
    _record_before_the_aim(A, "adjust", "left")
    _record_before_the_aim(B, "good", "right")

    body, cams = _status(rig)

    assert body["step_due"] is False
    assert (cams["left"]["state"], cams["left"]["band"]) == ("recorded", "adjust")
    assert (cams["right"]["state"], cams["right"]["band"]) == ("recorded", "good")
    assert "aim_mm" not in cams["left"]["alignment"]["readings"]
    detail = _refused(_dual(rig, rig.real_volume.id), "camera_alignment_adjust")
    assert detail["cameras"] == [0]


def test_the_registry_refuses_an_alignment_for_a_body_it_does_not_know(rig):
    with pytest.raises(KeyError):
        _registry().set_alignment("nobody", {}, role="left", pair={"left": A, "right": B}, recorded_by="x")
    assert _registry().get_alignment("nobody") is None


# ---------------------------------------------------------------------------
# The camera check's reading and the set-up's step
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/cameras/alignment-check/0", "/cameras/alignment/0",
                                  "/cameras/alignment-live/0"])
def test_without_opencv_every_read_answers_503_before_a_camera_is_touched(rig, reader, monkeypatch, path):
    reader["available"] = False
    asked = _stub_capture(monkeypatch)
    frames = _stub_preview(monkeypatch)

    resp = rig.post("admin", path)

    assert resp.status_code == 503, resp.text
    assert resp.json()["detail"]["code"] == "alignment_unavailable"
    assert asked == [] and frames == [] and reader["reads"] == []
    assert rig.backend.listings == 0


@pytest.mark.parametrize("caller", ["operator", "admin"])
def test_the_camera_checks_reading_records_nothing(rig, reader, monkeypatch, caller):
    asked = _stub_capture(monkeypatch, rotate_deg=270)
    reader["result"] = _reading("adjust")
    before = json.loads(_registry().registry_path.read_text())

    resp = rig.post(caller, "/cameras/alignment-check/1")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["camera_index"] == 1 and body["rotation_deg"] == 270
    assert body["result"]["band"] == "adjust" and body["recorded"] is None
    assert body["overlay_jpeg"] == "b3ZlcmxheQ=="  # base64 of b"overlay"
    assert asked == [(1, "high")] and reader["reads"] == [270]
    # Camera 1 holds role right, the odd/recto page, which the left camera photographs.
    assert reader["cards"] == ["left_camera"]
    assert json.loads(_registry().registry_path.read_text()) == before


def test_the_camera_check_reads_either_card_when_the_cameras_page_is_not_known(rig, reader, monkeypatch):
    _stub_capture(monkeypatch)
    _write_roles(confirmed=False)

    resp = rig.post("operator", "/cameras/alignment-check/0")

    assert resp.status_code == 200, resp.text
    assert reader["cards"] == [None]


def test_the_set_up_step_records_the_reading_for_the_cameras_body(rig, reader, monkeypatch):
    _stub_capture(monkeypatch)
    reader["result"] = _reading("acceptable")

    resp = rig.post("admin", "/cameras/alignment/1")

    assert resp.status_code == 200, resp.text
    recorded = resp.json()["recorded"]
    assert recorded["role"] == "right" and recorded["recorded_by"] == "u-admin"
    assert recorded["pair"] == {"left": A, "right": B}
    assert recorded["readings"] == alignment_card.summary(_reading("acceptable"))
    stored = _registry().get_alignment(B)
    assert stored == recorded and stored["recorded_at"]
    assert _registry().get_alignment(A) is None
    assert reader["cards"] == ["left_camera"]

    _stub_capture(monkeypatch)
    assert rig.post("admin", "/cameras/alignment/0").status_code == 200
    assert reader["cards"] == ["left_camera", "right_camera"]


@pytest.mark.parametrize("caller", ["operator", "reviewer"])
def test_only_an_administrator_records(rig, reader, monkeypatch, caller):
    asked = _stub_capture(monkeypatch)

    assert rig.post(caller, "/cameras/alignment/0").status_code == 403
    assert asked == [] and _registry().get_alignment(A) is None


def test_a_picture_without_the_card_records_nothing(rig, reader, monkeypatch):
    _stub_capture(monkeypatch)
    _record(A, "good", "left")
    before = _registry().get_alignment(A)
    reader["result"] = _reading(read=False)

    resp = rig.post("admin", "/cameras/alignment/0")

    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["read"] is False and resp.json()["recorded"] is None
    assert _registry().get_alignment(A) == before


def test_a_camera_without_a_confirmed_page_is_refused_before_it_is_touched(rig, reader, monkeypatch):
    asked = _stub_capture(monkeypatch)
    _write_roles(confirmed=False)

    resp = rig.post("admin", "/cameras/alignment/0")

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "alignment_role_unknown"
    assert asked == []


def test_a_camera_that_is_not_listed_is_not_found(rig, reader, monkeypatch):
    _stub_capture(monkeypatch)
    assert rig.post("admin", "/cameras/alignment/5").status_code == 404


# ---------------------------------------------------------------------------
# The live reading
# ---------------------------------------------------------------------------

LIMITS = {"aim_mm": [5.0, 15.0], "yaw_deg": [3.0]}


def _identifying(monkeypatch, rig):
    """The rig's backend tells bodies apart at capture, as gphoto2 and CHDK do."""
    monkeypatch.setattr(type(rig.backend), "identifies_bodies_at_capture", True, raising=False)


def _photograph(rig, monkeypatch, reader, focal_px=5000.0, width=4000, height=6000, assumed=False,
                camera=1):
    """A photograph of the card read by the camera check, with this focal length and upright size."""
    _stub_capture(monkeypatch, rotate_deg=90)
    reader["result"] = {**_reading(), "focal_px": focal_px, "focal_assumed": assumed,
                        "width_px": width, "height_px": height}
    resp = rig.post("operator", f"/cameras/alignment-check/{camera}")
    assert resp.status_code == 200, resp.text
    reader["result"] = _reading()
    return resp.json()


def _live(rig, camera=1, caller="operator"):
    resp = rig.post(caller, f"/cameras/alignment-live/{camera}")
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.parametrize("caller,status", [("operator", 200), ("admin", 200), ("reviewer", 403)])
def test_the_live_reading_is_anyones_who_may_take_test_captures(rig, reader, monkeypatch, caller, status):
    frames = _stub_preview(monkeypatch)

    resp = rig.post(caller, "/cameras/alignment-live/0")

    assert resp.status_code == status, resp.text
    assert frames == ([(0, "high")] if status == 200 else [])


def test_the_live_reading_reads_one_preview_frame_and_records_nothing(rig, reader, monkeypatch):
    _identifying(monkeypatch, rig)
    asked = _stub_capture(monkeypatch)
    frames = _stub_preview(monkeypatch)
    reader["result"] = _reading("adjust")
    before = json.loads(_registry().registry_path.read_text())

    body = _live(rig)

    assert frames == [(1, "high")] and asked == []
    assert body["camera_index"] == 1 and body["result"]["band"] == "adjust"
    assert body["frame_jpeg"] == "b3ZlcmxheQ==" and body["limits"] == LIMITS
    assert "recorded" not in body
    # Camera 1 holds role right, the odd/recto page, which the left camera photographs.
    assert reader["cards"] == ["left_camera"]
    assert json.loads(_registry().registry_path.read_text()) == before
    assert _registry().get_alignment(B) is None


def test_the_live_reading_turns_the_frame_by_the_bodys_rotation(rig, reader, monkeypatch):
    _identifying(monkeypatch, rig)
    _stub_preview(monkeypatch)

    # Never saved: the default for the body's role (right, 90).
    assert _live(rig)["rotation_deg"] == 90
    _registry().update_orientation(B, 180)
    body = _live(rig)

    assert body["rotation_deg"] == 180
    assert reader["reads"] == [90, 180]


@pytest.mark.parametrize("error,status,code", [
    ("not_connected", 404, None),
    ("frame_failed", 503, "preview_frame_failed"),
    ("not_answering", 503, "camera_not_answering"),
])
def test_the_live_reading_answers_a_preview_failure_as_the_preview_does(rig, reader, monkeypatch,
                                                                        error, status, code):
    from capture.backends.errors import (CameraNotAnsweringError, CameraNotConnectedError,
                                         PreviewFrameFailedError)

    exc = {"not_connected": CameraNotConnectedError("Camera 1 is not connected"),
           "frame_failed": PreviewFrameFailedError("no frame"),
           "not_answering": CameraNotAnsweringError(1)}[error]
    _stub_preview(monkeypatch, error=exc)

    live = rig.post("operator", "/cameras/alignment-live/1")
    preview = rig.get("operator", "/cameras/preview/1")

    assert live.status_code == preview.status_code == status, live.text
    assert live.json()["detail"] == preview.json()["detail"]
    if code is not None:
        assert live.json()["detail"]["code"] == code
    assert reader["reads"] == []


def test_a_live_reading_without_a_photograph_is_not_calibrated(rig, reader, monkeypatch):
    _stub_preview(monkeypatch)

    body = _live(rig)

    assert body["calibrated"] is False
    assert "focal_px" not in reader["options"][0]


def test_a_photograph_calibrates_the_live_reading_scaled_by_width(rig, reader, monkeypatch):
    _identifying(monkeypatch, rig)
    _photograph(rig, monkeypatch, reader, focal_px=5000.0, width=4000, height=6000)
    # Delivered 960 x 640 and turned 90 degrees: 640 x 960 upright, the photograph's 2:3.
    _stub_preview(monkeypatch, frame=_jpeg(960, 640))

    body = _live(rig)

    assert body["calibrated"] is True
    assert reader["options"][-1]["focal_px"] == pytest.approx(5000.0 * 640 / 4000)


def test_a_photograph_with_an_assumed_focal_length_does_not_calibrate(rig, reader, monkeypatch):
    _identifying(monkeypatch, rig)
    _photograph(rig, monkeypatch, reader, assumed=True)
    _stub_preview(monkeypatch)

    assert _live(rig)["calibrated"] is False
    assert "focal_px" not in reader["options"][-1]


def test_a_frame_of_another_aspect_ratio_is_not_calibrated(rig, reader, monkeypatch):
    _identifying(monkeypatch, rig)
    _photograph(rig, monkeypatch, reader, width=3000, height=4000)   # 3:4 upright
    _stub_preview(monkeypatch, frame=_jpeg(960, 640))                 # 2:3 upright

    assert _live(rig)["calibrated"] is False
    assert "focal_px" not in reader["options"][-1]


def test_a_calibration_belongs_to_its_camera(rig, reader, monkeypatch):
    _identifying(monkeypatch, rig)
    _photograph(rig, monkeypatch, reader, camera=1)
    _stub_preview(monkeypatch)

    assert _live(rig, camera=0)["calibrated"] is False


@pytest.mark.parametrize("how", ["zoom_factor", "zoom_step"])
def test_a_zoom_change_clears_the_cameras_calibration(rig, reader, monkeypatch, how):
    import capture.service_controls as service_controls

    _identifying(monkeypatch, rig)
    _photograph(rig, monkeypatch, reader)
    _stub_preview(monkeypatch)
    assert _live(rig)["calibrated"] is True
    monkeypatch.setattr(service_controls, "apply_zoom", lambda i, f: None)
    monkeypatch.setattr(service_controls, "set_camera_controls", lambda i, c: None)
    monkeypatch.setattr(service_controls, "apply_zoom_step", lambda i, s: s)
    monkeypatch.setattr(rig.backend, "get_capabilities", lambda: {"zoom_steps": True}, raising=False)
    body = {"zoom_factor": 1.5} if how == "zoom_factor" else {"zoom_step": 3}

    assert rig.post("operator", "/cameras/settings/1", body).status_code == 200

    assert _live(rig)["calibrated"] is False


def test_another_body_at_the_index_clears_the_calibration(rig, reader, monkeypatch):
    from app.api import cameras_alignment

    _identifying(monkeypatch, rig)
    clock = [1000.0]
    monkeypatch.setattr(cameras_alignment, "_now", lambda: clock[0])
    _photograph(rig, monkeypatch, reader)
    _stub_preview(monkeypatch)
    assert _live(rig)["calibrated"] is True

    rig.backend.rows[1]["hardware_id"] = "canoneosrebelt7_3333333"
    clock[0] += cameras_alignment.LIVE_ROLE_TTL_S + 1

    assert _live(rig)["calibrated"] is False


def test_the_live_reading_lists_the_cameras_once_in_ten_seconds(rig, reader, monkeypatch):
    from app.api import cameras_alignment

    clock = [1000.0]
    monkeypatch.setattr(cameras_alignment, "_now", lambda: clock[0])
    _stub_preview(monkeypatch)

    for _ in range(3):
        _live(rig)
        clock[0] += 3.0
    assert rig.backend.listings == 1
    clock[0] += cameras_alignment.LIVE_ROLE_TTL_S
    _live(rig)
    assert rig.backend.listings == 2
    assert reader["cards"] == ["left_camera"] * 4


def test_the_photograph_reading_carries_the_limits(rig, reader, monkeypatch):
    _stub_capture(monkeypatch)

    assert rig.post("operator", "/cameras/alignment-check/1").json()["limits"] == LIMITS
    assert rig.post("admin", "/cameras/alignment/1").json()["limits"] == LIMITS
    assert LIMITS == {"aim_mm": [alignment_card.AIM_GOOD_MM, alignment_card.AIM_ACCEPTABLE_MM],
                      "yaw_deg": [alignment_card.YAW_ADJUST_DEG]}


def test_only_the_live_reading_leaves_the_yaw_unjudged(rig, reader, monkeypatch):
    _stub_capture(monkeypatch)
    _stub_preview(monkeypatch)

    rig.post("operator", "/cameras/alignment-check/1")
    rig.post("admin", "/cameras/alignment/1")
    body = _live(rig)

    assert [o.get("judge_yaw", True) for o in reader["options"]] == [True, True, False]
    assert body["limits"] == LIMITS


# ---------------------------------------------------------------------------
# The capture refusal
# ---------------------------------------------------------------------------

def _post_as(unit, caller, dual, volume_id, **extra):
    body = {"project_name": unit.real_project.name, "volume_id": volume_id, **extra}
    if dual:
        return unit.post(caller, "/cameras/capture/dual", body)
    return unit.post(caller, "/cameras/capture", {**body, "camera_index": 0})


@pytest.mark.parametrize("dual", [True, False], ids=["dual", "single"])
@pytest.mark.parametrize("caller", ["operator", "admin"])
def test_a_capture_into_a_real_volume_is_refused_while_a_camera_is_to_adjust(rig, caller, dual):
    _record(A, "adjust", "left")
    _record(B, "good", "right")
    shots, counts = list(rig.backend.requested), _counts(rig)

    detail = _refused(_post_as(rig, caller, dual, rig.real_volume.id), "camera_alignment_adjust")

    assert detail["cameras"] == [0]
    assert detail["may_override"] is (caller == "admin")
    assert rig.backend.requested == shots and _counts(rig) == counts


def test_a_retake_is_refused_too(rig):
    _record(A, "adjust", "left")
    _refused(_dual(rig, rig.real_volume.id, record_id=rig.real_record_id), "camera_alignment_adjust")


def test_a_single_capture_is_refused_only_for_its_own_camera(rig):
    _record(B, "adjust", "right")

    _ok(_single(rig, rig.real_volume.id))
    assert _refused(_dual(rig, rig.real_volume.id), "camera_alignment_adjust")["cameras"] == [1]


@pytest.mark.parametrize("band", ["good", "acceptable"])
def test_good_and_acceptable_cameras_capture(rig, band):
    _record(A, band, "left")
    _record(B, band, "right")
    _ok(_dual(rig, rig.real_volume.id))


def test_a_step_never_done_or_stale_refuses_nothing(rig):
    _ok(_dual(rig, rig.real_volume.id))
    _record(A, "adjust", "left", pair={"left": A, "right": "an-earlier-body"})
    _ok(_dual(rig, rig.real_volume.id))


def test_a_camera_checks_reading_never_refuses_a_capture(rig, reader, monkeypatch):
    _stub_capture(monkeypatch)
    reader["result"] = _reading("adjust")
    assert rig.post("operator", "/cameras/alignment-check/0").status_code == 200
    _ok(_dual(rig, rig.real_volume.id))


def test_a_testing_volume_is_never_refused(rig):
    _record(A, "adjust", "left")
    project, volume = _testing_volume(rig)
    resp = rig.post("testing", "/cameras/capture/dual",
                    {"project_name": project["name"], "volume_id": volume["id"]})
    _ok(resp)


def test_an_administrator_captures_anyway_for_that_request_only(rig):
    _record(A, "adjust", "left")

    _ok(_post_as(rig, "admin", True, rig.real_volume.id, allow_misaligned_camera=True))
    _refused(_post_as(rig, "admin", True, rig.real_volume.id), "camera_alignment_adjust")


def test_anyone_else_sending_the_allowance_is_refused(rig):
    _record(A, "adjust", "left")
    shots = list(rig.backend.requested)

    resp = _post_as(rig, "operator", True, rig.real_volume.id, allow_misaligned_camera=True)

    assert resp.status_code == 403, resp.text
    assert resp.json()["detail"]["code"] == "alignment_override_admin_only"
    assert rig.backend.requested == shots
