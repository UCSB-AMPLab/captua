"""Synthetic photographs of the alignment cards with known poses, for tests/unit/test_alignment_card.py.

Each card (capture.alignment_card: the 265 x 195 mm pattern, its 1.5 mm
frame line and eleven DICT_4X4_100 markers of 22 and 36 mm) is drawn here
from the physical description of the card, as it lies printed side up with
its front end toward the viewer, and not from the reader's corner tables:

- the left camera's card has its gutter side on the viewer's left, so card
  x runs up the sheet and card y to the right;
- the right camera's card is its mirror image: gutter side on the right,
  card y running to the left;
- every marker is printed unmirrored, with its top row toward larger y:
  turned a quarter turn clockwise on the left camera's card and a quarter
  turn counterclockwise on the right camera's card.

The sheet is drawn at TEXTURE_PX_PER_MM and warped with the homography K
[r1 r2 t] of a known pose onto a cluttered grey background with two ArUco
markers that are on neither card (ids 3 and 7). Blur, noise, uneven light
and JPEG compression are added; a picture can be turned by a multiple of
90 degrees, as a sideways-mounted camera stores it. The card's text and
ruler are left out: the reader does not use them.

Poses. A pose (R, t) maps card coordinates (mm) to camera coordinates (x
right, y down, z forward) and R is a proper rotation for both cards. Poses
are built in a right-handed page frame (x along the gutter toward the back,
y_page, n out of the page toward the camera): on the right camera's card y
is y_page, on the left camera's card y is -y_page, so card coordinates are
page coordinates turned 180 degrees about x there. build_pose places a card
by the picture edge its gutter side lies along; scanner_pose places the
camera over the pane, as the camera of a scanner sees its page, with a
known yaw and position along the gutter, measured from the pane's centre,
which lies FRONT_STOP_TO_CENTRE_MM from the card's front end.

Two cards can share a picture, one on each page of an open book
(render_cards, facing_card_pose), and a card's markers can be projected
without rendering, through a lens with radial distortion (project_markers).

Version: 0.5.0
"""

import io
import math

import cv2
import numpy as np

from capture import alignment_card as ac

TEXTURE_PX_PER_MM = 8.0
FRAME_LINE_MM = 1.5
DECOY_IDS = (3, 7)

_textures = {}


def texture(card):
    """The card as it lies printed side up, front end toward the viewer, as a grey texture; and the
    matrix texture px -> card mm."""
    if card not in _textures:
        k = TEXTURE_PX_PER_MM
        cols, rows = int(round(ac.CARD_H * k)), int(round(ac.CARD_W * k))  # y across, x up the sheet
        img = np.full((rows, cols), 255, np.uint8)
        f = int(round(FRAME_LINE_MM * k))
        img[:f, :] = img[-f:, :] = 0
        img[:, :f] = img[:, -f:] = 0
        d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_100)
        left = card == ac.LEFT_CAMERA
        for mid, (x, y, s) in ac.MARKERS[card].items():
            side = int(round(s * k))
            upright = cv2.resize(cv2.aruco.generateImageMarker(d, mid, 6, borderBits=1), (side, side),
                                 interpolation=cv2.INTER_NEAREST)
            # Top row toward larger y: to the right on the left camera's card, to the left on the other.
            marker = np.rot90(upright, -1 if left else 1)
            row = int(round((ac.CARD_W - x - s) * k))              # x runs up the sheet
            col = int(round((y if left else ac.CARD_H - y - s) * k))
            img[row:row + side, col:col + side] = marker
        # Pixel centre (col, row) -> card (x, y): x = CARD_W - (row + 0.5) / k; y = (col + 0.5) / k on
        # the left camera's card and CARD_H - (col + 0.5) / k on the right camera's card.
        if left:
            A = np.array([[0, -1.0 / k, ac.CARD_W - 0.5 / k], [1.0 / k, 0, 0.5 / k], [0, 0, 1.0]])
        else:
            A = np.array([[0, -1.0 / k, ac.CARD_W - 0.5 / k], [-1.0 / k, 0, ac.CARD_H - 0.5 / k], [0, 0, 1.0]])
        _textures[card] = (img, A)
    return _textures[card]


def rot(axis, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    if axis == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def page_to_card(card):
    """Card coordinates from page coordinates (x, y_page, n): the identity on the right camera's card,
    a half turn about x on the left camera's card."""
    return np.diag([1.0, -1.0, -1.0]) if card == ac.LEFT_CAMERA else np.eye(3)


# The roll that puts the right camera's card's gutter side on each picture edge; the left camera's
# card, whose y runs the other way on the page, needs half a turn more.
BASE_ROLL = {"bottom": 0.0, "left": 90.0, "top": 180.0, "right": 270.0}


def pose_h(w, h, f, R, t):
    K = np.array([[f, 0, (w - 1) / 2.0], [0, f, (h - 1) / 2.0], [0, 0, 1]])
    H = K @ np.column_stack([R[:, 0], R[:, 1], t])
    return H / H[2, 2]


def build_pose(w, h, f, distance, roll=0.0, tilt_gutter=0.0, tilt_along=0.0,
               gutter_side="left", gutter_offset_mm=3.0, card=ac.RIGHT_CAMERA):
    """Pose with the card's gutter edge gutter_offset_mm inside (positive) or
    outside (negative) the named picture edge, centred along that edge."""
    base = BASE_ROLL[gutter_side] + (180.0 if card == ac.LEFT_CAMERA else 0.0)
    R_page = rot("z", base + roll) @ rot("x", tilt_gutter) @ rot("y", tilt_along) @ np.diag([1.0, -1.0, -1.0])
    R = R_page @ page_to_card(card).T
    centre = np.array([ac.CARD_W / 2.0, ac.CARD_H / 2.0, 0.0])
    t = np.array([0.0, 0.0, distance]) - R @ centre
    for _ in range(4):
        H = pose_h(w, h, f, R, t)
        gm = ac.apply_h(H, [(ac.CARD_W / 2.0, 0.0)])[0]
        cc = ac.apply_h(H, [(ac.CARD_W / 2.0, ac.CARD_H / 2.0)])[0]
        off = gutter_offset_mm * f / distance
        if gutter_side == "left":
            du, dv = (-0.5 + off) - gm[0], (h - 1) / 2.0 - cc[1]
        elif gutter_side == "right":
            du, dv = (w - 0.5 - off) - gm[0], (h - 1) / 2.0 - cc[1]
        elif gutter_side == "top":
            du, dv = (w - 1) / 2.0 - cc[0], (-0.5 + off) - gm[1]
        else:
            du, dv = (w - 1) / 2.0 - cc[0], (h - 0.5 - off) - gm[1]
        t = t + np.array([du, dv, 0.0]) * (t[2] / f)
    return R, t


def scanner_pose(card, yaw_deg=0.0, position_mm=0.0, distance=389.6, y_centre=52.6, roll=0.0,
                 tilt_gutter=0.0, turn=0, front_stop_to_centre_mm=ac.FRONT_STOP_TO_CENTRE_MM):
    """A camera over the pane, as a scanner's camera sees its page.

    The lens's optical centre is at x = front_stop_to_centre_mm +
    position_mm along the gutter, y_centre mm from the gutter and `distance`
    mm above the page; the lens axis leans yaw_deg toward the back (larger
    x) and tilt_gutter degrees toward the outer edge (positive) from square
    to the page; the picture is turned roll degrees about the lens axis,
    plus `turn` (0, 90, 180, 270) degrees. With no turn the picture's x runs
    toward the back. Returns (R, t).
    """
    th = math.radians(yaw_deg)
    # Page to camera, square on: the picture's x along +x, its y along -y_page, the lens looking down.
    R_yaw = np.array([[math.cos(th), 0, math.sin(th)], [0, -1.0, 0], [math.sin(th), 0, -math.cos(th)]])
    # Card y is +y_page on the right camera's card and -y_page on the left camera's card. A turn
    # of a about the camera's x leans the lens axis toward -y_page by sin(a).
    sign = -1.0 if card == ac.LEFT_CAMERA else 1.0
    R_page = rot("z", turn + roll) @ rot("x", -sign * tilt_gutter) @ R_yaw
    M = page_to_card(card)
    R = R_page @ M.T
    C_card = M @ np.array([front_stop_to_centre_mm + position_mm, sign * y_centre, distance])
    return R, -R @ C_card


def background(w, h, rng):
    small = rng.normal(0, 1, (h // 64 + 2, w // 64 + 2)).astype(np.float32)
    low = cv2.resize(cv2.GaussianBlur(small, (0, 0), 2), (w, h), interpolation=cv2.INTER_CUBIC)
    bg = (140 + 18 * low / (np.abs(low).max() + 1e-6)).astype(np.float32)
    for _ in range(40):
        x, y = rng.integers(0, w), rng.integers(0, h)
        rw, rh = rng.integers(20, max(21, w // 6)), rng.integers(20, max(21, h // 6))
        cv2.rectangle(bg, (int(x), int(y)), (int(x + rw), int(y + rh)), float(rng.integers(60, 220)), -1)
    for _ in range(80):
        p = tuple(int(v) for v in (rng.integers(0, w), rng.integers(0, h)))
        q = tuple(int(v) for v in (rng.integers(0, w), rng.integers(0, h)))
        cv2.line(bg, p, q, float(rng.integers(30, 230)), int(rng.integers(1, 6)))
    # two ArUco squares that are on neither card
    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_100)
    size = max(30, min(100, w // 20))
    for mid in DECOY_IDS:
        m = cv2.aruco.generateImageMarker(d, mid, size)
        x, y = int(rng.integers(0, w - size - 50)), int(rng.integers(0, h - size - 50))
        bg[y:y + size, x:x + size] = m
    return bg


def render(w, h, f, R, t, seed=0, blur=0.9, noise=2.5, cover_markers=(), light=0.25, card=ac.RIGHT_CAMERA):
    """(8-bit picture, true homography card mm -> picture px)."""
    pic, (H,) = render_cards(w, h, f, [dict(R=R, t=t, covers=cover_markers, card=card)], seed=seed,
                             blur=blur, noise=noise, light=light)
    return pic, H


def render_cards(w, h, f, cards, seed=0, blur=0.9, noise=2.5, light=0.25):
    """One picture of one or more cards: (8-bit picture, [true homography of each card]).

    Each card is {"R", "t", "card", "covers"}: its pose, which card it is,
    and the ids of its markers hidden under a grey patch. Cards are drawn in
    order, a later card over an earlier one.
    """
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    illum = 1.0 - light * (xx / w) * 0.6 - light * (yy / h) * 0.4
    pic = background(w, h, rng)
    homographies = []
    for c in cards:
        tex, A = texture(c.get("card", ac.RIGHT_CAMERA))
        H = pose_h(w, h, f, c["R"], c["t"])
        homographies.append(H)
        c0, c1 = ac.apply_h(H, [(200.0, 50.0), (201.0, 50.0)])
        px_per_mm = float(np.linalg.norm(c1 - c0))
        sigma = max(0.0, 0.5 * TEXTURE_PX_PER_MM / px_per_mm)
        src = cv2.GaussianBlur(tex.astype(np.float32), (0, 0), sigma) if sigma > 0.3 else tex.astype(np.float32)
        M = H @ A
        warped = cv2.warpPerspective(src, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
        mask = cv2.warpPerspective(np.ones(tex.shape, np.float32), M, (w, h), flags=cv2.INTER_LINEAR,
                                   borderValue=0)
        # Laser black is not 0 and paper is not 255.
        warped = 22 + warped * (232 - 22) / 255.0
        pic = pic * (1 - mask) + warped * illum * mask
    for c, H in zip(cards, homographies):
        markers = ac.MARKERS[c.get("card", ac.RIGHT_CAMERA)]
        for mid in c.get("covers", ()):
            x0, y0, s = markers[mid]
            q = ac.apply_h(H, [(x0 - 2, y0 - 2), (x0 + s + 2, y0 - 2), (x0 + s + 2, y0 + s + 2),
                               (x0 - 2, y0 + s + 2)])
            cv2.fillConvexPoly(pic, np.round(q).astype(np.int32), 170.0)
    if blur > 0:
        pic = cv2.GaussianBlur(pic, (0, 0), blur)
    pic = pic + rng.normal(0, noise, pic.shape).astype(np.float32)
    return np.clip(pic, 0, 255).astype(np.uint8), homographies


def facing_card_pose(R, t, card, fold_deg, gap_mm=6.0):
    """The pose of the other card on the facing page of an open book.

    The first card, `card`, has pose (R, t). The other camera's card lies
    on the facing page with its front end at the same end and its gutter side
    gap_mm across the gutter from the first card's, on a page that rises
    fold_deg toward the camera from the first card's plane: the two pages of
    a book in a V-shaped cradle. Its x runs as the first card's; its y runs
    away from the gutter on its own page.
    """
    a = math.radians(fold_deg)
    up = -1.0 if card == ac.LEFT_CAMERA else 1.0   # the first card's normal toward the camera, in its z
    c1 = np.array([1.0, 0.0, 0.0])
    c2 = np.array([0.0, -math.cos(a), up * math.sin(a)])
    M = np.column_stack([c1, c2, np.cross(c1, c2)])
    origin = np.array([0.0, -gap_mm, 0.0])
    return R @ M, R @ origin + t


def project_markers(w, h, f, R, t, ids, k1=0.0):
    """{id: 4x2 corners in picture px} of these markers seen with pose (R, t), through a lens with
    radial distortion k1; no picture is rendered."""
    K = np.array([[f, 0, (w - 1) / 2.0], [0, f, (h - 1) / 2.0], [0, 0, 1]])
    rvec, _ = cv2.Rodrigues(np.asarray(R, np.float64))
    out = {}
    for mid in ids:
        c = ac.marker_corners_mm(mid)
        obj = np.hstack([c, np.zeros((4, 1))])
        proj, _ = cv2.projectPoints(obj, rvec, np.asarray(t, np.float64), K, np.array([k1, 0, 0, 0, 0.0]))
        out[mid] = proj.reshape(4, 2)
    return out


def jpeg(pic, model=None, focal_mm=None, quality=92):
    """The picture as JPEG bytes, with the EXIF model and focal length when given."""
    from PIL import Image
    from PIL.TiffImagePlugin import IFDRational

    kw = {"quality": quality}
    if model is not None:
        ex = Image.Exif()
        ex[0x010F] = "Canon"
        ex[0x0110] = model
        sub = ex.get_ifd(0x8769)
        sub[0x920A] = IFDRational(int(round(focal_mm * 1000)), 1000)
        kw["exif"] = ex.tobytes()
    out = io.BytesIO()
    Image.fromarray(pic).save(out, format="JPEG", **kw)
    return out.getvalue()


def truth(H, w, h, R, t, card, front_stop_to_centre_mm=ac.FRONT_STOP_TO_CENTRE_MM):
    """True readings from the known homography and pose.

    The lens axis is R's third row in card coordinates; the page's normal
    toward the camera is +z on the right camera's card and -z on the left
    camera's card. The aim is where the lens axis meets the card's plane,
    along the gutter, less the pane's centre.
    """
    Hinv = np.linalg.inv(H)
    a = R[2, :]
    up = -a[2] if card == ac.RIGHT_CAMERA else a[2]
    g = ac.apply_h(H, [(0.0, 0.0), (ac.CARD_W, 0.0)])
    ang = math.degrees(math.atan2(g[1, 1] - g[0, 1], g[1, 0] - g[0, 0]))
    centre = ac.apply_h(Hinv, [((w - 1) / 2.0, (h - 1) / 2.0)])[0]
    J = ac.jacobian(H, centre[0], centre[1])
    C = -R.T @ np.asarray(t, np.float64)
    return dict(
        rot=ang - 90 * round(ang / 90),
        tilt=math.degrees(math.acos(up)),
        tilt_g=math.degrees(math.atan2(a[1], up)),
        yaw=math.degrees(math.atan2(a[0], up)),
        position=float(C[0] - front_stop_to_centre_mm),
        aim=float(C[0] - C[2] / a[2] * a[0] - front_stop_to_centre_mm),
        gutter=ac.gutter_position(lambda pix: ac.apply_h(Hinv, pix), w, h),
        dpi_x=float(np.linalg.norm(J[:, 0])) * 25.4,
        dpi_y=float(np.linalg.norm(J[:, 1])) * 25.4,
    )
