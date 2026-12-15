"""
This module holds what the capture service does with the files a capture
wrote: their names (image_filename), the paths a backend reports
(_capture_paths, _image_of), the clockwise rotation recorded in a JPEG's
EXIF Orientation tag (_apply_rotation, _rotate_capture_files), and the
capture that reads the rotation of the body that took the picture
(_capture_with_body_rotation).

Its tests are in backend/tests/unit (test_master_orientation.py,
test_capture_contract_naming.py, test_test_capture_route.py,
test_colour_card_body_used.py); run them with pytest from backend/.

Version: 0.5.0
"""

from pathlib import Path

from .utils import atomic_write
from .service_log import subprocess_logger

from app.core.paths import is_raw_suffix, preview_sidecar_of


# EXIF Orientation tag values for clockwise rotations.
# The pixel data is never modified; viewers that honour EXIF display the page upright.
_EXIF_ORIENTATION_FOR_DEG = {
    90: 6,    # 90 deg CW  > EXIF "rotated 90 CW"
    180: 3,   # 180 deg    > EXIF "rotated 180"
    270: 8,   # 270 deg CW > EXIF "rotated 90 CCW"
}

# The EXIF Orientation tag, 0x0112 = 274 decimal.
_EXIF_ORIENTATION_TAG = 0x0112


def _apply_rotation(file_path: Path, rotate_deg: int) -> None:
    """Record a clockwise rotation losslessly in a JPEG's EXIF Orientation tag.

    Applies to a JPEG master and to a RAW master's `_preview.jpg`: the pixel
    data is never re-encoded, only the orientation tag is set. A RAW master
    (`.cr2`, `.dng`, `.raw`) is a preservation master and is left as the
    camera wrote it; piexif can insert only into a JPEG in any case. Its
    rotation is recorded beside it instead
    (capture.camera.recorded_rotation). Skips 0 deg
    and every file that is not a JPEG, silently.
    """
    deg = rotate_deg % 360
    if deg == 0:
        return

    exif_val = _EXIF_ORIENTATION_FOR_DEG.get(deg)
    if exif_val is None:
        return
    if file_path.suffix.lower() not in (".jpg", ".jpeg"):
        return

    try:
        import piexif
        exif_dict = piexif.load(str(file_path))
        exif_dict["0th"][_EXIF_ORIENTATION_TAG] = exif_val
        exif_bytes = piexif.dump(exif_dict)
        # Durable: write the tag into a temp copy, then atomically replace the file
        atomic_write(file_path, lambda tmp: piexif.insert(exif_bytes, str(file_path), tmp))
    except Exception as e:
        # piexif raises some errors with no message (InvalidImageDataError), so name the type.
        subprocess_logger.warning(
            f"Could not set EXIF orientation on {file_path.name}: {type(e).__name__}: {e}")


def _capture_paths(actual_path) -> list[Path]:
    """Every file a backend reports for one capture, as Paths.

    A multi-format capture (Picamera2Backend with raw) reports a
    (jpeg_path, raw_path) tuple; each element is a file, and the tuple's
    string form names none.
    """
    if isinstance(actual_path, (tuple, list)):
        return [Path(str(p)) for p in actual_path]
    return [Path(str(actual_path))]


def _image_of(actual_path) -> str:
    """The path a capture's callers record as its image: the JPEG of a multi-format capture.

    A multi-format capture reports (jpeg_path, raw_path). The JPEG is the
    record's image and the raw file its sidecar, found again from the JPEG by
    app.core.paths.raw_sidecar_of, so the tuple goes no further than the
    manifest record and single_capture_image and dual_capture_image hand
    their callers one path (NEH-261).
    """
    return str(_capture_paths(actual_path)[0])


def _rotate_capture_files(paths: list[Path], rotate_deg: int) -> None:
    """Record rotate_deg on every JPEG of a capture.

    Each JPEG master gets the tag, and so does the `_preview.jpg` extracted
    from a RAW master. The RAW master itself is passed to _apply_rotation
    too, which leaves it as the camera wrote it.
    """
    if not rotate_deg:
        return
    for p in paths:
        _apply_rotation(p, rotate_deg)
        preview = preview_sidecar_of(p)
        if is_raw_suffix(p) and preview.exists():
            _apply_rotation(preview, rotate_deg)


def image_filename(
    camera_index: int,
    index: str,
    img_size: tuple = None,
    image_encoding: str = "jpg") -> str:
    """
    The file name of one camera's image of a capture event.

    Examples:
        - co-ahr-con-t055-img_0001_c1.jpg  (index "co-ahr-con-t055-img_0001")
        - co-ahr-con-t055-img_0001_c1_4624x3472.jpg  (with resolution)

    Args:
        camera_index (int): The camera index, appended as `_c<n>` on every capture.
        index (str): The event's filename index (capture_filename_index). Required:
            there is no timestamp fallback (exchange contract 1.1, section 3).
        img_size (tuple): The image size as (width, height), appended when given.
        image_encoding (str): The file suffix requested from the backend.
    Returns:
        str: The generated image filename.
    """
    if not index:
        raise ValueError("A capture's file name needs a filename index")

    filename = f"{index}_c{camera_index}"

    if img_size:
        width, height = img_size
        filename += f"_{width}x{height}"

    filename += image_encoding if image_encoding.startswith('.') else f".{image_encoding}"
    return filename


def _capture_with_body_rotation(backend, output_path, camera_config, *args, **kwargs):
    """Capture through backend.capture_image, with the rotation of the body that took the picture.

    For a page capture whose camera_config has rotation_from_body True (its
    rotate_deg was resolved for the body at the index when the request was
    read, not named by the caller; CameraConfig.rotation_from_body), and for
    every colour card shot and test capture. *args and **kwargs are passed
    to backend.capture_image as given.

    A backend that tells bodies apart (its class sets
    identifies_bodies_at_capture = True: gphoto2, CHDK) calls body_identified
    under the camera lock with the hardware id of the body it holds, or None
    and the registry id of the position when it cannot identify the body.
    The rotation is read there (project_manager.body_rotation, which states
    the rule) and set on camera_config, so the EXIF tag, the manifest record
    and the caller's row all carry it. The body's registry id is set there
    too (CameraConfig.body_reported, body_id): its hardware id, or the
    position's id for a body with no identity. A capture that returns without
    reporting a body is given the rotation of an unknown body, 90. The
    rotation resolved before the lock is never kept on these backends: a
    rescan in between can have put another body at the index (NEH-404).

    Any other backend (picamera2, subprocess) has fixed bodies at fixed
    indices, and camera_config keeps the rotation it was built with.
    """
    # The class, not the instance: getattr on a mock instance is truthy.
    if getattr(type(backend), "identifies_bodies_at_capture", False) is not True:
        return backend.capture_image(output_path, camera_config, *args, **kwargs)

    from .project_manager import body_rotation

    reported = []

    def body_identified(hardware_id, position_id=None):
        camera_config.rotate_deg = body_rotation(hardware_id, position_id)
        camera_config.body_reported = True
        camera_config.body_id = hardware_id or position_id
        reported.append(hardware_id)
        subprocess_logger.info(
            f"Camera {camera_config.camera_index}: rotate_deg={camera_config.rotate_deg} "
            f"for the body that took the picture "
            f"({hardware_id or f'identity unknown, position {position_id}'})"
        )

    result = backend.capture_image(
        output_path, camera_config, *args, body_identified=body_identified, **kwargs
    )
    if not reported:
        body_identified(None)
    return result
