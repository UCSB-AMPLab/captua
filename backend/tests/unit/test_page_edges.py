"""NEH-520: a page that reaches the edge of its photo is flagged.

This suite pins app.core.page_edges. The measure: which edges of an upright
photo the page covers a run of, by the image's role, the inner edge and the
part of the top and bottom next to it left out; and when nothing is judged,
because the page cannot be told from its background or the photo cannot be
read. The warning, through the capture routes: it is put in the record's
focal_length_warnings, opens the same notice as the focal length warnings,
and holds the volume's next capture until it is dismissed; a run of pages
framed the same way raises one notice.

The photos are drawn here: a light page on a dark ground. No camera is
attached: the capture routes are given the fakes of test_sharpness_warnings.

Run with: python -m pytest tests/unit/test_page_edges.py

Version: 0.5.2
"""

import io

import numpy as np
import pytest

from app.core import page_edges
from app.core.page_edges import edges_reached

from .test_sharpness_warnings import (  # noqa: F401  (fixtures)
    _dismiss, _dual, _notice, _ok, _record, _single, api, rig, volume,
)
from . import test_sharpness_warnings as captures

W, H = 800, 1200


def photo(left=60, top=100, right=W - 60, bottom=H - 100, ground=15, paper=150, facing=None):
    """An upright photo of a page with rows of writing; `facing` is a second page, as (from, to) across."""
    a = np.full((H, W), ground, np.uint8)
    a[top:bottom, left:right] = paper
    for y in range(top + 60, bottom - 60, 30):
        a[y:y + 6, left + 60:right - 60] = 40
    if facing:
        a[top - 20:, facing[0]:facing[1]] = paper
    return a


def jpeg(a, rotate=0):
    """The photo as a camera stores it: turned so that `rotate` degrees clockwise make it upright."""
    from PIL import Image
    buf = io.BytesIO()
    img = Image.fromarray(a)
    if rotate:
        img = img.rotate(rotate, expand=True)
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def reached(tmp_path, a, role="left", rotate=0):
    path = tmp_path / "p.jpg"
    path.write_bytes(jpeg(a, rotate))
    return edges_reached(path, rotate, role)


@pytest.mark.unit
@pytest.mark.parametrize("role", ["left", "right", "single"])
def test_a_whole_page_reaches_no_edge(tmp_path, role):
    assert reached(tmp_path, photo(), role) == []


@pytest.mark.unit
@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_the_outer_edge_is_the_left_of_a_left_page_and_the_right_of_a_right_page(tmp_path, rotate):
    assert reached(tmp_path, photo(left=0), "left", rotate) == ["outer"]
    assert reached(tmp_path, photo(right=W), "right", rotate) == ["outer"]


@pytest.mark.unit
def test_the_inner_edge_is_not_judged(tmp_path):
    assert reached(tmp_path, photo(right=W), "left") == []
    assert reached(tmp_path, photo(left=0), "right") == []


@pytest.mark.unit
def test_the_facing_page_at_the_bottom_is_not_judged(tmp_path):
    assert reached(tmp_path, photo(right=560, facing=(600, W)), "left") == []
    assert reached(tmp_path, photo(left=240, facing=(0, 200)), "right") == []


@pytest.mark.unit
def test_one_camera_does_not_judge_a_facing_page_on_either_side(tmp_path):
    assert reached(tmp_path, photo(right=560, facing=(560, W)), "single") == []
    assert reached(tmp_path, photo(left=240, facing=(0, 240)), "single") == []


@pytest.mark.unit
@pytest.mark.parametrize("role", ["left", "right", "single"])
def test_a_bright_patch_apart_from_the_page_is_not_the_page(tmp_path, role):
    a = photo()
    a[:40, 300:500] = 230        # a reflection at the top
    a[400:800, :20] = 230        # the lip of the cradle at the sides
    a[400:800, W - 20:] = 230
    assert reached(tmp_path, a, role) == []


@pytest.mark.unit
def test_a_dark_cover_on_a_light_table_is_not_judged(tmp_path):
    a = photo(ground=220, paper=35)
    a[H - 90:] = 10
    assert reached(tmp_path, a) == []


@pytest.mark.unit
def test_the_top_and_the_bottom_are_judged(tmp_path):
    assert reached(tmp_path, photo(top=0), "left") == ["top"]
    assert reached(tmp_path, photo(top=0, bottom=H, left=0), "left") == ["top", "bottom", "outer"]


@pytest.mark.unit
def test_one_camera_judges_the_sides_only_when_both_are_reached(tmp_path):
    assert reached(tmp_path, photo(left=0), "single") == []
    assert reached(tmp_path, photo(right=W), "single") == []
    assert reached(tmp_path, photo(left=0, right=W), "single") == ["sides"]
    assert reached(tmp_path, photo(bottom=H), "single") == ["bottom"]


@pytest.mark.unit
def test_a_touch_shorter_than_the_least_run_is_not_counted(tmp_path):
    a = photo()
    a[500:500 + int(H * page_edges.MIN_RUN * 0.6), :70] = 150
    assert reached(tmp_path, a) == []
    a[500:500 + int(H * page_edges.MIN_RUN * 1.5), :70] = 150
    assert reached(tmp_path, a) == ["outer"]
    # The same share of the whole edge, however much of the edge is looked at.
    for role in ("left", "single"):
        a = photo()
        a[:110, 380:380 + int(W * page_edges.MIN_RUN * 0.6)] = 150
        assert reached(tmp_path, a, role) == []
        a[:110, 380:380 + int(W * page_edges.MIN_RUN * 1.5)] = 150
        assert reached(tmp_path, a, role) == ["top"]


@pytest.mark.unit
@pytest.mark.parametrize("a", [
    photo(left=0, ground=100, paper=220),                 # the ground is not dark
    photo(left=0, ground=15, paper=60),                   # the page is hardly lighter
    photo(left=0, top=0, right=W, bottom=H),              # the page fills the photo
    np.full((H, W), 200, np.uint8),
    np.full((H, W), 0, np.uint8),
], ids=["light-ground", "dark-page", "filled", "all-light", "all-black"])
def test_nothing_is_judged_when_the_page_cannot_be_told_from_its_ground(tmp_path, a):
    assert reached(tmp_path, a) == []


@pytest.mark.unit
def test_a_page_photo_lying_on_its_side_is_not_judged(tmp_path):
    """A camera whose rotation is not set: its edges cannot be named."""
    path = tmp_path / "p.jpg"
    path.write_bytes(jpeg(photo(left=0), 90))
    assert edges_reached(path, 0, "left") == []
    assert edges_reached(path, None, "left") == []
    assert edges_reached(path, 90, "left") == ["outer"]


@pytest.mark.unit
def test_a_raw_master_is_judged_from_its_preview(tmp_path):
    from app.core.paths import preview_sidecar_of
    master = tmp_path / "p.dng"
    master.write_bytes(b"raw")
    assert edges_reached(master, 0, "left") == []
    preview_sidecar_of(master).write_bytes(jpeg(photo(left=0)))
    assert edges_reached(master, 0, "left") == ["outer"]
    preview_sidecar_of(master).write_bytes(jpeg(photo(left=0), 270))
    assert edges_reached(master, 270, "left") == ["outer"]
    assert edges_reached(master, 0, "left") == []


@pytest.mark.unit
def test_a_file_that_cannot_be_read_has_no_warning(tmp_path):
    path = tmp_path / "p.jpg"
    path.write_bytes(b"not a picture")
    assert edges_reached(path, 0, "left") == []
    assert edges_reached(tmp_path / "gone.jpg", 0, "left") == []


# ---------------------------------------------------------------------------
# Through the capture routes
# ---------------------------------------------------------------------------

WHOLE, CUT_LEFT, CUT_RIGHT, CUT_TOP = "whole", "cut-left", "cut-right", "cut-top"


@pytest.fixture(autouse=True)
def _pages(monkeypatch):
    for name, a in ((WHOLE, photo()), (CUT_LEFT, photo(left=0)), (CUT_RIGHT, photo(right=W)),
                    (CUT_TOP, photo(left=0, top=0))):
        monkeypatch.setitem(captures._PAGES, name, lambda a=a: jpeg(a))


def _warnings(db_session, record_id):
    return _record(db_session, record_id).focal_length_warnings


@pytest.mark.unit
def test_a_page_at_the_edge_is_flagged_and_holds_the_next_capture(api, db_session, test_project, volume, rig):  # noqa: F811
    rid = _ok(_dual(api, test_project, volume, rig, WHOLE, CUT_RIGHT))
    warning = {"kind": "page_edge", "role": "right", "edges": ["outer"]}
    assert _warnings(db_session, rid) == [warning]
    notice = _notice(api, volume)
    assert notice["record_id"] == rid
    assert [{k: v for k, v in w.items() if v is not None} for w in notice["warnings"]] == [warning]
    refused = _dual(api, test_project, volume, rig, WHOLE, WHOLE)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "focal_length_notice_open"
    assert _dismiss(api, volume) == 1
    # Retaken whole: the flag goes.
    assert _ok(_dual(api, test_project, volume, rig, WHOLE, WHOLE, record_id=rid)) == rid
    assert _warnings(db_session, rid) is None
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_a_run_of_pages_at_the_same_edge_raises_one_notice(api, db_session, test_project, volume, rig):  # noqa: F811
    _ok(_dual(api, test_project, volume, rig, CUT_LEFT, WHOLE))
    _dismiss(api, volume)
    rid = _ok(_dual(api, test_project, volume, rig, CUT_LEFT, WHOLE))
    assert _warnings(db_session, rid) == [{"kind": "page_edge", "role": "left", "edges": ["outer"]}]
    assert _notice(api, volume) is None
    # Another edge: a new notice.
    rid = _ok(_dual(api, test_project, volume, rig, CUT_TOP, WHOLE))
    assert _notice(api, volume)["record_id"] == rid
    _dismiss(api, volume)
    # One of the edges it already had: none.
    _ok(_dual(api, test_project, volume, rig, CUT_LEFT, WHOLE))
    assert _notice(api, volume) is None
    # Whole, then at the edge again: a new notice.
    _ok(_dual(api, test_project, volume, rig, WHOLE, WHOLE))
    rid = _ok(_dual(api, test_project, volume, rig, CUT_LEFT, WHOLE))
    assert _notice(api, volume)["record_id"] == rid


@pytest.mark.unit
def test_a_retake_still_at_the_edge_raises_a_new_notice(api, db_session, test_project, volume, rig):  # noqa: F811
    rid = _ok(_dual(api, test_project, volume, rig, CUT_LEFT, WHOLE))
    _dismiss(api, volume)
    assert _ok(_dual(api, test_project, volume, rig, CUT_LEFT, WHOLE, record_id=rid)) == rid
    assert _notice(api, volume)["record_id"] == rid


@pytest.mark.unit
def test_one_camera_pages_are_judged(api, db_session, test_project, volume, rig):  # noqa: F811
    rid = _ok(_single(api, test_project, volume, rig, CUT_TOP))
    assert _warnings(db_session, rid) == [{"kind": "page_edge", "role": "single", "edges": ["top"]}]


@pytest.mark.unit
def test_exchanging_the_pages_drops_the_warning_of_either_page():
    from app.core.page_exchange import _exchanged_warnings
    assert _exchanged_warnings([
        {"kind": "page_edge", "role": "left", "edges": ["top", "outer"]},
        {"kind": "page_edge", "role": "right", "edges": ["outer"]},
        {"kind": "page_edge", "role": "single", "edges": ["sides"]},
    ]) == [
        {"kind": "page_edge", "role": "single", "edges": ["sides"]},
    ]


@pytest.mark.unit
def test_exchanging_the_pages_clears_a_notice_left_with_no_warning(api, db_session, test_project, volume, rig):  # noqa: F811
    from app.core.page_exchange import _exchange_records
    rid = _ok(_dual(api, test_project, volume, rig, CUT_LEFT, WHOLE))
    assert _notice(api, volume) is not None
    _exchange_records(db_session, [rid])
    db_session.commit()
    record = _record(db_session, rid)
    assert record.focal_length_warnings is None
    assert record.focal_length_notice_at is None
    assert _notice(api, volume) is None
