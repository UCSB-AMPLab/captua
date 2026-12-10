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

Two copies of the card can share a picture, one on each page of an open
book (NEH-508). Captua groups the markers into cards and reads the card that
faces the camera most squarely; markers that do not fit one flat card are
refused as `inconsistent`, never read.

These tests need OpenCV, which the backend's pixi environment carries. They
are skipped, module and all, where cv2 cannot be imported, so the rest of
the suite runs without it.

    python -m pytest tests/unit/test_alignment_card.py

Version: 0.5.0
"""

import itertools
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
    assert result["cards_in_picture"] == 1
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
# Two cards in one picture (NEH-508)
# ---------------------------------------------------------------------------

F_T7 = 24 * W / 22.3
T7_EXIF = dict(model=T7["model"], focal_mm=24)


def _book(gutter_inside_mm=150.0, fold=50.0, covers1=(), covers2=(), seed=21, distance=600, **pose):
    """A picture of two cards, one on each page of a book open in a V-shaped cradle.

    The camera faces card 1's page; its gutter edge is gutter_inside_mm inside
    the picture's right edge, and card 2 lies across the gutter on the facing
    page, which rises `fold` degrees toward the camera. covers1 and covers2 are
    the ids of the markers hidden on each card. Returns the picture, the same
    picture with card 1 alone, and card 1's true readings.
    """
    R1, t1 = synth.build_pose(W, H, F_T7, distance, gutter_side="right", gutter_offset_mm=gutter_inside_mm,
                              **pose)
    R2, t2 = synth.facing_card_pose(R1, t1, fold)
    card1 = dict(R=R1, t=t1, covers=[ac.MARKERS[i] for i in covers1])
    card2 = dict(R=R2, t=t2, covers=[ac.MARKERS[i] for i in covers2])
    pic, (H1, _H2) = synth.render_cards(W, H, F_T7, [card1, card2], seed=seed)
    alone, _ = synth.render_cards(W, H, F_T7, [card1], seed=seed)
    return pic, alone, synth.truth(H1, W, H, R1)


NUMBERS = ("rotation_deg", "tilt_deg", "tilt_about_gutter_deg", "tilt_along_gutter_deg", "dpi_along_gutter",
           "dpi_across_gutter", "reprojection_error_px", "marker_side_px", "distortion_k1", "focal_px")


def _ids_found(pic):
    return sorted(mid for mid, _ in ac.detect_card(pic, ac.make_detector()))


def _assert_reads_card_1(pic, alone, tr):
    """The picture's reading is card 1's: the reading of card 1 photographed alone, and its true pose."""
    result, _ = ac.read_jpeg(synth.jpeg(pic, **T7_EXIF))
    single, _ = ac.read_jpeg(synth.jpeg(alone, **T7_EXIF))

    assert result["read"] is True, result
    assert result["cards_in_picture"] == 2 and single["cards_in_picture"] == 1
    for key in NUMBERS:
        assert result[key] == pytest.approx(single[key], rel=1e-6, abs=1e-6), key
    assert result["gutter"] == pytest.approx(single["gutter"])
    assert result["markers_found"] == single["markers_found"]
    assert result["markers_missing"] == single["markers_missing"]
    assert abs(result["rotation_deg"] - tr["rot"]) <= TOL["rot"]
    assert abs(result["tilt_deg"] - tr["tilt"]) <= TOL["tilt"]
    json.dumps(result, allow_nan=False)
    return result


def test_two_whole_cards_read_the_one_that_faces_the_camera():
    # At a fold of 70 degrees all four of the facing card's markers are in the picture and read.
    pic, alone, tr = _book(fold=70.0, roll=0.6, tilt_gutter=0.8, seed=26)
    assert _ids_found(pic) == [21, 21, 22, 22, 23, 23, 24, 24]
    result = _assert_reads_card_1(pic, alone, tr)

    assert result["markers_found"] == [21, 22, 23, 24]
    assert result["markers_missing"] == []
    assert result["reprojection_error_px"] < 1.0


def test_a_facing_card_partly_outside_the_picture_is_told_apart():
    # Only the facing card's markers nearest the gutter, 21 and 22, are in the picture.
    pic, alone, tr = _book(gutter_inside_mm=75.0, roll=-0.9, tilt_along=0.7, seed=22)
    assert _ids_found(pic) == [21, 21, 22, 22, 23, 24]
    result = _assert_reads_card_1(pic, alone, tr)

    assert result["markers_found"] == [21, 22, 23, 24]


def test_a_marker_hidden_on_the_near_card_and_seen_once_on_the_facing_card_is_given_to_the_facing_card():
    pic, alone, tr = _book(fold=70.0, covers1=(24,), roll=0.3, seed=23)
    assert _ids_found(pic) == [21, 21, 22, 22, 23, 23, 24]
    result = _assert_reads_card_1(pic, alone, tr)

    assert result["markers_found"] == [21, 22, 23]


def test_four_markers_taken_from_two_cards_are_never_read():
    # Each id once: 21 and 22 from the near card, 23 and 24 from the facing card.
    pic, _, _ = _book(fold=70.0, covers1=(23, 24), covers2=(21, 22), seed=24)
    assert _ids_found(pic) == [21, 22, 23, 24]
    result, _ = ac.read_jpeg(synth.jpeg(pic, **T7_EXIF))

    assert result["read"] is False, result
    assert result["why"] == ac.INCONSISTENT
    assert result["card_version"] == "v1"


def _two_poses(fold=50.0):
    R1, t1 = synth.build_pose(W, H, F_T7, 600, gutter_side="right", gutter_offset_mm=150.0, roll=0.5)
    return (R1, t1), synth.facing_card_pose(R1, t1, fold)


def _detections(*cards):
    return [(mid, c) for card in cards for mid, c in card.items()]


def test_markers_from_two_cards_with_each_id_once_do_not_group():
    (R1, t1), (R2, t2) = _two_poses()
    near = synth.project_markers(W, H, F_T7, R1, t1, ids=[21, 23])
    far = synth.project_markers(W, H, F_T7, R2, t2, ids=[22, 24])
    assert ac.group_cards(_detections(near, far)) is None
    assert ac.card_fit({**near, **far}) > ac.CARD_FIT_LIMIT
    # Two markers, one from each card, are refused as well.
    assert ac.group_cards(_detections({21: near[21]}, {22: far[22]})) is None


def test_two_cards_group_by_geometry_whatever_the_order_of_the_detections():
    (R1, t1), (R2, t2) = _two_poses()
    near = synth.project_markers(W, H, F_T7, R1, t1)
    far = synth.project_markers(W, H, F_T7, R2, t2, ids=[21, 22, 24])
    # The detections of the two cards interleaved: far 21, near 21, far 22, near 22, far 24, near 23, near 24.
    dets = [d for pair in itertools.zip_longest(_detections(far), _detections(near)) for d in pair if d is not None]
    cards = ac.group_cards(dets)

    assert cards is not None and len(cards) == 2
    by_size = sorted(cards, key=len)
    assert sorted(by_size[0]) == [21, 22, 24] and sorted(by_size[1]) == [21, 22, 23, 24]
    for mid, c in by_size[1].items():
        np.testing.assert_allclose(c, near[mid])


def test_an_id_seen_three_times_is_inconsistent():
    (R1, t1), (R2, t2) = _two_poses()
    near = synth.project_markers(W, H, F_T7, R1, t1)
    far = synth.project_markers(W, H, F_T7, R2, t2)
    third = {21: near[21] + 400.0}
    assert ac.group_cards(_detections(near, far, third)) is None


@pytest.mark.parametrize("k1", [-0.15, -0.05, 0.05, 0.15])
def test_a_card_seen_through_a_distorting_lens_still_fits_one_flat_card(k1):
    # The card fills most of the picture, so the distortion at its corners is large.
    R, t = synth.build_pose(W, H, F_T7, 330, gutter_side="left", gutter_offset_mm=3.0, roll=1.0, tilt_gutter=3.0)
    markers = synth.project_markers(W, H, F_T7, R, t, k1=k1)
    assert ac.card_fit(markers) <= ac.CARD_FIT_LIMIT / 3
    assert ac.group_cards(_detections(markers)) is not None


def test_a_marker_found_in_both_detection_passes_is_counted_once():
    pic, _, _ = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw=dict(cover_marker=ac.MARKERS[23])))
    gray = pic
    real = ac.make_detector()
    detections = ac.detect_card(gray, real)

    assert sorted(mid for mid, _ in detections) == [21, 22, 24]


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
