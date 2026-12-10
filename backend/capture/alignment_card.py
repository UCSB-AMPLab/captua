"""Reading the alignment card in a camera's picture: rotation, tilt, gutter edge and DPI (NEH-462).

Each camera of a unit is held by one screw, and nothing squares it to the
page. The alignment card (version v1) is a printed 250 x 180 mm pattern with
four ArUco markers (DICT_4X4_50, ids 21 to 24) whose ids fix which long edge
is the gutter edge, and which end is A and which B. The card is laid on one
page with its gutter edge in the gutter and photographed by that page's
camera, then moved to the facing page for the other camera. Captua ships the
card as two PDFs (Letter and A4) in the frontend's static files.

For one picture this module finds the markers, fits the card's pose, and
returns:

- the camera's rotation about its lens axis: the angle of the card's gutter
  edge against the nearest picture axis, clockwise on screen positive;
- its tilt: the angle between the lens axis and a line square to the card,
  in total and split into a part about the gutter edge (positive when the
  lens points toward the card's outer edge) and a part along the gutter
  (positive when it points toward end B);
- where the card's gutter edge falls against the nearest picture edge that
  runs the same way, in mm on the card, at the card's middle and at each
  end: inside the picture (part of the facing page shows) or outside it
  (that much of the page at the gutter is missing);
- the resolution on the card, in DPI, along the gutter edge and across it;
- how much of the picture the card fills;
- a band for rotation and for tilt (good, acceptable, adjust), and the
  camera's band, the worse of the two.

The module returns codes and numbers only. The interface words the advice
("turn the camera a little clockwise") from them, in both languages.

Camera model: a pinhole with square pixels, the principal point at the
picture's centre and one radial distortion term (k1), fitted with the pose
from the markers' 16 corners when at least three markers are read; without
it an ordinary lens gives 0.6 to 0.9 degrees of false tilt. The focal length
in pixels comes, in this order, from `focal_px`; the EXIF focal length and
the sensor width of a known camera model; EXIF FocalPlaneXResolution; EXIF
FocalLengthIn35mmFilm; and failing all of these, from the card's scale and
an assumed lens-to-card distance (`distance_mm`), when the result says the
focal length was assumed. The tilt scales with the focal length used, so a
focal length 10% wrong gives a tilt 10% wrong. The focal length is also
solved from the card alone when the card is tilted more than
FOCAL_SOLVE_MIN_TILT_DEG; closer to square that solution is ill-conditioned
and is not used.

Two copies of the card can share a picture: one on each page of a book open
in the cradle, one seen nearly square-on and the other foreshortened. Every
detection of each marker is kept, the markers are grouped into cards by
geometry (group_cards), and the card that faces the camera most squarely is
read. A group of markers is one card when a single homography maps the
card's marker corners onto all of them to within CARD_FIT_LIMIT of a marker
side (card_fit). Markers that do not group into cards that way are refused
as INCONSISTENT and never read, whatever their number.

The picture is the test capture's JPEG as the sensor delivered it. It is
turned upright by the camera's rotation, as capture.page_layout turns it,
and the EXIF orientation tag is ignored, so picture edges are named as the
capture screen shows the picture.

OpenCV is imported only when a picture is read (`opencv()`), so the rest of
the backend imports and runs without it; `available()` says whether it can
be imported. The calls used are the same on OpenCV 4.7 and later, 4.x and
5.x (checked on 4.11 with numpy 1.26, and on 5.1).

The mathematics is that of the card's command-line reader, which was tested
on synthetic photographs only. No real photograph of a printed card has been
read yet, so the limits below are first limits, set to be tuned.

Version: 0.5.0
"""

import io
import math

import numpy as np

# ---------------------------------------------------------------- limits
# Bands, in degrees: good up to GOOD, acceptable up to ACCEPTABLE, adjust above.
ROTATION_GOOD = 0.5
ROTATION_ACCEPTABLE = 1.5
TILT_GOOD = 0.5
TILT_ACCEPTABLE = 1.5

# The picture may leave out at most this much of the page at the gutter (mm)
# before the interface asks for the camera to be moved toward the gutter.
GUTTER_OUTSIDE_TOLERANCE_MM = 1.0

# Below this marker size (px) the card is too small in the picture for a
# reliable reading; the result says so.
MIN_MARKER_SIDE_PX = 40

DEFAULT_DISTANCE_MM = 450.0      # assumed lens-to-card distance, last resort
DETECT_MAX_SIDE = 2400           # pictures are detected at this size first
OVERLAY_MAX_SIDE = 1600          # long side of the overlay picture
OVERLAY_JPEG_QUALITY = 85
# Markers are one card when the RMS corner residual of one homography fitted
# to them is at most this fraction of their marker side. On synthetic
# pictures an honest card fits to about 0.0015; a card filling the picture
# through a lens with k1 = 0.3 (K1_MAX_ABS) to about 0.05; markers taken from
# two cards on facing pages to 0.5 or more.
CARD_FIT_LIMIT = 0.1
SAME_MARKER = 0.5                # detections of one id whose centres are closer than this
                                 # fraction of a marker side are one marker
TILT_TIE_DEG = 2.0               # two cards whose tilts differ by less are a tie, broken by size
FOCAL_SOLVE_MIN_TILT_DEG = 4.0   # below this the self-calibration is ill-conditioned
K1_MAX_STD = 0.01                # a k1 less certain than this is not used
K1_MAX_ABS = 0.3                 # nor one larger than any lens here should need

BANDS = ("good", "acceptable", "adjust")

# ---------------------------------------------------------------- the card (v1)
# Millimetres; origin where the gutter edge meets end A; x along the gutter
# edge towards end B; y away from the gutter. Must match the card's PDFs.
CARD_VERSION = "v1"
CARD_W = 250.0
CARD_H = 180.0
MARKER = 36.0
MARKER_INSET = 9.0
MARKERS = {
    21: (MARKER_INSET, MARKER_INSET),
    22: (CARD_W - MARKER_INSET - MARKER, MARKER_INSET),
    23: (CARD_W - MARKER_INSET - MARKER, CARD_H - MARKER_INSET - MARKER),
    24: (MARKER_INSET, CARD_H - MARKER_INSET - MARKER),
}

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
    """Card coordinates of a marker's corners in ArUco order (TL, TR, BR, BL).

    The marker is printed upright with the card's text, so its top row is at
    the larger y.
    """
    x, y = MARKERS[mid]
    return np.array([[x, y + MARKER], [x + MARKER, y + MARKER],
                     [x + MARKER, y], [x, y]], dtype=np.float64)


# ---------------------------------------------------------------- detection
def make_detector():
    """Return a function gray -> (corners, ids) using the ArucoDetector API."""
    cv2 = opencv()
    aruco = cv2.aruco
    dictionary = aruco.getPredefinedDictionary(aruco.DICT_4X4_50)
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
    """How far markers {id: 4x2 corners} are from one flat card.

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


def group_cards(detections):
    """The detections [(id, corners)] grouped into cards [{id: corners}]; None when they do not group.

    Without an id found twice there is one card, and all its markers must
    fit it. An id found twice means two cards: every assignment of the
    detections to two cards that keeps each id once per card is tried, and
    each card of two or more markers must fit (card_fit within
    CARD_FIT_LIMIT); a card of one marker cannot be checked. Of the
    assignments that fit, the one with the fewest cards of a single marker
    is taken, then the one with the smallest residual. An id found more than
    twice, or no assignment that fits, gives None.
    """
    by_id = {}
    for mid, pts in detections:
        by_id.setdefault(mid, []).append(pts)
    if any(len(v) > 2 for v in by_id.values()):
        return None
    if all(len(v) == 1 for v in by_id.values()):
        card = {mid: v[0] for mid, v in by_id.items()}
        return [card] if len(card) < 2 or card_fit(card) <= CARD_FIT_LIMIT else None
    items = [(mid, pts) for mid in sorted(by_id) for pts in by_id[mid]]
    fits = {}

    def fit(group):
        if group not in fits:
            fits[group] = 0.0 if len(group) < 2 else card_fit({items[k][0]: items[k][1] for k in group})
        return fits[group]

    best = None
    for mask in range(2 ** (len(items) - 1)):  # the first detection is always on the first card
        groups = (tuple(k for k in range(len(items)) if k == 0 or not (mask >> (k - 1)) & 1),
                  tuple(k for k in range(1, len(items)) if (mask >> (k - 1)) & 1))
        if any(len({items[k][0] for k in g}) < len(g) for g in groups):
            continue
        residuals = [fit(g) for g in groups if g]
        if any(r > CARD_FIT_LIMIT for r in residuals):
            continue
        key = (sum(1 for g in groups if len(g) == 1), sum(residuals))
        if best is None or key < best[0]:
            best = (key, groups)
    if best is None:
        return None
    return [{items[k][0]: items[k][1] for k in g} for g in best[1] if g]


def detect_card(gray, detect):
    """Find the card's markers: every detection of ids 21 to 24, as [(id, 4x2 corners in full-size pixels)].

    Two copies of the card can share a picture, so an id can be found twice.
    The picture is searched at reduced size first, then at full size, unless
    the first pass found each of the four ids once and they fit one card. A
    detection whose centre lies within SAME_MARKER of a marker side of a
    detection already kept with the same id is that marker again, and is not
    kept twice.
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
                if i not in MARKERS:
                    continue
                pts = (c.reshape(4, 2).astype(np.float64) + 0.5) / s - 0.5
                if any(j == i and np.linalg.norm(q.mean(axis=0) - pts.mean(axis=0)) < SAME_MARKER * marker_side(q)
                       for j, q in found):
                    continue
                found.append((i, pts))
        if sorted(i for i, _ in found) == sorted(MARKERS) and card_fit(dict(found)) <= CARD_FIT_LIMIT:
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
def band(deg, good, acceptable):
    a = abs(deg)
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


def solve_focal(H, w, h):
    """Focal length from the homography alone (square pixels, centred principal point).

    Returns f in pixels, or None when the two constraints do not give a
    positive value. Ill-conditioned near fronto-parallel; the caller decides.
    """
    T = np.array([[1, 0, -(w - 1) / 2.0], [0, 1, -(h - 1) / 2.0], [0, 0, 1]])
    G = T @ H
    G = G / np.linalg.norm(G[:, 0])
    a1 = G[0, 0] * G[0, 1] + G[1, 0] * G[1, 1]
    b1 = G[2, 0] * G[2, 1]
    a2 = G[0, 0] ** 2 + G[1, 0] ** 2 - G[0, 1] ** 2 - G[1, 1] ** 2
    b2 = G[2, 0] ** 2 - G[2, 1] ** 2
    # a/f^2 + b = 0 for both, least squares in u = 1/f^2
    A = np.array([a1, a2])
    B = -np.array([b1, b2])
    den = float(A @ A)
    if den <= 0:
        return None
    u = float(A @ B) / den
    if u <= 0:
        return None
    return 1.0 / math.sqrt(u)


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
        "end_a_signed_mm": -ya,
        "end_b_signed_mm": -yb,
        # The picture leaves out more of the page at the gutter than it may.
        "outside_beyond_tolerance": ym >= 0 and abs(ym) > GUTTER_OUTSIDE_TOLERANCE_MM,
    }


def fit_pose_k1(obj3, img, K, rvec, tvec):
    """Refine pose and one radial distortion term k1 together (Levenberg-Marquardt).

    A homography keeps straight lines straight and radial distortion bends
    them, so the markers' corners along the card's long edges separate k1
    from tilt. Returns rvec, tvec, k1, its standard error, RMS error.
    """
    cv2 = opencv()
    p = np.concatenate([np.ravel(rvec), np.ravel(tvec), [0.0]]).astype(np.float64)
    steps = np.array([1e-6, 1e-6, 1e-6, 1e-4, 1e-4, 1e-4, 1e-6])

    def resid(q):
        D = np.array([q[6], 0.0, 0.0, 0.0, 0.0])
        proj, _ = cv2.projectPoints(obj3, q[:3], q[3:6], K, D)
        return (proj.reshape(-1, 2) - img).ravel()

    lam = 1e-3
    r = resid(p)
    cost = float(r @ r)
    for _ in range(50):
        J = np.empty((len(r), 7))
        for j in range(7):
            dq = np.zeros(7)
            dq[j] = steps[j]
            J[:, j] = (resid(p + dq) - r) / steps[j]
        A = J.T @ J
        g = J.T @ r
        improved = False
        for _ in range(10):
            delta = np.linalg.solve(A + lam * np.diag(np.diag(A)), -g)
            q = p + delta
            rq = resid(q)
            cq = float(rq @ rq)
            if cq < cost:
                p, r, cost, lam, improved = q, rq, cq, lam * 0.3, True
                break
            lam *= 10.0
        if not improved or np.max(np.abs(delta) / steps) < 1e-2:
            break
    J = np.empty((len(r), 7))
    for j in range(7):
        dq = np.zeros(7)
        dq[j] = steps[j]
        J[:, j] = (resid(p + dq) - r) / steps[j]
    dof = max(1, len(r) - 7)
    sigma2 = cost / dof
    try:
        cov = np.linalg.inv(J.T @ J) * sigma2
        k1_std = float(math.sqrt(max(0.0, cov[6, 6])))
    except np.linalg.LinAlgError:
        k1_std = float("inf")
    rms = math.sqrt(cost / (len(r) / 2))
    return p[:3].reshape(3, 1), p[3:6].reshape(3, 1), float(p[6]), k1_std, rms


def solve_pose(obj3, img, K):
    """Planar pose without distortion: both IPPE solutions, keep the better
    one, refine with LM. Returns rvec, tvec, RMS reprojection error."""
    cv2 = opencv()
    n, rvecs, tvecs, errs = cv2.solvePnPGeneric(obj3, img, K, None, flags=cv2.SOLVEPNP_IPPE)
    best = int(np.argmin(np.asarray(errs).ravel()))
    rvec, tvec = rvecs[best], tvecs[best]
    rvec, tvec = cv2.solvePnPRefineLM(obj3, img, K, None, rvec, tvec)
    proj, _ = cv2.projectPoints(obj3, rvec, tvec, K, None)
    err = float(np.sqrt(np.mean(np.sum((proj.reshape(-1, 2) - img) ** 2, axis=1))))
    return rvec, tvec, err


def _distortion(obj3, img, K, rvec, tvec, err0, marker_count, fit_distortion):
    """analyse's radial distortion: (rvec, tvec, k1, k1_std, err, distortion).

    The pose and error are those given, and k1 0, unless the fit is asked
    for, at least three markers were found and k1 is well determined
    (distortion "fitted"); otherwise distortion says why not.
    """
    k1, k1_std, err = 0.0, None, err0
    distortion = "not_fitted"
    if fit_distortion:
        if marker_count < 3:
            distortion = "too_few_markers"
        else:
            rv, tv, k1f, k1_std, errf = fit_pose_k1(obj3, img, K, rvec, tvec)
            if k1_std <= K1_MAX_STD and abs(k1f) <= K1_MAX_ABS:
                rvec, tvec, k1, err = rv, tv, k1f, errf
                distortion = "fitted"
            else:
                distortion = "undetermined"
    return rvec, tvec, k1, k1_std, err, distortion


def _missing_markers(found, to_pixels, w, h):
    """Each marker not found, in id order, and whether it falls outside the w x h picture."""
    missing = []
    for mid in sorted(MARKERS):
        if mid in found:
            continue
        q = to_pixels(marker_corners_mm(mid))
        out = bool(np.any(q[:, 0] < 0) or np.any(q[:, 1] < 0) or np.any(q[:, 0] > w - 1) or np.any(q[:, 1] > h - 1))
        missing.append({"id": mid, "outside_picture": out})
    return missing


def analyse(gray, found, exif, *, focal_px=None, distance_mm=DEFAULT_DISTANCE_MM, fit_distortion=True):
    """The reading of one card whose markers {id: corners} were found (at least two)."""
    cv2 = opencv()
    h, w = gray.shape[:2]
    ids = sorted(found)
    obj = np.vstack([marker_corners_mm(i) for i in ids])
    img = np.vstack([found[i] for i in ids])

    H, _ = cv2.findHomography(obj, img, 0)

    # Focal length.
    f_solved = solve_focal(H, w, h)
    focal, src = None, None
    if focal_px:
        focal, src = float(focal_px), "given"
    if focal is None:
        focal, src = focal_from_exif(exif, w, h)
    assumed = False
    J = jacobian(H, CARD_W / 2.0, CARD_H / 2.0)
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
    total_tilt = math.degrees(math.acos(max(-1.0, min(1.0, -R[2, 2]))))
    solved_ok = f_solved is not None and total_tilt >= FOCAL_SOLVE_MIN_TILT_DEG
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

    a = R[2, :]  # camera's viewing direction in card coordinates
    total_tilt = math.degrees(math.acos(max(-1.0, min(1.0, -a[2]))))
    tilt_gutter = math.degrees(math.atan2(a[1], -a[2]))  # + : lens points toward the outer edge
    tilt_along = math.degrees(math.atan2(a[0], -a[2]))   # + : lens points toward end B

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

    # DPI at the card centre, through the full camera model.
    c0, cx_, cy_ = to_pixels([(CARD_W / 2, CARD_H / 2), (CARD_W / 2 + 1, CARD_H / 2),
                              (CARD_W / 2, CARD_H / 2 + 1)])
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

    # Missing markers: outside the picture or unreadable inside it.
    missing = _missing_markers(found, to_pixels, w, h)
    side_px = float(np.mean([np.linalg.norm(found[i][k] - found[i][(k + 1) % 4])
                             for i in ids for k in range(4)]))

    rotation_band = band(rot, ROTATION_GOOD, ROTATION_ACCEPTABLE)
    tilt_band = band(total_tilt, TILT_GOOD, TILT_ACCEPTABLE)
    return {
        "read": True,
        "card_version": CARD_VERSION,
        "width_px": w, "height_px": h,
        "markers_found": ids,
        "markers_missing": missing,
        "marker_side_px": side_px,
        "card_too_small": side_px < MIN_MARKER_SIDE_PX,
        "reprojection_error_px": float(err),
        "reprojection_error_px_without_distortion": float(err0),
        # An infinite standard error (a singular fit) is not JSON: None.
        "distortion_k1": float(k1),
        "distortion_k1_std": k1_std if k1_std is not None and math.isfinite(k1_std) else None,
        "distortion": distortion,
        "focal_px": float(focal), "focal_source": src, "focal_assumed": assumed,
        "assumed_distance_mm": float(distance_mm) if assumed else None,
        "focal_px_solved": f_solved if solved_ok else None,
        "rotation_deg": float(rot),
        "rotation_band": rotation_band,
        "tilt_deg": float(total_tilt),
        "tilt_about_gutter_deg": float(tilt_gutter),
        "tilt_along_gutter_deg": float(tilt_along),
        "tilt_band": tilt_band,
        "band": worse_band(rotation_band, tilt_band),
        "gutter": gut,
        "dpi_along_gutter": dpi_x, "dpi_across_gutter": dpi_y,
        "card_fill_fraction": fill,
        "card_outline_px": outline.tolist(),
        "camera_distance_mm": float(np.linalg.norm(t)),
    }


# ---------------------------------------------------------------- reading a picture
def read_gray(gray, exif=None, **options):
    """The reading of an upright grey picture; see read_jpeg for the result.

    The markers are grouped into cards (group_cards) and each card of at
    least two markers is analysed; the one with the smallest total tilt is
    returned, or, among cards whose tilts are within TILT_TIE_DEG of it, the
    one with the largest markers in the picture.
    """
    detections = detect_card(gray, make_detector())
    h, w = gray.shape[:2]
    cards = group_cards(detections)
    readable = [card for card in cards or [] if len(card) >= 2]
    if not readable:
        why = INCONSISTENT if cards is None else (NO_MARKERS if not detections else ONE_MARKER)
        return {"read": False, "why": why, "width_px": w, "height_px": h,
                "markers_found": sorted({mid for mid, _ in detections}), "card_version": CARD_VERSION}
    results = [analyse(gray, card, exif or {}, **options) for card in readable]
    squarest = min(r["tilt_deg"] for r in results)
    chosen = max((r for r in results if r["tilt_deg"] - squarest < TILT_TIE_DEG),
                 key=lambda r: r["marker_side_px"])
    chosen["cards_in_picture"] = len(cards)
    return chosen


def read_jpeg(jpeg_bytes, *, rotation_deg=0, **options):
    """Read the card in a JPEG; returns (result, upright grey picture or None).

    The result is a dict of codes and numbers, JSON-safe. "read" says
    whether the card was found; when it was not, "why" is NO_MARKERS,
    ONE_MARKER (at least two markers are needed), INCONSISTENT (the markers
    found do not fit one flat card, nor two) or UNREADABLE (the JPEG could
    not be decoded). A reading says in "cards_in_picture" how many copies of
    the card the picture holds (1 or 2); its markers_found and
    markers_missing are those of the card read. options are analyse's:
    focal_px, distance_mm, fit_distortion.

    Raises AlignmentUnavailable when OpenCV cannot be imported.
    """
    gray = decode_upright(jpeg_bytes, rotation_deg)
    if gray is None:
        return {"read": False, "why": UNREADABLE, "card_version": CARD_VERSION}, None
    return read_gray(gray, read_exif(jpeg_bytes), **options), gray


def overlay_jpeg(gray, result):
    """A reduced JPEG of the picture with the reading drawn on it.

    The card's outline in green, its gutter edge in red and thicker, and the
    picture's centre lines. No text is drawn: the interface writes the
    reading beside the picture, in the operator's language.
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
        gutter = np.vstack([o[:26]])  # first side of the outline is the gutter edge
        cv2.polylines(img, [np.round(gutter * 16).astype(np.int32)], False, (0, 0, 255), lw * 2,
                      cv2.LINE_AA, shift=4)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, OVERLAY_JPEG_QUALITY])
    if not ok:
        raise RuntimeError("the overlay could not be encoded as JPEG")
    return buf.tobytes()


def summary(result):
    """The readings Captua records for a camera: the result without the outline and the picture's size."""
    keep = ("card_version", "rotation_deg", "rotation_band", "tilt_deg", "tilt_about_gutter_deg",
            "tilt_along_gutter_deg", "tilt_band", "band", "gutter", "dpi_along_gutter",
            "dpi_across_gutter", "card_fill_fraction", "markers_found", "reprojection_error_px",
            "focal_source", "focal_assumed", "distortion")
    return {key: result.get(key) for key in keep}
