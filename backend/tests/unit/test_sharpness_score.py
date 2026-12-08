"""NEH-302: the sharpness score of a captured picture, from a reduced grey copy of it.

This suite pins the score of app.core.sharpness: read from the master, or
a RAW master's `_preview.jpg`, reduced to SCORE_PX on its long side, cut
into tiles, and taken from the sharpest tiles that hold detail. A page
whose tiles hold no detail has no score, and neither has a file that
cannot be read. A sharp page scores well above a defocused copy of itself,
a page with two lines of writing scores close to a full page in the same
hand, and the judgement against the camera's earlier pictures warns only
below LESS_SHARP_FRACTION of their median, once MIN_EARLIER of them are
scored.

The pages are drawn here: rows of dark marks on a light ground, in the
manner of a handwritten page, with a fixed seed.

Run with: python -m pytest tests/unit/test_sharpness_score.py

Version: 0.5.0
"""

import io

import numpy as np
import pytest


# ---------------------------------------------------------------------------
# Pages drawn for the tests
# ---------------------------------------------------------------------------

def page_array(width=1200, height=900, lines=None, seed=302):
    """A light page on a dark ground, as a camera frames it, with rows of handwriting-like strokes.

    `lines` limits how many rows are written: 0 leaves the page blank.
    The strokes are 2 px wide, as a hand's are at SCORE_PX.
    """
    rng = np.random.default_rng(seed)
    page = np.full((height, width), 60.0)
    page[40:height - 40, 50:width - 50] = 225.0
    rows = list(range(80, height - 80, 36))
    if lines is not None:
        middle = len(rows) // 2
        rows = rows[middle:middle + lines]
    for y in rows:
        x = 80
        while x < width - 120:
            w = int(rng.integers(8, 40))
            h = int(rng.integers(10, 18))
            for sx in range(x, x + w, 5):
                page[y:y + h, sx:sx + 2] = 45.0
            page[y + h - 2:y + h, x:x + w] = 45.0
            x += w + int(rng.integers(8, 20))
    return page


# The lens of a camera in focus: a Gaussian of this many pixels.
_IN_FOCUS = 0.8
# The sensor's noise, in grey levels, added after the lens.
_NOISE = 1.5


def jpeg_of(array, blur=0.0, seed=1):
    """JPEG bytes of a page as a camera takes it: through the lens, defocused by `blur` more pixels, with noise."""
    from PIL import Image, ImageFilter
    img = Image.fromarray(np.clip(array, 0, 255).astype(np.uint8), "L")
    img = img.filter(ImageFilter.GaussianBlur(float(np.hypot(_IN_FOCUS, blur))))
    noisy = np.asarray(img, dtype=np.float64) + np.random.default_rng(seed).normal(0, _NOISE, array.shape)
    buf = io.BytesIO()
    Image.fromarray(np.clip(noisy, 0, 255).astype(np.uint8), "L").convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue()


def sharp_page(**kw):
    return jpeg_of(page_array(**kw))


def blurred_page(radius=3.0, **kw):
    return jpeg_of(page_array(**kw), blur=radius)


def blank_page():
    """A page with nothing on it, filling the frame: no detail anywhere."""
    return jpeg_of(np.full((900, 1200), 225.0))


def _score_bytes(tmp_path, data, name="p.jpg"):
    from app.core.sharpness import score_image
    path = tmp_path / name
    path.write_bytes(data)
    return score_image(path)


# ---------------------------------------------------------------------------
# The score
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_sharp_page_scores_far_above_its_defocused_copy(tmp_path):
    from app.core.sharpness import LESS_SHARP_FRACTION
    sharp = _score_bytes(tmp_path, sharp_page(), "a.jpg")
    for radius in (2.0, 4.0):
        blurred = _score_bytes(tmp_path, blurred_page(radius), f"b{radius}.jpg")
        assert blurred is not None
        assert blurred < LESS_SHARP_FRACTION * sharp, (radius, blurred, sharp)


@pytest.mark.unit
def test_a_blank_page_has_no_score(tmp_path):
    assert _score_bytes(tmp_path, blank_page()) is None


@pytest.mark.unit
def test_a_page_with_two_lines_scores_close_to_a_full_page(tmp_path):
    from app.core.sharpness import LESS_SHARP_FRACTION
    full = _score_bytes(tmp_path, sharp_page(), "full.jpg")
    sparse = _score_bytes(tmp_path, sharp_page(lines=2), "two.jpg")
    assert sparse is not None
    assert sparse >= LESS_SHARP_FRACTION * full, (sparse, full)


@pytest.mark.unit
def test_the_score_does_not_follow_the_exposure(tmp_path):
    darker = page_array() * 0.6
    a = _score_bytes(tmp_path, sharp_page(), "a.jpg")
    b = _score_bytes(tmp_path, jpeg_of(darker), "b.jpg")
    assert b == pytest.approx(a, rel=0.25)


@pytest.mark.unit
def test_a_large_master_is_reduced_to_the_same_scale(tmp_path):
    """The same page taken at twice the resolution scores about the same."""
    from PIL import Image
    small = jpeg_of(page_array(width=1600, height=1200))
    with Image.open(io.BytesIO(small)) as img:
        big = img.resize((3200, 2400), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    big.save(buf, "JPEG", quality=90)
    a = _score_bytes(tmp_path, small, "a.jpg")
    b = _score_bytes(tmp_path, buf.getvalue(), "b.jpg")
    assert b == pytest.approx(a, rel=0.35)


@pytest.mark.unit
def test_a_raw_master_is_scored_from_its_preview(tmp_path):
    from app.core.paths import preview_sidecar_of
    from app.core.sharpness import score_image
    master = tmp_path / "IMG_0001.dng"
    master.write_bytes(b"not read")
    preview_sidecar_of(master).write_bytes(sharp_page())
    assert score_image(master) is not None
    missing = tmp_path / "IMG_0002.dng"
    missing.write_bytes(b"not read")
    assert score_image(missing) is None


@pytest.mark.unit
@pytest.mark.parametrize("content", [None, b"junk"], ids=["no-file", "unreadable"])
def test_a_file_that_cannot_be_read_has_no_score(tmp_path, content):
    from app.core.sharpness import score_image
    path = tmp_path / "x.jpg"
    if content is not None:
        path.write_bytes(content)
    assert score_image(path) is None


@pytest.mark.unit
def test_a_picture_smaller_than_a_few_tiles_has_no_score(tmp_path):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (8, 6)).save(buf, "JPEG")
    assert _score_bytes(tmp_path, buf.getvalue()) is None


# ---------------------------------------------------------------------------
# The judgement against the earlier pictures
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_no_judgement_before_enough_earlier_pictures():
    from app.core.sharpness import MIN_EARLIER, less_sharp
    assert less_sharp(0.01, [1.0] * (MIN_EARLIER - 1)) is None
    assert less_sharp(0.01, [1.0] * MIN_EARLIER) == pytest.approx(1.0)


@pytest.mark.unit
def test_the_baseline_is_the_median_of_the_earlier_pictures():
    from app.core.sharpness import less_sharp
    # One odd early picture (a cover, a blank leaf) does not move the median.
    earlier = [0.02, 1.0, 1.1, 0.9, 1.0, 1.05]
    assert less_sharp(0.3, earlier) == pytest.approx(1.0)
    assert less_sharp(0.6, earlier) is None


@pytest.mark.unit
def test_a_picture_at_the_fraction_is_not_less_sharp():
    from app.core.sharpness import LESS_SHARP_FRACTION, less_sharp
    assert less_sharp(LESS_SHARP_FRACTION * 1.0, [1.0] * 5) is None
    assert less_sharp(LESS_SHARP_FRACTION * 0.99, [1.0] * 5) == pytest.approx(1.0)


@pytest.mark.unit
def test_a_picture_without_a_score_is_never_less_sharp():
    from app.core.sharpness import less_sharp
    assert less_sharp(None, [1.0] * 10) is None
