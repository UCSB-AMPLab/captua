"""Capture formats and raw previews for the gphoto2 backend.

The embedded preview JPEG of a raw capture is written beside it
(_write_raw_preview). A capture format (base.IMAGE_FORMATS) maps to the PTP
imageformat widget value it is set as (_IMAGE_FORMAT_MAP), and the helpers
here set that widget on a session and keep the session's memory of the value
it last set.

atomic_write is read from here by every gphoto2 module that writes a file,
so a test that replaces it here sees every write.

Its tests are among backend/tests/unit/test_gphoto2_*.py; run them from
backend/ with `python -m pytest tests/unit/test_gphoto2_*.py -m "not camera"`.

Version: 0.5.0
"""

from pathlib import Path

from .base import normalise_image_format
from ..utils import atomic_write


try:
    import rawpy
    _RAWPY_AVAILABLE = True
except ImportError:
    rawpy = None  # type: ignore[assignment]
    _RAWPY_AVAILABLE = False


def _write_raw_preview(raw_path: Path, preview_path: Path, logger) -> bool:
    """
    Extract the embedded preview JPEG from a raw file and write it to preview_path.

    rawpy's extract_thumb() returns either an already-encoded JPEG
    (ThumbFormat.JPEG, .data is bytes) or a raw bitmap (ThumbFormat.BITMAP,
    .data is an HxWx3 uint8 array) that must be encoded via Pillow. Never
    raises - by the time this runs the master file has already been saved
    and deleted from the camera, so a preview failure must not abort capture.
    """
    if not _RAWPY_AVAILABLE:
        logger.warning(
            f"[gphoto2] rawpy is not installed; no preview written for {raw_path.name}"
        )
        return False

    try:
        with rawpy.imread(str(raw_path)) as raw:
            thumb = raw.extract_thumb()

        if thumb.format == rawpy.ThumbFormat.JPEG:
            atomic_write(preview_path, lambda tmp: Path(tmp).write_bytes(thumb.data))
        elif thumb.format == rawpy.ThumbFormat.BITMAP:
            from PIL import Image

            atomic_write(
                preview_path,
                lambda tmp: Image.fromarray(thumb.data).save(
                    tmp, format="JPEG", quality=90
                ),
            )
        else:
            logger.warning(
                f"[gphoto2] unsupported thumbnail format {thumb.format!r} for "
                f"{raw_path.name}; no preview written"
            )
            return False

        logger.info(f"[gphoto2] embedded JPEG saved to {preview_path.name}")
        return True
    except Exception as exc:
        logger.warning(
            f"[gphoto2] failed to extract embedded JPEG from {raw_path.name}: {exc}"
        )
        return False


# Capture format (base.IMAGE_FORMATS, where the rule is stated) -> the PTP
# imageformat widget value. RAW+JPEG is the camera's "RAW": one .cr2, whose
# embedded JPEG is extracted as the preview. "RAW + L" is never set, because
# the camera then writes two files and capture collects one. The old name RAW
# reaches this map through normalise_image_format.
_IMAGE_FORMAT_MAP = {
    "JPEG":     "L",
    "RAW+JPEG": "RAW",
}
# The widget value for a format the map does not hold.
_IMAGE_FORMAT_DEFAULT = "L"
# The camera's widget value -> the format reported for it. A camera left in
# "RAW + L" (set on the body, or by an earlier build) is reported as RAW+JPEG,
# the format that keeps a raw master.
_IMAGE_FORMAT_REVERSE_MAP = {
    "L":       "JPEG",
    "RAW":     "RAW+JPEG",
    "RAW + L": "RAW+JPEG",
}


def _ptp_image_format(image_format):
    """The imageformat widget value for a capture format, old name included."""
    return _IMAGE_FORMAT_MAP.get(
        normalise_image_format(image_format), _IMAGE_FORMAT_DEFAULT
    )


def _set_imageformat(session, widget) -> bool:
    """Set the imageformat widget on `session` and record what it now holds.

    session.imageformat_set is the widget value this session last set
    successfully, or None when the camera's value is not known to be one
    Captua set: before the first set, and after a set that failed.
    """
    took = session._set_config("imageformat", widget)
    session.imageformat_set = widget if took else None
    return took


def _apply_format(session, camera_config, image_format) -> bool:
    """Write apply_dslr_config's format on `session`; False, with a warning logged, when the camera refuses it.

    A format is written only when it differs from the one the session last
    set; with no format in the configuration or `image_format`, the camera's
    value is left as it is.
    """
    fmt = getattr(camera_config, "image_format", None)
    if fmt is None:
        fmt = image_format
    if fmt is None:
        return True
    widget = _ptp_image_format(fmt)
    if widget == getattr(session, "imageformat_set", None) or _set_imageformat(session, widget):
        return True
    session._logger.warning(
        f"[gphoto2] {session._label}: the camera refused imageformat={widget!r} "
        "before a capture; the capture is taken in the format the camera holds"
    )
    return False


def _forget_imageformat_if_changed(session, held) -> None:
    """Drop the session's record of the format it set when a read shows another.

    A body whose format was changed on its own menu then has the stored
    format set again by the next capture.
    """
    known = getattr(session, "imageformat_set", None)
    if known is not None and held != known:
        session.imageformat_set = None
