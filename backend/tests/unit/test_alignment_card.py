"""capture.alignment_card reads the aim, yaw, position, the gutter edge and DPI from synthetic pictures of the cards (NEH-462).

Each case renders one of the two cards (the left camera's or the right
camera's) with a known pose (tests/unit/alignment_synth.py, which draws
each card from its physical description, not from the reader's tables),
encodes it as a JPEG with the EXIF a camera writes, reads it, and compares
every number with the truth computed from the known pose. The tolerances,
stated before measuring: rotation 0.05 degrees; yaw and tilt 0.15 degrees
when the focal length is known, 20% of the true tilt plus 0.15 degrees when
it is assumed; position along the gutter and the aim (where the lens axis
meets the page along the gutter) 1.5 mm when the focal length is known;
gutter edge position 0.3 mm; DPI 0.3%; the bands match the true bands.
The aim is positive when the camera points toward the back; its band is
good up to 5 mm and acceptable up to 15 mm; the yaw is judged on a
photograph only, as adjust beyond 3 degrees, and not on a live frame
(judge_yaw false); the camera's band is the worse of the two. Then: the cards carry the eleven markers of version 3; the corner
tables match the cards as printed; preview-size frames (960 x 640 and 720
x 540) at 18 and 55 mm read the aim within 1.5 mm, yaw within 0.5 degrees
and position within 4 mm near alignment; frames of the live reading's
sizes (960 x 640, 720 x 480 and 640 x 480) without EXIF, read with the
true focal length, read every marker in view and the aim within 1.5 mm;
and with the camera at the pane's centre the picture at
55 mm holds the whole block of 22 mm markers and the picture at 18 mm all
eleven markers; the position is
measured from the card's front end, which stops against the front of the
glass; a picture turned by the camera's rotation is read upright; a
covered marker, a front-end marker under a peg among them, is reported as
unread inside the picture; a picture without a card gives no reading and
its reason; the other camera's card is refused as `wrong_card`; markers
that do not fit one flat card are dropped or refused; the pose solver does
not return the wrong pose IPPE sometimes gives for a card seen square-on;
the overlay is a reduced JPEG; and the camera set-up's step reads and
records a synthetic picture end to end.

These tests need OpenCV, which the backend's pixi environment carries. They
are skipped, module and all, where cv2 cannot be imported, so the rest of
the suite runs without it.

    python -m pytest tests/unit/test_alignment_card.py

Version: 0.5.0
"""

import json
import math

import numpy as np
import pytest

cv2 = pytest.importorskip("cv2", reason="OpenCV is not installed: the alignment card cannot be read here")

from capture import alignment_card as ac  # noqa: E402
from tests.unit import alignment_synth as synth  # noqa: E402

pytestmark = [pytest.mark.unit, pytest.mark.alignment]

LEFT, RIGHT = ac.LEFT_CAMERA, ac.RIGHT_CAMERA
W, H = 3000, 2000
T7 = dict(w=W, h=H, sensor=22.3, model="Canon EOS REBEL T7")
A25 = dict(w=2304, h=1728, sensor=6.17, model="Canon PowerShot A2500")
TOL = dict(rot=0.05, tilt=0.15, position=1.5, aim=1.5, gutter=0.3, dpi_rel=0.003)
# The block of nine 22 mm markers near the gutter at the back end, and the two 36 mm markers at the front end.
BLOCK = {i for i, x, y, s in ac.LAYOUT if s == 22.0}
FRONT = {i for i, x, y, s in ac.LAYOUT if s == 36.0}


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


def _render(c, card):
    cam = c["cam"]
    w, h = cam["w"], cam["h"]
    f = c["f_mm"] * max(w, h) / cam["sensor"]
    kw = dict(c["kw"])
    render_kw = {k: kw.pop(k) for k in ("seed", "cover_markers") if k in kw}
    R, t = synth.build_pose(w, h, f, c["distance"], card=card, **kw)
    pic, Htrue = synth.render(w, h, f, R, t, card=card, **render_kw)
    exif = dict(model=cam["model"], focal_mm=c["f_mm"]) if c["exif"] else {}
    return pic, synth.truth(Htrue, w, h, R, t, card), exif


def _read(pic, exif, **options):
    return ac.read_jpeg(synth.jpeg(pic, **exif), **options)


@pytest.mark.parametrize("card", [LEFT, RIGHT])
@pytest.mark.parametrize("c", CASES)
def test_the_readings_match_the_known_pose(c, card):
    pic, tr, exif = _render(c, card)
    result, gray = _read(pic, exif, expect_card=card)

    assert result["read"] is True, result
    assert result["card"] == card and result["card_version"] == "v3"
    assert set(result["markers_found"]) <= set(ac.MARKERS[card])
    assert result["markers_dropped"] == 0
    assert gray.shape == pic.shape
    assumed = result["focal_assumed"]
    assert assumed is (not c["exif"]) or result["focal_source"] == "solved"
    tilt_tol = TOL["tilt"] + (0.2 * tr["tilt"] if assumed or not c["exif"] else 0.0)
    assert abs(result["rotation_deg"] - tr["rot"]) <= TOL["rot"]
    assert abs(result["tilt_deg"] - tr["tilt"]) <= tilt_tol
    assert abs(result["tilt_about_gutter_deg"] - tr["tilt_g"]) <= tilt_tol
    assert abs(result["yaw_deg"] - tr["yaw"]) <= tilt_tol
    if c["exif"]:
        # The position and the aim scale with the distance, which an assumed or solved focal length does
        # not fix.
        assert abs(result["position_mm"] - tr["position"]) <= TOL["position"]
        assert abs(result["aim_mm"] - tr["aim"]) <= TOL["aim"]
        assert result["focal_mm"] == pytest.approx(c["f_mm"])
    g, gt = result["gutter"], tr["gutter"]
    assert abs(g["signed_mm"] - gt["signed_mm"]) <= TOL["gutter"]
    assert g["picture_edge"] == gt["picture_edge"] and g["inside"] == gt["inside"]
    assert abs(result["dpi_along_gutter"] - tr["dpi_x"]) / tr["dpi_x"] <= TOL["dpi_rel"]
    assert abs(result["dpi_across_gutter"] - tr["dpi_y"]) / tr["dpi_y"] <= TOL["dpi_rel"]
    if not assumed and c["exif"]:
        assert result["aim_band"] == ac.band(tr["aim"], ac.AIM_GOOD_MM, ac.AIM_ACCEPTABLE_MM)
        assert result["yaw_band"] == ("adjust" if abs(tr["yaw"]) > ac.YAW_ADJUST_DEG else "good")
    assert result["band"] == ac.worse_band(result["aim_band"], result["yaw_band"])
    for gone in ("rotation_band", "tilt_band", "tilt_along_gutter_deg", "markers_missing", "cards_in_picture",
                 "position_band"):
        assert gone not in result
    json.dumps(result, allow_nan=False)


def test_the_aim_band_is_good_to_5_mm_and_acceptable_to_15_mm():
    assert (ac.AIM_GOOD_MM, ac.AIM_ACCEPTABLE_MM, ac.YAW_ADJUST_DEG) == (5.0, 15.0, 3.0)
    assert ac.band(5.0, ac.AIM_GOOD_MM, ac.AIM_ACCEPTABLE_MM) == "good"
    assert ac.band(-5.01, ac.AIM_GOOD_MM, ac.AIM_ACCEPTABLE_MM) == "acceptable"
    assert ac.band(15.0, ac.AIM_GOOD_MM, ac.AIM_ACCEPTABLE_MM) == "acceptable"
    assert ac.band(-15.01, ac.AIM_GOOD_MM, ac.AIM_ACCEPTABLE_MM) == "adjust"
    assert ac.worse_band("good", "adjust") == "adjust"
    assert ac.worse_band("acceptable", "good") == "acceptable"
    for gone in ("ROTATION_GOOD", "ROTATION_ACCEPTABLE", "TILT_GOOD", "TILT_ACCEPTABLE", "YAW_GOOD",
                 "YAW_ACCEPTABLE", "POSITION_GOOD_MM", "POSITION_ACCEPTABLE_MM"):
        assert not hasattr(ac, gone)


# ---------------------------------------------------------------------------
# The two cards: ids, corner order and pose
# ---------------------------------------------------------------------------

def test_the_two_cards_carry_the_specified_markers():
    assert ac.CARD_VERSION == "v3"
    assert (ac.CARD_W, ac.CARD_H) == (265.0, 195.0)
    left, right = ac.MARKERS[LEFT], ac.MARKERS[RIGHT]
    assert left == {
        0: (20.0, 48.0, 36.0), 1: (20.0, 140.0, 36.0),
        2: (179.0, 9.0, 22.0), 4: (208.5, 9.0, 22.0), 5: (238.0, 9.0, 22.0),
        6: (179.0, 41.0, 22.0), 8: (208.5, 41.0, 22.0), 9: (238.0, 41.0, 22.0),
        10: (179.0, 73.0, 22.0), 11: (208.5, 73.0, 22.0), 12: (238.0, 73.0, 22.0),
    }
    assert {mid + 50: pos for mid, pos in left.items()} == right
    assert not {3, 7, 53, 57} & (set(left) | set(right))
    assert FRONT == {0, 1} and len(BLOCK) == 9


@pytest.mark.parametrize("card", [LEFT, RIGHT])
@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_the_corner_tables_match_the_cards_as_printed(card, turn):
    # The renderer draws each card from its physical description; every corner the detector finds
    # must lie where the reader's table puts that corner under the true pose.
    f = 24 * W / 22.3
    # The lens over the card's middle, so the whole card is in the picture at every turn.
    R, t = synth.scanner_pose(card, yaw_deg=0.4, position_mm=ac.CARD_W / 2.0 - ac.FRONT_STOP_TO_CENTRE_MM, distance=650,
                              y_centre=97.5, turn=turn)
    pic, Htrue = synth.render(W, H, f, R, t, card=card, seed=40 + turn)
    found = ac.detect_card(pic, ac.make_detector())

    ids = {mid for mid, _ in found}
    assert ids == set(ac.MARKERS[card])
    for mid, pts in found:
        np.testing.assert_allclose(pts, ac.apply_h(Htrue, ac.marker_corners_mm(mid)), atol=1.0)


@pytest.mark.parametrize("card", [LEFT, RIGHT])
def test_each_cards_pose_is_a_proper_rotation_with_the_page_facing_the_camera(card):
    f = 24 * W / 22.3
    R, t = synth.scanner_pose(card, yaw_deg=0.8, position_mm=4.0, distance=560, y_centre=97.5, tilt_gutter=0.6)
    pic, _ = synth.render(W, H, f, R, t, card=card, seed=12)
    # Without the distortion fit: this test is of the pose's handedness and signs. With it, the
    # renderer's corners, which the detector finds about 0.2 px inside the true ones, are taken up as a
    # slight barrel distortion that moves the yaw about 0.13 degrees here (the test of known poses above
    # reads with the fit).
    result, _ = _read(pic, dict(model=T7["model"], focal_mm=24), expect_card=card, fit_distortion=False)

    assert result["read"] is True, result
    assert result["reprojection_error_px"] < 0.5
    # Against the construction itself: the lens leans 0.8 degrees toward the back, 0.6 toward the outer
    # edge, and sits 4 mm toward the back of the pane's centre, which is FRONT_STOP_TO_CENTRE_MM from the
    # card's front end. Positive yaw and position are toward the back.
    assert result["yaw_deg"] == pytest.approx(0.8, abs=TOL["tilt"])
    assert result["tilt_about_gutter_deg"] == pytest.approx(0.6, abs=TOL["tilt"])
    assert result["position_mm"] == pytest.approx(4.0, abs=TOL["position"])
    assert result["tilt_deg"] < 2.0
    # The lens axis meets the page 560 x tan(0.8 degrees), about 7.8 mm, further toward the back.
    assert result["aim_mm"] == pytest.approx(4.0 + 560.0 * math.tan(math.radians(0.8)), abs=TOL["aim"])
    assert result["aim_mm"] == pytest.approx(
        result["position_mm"] + 560.0 * math.tan(math.radians(result["yaw_deg"])), abs=0.5)


# ---------------------------------------------------------------------------
# Preview-size frames
# ---------------------------------------------------------------------------

PREVIEWS = {"960x640": (960, 640), "720x540": (720, 540)}
DISTANCE = 389.6
SENSOR = 22.3


def _true_aim(yaw, position, distance=DISTANCE):
    """Where the lens axis of scanner_pose meets the page along the gutter, less the pane's centre."""
    return position + distance * math.tan(math.radians(yaw))


def _preview(card, size, focal, yaw, position, seed):
    w, h = PREVIEWS[size]
    f = focal * w / SENSOR                           # the T7's field of view along the gutter
    across = h * DISTANCE / f
    y_min = -0.125 * across if focal == 18 else 0.0  # at 18 mm part of the facing page shows
    R, t = synth.scanner_pose(card, yaw_deg=yaw, position_mm=position, distance=DISTANCE,
                              y_centre=y_min + across / 2.0)
    pic, _ = synth.render(w, h, f, R, t, card=card, seed=seed, blur=0.7, noise=2.0)
    return _read(pic, dict(model=T7["model"], focal_mm=focal), expect_card=card)[0]


@pytest.mark.parametrize("card", [LEFT, RIGHT])
@pytest.mark.parametrize("size", sorted(PREVIEWS))
@pytest.mark.parametrize("focal", [18, 55])
@pytest.mark.parametrize("yaw, position", [(0.3, 2.0), (-0.4, -2.5)])
def test_a_preview_frame_reads_the_aim_yaw_and_position_near_alignment(card, size, focal, yaw, position):
    result = _preview(card, size, focal, yaw, position, seed=int(focal + 10 * yaw + position))

    assert result["read"] is True, result
    assert abs(result["aim_mm"] - _true_aim(yaw, position)) <= TOL["aim"]
    # The split into yaw and position is checked loosely: on these frames it is less steady than the aim.
    assert abs(result["yaw_deg"] - yaw) <= 0.5
    assert abs(result["position_mm"] - position) <= 4.0
    found = set(result["markers_found"])
    # A marker within MARKER_EDGE_MARGIN_PX of the picture's edge is not expected, and may still be read.
    assert found >= set(result["markers_expected_in_view"])
    block = {mid + (50 if card == RIGHT else 0) for mid in BLOCK}
    if focal == 55:
        # Only the block can be in view. Its column nearest the front end is at the picture's edge with the
        # camera at the pane's centre, and leaves the picture when the camera sits or points about 2 mm
        # toward the back.
        assert found <= block
    else:
        # The whole block is read. The front end's markers lie about 5 mm inside the picture's front edge
        # with the camera at the pane's centre, and leave the picture when it aims about 4 mm toward the back.
        assert found >= block


LIVE_PREVIEWS = ((960, 640), (720, 480), (640, 480))


@pytest.mark.parametrize("card", [LEFT, RIGHT])
@pytest.mark.parametrize("w, h", LIVE_PREVIEWS, ids=[f"{w}x{h}" for w, h in LIVE_PREVIEWS])
@pytest.mark.parametrize("focal", [18, 55])
@pytest.mark.parametrize("yaw, position", [(0.3, 2.0), (-0.4, -2.5)])
def test_a_live_preview_frame_with_the_true_focal_length_reads_every_marker_in_view(card, w, h, focal, yaw,
                                                                                     position):
    """A frame of the live reading's sizes, without EXIF, read with the true focal length given.

    MIN_MARKER_SIDE_PX and DETECT_MAX_SIDE were set for photographs and are
    not changed for these frames. At 18 mm the 22 mm markers are about 32 px
    a side at 640 x 480. Every marker expected in view is read (one within
    MARKER_EDGE_MARGIN_PX of the picture's edge is not expected: OpenCV 5.1
    does not return it), and the aim is within 1.5 mm of the truth. Yaw and
    position are checked more loosely, 1.5 degrees and 10 mm: at 18 mm on
    these sizes the split between them is less steady than the aim.
    """
    f = focal * w / SENSOR
    across = h * DISTANCE / f
    y_min = -0.125 * across if focal == 18 else 0.0
    R, t = synth.scanner_pose(card, yaw_deg=yaw, position_mm=position, distance=DISTANCE,
                              y_centre=y_min + across / 2.0)
    pic, _ = synth.render(w, h, f, R, t, card=card, seed=int(focal + 10 * yaw + position), blur=0.7, noise=2.0)

    result = ac.read_jpeg(synth.jpeg(pic), expect_card=card, focal_px=f)[0]

    assert result["read"] is True, result
    assert result["focal_source"] == "given" and result["focal_assumed"] is False
    assert set(result["markers_found"]) >= set(result["markers_expected_in_view"])
    assert result["card_too_small"] is False
    assert abs(result["aim_mm"] - _true_aim(yaw, position)) <= TOL["aim"]
    assert abs(result["yaw_deg"] - yaw) <= 1.5
    assert abs(result["position_mm"] - position) <= 10.0


@pytest.mark.parametrize("card", [LEFT, RIGHT])
@pytest.mark.parametrize("size", sorted(PREVIEWS))
@pytest.mark.parametrize("focal", [18, 55])
def test_with_the_camera_at_the_panes_centre_the_picture_holds_the_markers_whole(card, size, focal):
    w, h = PREVIEWS[size]
    f = focal * w / SENSOR
    across = h * DISTANCE / f
    y_min = -0.125 * across if focal == 18 else 0.0
    R, t = synth.scanner_pose(card, distance=DISTANCE, y_centre=y_min + across / 2.0)
    K = np.array([[f, 0, (w - 1) / 2.0], [0, f, (h - 1) / 2.0], [0, 0, 1.0]])
    rvec, _ = cv2.Rodrigues(R)

    def to_pixels(c):
        c3 = np.hstack([np.asarray(c, np.float64).reshape(-1, 2), np.zeros((len(c), 1))])
        return cv2.projectPoints(c3, rvec, np.asarray(t, np.float64), K, None)[0].reshape(-1, 2)

    expected = {mid - (50 if card == RIGHT else 0) for mid in ac._in_view(to_pixels, card, w, h)}
    assert expected == (BLOCK if focal == 55 else set(ac.MARKERS[LEFT]))


# ---------------------------------------------------------------------------
# The picture and what is in it
# ---------------------------------------------------------------------------

def test_a_gutter_edge_outside_the_picture_beyond_the_tolerance_is_flagged():
    c = dict(cam=T7, f_mm=24, distance=495, exif=True, kw=dict(gutter_offset_mm=-4.0, seed=8))
    pic, tr, exif = _render(c, LEFT)
    result, _ = _read(pic, exif)

    assert result["gutter"]["inside"] is False
    assert result["gutter"]["outside_beyond_tolerance"] is True
    assert result["gutter"]["distance_mm"] == pytest.approx(4.0, abs=TOL["gutter"])

    pic, tr, exif = _render(dict(c, kw=dict(gutter_offset_mm=3.0)), LEFT)
    result, _ = _read(pic, exif)
    assert result["gutter"]["inside"] is True
    assert result["gutter"]["outside_beyond_tolerance"] is False


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_a_picture_stored_turned_is_read_upright_by_the_cameras_rotation(turn):
    pic, tr, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True,
                                 kw=dict(roll=0.7, tilt_gutter=0.5, seed=3)), RIGHT)
    # As the sensor delivered it: turned counterclockwise by `turn`, which
    # the capture screen turns back clockwise.
    stored = np.ascontiguousarray(np.rot90(pic, turn // 90))
    result, gray = _read(stored, exif, rotation_deg=turn)

    assert gray.shape == pic.shape
    assert abs(result["rotation_deg"] - tr["rot"]) <= TOL["rot"]
    assert result["gutter"]["picture_edge"] == tr["gutter"]["picture_edge"] == "left"
    assert abs(result["gutter"]["signed_mm"] - tr["gutter"]["signed_mm"]) <= TOL["gutter"]


def test_a_covered_marker_is_reported_as_unread_inside_the_picture():
    pic, tr, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True,
                                 kw=dict(tilt_gutter=0.6, roll=0.4, cover_markers=(0, 9), seed=7)), LEFT)
    result, _ = _read(pic, exif, expect_card=LEFT)

    # Marker 0, at the front end, as under one of the pegs that hold the glass; marker 9 in the block.
    assert result["read"] is True
    assert sorted(result["markers_expected_in_view"]) == sorted(ac.MARKERS[LEFT])
    assert sorted(set(result["markers_expected_in_view"]) - set(result["markers_found"])) == [0, 9]
    assert abs(result["rotation_deg"] - tr["rot"]) <= TOL["rot"]


def test_markers_outside_the_picture_are_not_expected():
    result = _preview(LEFT, "960x640", 55, 0.0, 0.0, seed=5)

    expected = set(result["markers_expected_in_view"])
    assert expected and expected <= BLOCK
    assert set(result["markers_found"]) <= expected


def test_a_card_whose_markers_are_too_small_is_flagged():
    # 18 mm on a 720 x 540 preview: 22 mm markers about 33 px a side, large enough.
    assert _preview(LEFT, "720x540", 18, 0.0, 0.0, seed=2)["card_too_small"] is False
    # The same card from twice as far away: no marker reaches MIN_MARKER_SIDE_PX.
    f = 18 * 720 / SENSOR
    R, t = synth.scanner_pose(LEFT, distance=1000.0, y_centre=97.5)
    pic, _ = synth.render(720, 540, f, R, t, card=LEFT, seed=3, blur=0.5, noise=1.0)
    result, _ = _read(pic, dict(model=T7["model"], focal_mm=18))
    assert result["read"] is True
    assert result["card_too_small"] is True


def test_a_picture_without_a_card_gives_no_reading_and_its_reason():
    rng = np.random.default_rng(99)
    empty = np.clip(synth.background(W, H, rng), 0, 255).astype(np.uint8)
    result, gray = ac.read_jpeg(synth.jpeg(empty))

    assert result["read"] is False
    assert result["why"] == ac.NO_MARKERS
    assert gray is not None


def test_bytes_that_are_not_a_picture_give_no_reading():
    result, gray = ac.read_jpeg(b"not a jpeg")

    assert result == {"read": False, "why": ac.UNREADABLE, "card_version": "v3"}
    assert gray is None


def test_the_overlay_is_a_reduced_jpeg_with_the_gutter_side_and_the_front_end_marked():
    pic, _, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw={}), RIGHT)
    result, gray = _read(pic, exif)
    overlay = cv2.imdecode(np.frombuffer(ac.overlay_jpeg(gray, result), np.uint8), cv2.IMREAD_COLOR)

    assert overlay.shape[:2] == (round(H * 1600 / W), 1600)
    b, g, r = overlay[..., 0].astype(int), overlay[..., 1].astype(int), overlay[..., 2].astype(int)
    assert ((r > 180) & (g < 80) & (b < 80)).sum() > 100   # the gutter side in red
    assert ((b > 180) & (g < 80) & (r < 80)).sum() > 100   # the front end in blue


def test_the_summary_holds_the_readings_and_no_outline():
    pic, _, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw=dict(tilt_along=-1.6)), RIGHT)
    result, _ = _read(pic, exif)
    summary = ac.summary(result)

    assert summary["card_version"] == "v3" and summary["card"] == RIGHT
    # The card lies about 124 mm toward the front of the pane's centre: the aim is to adjust, the yaw of
    # 1.6 degrees is not.
    assert summary["aim_band"] == "adjust" and summary["yaw_band"] == "good" and summary["band"] == "adjust"
    for key in ("aim_mm", "yaw_deg", "position_mm", "rotation_deg", "tilt_about_gutter_deg",
                "gutter", "dpi_along_gutter", "focal_mm", "front_stop_to_centre_mm"):
        assert key in summary
    assert "card_outline_px" not in summary and "pane_span_mm" not in summary
    assert "position_band" not in summary
    json.dumps(summary, allow_nan=False)


def test_the_distance_from_the_front_stop_to_the_panes_centre_is_an_option():
    pic, tr, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw={}), RIGHT)
    default, _ = _read(pic, exif)
    longer, _ = _read(pic, exif, front_stop_to_centre_mm=ac.FRONT_STOP_TO_CENTRE_MM + 10.0)

    # Captua uses 256 mm for every scanner: the design values are 254.5, 255.8 and 257.7 mm.
    assert ac.FRONT_STOP_TO_CENTRE_MM == 256.0
    assert not hasattr(ac, "PANE_SPAN_MM")
    assert default["front_stop_to_centre_mm"] == 256.0 and longer["front_stop_to_centre_mm"] == 266.0
    assert "pane_span_mm" not in default
    assert longer["position_mm"] == pytest.approx(default["position_mm"] - 10.0, abs=1e-6)
    assert longer["aim_mm"] == pytest.approx(default["aim_mm"] - 10.0, abs=1e-6)


# ---------------------------------------------------------------------------
# The aim and the verdict
# ---------------------------------------------------------------------------

def _scanner_photograph(card, yaw, position, seed, focal=24, distance=DISTANCE, **options):
    """A 3000 x 2000 photograph by a camera over the pane (scanner_pose), read with its EXIF."""
    f = focal * W / SENSOR
    R, t = synth.scanner_pose(card, yaw_deg=yaw, position_mm=position, distance=distance, y_centre=97.5)
    pic, _ = synth.render(W, H, f, R, t, card=card, seed=seed)
    return _read(pic, dict(model=T7["model"], focal_mm=focal), expect_card=card, **options)[0]


@pytest.mark.parametrize("card", [LEFT, RIGHT])
@pytest.mark.parametrize("yaw, position", [(1.0, 0.0), (0.0, 6.0), (-1.0, 0.0), (0.0, -6.0)])
def test_the_aim_is_positive_when_the_camera_points_toward_the_back(card, yaw, position):
    result = _scanner_photograph(card, yaw, position, seed=31)

    assert result["read"] is True, result
    truth = _true_aim(yaw, position)
    assert abs(truth) > 5.0
    assert result["aim_mm"] == pytest.approx(truth, abs=TOL["aim"])
    assert math.copysign(1.0, result["aim_mm"]) == math.copysign(1.0, yaw or position)


@pytest.mark.parametrize("card", [LEFT, RIGHT])
def test_a_live_frame_does_not_judge_the_yaw(card):
    # The yaw alone would be to adjust; the lens axis meets the page 0.8 mm from the pane's centre.
    position = -DISTANCE * math.tan(math.radians(3.6)) + 0.8
    photograph = _scanner_photograph(card, 3.6, position, seed=32)
    live = _scanner_photograph(card, 3.6, position, seed=32, judge_yaw=False)

    assert photograph["aim_band"] == live["aim_band"] == "good"
    assert photograph["aim_mm"] == pytest.approx(0.8, abs=TOL["aim"])
    assert photograph["yaw_band"] == "adjust" and photograph["band"] == "adjust"
    assert live["yaw_band"] is None and live["band"] == "good"
    assert live["yaw_deg"] == pytest.approx(photograph["yaw_deg"])


@pytest.mark.parametrize("card", [LEFT, RIGHT])
@pytest.mark.parametrize("aim, band", [(2.0, "good"), (9.0, "acceptable"), (-22.0, "adjust")])
def test_on_a_photograph_with_the_yaw_within_its_limit_the_aim_decides(card, aim, band):
    yaw = 1.2
    result = _scanner_photograph(card, yaw, aim - DISTANCE * math.tan(math.radians(yaw)), seed=33)

    assert result["yaw_band"] == "good"
    assert result["aim_band"] == result["band"] == band


# ---------------------------------------------------------------------------
# Which card a camera may read
# ---------------------------------------------------------------------------

F_T7 = 24 * W / 22.3
T7_EXIF = dict(model=T7["model"], focal_mm=24)


def test_the_card_of_each_page_role_is_the_camera_that_photographs_it():
    # Role "right" is the odd/recto page, photographed by the left camera; role "left" the
    # even/verso page, photographed by the right camera.
    assert ac.CARD_FOR_ROLE == {"right": LEFT, "left": RIGHT}


def test_the_other_cameras_card_alone_is_refused_as_the_wrong_card():
    pic, _, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw={}), RIGHT)

    result, _ = _read(pic, exif, expect_card=LEFT)
    assert result["read"] is False and result["why"] == ac.WRONG_CARD
    assert result["card"] == LEFT and result["markers_found"] == []

    either, _ = _read(pic, exif)
    assert either["read"] is True and either["card"] == RIGHT


def _book(card, fold=60.0, seed=21):
    """`card` on the page the camera faces and the other card on the facing page, rising `fold` degrees."""
    R1, t1 = synth.build_pose(W, H, F_T7, 650, gutter_side="right", gutter_offset_mm=110.0, roll=0.4,
                              tilt_gutter=0.5, card=card)
    other = RIGHT if card == LEFT else LEFT
    R2, t2 = synth.facing_card_pose(R1, t1, card, fold)
    pic, (H1, H2) = synth.render_cards(W, H, F_T7, [dict(R=R1, t=t1, card=card), dict(R=R2, t=t2, card=other)],
                                       seed=seed)
    alone, _ = synth.render_cards(W, H, F_T7, [dict(R=R1, t=t1, card=card)], seed=seed)
    return pic, alone, synth.truth(H1, W, H, R1, t1, card), other


NUMBERS = ("rotation_deg", "tilt_deg", "tilt_about_gutter_deg", "yaw_deg", "position_mm", "dpi_along_gutter",
           "dpi_across_gutter", "reprojection_error_px", "marker_side_px", "distortion_k1", "focal_px")


@pytest.mark.parametrize("card", [LEFT, RIGHT])
def test_with_both_cards_in_the_picture_each_camera_reads_its_own(card):
    pic, alone, tr, other = _book(card)
    ids = {mid for mid, _ in ac.detect_card(pic, ac.make_detector())}
    assert ids & set(ac.MARKERS[other]), "the facing card is in the picture"

    result, _ = _read(pic, T7_EXIF, expect_card=card)
    single, _ = _read(alone, T7_EXIF, expect_card=card)

    assert result["read"] is True, result
    assert result["card"] == card and set(result["markers_found"]) <= set(ac.MARKERS[card])
    for key in NUMBERS:
        assert result[key] == pytest.approx(single[key], rel=1e-6, abs=1e-6), key
    assert abs(result["yaw_deg"] - tr["yaw"]) <= TOL["tilt"]


# ---------------------------------------------------------------------------
# Markers that do not fit one flat card
# ---------------------------------------------------------------------------

def _pose(card=LEFT, gutter_offset_mm=20.0, **kw):
    return synth.build_pose(W, H, F_T7, 600, gutter_side="left", gutter_offset_mm=gutter_offset_mm, roll=0.5,
                            card=card, **kw)


def _detections(*cards):
    return [(mid, c) for card in cards for mid, c in card.items()]


def test_a_marker_with_a_misread_id_is_dropped():
    R, t = _pose()
    markers = synth.project_markers(W, H, F_T7, R, t, ids=sorted(ac.MARKERS[LEFT]))
    # The detector reads marker 12's square as id 2: two detections of 2, one far from its place.
    misread = markers.pop(12)
    kept, dropped = ac.fit_card(_detections(markers) + [(2, misread)])

    assert dropped == 1
    assert sorted(kept) == sorted(set(ac.MARKERS[LEFT]) - {12})
    np.testing.assert_allclose(kept[2], synth.project_markers(W, H, F_T7, R, t, ids=[2])[2])


def test_a_misplaced_marker_among_many_is_dropped_and_the_reading_kept():
    R, t = _pose()
    markers = synth.project_markers(W, H, F_T7, R, t, ids=sorted(ac.MARKERS[LEFT]))
    markers[5] = markers[5] + 300.0
    kept, dropped = ac.fit_card(_detections(markers))

    assert dropped == 1 and 5 not in kept and len(kept) == 10
    assert ac.card_fit(kept) <= ac.CARD_FIT_LIMIT


def test_markers_from_two_planes_with_no_majority_are_never_read():
    # Markers of the left camera's card on two planes: the page the camera faces and the facing page,
    # which rises 50 degrees toward the camera.
    (R1, t1) = _pose(gutter_offset_mm=150.0)
    R2, t2 = synth.facing_card_pose(R1, t1, LEFT, 50.0)
    near = synth.project_markers(W, H, F_T7, R1, t1, ids=[0, 1])
    far = synth.project_markers(W, H, F_T7, R2, t2, ids=[2, 12])
    assert ac.fit_card(_detections(near, far))[0] is None
    assert ac.card_fit({**near, **far}) > ac.CARD_FIT_LIMIT
    # Two markers, one from each plane, are refused as well.
    assert ac.fit_card(_detections({0: near[0]}, {12: far[12]}))[0] is None


def test_an_id_found_twice_where_both_fit_is_inconsistent():
    R, t = _pose()
    markers = synth.project_markers(W, H, F_T7, R, t, ids=[0, 1, 2, 4, 5, 6])
    nudged = markers[1] + 0.02 * ac.marker_side(markers[1])
    assert ac.fit_card(_detections(markers) + [(1, nudged)])[0] is None


@pytest.mark.parametrize("k1", [-0.15, -0.05, 0.05, 0.15])
def test_a_card_seen_through_a_distorting_lens_still_fits_one_flat_card(k1):
    # The card fills most of the picture, so the distortion at its corners is large.
    R, t = synth.build_pose(W, H, F_T7, 330, gutter_side="left", gutter_offset_mm=3.0, roll=1.0, tilt_gutter=3.0,
                            card=RIGHT)
    markers = synth.project_markers(W, H, F_T7, R, t, ids=sorted(ac.MARKERS[RIGHT]), k1=k1)
    assert ac.card_fit(markers) <= ac.CARD_FIT_LIMIT / 2
    kept, dropped = ac.fit_card(_detections(markers))
    assert dropped == 0 and len(kept) == 11


def test_a_marker_found_in_both_detection_passes_is_counted_once():
    pic, _, _ = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw=dict(cover_markers=(11,))), LEFT)
    detections = ac.detect_card(pic, ac.make_detector())

    ids = [mid for mid, _ in detections]
    assert len(ids) == len(set(ids)) == 10 and 11 not in ids


# ---------------------------------------------------------------------------
# The pose solver and a card seen square-on
# ---------------------------------------------------------------------------

def _square_on_case():
    """A card seen square-on: the right camera's card from 389.6 mm with an 18 mm lens on a 6000 x 4000
    picture, no yaw, at the pane's centre; markers wholly inside the picture less a 2% margin and at least
    24 px a side, in the card's layout order."""
    w, h, focal = 6000, 4000, 18
    fov_along = SENSOR * DISTANCE / focal
    f = w * DISTANCE / fov_along
    across = h * DISTANCE / f
    R = np.diag([1.0, -1.0, -1.0])
    C = np.array([ac.FRONT_STOP_TO_CENTRE_MM, -0.125 * across + across / 2.0, DISTANCE])
    t = -R @ C
    K = np.array([[f, 0, (w - 1) / 2.0], [0, f, (h - 1) / 2.0], [0, 0, 1.0]])
    obj, img = [], []
    for mid, _x, _y, _s in ac.LAYOUT:
        c = ac.marker_corners_mm(mid + 50)
        pc = np.hstack([c, np.zeros((4, 1))]) @ R.T + t
        uv = pc[:, :2] / pc[:, 2:3] * [K[0, 0], K[1, 1]] + [K[0, 2], K[1, 2]]
        if np.all(uv[:, 0] >= 0.02 * w - 0.5) and np.all(uv[:, 0] <= w - 0.5 - 0.02 * w) and \
           np.all(uv[:, 1] >= 0.02 * h - 0.5) and np.all(uv[:, 1] <= h - 0.5 - 0.02 * h) and \
           ac.marker_side(uv) >= 24.0:
            obj.append(c)
            img.append(uv)
    obj3 = np.hstack([np.vstack(obj), np.zeros((4 * len(obj), 1))])
    return obj3, np.vstack(img), K


def _yaw(rvec):
    R, _ = cv2.Rodrigues(rvec)
    a = R[2, :]
    return math.degrees(math.atan2(a[0], -a[2]))


def test_a_square_on_card_is_not_given_the_wrong_pose_ippe_can_return():
    obj3, img0, K = _square_on_case()
    # The block of nine; the front end's markers lie in the 2% margin.
    assert len(obj3) == 4 * 9
    rng = np.random.default_rng(5)
    # IPPE alone has returned a wrong rotation for a card seen square-on, about 17 degrees of yaw, about
    # once in 500 to 2,000 noisy pictures, on some versions of OpenCV and not others, so every one of
    # 3,000 draws of 0.3 px noise is checked, and only what solve_pose returns is asserted. The noise
    # alone moves the yaw read from these nine markers by up to about 0.19 degrees.
    for _ in range(3000):
        img = img0 + rng.normal(0, 0.3, img0.shape)
        rvec, tvec, err = ac.solve_pose(obj3, img, K)
        assert abs(_yaw(rvec)) < 0.5
        assert err < 1.0


@pytest.mark.parametrize("card", [LEFT, RIGHT])
def test_the_pose_solver_finds_the_true_pose_in_every_noisy_trial(card):
    rng = np.random.default_rng(17)
    f = 18 * 960 / SENSOR
    K = np.array([[f, 0, 479.5], [0, f, 319.5], [0, 0, 1.0]])
    for turn in (0, 90, 180, 270):
        R, t = synth.scanner_pose(card, yaw_deg=0.3, distance=DISTANCE, y_centre=120.0, turn=turn)
        ids = sorted(ac.MARKERS[card])
        obj = np.vstack([ac.marker_corners_mm(i) for i in ids])
        obj3 = np.hstack([obj, np.zeros((len(obj), 1))])
        rv, _ = cv2.Rodrigues(R)
        img0, _ = cv2.projectPoints(obj3, rv, t, K, None)
        img0 = img0.reshape(-1, 2)
        for _ in range(150):
            img = img0 + rng.normal(0, 0.3, img0.shape)
            rvec, tvec, err = ac.solve_pose(obj3, img, K)
            Rs, _ = cv2.Rodrigues(rvec)
            assert err < 1.0
            assert np.abs(Rs - R).max() < 0.02


# ---------------------------------------------------------------------------
# The camera set-up's step, end to end on a synthetic picture
# ---------------------------------------------------------------------------

from tests.unit.test_alignment_routes import _stub_capture  # noqa: E402
from tests.unit.test_capture_refusals_set_up import rig  # noqa: E402,F401  (fixture)
from tests.unit.test_testing_space_capture import backend, lookups, unit  # noqa: E402,F401  (fixtures)


def test_the_set_up_step_reads_and_records_a_synthetic_picture(rig, monkeypatch):
    # Camera 0 holds role left, the even/verso page, which the right camera photographs.
    pic, tr, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw=dict(tilt_along=-1.6)), RIGHT)
    _stub_capture(monkeypatch, synth.jpeg(pic, **exif), rotate_deg=0)

    resp = rig.post("admin", "/cameras/alignment/0")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["result"]["read"] is True and body["result"]["card"] == RIGHT
    assert abs(body["result"]["yaw_deg"] - tr["yaw"]) <= TOL["tilt"]
    assert body["overlay_jpeg"]
    recorded = body["recorded"]
    assert recorded["role"] == "left" and recorded["readings"]["band"] == "adjust"
    status = rig.get("operator", "/cameras/alignment").json()
    assert status["available"] is True
    assert {c["role"]: c["band"] for c in status["cameras"]}["left"] == "adjust"


def test_the_set_up_step_refuses_the_other_cameras_card_and_records_nothing(rig, monkeypatch):
    pic, _, exif = _render(dict(cam=T7, f_mm=24, distance=495, exif=True, kw={}), LEFT)
    _stub_capture(monkeypatch, synth.jpeg(pic, **exif), rotate_deg=0)

    body = rig.post("admin", "/cameras/alignment/0").json()

    assert body["result"]["read"] is False and body["result"]["why"] == ac.WRONG_CARD
    assert body["recorded"] is None


def test_the_live_route_reads_a_frame_without_judging_the_yaw(rig, monkeypatch):
    from tests.unit.test_alignment_routes import A, _identifying, _registry, _stub_preview

    # Camera 0 holds role left, the even/verso page, which the right camera photographs. Its frames are
    # read as delivered.
    _identifying(monkeypatch, rig)
    _registry().update_orientation(A, 0)
    w, h, focal = 960, 640, 18
    f = focal * w / SENSOR
    across = h * DISTANCE / f
    R, t = synth.scanner_pose(RIGHT, yaw_deg=3.6, position_mm=-20.0, distance=DISTANCE,
                              y_centre=-0.125 * across + across / 2.0)
    pic, _ = synth.render(w, h, f, R, t, card=RIGHT, seed=34, blur=0.7, noise=2.0)
    _stub_preview(monkeypatch, frame=synth.jpeg(pic))

    resp = rig.post("operator", "/cameras/alignment-live/0")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["rotation_deg"] == 0
    assert body["result"]["read"] is True and body["result"]["card"] == RIGHT
    assert body["result"]["yaw_band"] is None
    assert body["result"]["band"] == body["result"]["aim_band"]
    assert body["limits"] == {"aim_mm": [5.0, 15.0], "yaw_deg": [3.0]}
