"""Fitting the alignment card's pose, focal length and lens distortion (NEH-462).

capture.alignment_card reads the card's markers in a picture; this module
holds the mathematics it fits to their corners, and nothing else:

- solve_focal: the focal length from the card's homography alone, for a
  card seen at a slant (square pixels, principal point at the centre);
- solve_pose: the card's pose with the focal length known, by IPPE solved
  in two frames of the card (see its docstring for why);
- fit_pose_k1 and _distortion: the pose refitted together with one radial
  distortion term, k1, and whether k1 is determined well enough to use.

The card's corners come in card millimetres on the plane z = 0 (obj3, N x
3) and picture pixels (img, N x 2); K is the camera matrix. OpenCV is
imported on first use, through capture.alignment_card.opencv().

Version: 0.5.0
"""

import math

import numpy as np

K1_MAX_STD = 0.01                # a k1 less certain than this is not used
K1_MAX_ABS = 0.3                 # nor one larger than any lens here should need


def opencv():
    """The cv2 module (capture.alignment_card.opencv)."""
    from capture.alignment_card import opencv as load

    return load()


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


def fit_pose_k1(obj3, img, K, rvec, tvec):
    """Refine pose and one radial distortion term k1 together (Levenberg-Marquardt).

    A homography keeps straight lines straight and radial distortion bends
    them, so the markers' corners across the card separate k1 from tilt.
    Returns rvec, tvec, k1, its standard error, RMS error.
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


def _ippe(obj3, img, K):
    """IPPE's two planar solutions, the better one refined with LM: rvec, tvec, RMS reprojection error."""
    cv2 = opencv()
    n, rvecs, tvecs, errs = cv2.solvePnPGeneric(obj3, img, K, None, flags=cv2.SOLVEPNP_IPPE)
    best = int(np.argmin(np.asarray(errs).ravel()))
    rvec, tvec = cv2.solvePnPRefineLM(obj3, img, K, None, rvecs[best], tvecs[best])
    proj, _ = cv2.projectPoints(obj3, rvec, tvec, K, None)
    err = float(np.sqrt(np.mean(np.sum((proj.reshape(-1, 2) - img) ** 2, axis=1))))
    return rvec, tvec, err


def _card_frame(obj3, img, K):
    """A turn Q of the card's plane onto itself under which the card's pose is near the identity.

    The rough pose comes from the homography: K^-1 H = [r1 r2 t] up to
    scale. Q turns the card about its normal so that its x lies along r1,
    and half a turn about x as well when its normal points toward the
    camera. Returns Q (3 x 3) or None when the homography cannot be fitted.
    """
    cv2 = opencv()
    H, _ = cv2.findHomography(obj3[:, :2], img, 0)
    if H is None:
        return None
    B = np.linalg.inv(K) @ H
    scale = np.linalg.norm(B[:, 0])
    if scale <= 0:
        return None
    B = B / scale
    if B[2, 2] < 0:                              # the card is in front of the camera
        B = -B
    r1, r2 = B[:, 0], B[:, 1]
    sigma = 1.0 if np.cross(r1, r2)[2] >= 0 else -1.0
    phi = math.atan2(r1[1], r1[0])
    c, s = math.cos(phi), math.sin(phi)
    return np.array([[c, -sigma * s, 0.0], [s, sigma * c, 0.0], [0.0, 0.0, sigma]])


def solve_pose(obj3, img, K):
    """Planar pose without distortion: rvec, tvec, RMS reprojection error.

    IPPE, the better of its two solutions refined with LM, solved twice:
    in the card's own frame, and in the card's frame turned by
    _card_frame's Q, where the pose is near the identity, the result turned
    back. The solution with the smaller error is kept. For a card seen
    square-on with its normal toward the camera the pose is a half turn,
    and there IPPE alone has returned a wrong rotation with a large error,
    about once in 500 to 2,000 noisy pictures.
    """
    cv2 = opencv()
    best = _ippe(obj3, img, K)
    Q = _card_frame(obj3, img, K)
    if Q is not None:
        rq, tq, _ = _ippe(obj3 @ Q.T, img, K)
        Rq, _ = cv2.Rodrigues(rq)
        rvec, _ = cv2.Rodrigues(Rq @ Q)
        rvec, tvec = cv2.solvePnPRefineLM(obj3, img, K, None, rvec, tq.copy())
        proj, _ = cv2.projectPoints(obj3, rvec, tvec, K, None)
        err = float(np.sqrt(np.mean(np.sum((proj.reshape(-1, 2) - img) ** 2, axis=1))))
        if err < best[2]:
            best = (rvec, tvec, err)
    return best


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
