"""capture.alignment_card reads rotation, tilt, the gutter edge and DPI from synthetic pictures of the card (NEH-462).

Each case renders the card with a known pose (tests/unit/alignment_synth.py),
encodes it as a JPEG with the EXIF a camera writes, reads it, and compares
every number with the truth computed from the known homography and rotation.
The tolerances are the card reader's, stated before measuring: rotation 0.05
degrees; tilt (total and each axis) 0.15 degrees when the focal length is
known, 20% of the true tilt plus 0.15 degrees when it is assumed; gutter
edge position 0.3 mm; DPI 0.3%; the bands match the true bands. Then: a
picture turned by the camera's rotation is read upright, a covered marker
is reported as unreadable inside the picture, a picture without the card
gives no reading and its reason, the overlay is a reduced JPEG, and the
camera set-up's step reads and records a synthetic picture end to end.

These tests need OpenCV, which the backend's pixi environment carries. They
are skipped, module and all, where cv2 cannot be imported, so the rest of
the suite runs without it.

    python -m pytest tests/unit/test_alignment_card.py

Version: 0.5.0
"""

import json

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2", reason="OpenCV is not installed: the alignment card cannot be read here")

from capture import alignment_card as ac  # noqa: E402
from tests.unit import alignment_synth as synth  # noqa: E402

pytestmark = [pytest.mark.unit, pytest.mark.alignment]

W, H = 3000, 2000
T7 = dict(w=W, h=H, sensor=22.3, model="Canon EOS REBEL T7")
A25 = dict(w=2304, h=1728, sensor=6.17, model="Canon PowerShot A2500")
TOL = dict(rot=0.05, tilt=0.15, gutter=0.3, dpi_rel=0.003)


def _case(name, cam, f_mm, distance, exif=True, **kw):
    return pytest.param(dict(cam=cam, f_mm=f_mm, distance=distance, exif=exif, kw=kw), id=name)


CASES = [
    _case("square", T7, 24, 495),
    _case("rot_+0.4", T7, 24, 495, roll=0.4),
    _case("rot_-1.6", T7, 24, 495, roll=-1.6),
    _case("tilt_gutter_1.4", T7, 24, 495, tilt_gutter=1.4),
    _case("tilt_gutter_-0.6", T7, 24, 495, tilt_gutter=-0.6),
    _case("tilt_along_-1.6", T7, 24, 495, tilt_along=-1.6),
    _case("mixed_gutter_top", T7, 24, 495, roll=0.7, tilt_gutter=0.5, tilt_along=-0.4, gutter_side="top", seed=3),
    _case("a2500_gutter_right", A25, 5.0, 397, roll=-1.4, tilt_along=1.4, gutter_side="right", seed=6),
    _case("gutter_4mm_outside", T7, 24, 495, gutter_offset_mm=-4.0, roll=0.3, seed=8),
    _case("no_exif_tilted", T7, 24, 495, exif=False, tilt_gutter=5.0, tilt_along=2.0, seed=11),
]


def _render(c):
    cam = c["cam"]
    w, h = cam["w"], cam["h"]
    f = c["f_mm"] * max(w, h) / cam["sensor"]
    kw = dict(c["kw"])
    render_kw = {k: kw.pop(k) for k in ("seed", "cover_marker") if k in kw}
    R, t = synth.build_pose(w, h, f, c["distance"], **kw)
    pic, Htrue = synth.render(w, h, f, R, t, **render_kw)
    exif = dict(model=cam["model"], focal_mm=c["f_mm"]) if c["exif"] else {}
    return pic, synth.truth(Htrue, w, h, R), exif


@pytest.mark.parametrize("c", CASES)
def test_the_readings_match_the_known_pose(c):
    pic, tr, exif = _render(c)
    result, gray = ac.read_jpeg(synth.jpeg(pic, **exif))

    assert result["read"] is True, result
    assert gray.shape == pic.shape
    assumed = result["focal_assumed"]
    assert assumed is (not c["exif"]) or result["focal_source"] == "solved"
    tilt_tol = TOL["tilt"] + (0.2 * tr["tilt"] if assumed else 0.0)
    assert abs(result["rotation_deg"] - tr["rot"]) <= TOL["rot"]
    assert abs(result["tilt_deg"] - tr["tilt"]) <= tilt_tol
    assert abs(result["tilt_about_gutter_deg"] - tr["tilt_g"]) <= tilt_tol
    assert abs(result["tilt_along_gutter_deg"] - tr["tilt_a"]) <= tilt_tol
    g, gt = result["gutter"], tr["gutter"]
    assert abs(g["signed_mm"] - gt["signed_mm"]) <= TOL["gutter"]
    assert g["picture_edge"] == gt["picture_edge"] and g["inside"] == gt["inside"]
    assert abs(result["dpi_along_gutter"] - tr["dpi_x"]) / tr["dpi_x"] <= TOL["dpi_rel"]
    assert abs(result["dpi_across_gutter"] - tr["dpi_y"]) / tr["dpi_y"] <= TOL["dpi_rel"]
    assert result["rotation_band"] == ac.band(tr["rot"], ac.ROTATION_GOOD, ac.ROTATION_ACCEPTABLE)
    if not assumed:
        assert result["tilt_band"] == ac.band(tr["tilt"], ac.TILT_GOOD, ac.TILT_ACCEPTABLE)
    assert result["band"] == ac.worse_band(result["rotation_band"], result["tilt_band"])
    json.dumps(result, allow_nan=False)


def test_the_bands_follow_the_first_limits():
    assert ac.band(0.5, ac.ROTATION_GOOD, ac.ROTATION_ACCEPTABLE) == "good"
    assert ac.band(-0.51, ac.ROTATION_GOOD, ac.ROTATION_ACCEPTABLE) == "acceptable"
    assert ac.band(1.5, ac.TILT_GOOD, ac.TILT_ACCEPTABLE) == "acceptable"
    assert ac.band(1.51, ac.TILT_GOOD, ac.TILT_ACCEPTABLE) == "adjust"
    assert ac.worse_band("good", "adjust") == "adjust"
    assert ac.worse_band("acceptable", "good") == "acceptable"


def test_a_gutter_edge_outside_the_picture_beyond_the_tolerance_is_flagged():
    pic, tr, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True,
                                 kw=dict(gutter_offset_mm=-4.0, seed=8)))
    result, _ = ac.read_jpeg(synth.jpeg(pic, **exif))

    assert result["gutter"]["inside"] is False
    assert result["gutter"]["outside_beyond_tolerance"] is True
    assert result["gutter"]["distance_mm"] == pytest.approx(4.0, abs=TOL["gutter"])

    pic, tr, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw=dict(gutter_offset_mm=3.0)))
    result, _ = ac.read_jpeg(synth.jpeg(pic, **exif))
    assert result["gutter"]["inside"] is True
    assert result["gutter"]["outside_beyond_tolerance"] is False


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_a_picture_stored_turned_is_read_upright_by_the_cameras_rotation(turn):
    pic, tr, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True,
                                 kw=dict(roll=0.7, tilt_gutter=0.5, seed=3)))
    # As the sensor delivered it: turned counterclockwise by `turn`, which
    # the capture screen turns back clockwise.
    stored = np.ascontiguousarray(np.rot90(pic, turn // 90))
    result, gray = ac.read_jpeg(synth.jpeg(stored, **exif), rotation_deg=turn)

    assert gray.shape == pic.shape
    assert abs(result["rotation_deg"] - tr["rot"]) <= TOL["rot"]
    assert result["gutter"]["picture_edge"] == tr["gutter"]["picture_edge"] == "left"
    assert abs(result["gutter"]["signed_mm"] - tr["gutter"]["signed_mm"]) <= TOL["gutter"]


def test_a_covered_marker_is_reported_as_unreadable_inside_the_picture():
    pic, tr, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True,
                                 kw=dict(tilt_gutter=0.6, roll=0.4, cover_marker=ac.MARKERS[23], seed=7)))
    result, _ = ac.read_jpeg(synth.jpeg(pic, **exif))

    assert result["read"] is True
    assert result["markers_found"] == [21, 22, 24]
    assert result["markers_missing"] == [{"id": 23, "outside_picture": False}]
    assert abs(result["rotation_deg"] - tr["rot"]) <= TOL["rot"]


def test_a_picture_without_the_card_gives_no_reading_and_its_reason():
    rng = np.random.default_rng(99)
    empty = np.clip(synth.background(W, H, rng), 0, 255).astype(np.uint8)
    result, gray = ac.read_jpeg(synth.jpeg(empty))

    assert result["read"] is False
    assert result["why"] == ac.NO_MARKERS
    assert gray is not None


def test_bytes_that_are_not_a_picture_give_no_reading():
    result, gray = ac.read_jpeg(b"not a jpeg")

    assert result == {"read": False, "why": ac.UNREADABLE, "card_version": "v1"}
    assert gray is None


def test_the_overlay_is_a_reduced_jpeg_of_the_upright_picture():
    pic, _, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw={}))
    result, gray = ac.read_jpeg(synth.jpeg(pic, **exif))
    overlay = cv2.imdecode(np.frombuffer(ac.overlay_jpeg(gray, result), np.uint8), cv2.IMREAD_COLOR)

    assert overlay.shape[:2] == (round(H * 1600 / W), 1600)
    # The gutter edge is drawn in red: some pixels are strongly red.
    b, g, r = overlay[..., 0].astype(int), overlay[..., 1].astype(int), overlay[..., 2].astype(int)
    assert ((r > 180) & (g < 80) & (b < 80)).sum() > 100


def test_the_summary_holds_the_readings_and_no_outline():
    pic, _, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw=dict(roll=-1.6)))
    result, _ = ac.read_jpeg(synth.jpeg(pic, **exif))
    summary = ac.summary(result)

    assert summary["band"] == "adjust" and summary["rotation_band"] == "adjust"
    assert "card_outline_px" not in summary
    json.dumps(summary, allow_nan=False)


# ---------------------------------------------------------------------------
# The camera set-up's step, end to end on a synthetic picture
# ---------------------------------------------------------------------------

from tests.unit.test_alignment_routes import _stub_capture  # noqa: E402
from tests.unit.test_capture_refusals_set_up import rig  # noqa: E402,F401  (fixture)
from tests.unit.test_testing_space_capture import backend, lookups, unit  # noqa: E402,F401  (fixtures)


def test_the_set_up_step_reads_and_records_a_synthetic_picture(rig, monkeypatch):
    pic, tr, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw=dict(roll=-1.6)))
    _stub_capture(monkeypatch, synth.jpeg(pic, **exif), rotate_deg=0)

    resp = rig.post("admin", "/cameras/alignment/0")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["result"]["read"] is True
    assert abs(body["result"]["rotation_deg"] - tr["rot"]) <= TOL["rot"]
    assert body["overlay_jpeg"]
    recorded = body["recorded"]
    assert recorded["role"] == "left" and recorded["readings"]["band"] == "adjust"
    status = rig.get("operator", "/cameras/alignment").json()
    assert status["available"] is True
    assert {c["role"]: c["band"] for c in status["cameras"]}["left"] == "adjust"
