"""This suite pins parse_live_view on its own: the dictionary it returns for
a well-formed CHDK live view frame, and, for each frame it refuses, the
exact ValueError message, in the order the checks are made (a frame wrong
in two ways is refused for the first).

The frames are built with the same layout test_chdk_live_view.py uses: a
28-byte lv_data_header, a 36-byte lv_framebuffer_desc, then the UYVYYY
viewport.

Version: 0.5.0
"""

import struct

import pytest

from capture.backends import chdk_live_view

pytestmark = pytest.mark.unit

HEADER_SIZE = 28
FB_DESC_SIZE = 36


def _frame(rows_bytes=6, buffer_width=4, visible_width=4, visible_height=1,
           margins=(0, 0, 0, 0), aspect=1, fb_type=0, version=(2, 1),
           vp_desc_start=HEADER_SIZE, data_start=HEADER_SIZE + FB_DESC_SIZE,
           palette=(3, 7), bm_desc_start=99, truncate=0):
    header = struct.pack("<7i", version[0], version[1], aspect, palette[0], palette[1],
                         vp_desc_start, bm_desc_start)
    desc = struct.pack("<9i", fb_type, data_start, buffer_width, visible_width,
                       visible_height, *margins)
    body = header + desc
    body += b"\x00" * max(0, data_start - len(body))
    body += b"\x01" * rows_bytes
    if truncate:
        body = body[:-truncate]
    return body


def _refused(data):
    with pytest.raises(ValueError) as info:
        chdk_live_view.parse_live_view(data)
    return str(info.value)


def test_a_good_frame_gives_every_field():
    data = _frame(rows_bytes=12 * 2, buffer_width=8, visible_width=4, visible_height=2,
                  margins=(1, 2, 3, 4))
    assert chdk_live_view.parse_live_view(data) == {
        "version_major": 2, "version_minor": 1, "lcd_aspect_ratio": 1,
        "palette_type": 3, "palette_data_start": 7, "vp_desc_start": 28, "bm_desc_start": 99,
        "fb_type": 0, "data_start": 64, "buffer_width": 8, "visible_width": 4,
        "visible_height": 2, "margin_left": 1, "margin_top": 2, "margin_right": 3,
        "margin_bot": 4, "row_bytes": 12,
    }


def test_a_frame_shorter_than_the_header():
    assert _refused(b"\x00" * 27) == "live view frame is short: 27 bytes, header needs 28"


def test_another_major_version_is_checked_before_the_descriptor():
    assert _refused(_frame(version=(3, 4), vp_desc_start=0)) == (
        "live view protocol version 3.4 is not 2.x; this decoder cannot read it")


@pytest.mark.parametrize("start", [0, -5])
def test_no_descriptor(start):
    assert _refused(_frame(vp_desc_start=start)) == "live view frame carries no viewport descriptor"


def test_a_descriptor_past_the_end():
    data = _frame(rows_bytes=0, vp_desc_start=40)
    assert _refused(data) == (
        f"live view frame is short: viewport descriptor at 40 needs 36 bytes of {len(data)}")


def test_the_framebuffer_type_is_checked_before_the_widths():
    assert _refused(_frame(fb_type=1, visible_width=9, visible_height=0)) == (
        "viewport fb_type 1 is not LV_FB_YUV8; this decoder reads only the UYVYYY viewport")


def test_a_visible_width_past_the_buffer_is_checked_before_emptiness():
    assert _refused(_frame(buffer_width=4, visible_width=5, visible_height=0)) == (
        "viewport visible_width 5 is wider than buffer_width 4")


@pytest.mark.parametrize("w, h", [(0, 1), (4, 0), (-1, 1), (4, -2)])
def test_an_empty_viewport(w, h):
    assert _refused(_frame(visible_width=w, visible_height=h)) == f"viewport is empty: {w}x{h}"


@pytest.mark.parametrize("margins, field, value", [
    ((-1, -2, -3, -4), "margin_left", -1),
    ((0, -2, -3, -4), "margin_top", -2),
    ((0, 0, -3, -4), "margin_right", -3),
    ((0, 0, 0, -4), "margin_bot", -4),
])
def test_the_first_negative_margin_is_named(margins, field, value):
    assert _refused(_frame(margins=margins)) == f"viewport {field} is negative: {value}"


@pytest.mark.parametrize("margins, screen", [
    ((4093, 0, 0, 0), "4097x1"),
    ((0, 4096, 0, 0), "4x4097"),
])
def test_a_screen_past_the_bound(margins, screen):
    assert _refused(_frame(margins=margins, data_start=0)) == (
        f"viewport describes a {screen} screen, past the 4096 px in either dimension "
        "this decoder will build a frame for")


def test_a_screen_at_the_bound_is_read():
    info = chdk_live_view.parse_live_view(_frame(margins=(4092, 4095, 0, 0)))
    assert info["margin_left"] == 4092


@pytest.mark.parametrize("data_start", [0, -1])
def test_no_viewport_data(data_start):
    assert _refused(_frame(data_start=data_start)) == "live view frame has no viewport data"


def test_a_viewport_past_the_end():
    data = _frame(rows_bytes=12, buffer_width=8, visible_width=4, visible_height=2)
    assert _refused(data) == f"live view frame is short: viewport needs 88 bytes of {len(data)}"


def test_a_viewport_that_ends_at_the_end_is_read():
    data = _frame(rows_bytes=6)
    assert len(data) == 70
    assert chdk_live_view.parse_live_view(data)["row_bytes"] == 6
