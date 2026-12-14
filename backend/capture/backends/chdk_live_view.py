"""
This module deals with the CHDK live view: decoding a frame of
PTP_CHDK_GetDisplayData into an RGB image and a JPEG, and the backend's
capture_preview (ChdkLiveViewMixin).

``PTP_CHDK_GetDisplayData`` answers with CHDK's own sub-protocol, defined in
its ``core/live_view.h``: a 28-byte ``lv_data_header`` of seven int32 values
(version_major, version_minor, lcd_aspect_ratio, palette_type,
palette_data_start, vp_desc_start, bm_desc_start), and at ``vp_desc_start`` a
36-byte ``lv_framebuffer_desc`` of nine (fb_type, data_start, buffer_width,
visible_width, visible_height, margin_left, margin_top, margin_right,
margin_bot). Everything is little endian.

For ``LV_FB_YUV8`` the viewport is UYVYYY: six bytes carry one U, one V and
four Y values, so four pixels, and a row is ``buffer_width * 12 / 8`` bytes of
which only the first ``visible_width`` pixels are image ("if buffer_width is >
width, the additional data should be skipped"). The colour conversion is
chdkptp's, from its ``liveimg.c``::

    r = clip(((y<<12) +          v*5743 + 2048)>>12)
    g = clip(((y<<12) - u*1411 - v*2925 + 2048)>>12)
    b = clip(((y<<12) + u*7258          + 2048)>>12)

which is full-range BT.601 in 12-bit fixed point, with U and V read as signed
bytes (the viewport's chroma is centred on zero; the bitmap formats that
centre it on 0x80 are a later protocol and are refused here).

Viewport pixels are not square, so the frame cannot simply be cropped to
visible_width and encoded. chdkptp sizes its canvas as the screen's width -
margins included - over the LCD's aspect ratio and stretches the frame into
it (``gui_live.lua``, update_canvas_size and the put_to_cd_canvas call under
it); the same geometry is reproduced here so a page looks on the dashboard
the way it looks on the camera's screen.

Its tests are in backend/tests/unit (test_chdk_live_view.py,
test_chdk_live_view_header.py, test_chdk_preview.py); run them with pytest
from backend/.

Version: 0.5.0
"""

import struct
import time

try:
    import numpy as np
    _NUMPY_AVAILABLE = True
except ImportError:  # pragma: no cover - numpy is a hard requirement on the Pi
    np = None  # type: ignore[assignment]
    _NUMPY_AVAILABLE = False

from . import chdk_wire
from .chdk_errors import _BodyGoneError, _is_gone_from_the_bus, _name_failure
from .chdk_record_mode import _ALT_REASSERT_INTERVAL_S


# --- CHDK live view protocol (core/live_view.h) ----------------------------

# Control flag selecting the viewport block of PTP_CHDK_GetDisplayData.
LV_TFR_VIEWPORT = 0x01

# The only live view protocol this decoder speaks. A major version bump is a
# backwards-incompatible change by CHDK's own definition, so a frame from one
# is refused rather than guessed at.
_LV_VERSION_MAJOR = 2

# lv_fb_type. LV_FB_YUV8 is the viewport; LV_FB_PAL8 is the bitmap overlay,
# and the YUV8B/YUV8C viewports belong to a later minor protocol than the one
# this decoder was written against.
_LV_FB_YUV8 = 0

_LV_HEADER_FMT = "<7i"
_LV_HEADER_SIZE = struct.calcsize(_LV_HEADER_FMT)
_LV_HEADER_FIELDS = (
    "version_major", "version_minor", "lcd_aspect_ratio", "palette_type",
    "palette_data_start", "vp_desc_start", "bm_desc_start",
)

_LV_FB_DESC_FMT = "<9i"
_LV_FB_DESC_SIZE = struct.calcsize(_LV_FB_DESC_FMT)
_LV_FB_DESC_FIELDS = (
    "fb_type", "data_start", "buffer_width", "visible_width",
    "visible_height", "margin_left", "margin_top", "margin_right",
    "margin_bot",
)

# lv_aspect_ratio. The header names 4:3 and 16:9; chdkptp carries a third
# value, 3:2, and falls back to 4:3 for anything it does not know rather than
# refusing the frame, which is what a preview wants.
_LCD_ASPECTS = {0: 4 / 3, 1: 16 / 9, 2: 3 / 2}
_DEFAULT_LCD_ASPECT = 4 / 3

# How long after a remote capture, in seconds, the viewport is read again.
# After a shot the A2500's viewport first holds a scrambled frame, in which
# Captua reads no card, and then the picture just taken. On the bench (14
# December 2026, zoom step 0) the scrambled frame was still there 0.5 s after
# shoot() returned and the picture until about 0.7 s; with a 1.0 s wait, 36
# frames after 12 shots were all live view. The capture script had ended
# before then, so waiting for it is not enough. A preview asked for sooner
# waits out the rest; one asked for later does not wait.
_SHOT_SETTLE_S = 1.0

# JPEG quality for a preview frame. High enough to focus on, small enough to
# poll.
_PREVIEW_JPEG_QUALITY = 85

# A sanity bound, in pixels, on the screen a viewport descriptor may describe
# - margins included - in either dimension.
#
# The descriptor's four margins are signed int32 and live_view.h states no
# range for them. Unlike the viewport itself, whose size is bounded by the
# bytes that have to be present for it, a margin costs nothing on the wire
# and still sizes the canvas encode_viewport_jpeg allocates: on a four-pixel
# viewport a margin_left of 30000 asks for a 30004x22503 image, and one near
# INT_MAX raises MemoryError. Neither is the ValueError the preview path
# reports a bad frame with, and on the appliance the backend runs natively,
# with nothing around it to absorb the difference.
#
# This number is a limit this decoder chooses, not a statement about any
# camera's screen. A frame describing a screen past it in either dimension is
# treated as malformed rather than allocated for.
_LV_MAX_SCREEN = 4096


def parse_live_view(data):
    """Read the header and the viewport descriptor out of one frame.

    Args:
        data: The bytes PTP_CHDK_GetDisplayData answered with.

    Returns:
        Dict of every header and viewport-descriptor field, by the names
        CHDK's own structures give them.

    Raises:
        ValueError: If the frame is too short, speaks another major version
            of the protocol, carries no viewport descriptor, or describes a
            viewport this decoder cannot read - which includes a margin below
            zero and a screen, margins included, past _LV_MAX_SCREEN in
            either dimension.
    """
    header = _read_lv_header(data)
    vp = _read_lv_viewport_desc(data, header["vp_desc_start"])
    _check_lv_viewport_shape(vp)
    if vp["data_start"] <= 0:
        # CHDK sends the descriptions whether or not the data is available,
        # and zeroes the offset when it is not.
        raise ValueError("live view frame has no viewport data")

    row_bytes = (vp["buffer_width"] * 12) // 8
    needed = vp["data_start"] + row_bytes * vp["visible_height"]
    if needed > len(data):
        raise ValueError(
            f"live view frame is short: viewport needs {needed} bytes of "
            f"{len(data)}"
        )

    info = dict(header)
    info.update(vp)
    info["row_bytes"] = row_bytes
    return info


def _read_lv_header(data):
    """The lv_data_header fields of a frame. Raises ValueError for a short frame or another major version."""
    if len(data) < _LV_HEADER_SIZE:
        raise ValueError(
            f"live view frame is short: {len(data)} bytes, header needs "
            f"{_LV_HEADER_SIZE}"
        )
    header = dict(zip(
        _LV_HEADER_FIELDS, struct.unpack_from(_LV_HEADER_FMT, data)
    ))
    if header["version_major"] != _LV_VERSION_MAJOR:
        raise ValueError(
            f"live view protocol version {header['version_major']}."
            f"{header['version_minor']} is not "
            f"{_LV_VERSION_MAJOR}.x; this decoder cannot read it"
        )
    return header


def _read_lv_viewport_desc(data, start):
    """The lv_framebuffer_desc fields at `start`. Raises ValueError when there is none or it runs past the frame."""
    if start <= 0:
        raise ValueError("live view frame carries no viewport descriptor")
    if start + _LV_FB_DESC_SIZE > len(data):
        raise ValueError(
            f"live view frame is short: viewport descriptor at {start} needs "
            f"{_LV_FB_DESC_SIZE} bytes of {len(data)}"
        )
    return dict(zip(
        _LV_FB_DESC_FIELDS, struct.unpack_from(_LV_FB_DESC_FMT, data, start)
    ))


def _check_lv_viewport_shape(vp):
    """Raise ValueError for a viewport this decoder cannot read.

    In order: a framebuffer type other than LV_FB_YUV8, a visible width
    past the buffer width, an empty viewport, a negative margin, and a
    screen, margins included, past _LV_MAX_SCREEN in either dimension.
    """
    if vp["fb_type"] != _LV_FB_YUV8:
        raise ValueError(
            f"viewport fb_type {vp['fb_type']} is not LV_FB_YUV8; this "
            "decoder reads only the UYVYYY viewport"
        )
    if vp["visible_width"] > vp["buffer_width"]:
        raise ValueError(
            f"viewport visible_width {vp['visible_width']} is wider than "
            f"buffer_width {vp['buffer_width']}"
        )
    if vp["visible_width"] <= 0 or vp["visible_height"] <= 0:
        raise ValueError(
            f"viewport is empty: {vp['visible_width']}x{vp['visible_height']}"
        )
    # The margins are bounded in both directions here, where the
    # malformed-frame contract is documented, because encode_viewport_jpeg
    # measures the camera's screen from them and neither builds nor divides
    # by that screen safely on its own.
    for field in ("margin_left", "margin_top", "margin_right", "margin_bot"):
        if vp[field] < 0:
            # A negative margin describes a screen smaller than the viewport
            # inside it. The screen height is the divisor - margin_top +
            # visible_height + margin_bot - so the one combination that
            # cancels it exactly raises ZeroDivisionError, past the except
            # ValueError the preview path uses to report a bad frame as a
            # failed poll.
            raise ValueError(f"viewport {field} is negative: {vp[field]}")
    screen_width = vp["margin_left"] + vp["visible_width"] + vp["margin_right"]
    screen_height = vp["margin_top"] + vp["visible_height"] + vp["margin_bot"]
    if screen_width > _LV_MAX_SCREEN or screen_height > _LV_MAX_SCREEN:
        raise ValueError(
            f"viewport describes a {screen_width}x{screen_height} screen, "
            f"past the {_LV_MAX_SCREEN} px in either dimension this decoder "
            "will build a frame for"
        )


def decode_viewport_rgb(data):
    """Decode one UYVYYY viewport into an (h, visible_width, 3) uint8 array.

    The pixels are the camera's own, un-stretched: the display aspect is
    applied later, by encode_viewport_jpeg.

    Args:
        data: The bytes PTP_CHDK_GetDisplayData answered with.

    Returns:
        Tuple of (rgb array, info dict from parse_live_view).

    Raises:
        ValueError: For any frame parse_live_view refuses.
        RuntimeError: If numpy is missing.
    """
    if not _NUMPY_AVAILABLE:
        raise RuntimeError(
            "numpy is not installed; the CHDK live view cannot be decoded"
        )

    info = parse_live_view(data)
    height = info["visible_height"]
    width = info["visible_width"]
    row_bytes = info["row_bytes"]

    # Six bytes are four pixels. A row that does not divide by four is read a
    # whole group at a time and trimmed afterwards, so no group ever reaches
    # past the row it belongs to.
    groups = min(-(-width // 4), row_bytes // 6)
    if groups * 4 < width:
        raise ValueError(
            f"viewport row of {row_bytes} bytes cannot hold {width} pixels"
        )

    flat = np.frombuffer(
        data, dtype=np.uint8, count=row_bytes * height, offset=info["data_start"]
    )
    rows = flat.reshape(height, row_bytes)[:, :groups * 6].reshape(
        height, groups, 6
    )

    def _signed(plane):
        value = plane.astype(np.int32)
        return np.where(value >= 128, value - 256, value)

    u = _signed(rows[:, :, 0])
    v = _signed(rows[:, :, 2])
    # 1.402, 0.344136, 0.714136 and 1.772 in 12-bit fixed point: chdkptp's
    # yuv_to_r/g/b, shifted arithmetically exactly as the C does.
    r_chroma = v * 5743 + 2048
    g_chroma = -u * 1411 - v * 2925 + 2048
    b_chroma = u * 7258 + 2048

    rgb = np.empty((height, groups * 4, 3), dtype=np.uint8)
    for offset, column in enumerate((1, 3, 4, 5)):
        y = rows[:, :, column].astype(np.int32) << 12
        for plane, chroma in enumerate((r_chroma, g_chroma, b_chroma)):
            rgb[:, offset::4, plane] = np.clip((y + chroma) >> 12, 0, 255)

    return rgb[:, :width, :], info


def encode_viewport_jpeg(data, quality=_PREVIEW_JPEG_QUALITY):
    """Decode one viewport and encode it as a JPEG at the display's aspect.

    The output is the camera's screen: ``margin_left + visible_width +
    margin_right`` wide, and that width over the LCD's aspect ratio high, with
    the viewport stretched into the rectangle the margins leave for it. That
    is chdkptp's geometry, and without it a 720x240 viewport on a 4:3 screen
    reaches the operator squashed to a third of its height.

    Args:
        data: The bytes PTP_CHDK_GetDisplayData answered with.
        quality: JPEG quality.

    Returns:
        Tuple of (jpeg bytes, info dict). The info carries every field the
        bench needs to read - protocol version, aspect, framebuffer geometry,
        margins - plus jpeg_bytes.

    Raises:
        ValueError: For any frame parse_live_view refuses.
    """
    from io import BytesIO

    from PIL import Image

    rgb, info = decode_viewport_rgb(data)

    screen_width = (
        info["margin_left"] + info["visible_width"] + info["margin_right"]
    )
    screen_height = (
        info["margin_top"] + info["visible_height"] + info["margin_bot"]
    )
    aspect = _LCD_ASPECTS.get(info["lcd_aspect_ratio"], _DEFAULT_LCD_ASPECT)
    out_width = max(1, screen_width)
    out_height = max(1, round(screen_width / aspect))
    factor = out_height / screen_height

    viewport = Image.fromarray(rgb, mode="RGB")
    scaled_height = max(1, round(info["visible_height"] * factor))
    if (viewport.width, viewport.height) != (info["visible_width"], scaled_height):
        viewport = viewport.resize(
            (info["visible_width"], scaled_height), Image.BILINEAR
        )

    if (out_width, out_height) == (viewport.width, viewport.height):
        canvas = viewport
    else:
        canvas = Image.new("RGB", (out_width, out_height), (0, 0, 0))
        canvas.paste(viewport, (info["margin_left"], round(info["margin_top"] * factor)))

    buffer = BytesIO()
    canvas.save(buffer, format="JPEG", quality=quality)
    payload = buffer.getvalue()

    info = dict(info)
    info["jpeg_width"] = out_width
    info["jpeg_height"] = out_height
    info["jpeg_bytes"] = len(payload)
    return payload, info


class ChdkLiveViewMixin:
    """ChdkBackend's live view preview."""

    def capture_preview(self, camera_index: int) -> bytes:
        """Return one live-preview JPEG frame; see _capture_preview_once.

        A body that has left the bus is replaced and the request retried
        once, by _retry_once_if_gone.
        """
        return self._retry_once_if_gone(
            camera_index, "preview",
            lambda expect: self._capture_preview_once(camera_index, expect),
        )

    def _capture_preview_once(
        self, camera_index: int, expect_identity=None
    ) -> bytes:
        """Return one live-preview JPEG frame from the body at this index.

        The capture service routes every non-picamera2 backend here, so this
        is the whole polling path. The body's own lock is held for the frame,
        which is what keeps a poll from landing in the middle of a capture on
        the same USB endpoint.

        A body with no identity is previewable: it may not capture, but the
        operator still has to be able to aim it. A frame the decoder refuses
        is reported as a failed poll and nothing more - the body is fine, it
        just sent something this decoder does not read - whereas a PTP failure
        drops the body so the next enumeration re-opens it.

        Raises:
            RuntimeError: No body at this index, or the frame could not be
                fetched or decoded.
        """
        with self._in_use(
            camera_index, "preview", refuse_unusable=False,
            expect_identity=expect_identity,
        ) as body:
            stage = "switching to record mode"
            try:
                just_sent = self._ensure_record_mode(body)
                if not just_sent and (
                    body.alt_asserted_at is None
                    or chdk_wire._monotonic() - body.alt_asserted_at
                    >= _ALT_REASSERT_INTERVAL_S
                ):
                    stage = "entering ALT mode"
                    self._assert_alt(body)
                stage = "live view"
                if body.shot_at is not None:
                    wait = _SHOT_SETTLE_S - (chdk_wire._monotonic() - body.shot_at)
                    if wait > 0:
                        chdk_wire._sleep(wait)
                frame = body.device._chdk.get_display_data(LV_TFR_VIEWPORT)
            except Exception as exc:
                named = _name_failure(exc)
                self.logger.error(
                    f"[chdk] body {camera_index} ({body.port}): {stage} failed "
                    f"with {named}: {exc}"
                )
                identity = body.hardware_id
                self._evict(body, f"{stage} failed with {named}")
                error = (
                    _BodyGoneError if _is_gone_from_the_bus(exc) else RuntimeError
                )(
                    f"CHDK preview failed on {body.port} during {stage} with "
                    f"{named}: {exc}"
                )
                if isinstance(error, _BodyGoneError):
                    error.identity = identity
                raise error from exc

            try:
                jpeg, info = encode_viewport_jpeg(frame)
            except ValueError as exc:
                self.logger.error(
                    f"[chdk] body {camera_index} ({body.port}): live view "
                    f"frame could not be decoded: {exc}"
                )
                raise RuntimeError(
                    f"CHDK preview frame from {body.port} could not be "
                    f"decoded: {exc}"
                ) from exc

            self._log_frame(camera_index, body, info)
            return jpeg

    def _log_frame(self, camera_index, body, info):
        """Record the frame geometry once, and the frame rate every so often.

        The geometry answers what the viewport actually is on this model -
        which the bench would otherwise have to read off a hex dump - and the
        rate answers how fast it arrives, without a stopwatch. Callers hold
        the body's lock, so the counters need none of their own.
        """
        if not body.geometry_logged:
            body.geometry_logged = True
            self.logger.info(
                f"[chdk] body {camera_index} ({body.port}): live view "
                f"{info['version_major']}.{info['version_minor']}, "
                f"lcd aspect {info['lcd_aspect_ratio']}, "
                f"fb_type {info['fb_type']}, "
                f"buffer {info['buffer_width']} wide, "
                f"visible {info['visible_width']}x{info['visible_height']}, "
                f"margins l{info['margin_left']} t{info['margin_top']} "
                f"r{info['margin_right']} b{info['margin_bot']}, "
                f"jpeg {info['jpeg_width']}x{info['jpeg_height']} in "
                f"{info['jpeg_bytes']} bytes"
            )

        now = time.monotonic()
        if body.last_frame_at is not None:
            interval = now - body.last_frame_at
            body.interval_total += interval
            body.interval_count += 1
            body.interval_worst = max(body.interval_worst, interval)
        body.last_frame_at = now
        body.frames += 1

        counted = body.frames - body.frames_at_last_report
        if counted < self._FRAME_LOG_INTERVAL:
            return
        mean = (
            body.interval_total / body.interval_count
            if body.interval_count else 0.0
        )
        rate = f"{1 / mean:.1f} fps" if mean > 0 else "faster than the clock"
        self.logger.info(
            f"[chdk] body {camera_index} ({body.port}): {counted} preview "
            f"frames, mean interval {mean * 1000:.1f} ms ({rate}), "
            f"worst {body.interval_worst * 1000:.1f} ms"
        )
        body.frames_at_last_report = body.frames
        body.interval_total = 0.0
        body.interval_count = 0
        body.interval_worst = 0.0
