"""Synthetic photographs of the alignment card with known poses, for tests/unit/test_alignment_card.py.

The card is drawn here from its geometry (capture.alignment_card: the 250 x
180 mm pattern, its 1.5 mm frame line and the four DICT_4X4_50 markers) at
TEXTURE_PX_PER_MM, and warped with the homography K [r1 r2 t] of a known
pose onto a cluttered grey background with two ArUco markers that are not
the card's. Blur, noise, uneven light and JPEG compression are added; a
picture can be turned by a multiple of 90 degrees, as a sideways-mounted
camera stores it. The card's text and ruler are left out: the reader does
not use them.

Pose convention: R = Rz(roll) . Rx(tilt_gutter) . Ry(tilt_along) . diag(1,-1,-1)
maps card coordinates (mm) to camera coordinates (x right, y down, z
forward). diag(1,-1,-1) puts the card face-on with its gutter edge at the
bottom of the picture; a base roll of 90, 180 or 270 degrees moves the
gutter edge to the picture's left, top or right edge.

Two cards can share a picture, as on the two pages of an open book
(render_cards, facing_card_pose), and a card's markers can be projected
without rendering, through a lens with radial distortion (project_markers).

The pictures are 3000 x 2000 px, half a 6000 x 4000 DSLR picture, so a case
renders and reads in well under a second.

Version: 0.5.0
"""

import io
import math

import cv2
import numpy as np

from capture import alignment_card as ac

TEXTURE_PX_PER_MM = 8.0
FRAME_LINE_MM = 1.5

_texture = None


def texture():
    """The card as a grey texture, and the matrix texture px -> card mm."""
    global _texture
    if _texture is None:
        k = TEXTURE_PX_PER_MM
        w, h = int(round(ac.CARD_W * k)), int(round(ac.CARD_H * k))
        img = np.full((h, w), 255, np.uint8)
        f = int(round(FRAME_LINE_MM * k))
        img[:f, :] = img[-f:, :] = 0
        img[:, :f] = img[:, -f:] = 0
        d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
        side = int(round(ac.MARKER * k))
        for mid, (x, y) in ac.MARKERS.items():
            cells = cv2.aruco.generateImageMarker(d, mid, 6, borderBits=1)
            marker = cv2.resize(cells, (side, side), interpolation=cv2.INTER_NEAREST)
            col = int(round(x * k))
            row = int(round((ac.CARD_H - y - ac.MARKER) * k))  # the marker's top row is at the larger y
            img[row:row + side, col:col + side] = marker
        A = np.array([[1.0 / k, 0, 0.5 / k],
                      [0, -1.0 / k, ac.CARD_H - 0.5 / k],
                      [0, 0, 1.0]])
        _texture = (img, A)
    return _texture


def rot(axis, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    if axis == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


BASE_ROLL = {"bottom": 0.0, "left": 90.0, "top": 180.0, "right": 270.0}


def pose_h(w, h, f, R, t):
    K = np.array([[f, 0, (w - 1) / 2.0], [0, f, (h - 1) / 2.0], [0, 0, 1]])
    H = K @ np.column_stack([R[:, 0], R[:, 1], t])
    return H / H[2, 2]


def build_pose(w, h, f, distance, roll=0.0, tilt_gutter=0.0, tilt_along=0.0,
               gutter_side="left", gutter_offset_mm=3.0):
    """Pose with the card's gutter edge gutter_offset_mm inside (positive) or
    outside (negative) the named picture edge, centred along that edge."""
    R = rot("z", BASE_ROLL[gutter_side] + roll) @ rot("x", tilt_gutter) @ rot("y", tilt_along) \
        @ np.diag([1.0, -1.0, -1.0])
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


def background(w, h, rng):
    small = rng.normal(0, 1, (h // 64 + 2, w // 64 + 2)).astype(np.float32)
    low = cv2.resize(cv2.GaussianBlur(small, (0, 0), 2), (w, h), interpolation=cv2.INTER_CUBIC)
    bg = (140 + 18 * low / (np.abs(low).max() + 1e-6)).astype(np.float32)
    for _ in range(40):
        x, y = rng.integers(0, w), rng.integers(0, h)
        rw, rh = rng.integers(20, w // 6), rng.integers(20, h // 6)
        cv2.rectangle(bg, (int(x), int(y)), (int(x + rw), int(y + rh)), float(rng.integers(60, 220)), -1)
    for _ in range(80):
        p = tuple(int(v) for v in (rng.integers(0, w), rng.integers(0, h)))
        q = tuple(int(v) for v in (rng.integers(0, w), rng.integers(0, h)))
        cv2.line(bg, p, q, float(rng.integers(30, 230)), int(rng.integers(1, 6)))
    # two ArUco squares that are not the card's markers
    d = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    for mid in (3, 7):
        m = cv2.aruco.generateImageMarker(d, mid, 100)
        x, y = int(rng.integers(0, w - 150)), int(rng.integers(0, h - 150))
        bg[y:y + 100, x:x + 100] = m
    return bg


def render(w, h, f, R, t, seed=0, blur=0.9, noise=2.5, cover_marker=None, light=0.25):
    """(8-bit picture, true homography card mm -> picture px)."""
    covers = () if cover_marker is None else (cover_marker,)
    pic, (H,) = render_cards(w, h, f, [dict(R=R, t=t, covers=covers)], seed=seed, blur=blur,
                             noise=noise, light=light)
    return pic, H


def render_cards(w, h, f, cards, seed=0, blur=0.9, noise=2.5, light=0.25):
    """One picture of one or more cards: (8-bit picture, [true homography of each card]).

    Each card is {"R", "t", "covers"}: its pose, and the lower-left corners
    (card mm) of the 36 mm markers hidden under a grey patch. Cards are drawn
    in order, a later card over an earlier one.
    """
    rng = np.random.default_rng(seed)
    tex, A = texture()
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    illum = 1.0 - light * (xx / w) * 0.6 - light * (yy / h) * 0.4
    pic = background(w, h, rng)
    homographies = []
    for c in cards:
        H = pose_h(w, h, f, c["R"], c["t"])
        homographies.append(H)
        c0, c1 = ac.apply_h(H, [(125.0, 90.0), (126.0, 90.0)])
        px_per_mm = float(np.linalg.norm(c1 - c0))
        sigma = max(0.0, 0.5 * TEXTURE_PX_PER_MM / px_per_mm)
        src = cv2.GaussianBlur(tex.astype(np.float32), (0, 0), sigma) if sigma > 0.3 else tex.astype(np.float32)
        M = H @ A
        card = cv2.warpPerspective(src, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
        mask = cv2.warpPerspective(np.ones(tex.shape, np.float32), M, (w, h), flags=cv2.INTER_LINEAR,
                                   borderValue=0)
        # Laser black is not 0 and paper is not 255.
        card = 22 + card * (232 - 22) / 255.0
        pic = pic * (1 - mask) + card * illum * mask
    for c, H in zip(cards, homographies):
        for x0, y0 in c.get("covers", ()):
            q = ac.apply_h(H, [(x0 - 2, y0 - 2), (x0 + 38, y0 - 2), (x0 + 38, y0 + 38), (x0 - 2, y0 + 38)])
            cv2.fillConvexPoly(pic, np.round(q).astype(np.int32), 170.0)
    if blur > 0:
        pic = cv2.GaussianBlur(pic, (0, 0), blur)
    pic = pic + rng.normal(0, noise, pic.shape).astype(np.float32)
    return np.clip(pic, 0, 255).astype(np.uint8), homographies


def facing_card_pose(R, t, fold_deg, gap_mm=6.0):
    """The pose of a second card on the facing page of an open book.

    The first card has pose (R, t). The second lies with its gutter edge
    along the first card's gutter edge, gap_mm across the gutter from it,
    turned end for end so that it reads upright on its own page, on a page
    that rises fold_deg toward the camera from the first card's plane: the
    two pages of a book in a V-shaped cradle.
    """
    a = math.radians(fold_deg)
    c1 = np.array([-1.0, 0.0, 0.0])                    # the card's x: along the gutter, reversed
    c2 = np.array([0.0, -math.cos(a), math.sin(a)])    # its y: away from the gutter, up the page
    M = np.column_stack([c1, c2, np.cross(c1, c2)])
    origin = np.array([ac.CARD_W, -gap_mm, 0.0])
    return R @ M, R @ origin + t


def project_markers(w, h, f, R, t, ids=None, k1=0.0):
    """{id: 4x2 corners in picture px} of the card's markers seen with pose (R, t), through a lens with
    radial distortion k1; no picture is rendered."""
    K = np.array([[f, 0, (w - 1) / 2.0], [0, f, (h - 1) / 2.0], [0, 0, 1]])
    rvec, _ = cv2.Rodrigues(np.asarray(R, np.float64))
    out = {}
    for mid in (ids if ids is not None else sorted(ac.MARKERS)):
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


def truth(H, w, h, R):
    """True readings from the known homography and rotation."""
    Hinv = np.linalg.inv(H)
    a = R[2, :]
    g = ac.apply_h(H, [(0.0, 0.0), (ac.CARD_W, 0.0)])
    ang = math.degrees(math.atan2(g[1, 1] - g[0, 1], g[1, 0] - g[0, 0]))
    J = ac.jacobian(H, ac.CARD_W / 2, ac.CARD_H / 2)
    return dict(
        rot=ang - 90 * round(ang / 90),
        tilt=math.degrees(math.acos(-a[2])),
        tilt_g=math.degrees(math.atan2(a[1], -a[2])),
        tilt_a=math.degrees(math.atan2(a[0], -a[2])),
        gutter=ac.gutter_position(lambda pix: ac.apply_h(Hinv, pix), w, h),
        dpi_x=float(np.linalg.norm(J[:, 0])) * 25.4,
        dpi_y=float(np.linalg.norm(J[:, 1])) * 25.4,
    )
