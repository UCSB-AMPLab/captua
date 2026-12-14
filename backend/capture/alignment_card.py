"""Reading the alignment card in a camera's picture: aim, yaw, position along the gutter, gutter edge and DPI (NEH-462).

Each camera of a unit is held by one screw. At that screw an operator can
adjust two things: the camera's yaw (the body turned on its screw, which
swings the lens axis along the gutter) and its position along the gutter.
Everything else, the picture's rotation about the lens axis and the tilt
toward the gutter or the outer edge, is fixed by the scanner and is only
reported.

The alignment card (version v3) is a printed 265 x 195 mm pattern of
eleven ArUco markers (DICT_4X4_100, LAYOUT): a block of nine 22 mm markers
near the gutter at the back end, which every zoom sees, and two 36 mm
markers at the front end, placed clear of the pegs that hold the glass,
for wider views. With the camera at the pane's centre, the picture at
55 mm holds the whole block and the picture at 18 mm all eleven. There are two cards, mirror images of each other in
print: the left camera's card (the ids of LAYOUT) and the right camera's
card (each id + 50). Each is laid flat on the page its camera photographs,
printed side up, its gutter side against the gutter and its front end
against the wall at the front end of the glass (the end nearest the
operator), and stays there at every zoom, even when part of it is outside
the picture. Captua ships each card as two PDFs (Letter and A4) in the
frontend's static files.

Card coordinates, the same on both cards, in mm: the origin where the
gutter side meets the front end; x along the gutter from the front end
toward the back end; y away from the gutter. A marker's position is its
corner nearest the front end and the gutter side; its top row is toward
larger y. The markers' patterns are not
mirrored between the cards, only their positions, so the order of a
marker's corners on the card differs between them (marker_corners_mm). On
the right camera's card x cross y points out of the printed face, toward
the camera; on the left camera's card it points into the page (FACE). The
pose fitted is a proper rotation for both, and the readings take the
page's normal toward the camera from FACE.

For one picture this module finds the markers, keeps those of the card the
camera may read, drops markers that disagree with one flat card (fit_card),
fits the card's pose (capture.alignment_card_pose), and returns:

- the aim: where the lens axis meets the card's plane, along the gutter,
  less the pane's centre, positive toward the back (larger x). It is
  computed from the fitted pose by intersecting the lens axis with the
  card's plane. The card's front end stops against the wall at the front
  end of the glass, and the pane's centre is FRONT_STOP_TO_CENTRE_MM from
  it (the `front_stop_to_centre_mm` option). The aim's band is good up to
  AIM_GOOD_MM, acceptable up to AIM_ACCEPTABLE_MM and adjust above. The
  verdict rests on the aim (see below);
- the yaw: the lean of the lens axis along the gutter, from square to the
  page, positive toward the back. It is judged on a photograph only: its
  band is adjust beyond YAW_ADJUST_DEG and good otherwise. A live frame
  (`judge_yaw` false) is not judged on its yaw, and its yaw band is None;
- the position: where the lens's optical centre is along the gutter, less
  the pane's centre, positive toward the back, as a figure without a band.
  The aim is about the position plus the lens's height above the page
  times the tangent of the yaw;
- the camera's band: the worse of the aim's band and, when it is judged,
  the yaw's;
- for information only: the picture's rotation about the lens axis (the
  angle of the card's gutter side against the nearest picture axis,
  clockwise on screen positive), the total tilt from square, and the tilt
  about the gutter (positive when the lens points toward the card's outer
  edge);
- where the card's gutter side falls against the nearest picture edge that
  runs the same way, in mm on the card, at the card's middle and at each
  end: inside the picture (part of the facing page shows) or outside it
  (that much of the page at the gutter is missing);
- the resolution in DPI, along the gutter and across it, on the card at
  the picture's centre; how much of the picture the card fills; and the
  markers read and those expected in view.

The module returns codes and numbers only. The interface words the advice
("turn the camera a little on its screw") from them, in both languages.

Camera model: a pinhole with square pixels, the principal point at the
picture's centre and one radial distortion term (k1), fitted with the pose
from the markers' corners when at least three markers are read. The focal
length in pixels comes, in this order, from `focal_px`; the EXIF focal
length and the sensor width of a known camera model; EXIF
FocalPlaneXResolution; EXIF FocalLengthIn35mmFilm; and failing all of
these, from the card's scale and an assumed lens-to-card distance
(`distance_mm`), when the result says the focal length was assumed. Yaw and
tilt scale with the focal length used, and the position with the distance
it implies, so a focal length 10% wrong gives them 10% wrong. The focal
length is also solved from the card alone when the card is tilted more than
FOCAL_SOLVE_MIN_TILT_DEG; closer to square that solution is ill-conditioned
and is not used.

The picture is the test capture's JPEG as the sensor delivered it. It is
turned upright by the camera's rotation, as capture.page_layout turns it,
and the EXIF orientation tag is ignored, so picture edges are named as the
capture screen shows the picture.

OpenCV is imported only when a picture is read (`opencv()`), so the rest of
the backend imports and runs without it; `available()` says whether it can
be imported. The calls used are the same on OpenCV 4.7 and later, 4.x and
5.x.

Measured on a scanner's bench, the aim stays within 1 mm from one frame
to the next, while its split into yaw and position does not stay steady;
the camera's band therefore rests on the aim. The tests read synthetic
pictures with known poses.

Version: 0.5.0
"""

import io
import itertools
import math

import numpy as np

from capture.alignment_card_pose import (  # noqa: F401  (re-exported for callers of this module)
    K1_MAX_ABS, K1_MAX_STD, _distortion, fit_pose_k1, solve_focal, solve_pose,
)

# ---------------------------------------------------------------- limits
# The aim's band: good up to AIM_GOOD_MM, acceptable up to AIM_ACCEPTABLE_MM,
# adjust above.
AIM_GOOD_MM = 5.0
AIM_ACCEPTABLE_MM = 15.0
# On a photograph the yaw is to adjust beyond this (degrees), and good up to
# it. A live frame's yaw is not judged.
YAW_ADJUST_DEG = 3.0

# The picture may leave out at most this much of the page at the gutter (mm)
# before the interface asks for the camera to be moved toward the gutter.
GUTTER_OUTSIDE_TOLERANCE_MM = 1.0

# A marker smaller than this in the picture (px a side, 4 px a cell of the
# marker's 6 x 6) is not counted on: the card is too small for a reliable
# reading while fewer than two of the markers read reach it, and a marker in
# view below it is not expected to be read. The floor is the detector's, so
# it is the same for the 22 mm and the 36 mm markers.
MIN_MARKER_SIDE_PX = 24

# A marker nearer than this to the picture's edge (px) is not expected to be
# read. OpenCV's detector does not return a marker with a corner within 3 px
# of the edge (DetectorParameters.minDistanceToBorder), and blur and noise
# move that limit by about a pixel.
MARKER_EDGE_MARGIN_PX = 4.0

# The distance along the gutter from the card's front end, which stops
# against the wall at the front end of the glass, to the camera station.
# The scanner's drawings put it at 254.5 mm, 255.8 mm or 257.7 mm, depending
# on the scanner's ribs. Captua uses 256 mm for every scanner, at most 1.7 mm
# from any of them. These are design values, not measurements.
FRONT_STOP_TO_CENTRE_MM = 256.0

DEFAULT_DISTANCE_MM = 450.0      # assumed lens-to-card distance, last resort
DETECT_MAX_SIDE = 2400           # pictures are detected at this size first
OVERLAY_MAX_SIDE = 1600          # long side of the overlay picture
OVERLAY_JPEG_QUALITY = 85
# Markers are one card when the RMS corner residual of one homography fitted
# to them is at most this fraction of their marker side. On synthetic
# pictures an honest card fits to about 0.0015, and a card filling the
# picture through a lens with k1 = 0.3 (K1_MAX_ABS) to about 0.05.
CARD_FIT_LIMIT = 0.1
# A marker whose own residual against the consensus exceeds this fraction
# of the marker side disagrees with the card, and is dropped.
MARKER_FIT_LIMIT = 0.2
SAME_MARKER = 0.5                # detections of one id whose centres are closer than this
                                 # fraction of a marker side are one marker
FOCAL_SOLVE_MIN_TILT_DEG = 4.0   # below this the self-calibration is ill-conditioned

BANDS = ("good", "acceptable", "adjust")

# ---------------------------------------------------------------- the cards (v3)
# Must match the cards' PDFs.
CARD_VERSION = "v3"
CARD_W = 265.0                   # along the gutter (x)
CARD_H = 195.0                   # away from the gutter (y)

LEFT_CAMERA = "left_camera"
RIGHT_CAMERA = "right_camera"
CARDS = (LEFT_CAMERA, RIGHT_CAMERA)
RIGHT_CAMERA_ID_OFFSET = 50

# (id on the left camera's card, x, y, side): x and y are the marker's
# corner nearest the front end and the gutter side. Ids 3 and 7 are on
# neither card.
LAYOUT = (
    # The front end, 36 mm, clear of the pegs that hold the glass (about 35 and 112 mm from the gutter).
    # 20 mm in from the front end: the picture at 18 mm starts about 15 mm from it.
    (0, 20.0, 48.0, 36.0), (1, 20.0, 140.0, 36.0),
    # The block near the gutter at the back end, 22 mm, x 179 to 260 and y 9 to 95: inside the
    # picture at 55 mm (x from about 179 to 330, y under about 103).
    (2, 179.0, 9.0, 22.0), (4, 208.5, 9.0, 22.0), (5, 238.0, 9.0, 22.0),
    (6, 179.0, 41.0, 22.0), (8, 208.5, 41.0, 22.0), (9, 238.0, 41.0, 22.0),
    (10, 179.0, 73.0, 22.0), (11, 208.5, 73.0, 22.0), (12, 238.0, 73.0, 22.0),
)

# {card: {id: (x, y, side)}}
MARKERS = {
    LEFT_CAMERA: {mid: (x, y, s) for mid, x, y, s in LAYOUT},
    RIGHT_CAMERA: {mid + RIGHT_CAMERA_ID_OFFSET: (x, y, s) for mid, x, y, s in LAYOUT},
}
CARD_OF = {mid: card for card, markers in MARKERS.items() for mid in markers}

# +1 where the card's x cross y points out of the printed face, toward the
# camera; -1 where it points into the page. Seen printed side up with the
# front end toward the viewer, the right camera's card has its gutter side on the
# right, so x runs away from the viewer and y to the left: x cross y points
# up out of the sheet. The left camera's card, its mirror image, has y
# running to the right, and x cross y points down into the sheet.
FACE = {RIGHT_CAMERA: 1.0, LEFT_CAMERA: -1.0}

# The card each page role's camera reads. The roles name pages
# (capture.camera_roles): "left" the even/verso page, whose gutter is on its
# right as the operator faces the scanner, and "right" the odd/recto page,
# whose gutter is on its left. The cameras look across the gutter, so the
# left camera photographs the odd/recto page and the right camera the
# even/verso page.
CARD_FOR_ROLE = {"right": LEFT_CAMERA, "left": RIGHT_CAMERA}

# Sensor width (long side, mm) by EXIF model. Values from the makers'
# published sensor sizes; check against a real file's EXIF before relying on them.
SENSOR_WIDTH_MM = {
    "canon eos rebel t7": 22.3,
    "canon eos 2000d": 22.3,
    "canon eos kiss x90": 22.3,
    "canon powershot a2500": 6.17,
}

# Why a picture gave no reading.
NO_MARKERS = "no_markers"
ONE_MARKER = "one_marker"
UNREADABLE = "unreadable"
INCONSISTENT = "inconsistent"
WRONG_CARD = "wrong_card"        # only the other camera's card is in the picture


class AlignmentUnavailable(RuntimeError):
    """OpenCV cannot be imported, or has no ArUco detector."""


def opencv():
    """The cv2 module, imported on first use.

    Raises AlignmentUnavailable when OpenCV is not installed, or is older
    than 4.7 (no cv2.aruco.ArucoDetector).
    """
    try:
        import cv2
    except ImportError as exc:
        raise AlignmentUnavailable(f"OpenCV is not installed: {exc}") from exc
    aruco = getattr(cv2, "aruco", None)
    if aruco is None or not hasattr(aruco, "ArucoDetector"):
        raise AlignmentUnavailable(f"OpenCV {cv2.__version__} has no cv2.aruco.ArucoDetector")
    return cv2


def available() -> bool:
    """True when a picture can be read here (OpenCV 4.7 or later imports)."""
    try:
        opencv()
    except AlignmentUnavailable:
        return False
    return True


def marker_corners_mm(mid):
    """Card coordinates of a marker's corners in ArUco order (TL, TR, BR, BL of the marker's pattern).

    The marker's top row (TL to TR) is at the larger y on both cards. Seen
    printed side up with the front end toward the viewer, the marker on the
    right camera's card is turned a quarter turn counterclockwise, so its
    left side is toward the front end; on the left camera's card it is
    turned a quarter turn clockwise, so its left side is toward the back
    end.
    """
    card = CARD_OF[mid]
    x, y, s = MARKERS[card][mid]
    if card == RIGHT_CAMERA:
        corners = [[x, y + s], [x + s, y + s], [x + s, y], [x, y]]
    else:
        corners = [[x + s, y + s], [x, y + s], [x, y], [x + s, y]]
    return np.array(corners, dtype=np.float64)


# ---------------------------------------------------------------- detection
def make_detector():
    """Return a function gray -> (corners, ids) using the ArucoDetector API."""
    cv2 = opencv()
    aruco = cv2.aruco
    dictionary = aruco.getPredefinedDictionary(aruco.DICT_4X4_100)
    params = aruco.DetectorParameters()
    params.cornerRefinementMethod = aruco.CORNER_REFINE_SUBPIX
    detector = aruco.ArucoDetector(dictionary, params)

    def detect(gray):
        corners, ids, _rejected = detector.detectMarkers(gray)
        return corners, ids
    return detect


def marker_side(pts):
    """The mean side of a marker's 4 x 2 corners, in pixels."""
    return float(np.mean([np.linalg.norm(pts[k] - pts[(k + 1) % 4]) for k in range(4)]))


def card_fit(markers):
    """How far markers {id: 4x2 corners} of one card are from one flat card.

    One homography is fitted from the card's marker corners (mm) to all the
    corners found; the result is the RMS distance between the corners found
    and the fitted ones, as a fraction of the mean marker side. One marker
    fixes a homography exactly, so the measure means something from two
    markers on, and it does not depend on the focal length.
    """
    ids = sorted(markers)
    obj = np.vstack([marker_corners_mm(i) for i in ids])
    img = np.vstack([markers[i] for i in ids]).astype(np.float64)
    H, _ = opencv().findHomography(obj, img, 0)
    if H is None:
        return float("inf")
    rms = math.sqrt(float(np.mean(np.sum((apply_h(H, obj) - img) ** 2, axis=1))))
    return rms / max(1e-9, float(np.mean([marker_side(markers[i]) for i in ids])))


def _marker_residuals(H, objs, imgs, side):
    """Each detection's RMS corner residual under H, as a fraction of `side`."""
    proj = apply_h(H, objs.reshape(-1, 2)).reshape(-1, 4, 2)
    return np.sqrt(np.mean(np.sum((proj - imgs) ** 2, axis=2), axis=1)) / side


def fit_card(detections):
    """The markers of one card that agree on one flat card: ({id: 4x2 corners} or None, how many dropped).

    detections are [(id, corners)] of one card's ids, an id possibly more
    than once. Each pair of detections with different ids proposes a
    homography (card mm to picture px); the proposal under which most
    detections lie within MARKER_FIT_LIMIT of a marker side, then the one
    with the smallest residual, is the consensus. It is refitted to those
    detections until they are the same twice running. The rest are dropped: a
    detection with a misread id, or one of a marker that does not lie on
    the card's plane. The result is None (the card is inconsistent) when no
    two markers agree, when as many detections are dropped as are kept,
    when an id is kept twice, or when the markers kept fit one card no
    better than CARD_FIT_LIMIT (card_fit). Fewer than two detections are
    returned as they are: one marker cannot be checked.
    """
    cv2 = opencv()
    if len(detections) < 2:
        return {mid: pts for mid, pts in detections}, 0
    ids = [mid for mid, _ in detections]
    objs = np.array([marker_corners_mm(mid) for mid in ids])
    imgs = np.array([np.asarray(pts, np.float64) for _, pts in detections])
    side = max(1e-9, float(np.median([marker_side(p) for p in imgs])))

    def fit(indices):
        H, _ = cv2.findHomography(objs[indices].reshape(-1, 2), imgs[indices].reshape(-1, 2), 0)
        return H

    best = None
    for a, b in itertools.combinations(range(len(ids)), 2):
        if ids[a] == ids[b]:
            continue
        H = fit([a, b])
        if H is None:
            continue
        res = _marker_residuals(H, objs, imgs, side)
        inliers = res <= MARKER_FIT_LIMIT
        if not (inliers[a] and inliers[b]):
            continue
        key = (int(inliers.sum()), -float(res[inliers].sum()))
        if best is None or key > best[0]:
            best = (key, inliers)
    if best is None:
        return None, len(ids)
    inliers = best[1]
    for _ in range(5):
        H = fit(np.flatnonzero(inliers))
        if H is None:
            return None, len(ids)
        again = _marker_residuals(H, objs, imgs, side) <= MARKER_FIT_LIMIT
        if np.array_equal(again, inliers) or again.sum() < 2:
            break
        inliers = again
    kept = np.flatnonzero(inliers)
    dropped = len(ids) - len(kept)
    kept_ids = [ids[k] for k in kept]
    if len(kept) < 2 or len(kept) <= dropped or len(set(kept_ids)) < len(kept_ids):
        return None, dropped
    markers = {ids[k]: imgs[k] for k in kept}
    if card_fit(markers) > CARD_FIT_LIMIT:
        return None, dropped
    return markers, dropped


def _seen_whole(found, w, h):
    """True when, for one card, the markers found fit and every marker of it in the picture was found.

    A homography fitted to the card's markers puts the others in the w x h
    picture; a marker counts when its corners all fall inside the picture
    and its side reaches MIN_MARKER_SIDE_PX.
    """
    cv2 = opencv()
    for card in CARDS:
        mine = {mid: pts for mid, pts in found if CARD_OF[mid] == card}
        if len(mine) < 2 or len(mine) != sum(1 for mid, _ in found if CARD_OF[mid] == card):
            continue
        if card_fit(mine) > CARD_FIT_LIMIT:
            continue
        ids = sorted(mine)
        H, _ = cv2.findHomography(np.vstack([marker_corners_mm(i) for i in ids]),
                                  np.vstack([mine[i] for i in ids]), 0)
        if H is None:
            continue
        expected = _in_view(lambda c: apply_h(H, c), card, w, h)
        if set(expected) <= set(mine):
            return True
    return False


def detect_card(gray, detect):
    """Find the cards' markers: every detection of a card's id, as [(id, 4x2 corners in full-size pixels)].

    The picture is searched at reduced size first, then at full size,
    unless the first pass found every marker of one card that lies in the
    picture (_seen_whole). A detection whose centre lies within SAME_MARKER
    of a marker side of a detection already kept with the same id is that
    marker again, and is not kept twice. Ids on neither card are ignored.
    """
    cv2 = opencv()
    h, w = gray.shape[:2]
    found = []
    scale = min(1.0, DETECT_MAX_SIDE / float(max(h, w)))
    passes = [scale] if scale >= 1.0 else [scale, 1.0]
    for s in passes:
        if s < 1.0:
            small = cv2.resize(gray, (int(round(w * s)), int(round(h * s))), interpolation=cv2.INTER_AREA)
        else:
            small = gray
        corners, ids = detect(small)
        if ids is not None:
            for c, i in zip(corners, ids.flatten()):
                i = int(i)
                if i not in CARD_OF:
                    continue
                pts = (c.reshape(4, 2).astype(np.float64) + 0.5) / s - 0.5
                if any(j == i and np.linalg.norm(q.mean(axis=0) - pts.mean(axis=0)) < SAME_MARKER * marker_side(q)
                       for j, q in found):
                    continue
                found.append((i, pts))
        if s < 1.0 and _seen_whole(found, w, h):
            break
    # Refine every corner on the full-size picture.
    refined = []
    for i, pts in found:
        win = int(max(3, min(15, marker_side(pts) / 6.0 * 0.3)))  # about a third of a cell
        p = pts.astype(np.float32).reshape(-1, 1, 2)
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.005)
        cv2.cornerSubPix(gray, p, (win, win), (-1, -1), crit)
        refined.append((i, p.reshape(4, 2).astype(np.float64)))
    return refined


def _in_view(to_pixels, card, w, h):
    """The ids of the card's markers that lie inside the w x h picture with every corner at least
    MARKER_EDGE_MARGIN_PX from its edge, at least MIN_MARKER_SIDE_PX a side there; to_pixels maps card mm
    (N x 2) to picture px."""
    ids = sorted(MARKERS[card])
    q = np.asarray(to_pixels(np.vstack([marker_corners_mm(i) for i in ids]))).reshape(-1, 4, 2)
    m = MARKER_EDGE_MARGIN_PX
    out = []
    for mid, c in zip(ids, q):
        inside = np.all(c[:, 0] >= m) and np.all(c[:, 1] >= m) and \
            np.all(c[:, 0] <= w - 1 - m) and np.all(c[:, 1] <= h - 1 - m)
        if inside and marker_side(c) >= MIN_MARKER_SIDE_PX:
            out.append(mid)
    return out


# ---------------------------------------------------------------- picture and EXIF
def read_exif(jpeg_bytes):
    """The EXIF fields the focal length is taken from; {} when there is no readable EXIF."""
    out = {}
    try:
        from PIL import Image

        with Image.open(io.BytesIO(jpeg_bytes)) as im:
            ex = im.getexif()
            out["make"] = str(ex.get(0x010F, "")).strip("\x00 ")
            out["model"] = str(ex.get(0x0110, "")).strip("\x00 ")
            sub = ex.get_ifd(0x8769)

            def num(tag):
                v = sub.get(tag)
                try:
                    return float(v) if v is not None else None
                except (TypeError, ValueError, ZeroDivisionError):
                    return None
            out["focal_mm"] = num(0x920A)
            out["focal_35mm"] = num(0xA405)
            out["fp_x_res"] = num(0xA20E)
            out["fp_unit"] = int(sub.get(0xA210, 2) or 2)
            out["pixel_x"] = num(0xA002)
            out["pixel_y"] = num(0xA003)
    except Exception:  # an unreadable EXIF block is not an error
        pass
    return out


def decode_upright(jpeg_bytes, rotation_deg):
    """The picture as 8-bit grey, turned clockwise by rotation_deg; None when it cannot be decoded.

    The EXIF orientation tag is ignored: rotation_deg is the turn the
    capture screen gives the camera's pictures, as in capture.page_layout.
    """
    cv2 = opencv()
    if rotation_deg not in (0, 90, 180, 270):
        raise ValueError(f"rotation_deg must be one of 0, 90, 180, 270; got {rotation_deg!r}")
    buf = np.frombuffer(jpeg_bytes, dtype=np.uint8)
    gray = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION)
    if gray is None:
        return None
    if rotation_deg:
        # np.rot90 turns counterclockwise for a positive k.
        gray = np.ascontiguousarray(np.rot90(gray, -(rotation_deg // 90)))
    return gray


def focal_from_exif(exif, w, h):
    long_side = float(max(w, h))
    model = (exif.get("model") or "").lower()
    f_mm = exif.get("focal_mm")
    if f_mm:
        for key, sw in SENSOR_WIDTH_MM.items():
            if key in model:
                return f_mm * long_side / sw, "exif_model"
        res = exif.get("fp_x_res")
        if res:
            unit_mm = {2: 25.4, 3: 10.0, 4: 1.0, 5: 0.001}.get(exif.get("fp_unit", 2), 25.4)
            px_per_mm = res / unit_mm
            native = exif.get("pixel_x") or long_side
            return f_mm * px_per_mm * long_side / max(native, 1.0), "exif_focal_plane"
    f35 = exif.get("focal_35mm")
    if f35:
        diag = math.hypot(w, h)
        return f35 * diag / math.hypot(36.0, 24.0), "exif_35mm"
    return None, None


# ---------------------------------------------------------------- geometry
def band(value, good, acceptable):
    a = abs(value)
    return "good" if a <= good else ("acceptable" if a <= acceptable else "adjust")


def worse_band(*bands):
    """The worst of these bands, in BANDS order."""
    return max(bands, key=BANDS.index)


def apply_h(H, pts):
    pts = np.asarray(pts, dtype=np.float64).reshape(-1, 2)
    p = np.hstack([pts, np.ones((len(pts), 1))]) @ H.T
    return p[:, :2] / p[:, 2:3]


def jacobian(H, x, y):
    p = H @ np.array([x, y, 1.0])
    u, v, s = p
    J = np.array([[H[0, 0] * s - u * H[2, 0], H[0, 1] * s - u * H[2, 1]],
                  [H[1, 0] * s - v * H[2, 0], H[1, 1] * s - v * H[2, 1]]]) / (s * s)
    return J


def picture_edges(w, h):
    """Picture edges as pairs of pixel points, on the outer boundary of the pixels."""
    l, t, r, b = -0.5, -0.5, w - 0.5, h - 0.5
    return {
        "top": ((l, t), (r, t)), "bottom": ((l, b), (r, b)),
        "left": ((l, t), (l, b)), "right": ((r, t), (r, b)),
    }


def gutter_position(to_card, w, h):
    """Where the card's gutter edge (y = 0) falls against the nearest picture edge.

    to_card maps picture pixels (N x 2) to card millimetres. Each picture edge
    is sampled, mapped onto the card plane and fitted with a quadratic (a
    straight picture edge is slightly curved on the card when the lens has
    distortion). Among the edges that run within 45 degrees of the gutter
    edge, the one nearest to it at the card's mid-length is taken. Negative
    y there means the picture reaches past the gutter edge, so the gutter
    edge is inside the picture.
    """
    best = None
    for name, (p, q) in picture_edges(w, h).items():
        s = np.linspace(0.0, 1.0, 101)[:, None]
        pix = np.asarray(p, float)[None, :] * (1 - s) + np.asarray(q, float)[None, :] * s
        cp = to_card(pix)
        d = cp[-1] - cp[0]
        if abs(d[0]) < abs(d[1]):  # more along y than x: not parallel to the gutter edge
            continue
        coef = np.polyfit(cp[:, 0], cp[:, 1], 2)
        ys = [float(np.polyval(coef, x)) for x in (0.0, CARD_W / 2.0, CARD_W)]
        if best is None or abs(ys[1]) < abs(best[1][1]):
            best = (name, ys)
    if best is None:
        return None
    name, (ya, ym, yb) = best
    return {
        "picture_edge": name,
        "inside": ym < 0,
        "distance_mm": abs(ym),
        "signed_mm": -ym,  # positive: gutter edge inside the picture by that much
        "front_end_signed_mm": -ya,
        "back_end_signed_mm": -yb,
        # The picture leaves out more of the page at the gutter than it may.
        "outside_beyond_tolerance": ym >= 0 and abs(ym) > GUTTER_OUTSIDE_TOLERANCE_MM,
    }


def _square_tilt(R, face):
    """The angle (degrees) between the lens axis and the page's normal toward the camera."""
    return math.degrees(math.acos(max(-1.0, min(1.0, -face * R[2, 2]))))


def analyse(gray, found, exif, *, focal_px=None, distance_mm=DEFAULT_DISTANCE_MM, fit_distortion=True,
            front_stop_to_centre_mm=FRONT_STOP_TO_CENTRE_MM, judge_yaw=True):
    """The reading of one card whose markers {id: corners} were found (at least two).

    With judge_yaw false, as for a live frame, the yaw is reported but not
    judged: yaw_band is None and the camera's band is the aim's.
    """
    cv2 = opencv()
    h, w = gray.shape[:2]
    ids = sorted(found)
    card = CARD_OF[ids[0]]
    face = FACE[card]
    obj = np.vstack([marker_corners_mm(i) for i in ids])
    img = np.vstack([found[i] for i in ids])

    H, _ = cv2.findHomography(obj, img, 0)
    # The point of the card at the picture's centre, where the scale is taken.
    cx, cy = apply_h(np.linalg.inv(H), [((w - 1) / 2.0, (h - 1) / 2.0)])[0]

    # Focal length.
    f_solved = solve_focal(H, w, h)
    focal, src = None, None
    if focal_px:
        focal, src = float(focal_px), "given"
    if focal is None:
        focal, src = focal_from_exif(exif, w, h)
    assumed = False
    J = jacobian(H, cx, cy)
    px_per_mm = math.sqrt(abs(np.linalg.det(J)))
    if focal is None:
        focal = px_per_mm * distance_mm
        src, assumed = "assumed", True

    K = np.array([[focal, 0, (w - 1) / 2.0], [0, focal, (h - 1) / 2.0], [0, 0, 1]])
    obj3 = np.hstack([obj, np.zeros((len(obj), 1))]).astype(np.float64)
    rvec, tvec, err0 = solve_pose(obj3, img, K)

    # If the card is tilted enough, the self-solved focal length is meaningful;
    # use it when nothing better is known.
    R, _ = cv2.Rodrigues(rvec)
    solved_ok = f_solved is not None and _square_tilt(R, face) >= FOCAL_SOLVE_MIN_TILT_DEG
    if assumed and solved_ok:
        focal, src, assumed = f_solved, "solved", False
        K[0, 0] = K[1, 1] = focal
        rvec, tvec, err0 = solve_pose(obj3, img, K)

    # Radial distortion, fitted with the pose unless switched off or ill-determined.
    rvec, tvec, k1, k1_std, err, distortion = _distortion(obj3, img, K, rvec, tvec, err0,
                                                          len(ids), fit_distortion)
    D = np.array([k1, 0.0, 0.0, 0.0, 0.0])
    R, _ = cv2.Rodrigues(rvec)
    t = tvec.ravel()

    a = R[2, :]                      # the lens axis in card coordinates
    up = -face * a[2]                # its part along the page's normal, away from the camera
    total_tilt = _square_tilt(R, face)
    tilt_gutter = math.degrees(math.atan2(a[1], up))   # + : lens points toward the outer edge
    yaw = math.degrees(math.atan2(a[0], up))           # + : lens points toward the back
    centre = -R.T @ t                # the lens's optical centre in card coordinates
    position = float(centre[0] - front_stop_to_centre_mm)   # + : camera toward the back
    # The aim: the lens axis, centre + s * a, meets the card's plane z = 0 at s = -centre[2] / a[2].
    aim = float(centre[0] - centre[2] / a[2] * a[0] - front_stop_to_centre_mm)   # + : toward the back

    # Homography of the undistorted picture, and the maps between picture and card.
    Hu = K @ np.column_stack([R[:, 0], R[:, 1], t])
    Hu = Hu / Hu[2, 2]
    Hu_inv = np.linalg.inv(Hu)

    def to_pixels(card_pts):
        c = np.asarray(card_pts, np.float64).reshape(-1, 2)
        c3 = np.hstack([c, np.zeros((len(c), 1))])
        proj, _ = cv2.projectPoints(c3, rvec, tvec, K, D)
        return proj.reshape(-1, 2)

    def to_card(pix):
        pix = np.asarray(pix, np.float64).reshape(-1, 1, 2)
        und = cv2.undistortPoints(pix, K, D, P=K).reshape(-1, 2) if k1 else pix.reshape(-1, 2)
        return apply_h(Hu_inv, und)

    # Rotation: angle of the gutter edge against the nearest picture axis, in
    # the undistorted picture; clockwise on screen positive.
    g = apply_h(Hu, [(0.0, 0.0), (CARD_W, 0.0)])
    ang = math.degrees(math.atan2(g[1, 1] - g[0, 1], g[1, 0] - g[0, 0]))
    rot = ang - 90.0 * round(ang / 90.0)

    # DPI on the card at the picture's centre, through the full camera model.
    cx, cy = to_card([((w - 1) / 2.0, (h - 1) / 2.0)])[0]
    c0, cx_, cy_ = to_pixels([(cx, cy), (cx + 1, cy), (cx, cy + 1)])
    dpi_x = float(np.linalg.norm(cx_ - c0)) * 25.4
    dpi_y = float(np.linalg.norm(cy_ - c0)) * 25.4

    edge_pts = []
    for (x0, y0), (x1, y1) in (((0, 0), (CARD_W, 0)), ((CARD_W, 0), (CARD_W, CARD_H)),
                               ((CARD_W, CARD_H), (0, CARD_H)), ((0, CARD_H), (0, 0))):
        s_ = np.linspace(0, 1, 25, endpoint=False)
        edge_pts.append(np.column_stack([x0 + (x1 - x0) * s_, y0 + (y1 - y0) * s_]))
    outline = to_pixels(np.vstack(edge_pts)).astype(np.float32)
    rect = np.array([[-0.5, -0.5], [w - 0.5, -0.5], [w - 0.5, h - 0.5], [-0.5, h - 0.5]], np.float32)
    inter, _ = cv2.intersectConvexConvex(cv2.convexHull(outline), rect)
    fill = float(inter) / float(w * h)

    gut = gutter_position(to_card, w, h)

    sides = [marker_side(found[i]) for i in ids]
    aim_band = band(aim, AIM_GOOD_MM, AIM_ACCEPTABLE_MM)
    yaw_band = ("adjust" if abs(yaw) > YAW_ADJUST_DEG else "good") if judge_yaw else None
    return {
        "read": True,
        "card_version": CARD_VERSION,
        "card": card,
        "width_px": w, "height_px": h,
        "markers_found": ids,
        "markers_expected_in_view": _in_view(to_pixels, card, w, h),
        "marker_side_px": float(np.mean(sides)),
        "card_too_small": sum(1 for s in sides if s >= MIN_MARKER_SIDE_PX) < 2,
        "reprojection_error_px": float(err),
        "reprojection_error_px_without_distortion": float(err0),
        # An infinite standard error (a singular fit) is not JSON: None.
        "distortion_k1": float(k1),
        "distortion_k1_std": k1_std if k1_std is not None and math.isfinite(k1_std) else None,
        "distortion": distortion,
        "focal_px": float(focal), "focal_source": src, "focal_assumed": assumed,
        "focal_mm": exif.get("focal_mm"),
        "assumed_distance_mm": float(distance_mm) if assumed else None,
        "focal_px_solved": f_solved if solved_ok else None,
        "aim_mm": aim,
        "aim_band": aim_band,
        "yaw_deg": float(yaw),
        "yaw_band": yaw_band,
        "position_mm": position,
        "front_stop_to_centre_mm": float(front_stop_to_centre_mm),
        "band": worse_band(aim_band, yaw_band) if yaw_band is not None else aim_band,
        "rotation_deg": float(rot),
        "tilt_deg": float(total_tilt),
        "tilt_about_gutter_deg": float(tilt_gutter),
        "gutter": gut,
        "dpi_along_gutter": dpi_x, "dpi_across_gutter": dpi_y,
        "card_fill_fraction": fill,
        "card_outline_px": outline.tolist(),
        "camera_distance_mm": float(np.linalg.norm(t)),
    }


# ---------------------------------------------------------------- reading a picture
def read_gray(gray, exif=None, *, expect_card=None, **options):
    """The reading of an upright grey picture; see read_jpeg for the result.

    With expect_card, only that card's markers are read and the other
    card's are ignored; without it, the card with more markers found is
    read (the left camera's card on a tie).
    """
    if expect_card is not None and expect_card not in CARDS:
        raise ValueError(f"expect_card must be one of {CARDS}; got {expect_card!r}")
    detections = detect_card(gray, make_detector())
    h, w = gray.shape[:2]
    by_card = {card: [(mid, pts) for mid, pts in detections if CARD_OF[mid] == card] for card in CARDS}
    card = expect_card or max(CARDS, key=lambda c: len(by_card[c]))
    mine = by_card[card]
    failed = {"read": False, "width_px": w, "height_px": h, "card_version": CARD_VERSION,
              "card": card if expect_card or mine else None,
              "markers_found": sorted({mid for mid, _ in mine})}
    if len(mine) < 2:
        other = by_card[RIGHT_CAMERA if card == LEFT_CAMERA else LEFT_CAMERA]
        if expect_card is not None and len(other) >= 2:
            why = WRONG_CARD
        else:
            why = NO_MARKERS if not mine else ONE_MARKER
        return {**failed, "why": why}
    markers, dropped = fit_card(mine)
    if markers is None:
        return {**failed, "why": INCONSISTENT, "markers_dropped": dropped}
    result = analyse(gray, markers, exif or {}, **options)
    result["markers_dropped"] = dropped
    return result


def read_jpeg(jpeg_bytes, *, rotation_deg=0, expect_card=None, **options):
    """Read the card in a JPEG; returns (result, upright grey picture or None).

    The result is a dict of codes and numbers, JSON-safe. "read" says
    whether the card was read; when it was not, "why" is NO_MARKERS,
    ONE_MARKER (at least two markers are needed), WRONG_CARD (only the other
    camera's card is in the picture), INCONSISTENT (the markers found do not
    agree on one flat card) or UNREADABLE (the JPEG could not be decoded).
    "card" names the card read (LEFT_CAMERA or RIGHT_CAMERA); expect_card,
    when given, is the only card read. A reading lists the ids of the
    markers read (markers_found), of those that lie in the picture large
    enough to be read (markers_expected_in_view), and how many markers were
    dropped as disagreeing with the card (markers_dropped). options are
    analyse's: focal_px, distance_mm, fit_distortion, front_stop_to_centre_mm,
    judge_yaw.

    Raises AlignmentUnavailable when OpenCV cannot be imported.
    """
    gray = decode_upright(jpeg_bytes, rotation_deg)
    if gray is None:
        return {"read": False, "why": UNREADABLE, "card_version": CARD_VERSION}, None
    return read_gray(gray, read_exif(jpeg_bytes), expect_card=expect_card, **options), gray


def overlay_jpeg(gray, result):
    """A reduced JPEG of the picture with the reading drawn on it.

    The card's outline in green, its gutter side in red and thicker, its
    front end in blue and thicker, and the picture's centre lines. No text is drawn:
    the interface writes the reading beside the picture, in the operator's
    language.
    """
    cv2 = opencv()
    h, w = gray.shape[:2]
    s = min(1.0, OVERLAY_MAX_SIDE / float(max(h, w)))
    small = cv2.resize(gray, (int(round(w * s)), int(round(h * s))), interpolation=cv2.INTER_AREA)
    img = cv2.cvtColor(small, cv2.COLOR_GRAY2BGR)
    sh, sw = img.shape[:2]
    lw = max(2, int(round(max(sh, sw) / 500.0)))
    cv2.line(img, (sw // 2, 0), (sw // 2, sh - 1), (200, 200, 0), 1, cv2.LINE_AA)
    cv2.line(img, (0, sh // 2), (sw - 1, sh // 2), (200, 200, 0), 1, cv2.LINE_AA)
    if result.get("read"):
        o = (np.array(result["card_outline_px"]) + 0.5) * s - 0.5
        cv2.polylines(img, [np.round(o * 16).astype(np.int32)], True, (0, 200, 0), lw, cv2.LINE_AA, shift=4)
        # The outline runs gutter side, back end, outer side, front end, 25 points each.
        sides = ((o[:26], (0, 0, 255)), (np.vstack([o[75:], o[:1]]), (255, 0, 0)))
        for side, colour in sides:
            cv2.polylines(img, [np.round(side * 16).astype(np.int32)], False, colour, lw * 2,
                          cv2.LINE_AA, shift=4)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, OVERLAY_JPEG_QUALITY])
    if not ok:
        raise RuntimeError("the overlay could not be encoded as JPEG")
    return buf.tobytes()


def summary(result):
    """The readings Captua records for a camera: the result without the outline and the picture's size."""
    keep = ("card_version", "card", "aim_mm", "aim_band", "yaw_deg", "yaw_band", "position_mm",
            "front_stop_to_centre_mm", "band", "rotation_deg", "tilt_deg", "tilt_about_gutter_deg", "gutter", "dpi_along_gutter",
            "dpi_across_gutter", "card_fill_fraction", "markers_found", "markers_dropped",
            "reprojection_error_px", "focal_mm", "focal_source", "focal_assumed", "distortion")
    return {key: result.get(key) for key in keep}
