# Version: 0.5.0

from dataclasses import dataclass, asdict
from typing import Optional, Tuple
import logging

subprocess_logger = logging.getLogger(__name__)
IMG_SIZES = {
    "low": (2312, 1736),      # ~4 MP, ~195 DPI for A4, 1379 pph - Preview only
    "medium": (3840, 2160),   # ~8 MP, ~350 DPI for A4, 883 pph - RECOMMENDED for production
    "high": (4624, 3472),     # 16 MP, ~420 DPI for A4, 474 pph - Special collections
}


@dataclass
class CameraConfig:
    """
    Configuration for a specific camera with all capture parameters.
    
    This allows each camera to have independent settings (orientation, white balance, etc.)
    and makes configurations easy to save/load from files or database.
    
    Default resolution is MEDIUM (3840x2160) which provides:
    - 350 DPI for A4 pages (exceeds 300 DPI archival standard)
    - 883 pages/hour throughput (meets 800 pph production target)
    - Optimal use of Raspberry Pi 5 ISP capacity
    
    For special collections requiring maximum quality, use HIGH (4624x3472):
    - 420 DPI for A4 pages
    - 474 pages/hour (slower but higher quality)
    - Pushes Pi 5 ISP to hardware limits
    """
    camera_index: int
    img_size: Tuple[int, int] = IMG_SIZES["medium"]
    vflip: bool = False
    hflip: bool = False
    awb: str = "indoor"  # auto, indoor, tungsten, fluorescent, etc. See https://www.raspberrypi.com/documentation/computers/camera_software.html#awb for all options
    timeout: int = 50  # Preview timeout in ms (needed for autofocus/auto-exposure)
    autofocus_on_capture: bool = True
    lens_position: Optional[float] = None  # Manual focus lens position in dioptres (overrides autofocus)
    # The lens position as the lens control's raw focus_absolute value (0 to
    # 4095 on the IMX519's motor), which the rpicam-still driver writes to
    # the control before the capture (capture.rpicam_lens). Never in
    # dioptres; picamera2 ignores it.
    focus_absolute: Optional[int] = None
    buffer_count: int = 2
    thumbnail: bool = False
    nopreview: bool = True
    quality: int = 93  # JPEG quality (1-100, default 93)
    encoding: str = "jpg"  # Options: jpg, png, bmp, rgb, yuv420
    raw: bool = False  # Capture RAW alongside JPEG
    denoise_frames: int = 10  # Number of frames to skip for temporal denoise warmup (Pi 5 feature, 0 to disable)
    zsl: bool = False  # Zero shutter lag mode (enables faster captures, may affect exposure)
    # Post-capture rotation applied to the saved file (degrees, clockwise).
    # 0 = landscape (default), 90 = portrait CW, 180 = upside-down, 270 = portrait CCW.
    rotate_deg: int = 0
    # Exposure and format fields for the camera-controlled backends.
    # gphoto2 uses all four; the CHDK backend reads iso, shutter_speed and
    # image_format ("JPEG" or "RAW", where RAW saves a .dng with the camera's
    # JPEG as its _preview.jpg; "RAW+JPEG" is refused) and ignores aperture;
    # picamera2/subprocess ignore all four.
    #
    # iso is the number printed in the camera's own ISO menu, not a real
    # sensitivity: gphoto2 writes it straight to the camera's iso PTP widget,
    # and the CHDK backend passes it to pychdk's shoot(market_iso=...), which
    # converts it to a real sv96 on the camera and requests a script exposure
    # override. Do not convert it here.
    iso: Optional[int] = None            # e.g. 400; None = camera default
    shutter_speed: Optional[str] = None  # e.g. "1/250" (PTP shutterspeed string)
    aperture: Optional[str] = None       # e.g. "5.6" (PTP aperture string)
    image_format: Optional[str] = None   # "JPEG" (default), "RAW" (.cr2, or .dng on CHDK), "RAW+JPEG"
    # The white balance preset as the camera names it ("Daylight"), from the
    # unit's exposure (capture.exposure); None leaves the camera's own. Only
    # gphoto2 sets it (the whitebalance widget). Not the Pi cameras' `awb`.
    white_balance: Optional[str] = None

    # Not a dataclass field (no annotation), so never in to_dict() or the
    # manifest. True when rotate_deg is the rotation resolved for the body at
    # camera_index when the request was read, rather than one the caller
    # named: a capture on a backend that identifies bodies at capture then
    # applies the rotation of the body that took the picture instead
    # (capture.service_files._capture_with_body_rotation). Set on the instance by
    # the page capture routes.
    rotation_from_body = False

    # Not dataclass fields either. Set by
    # capture.service_files._capture_with_body_rotation on a backend that
    # identifies bodies at capture: body_reported True once the backend has
    # reported, under the camera lock, the body that took the picture, and
    # body_id that body's registry id (its hardware id, or for a body with no
    # identity the id of the position it was taken at; None when it reported
    # neither). A colour card shot records body_id as its hardware_id.
    body_reported = False
    body_id = None

    # Not a dataclass field either, so never in to_dict() or a manifest. True
    # for a quick scan (capture.service.quick_scan_capture): the capture must
    # be taken in image_format ("JPEG") whatever the unit stores for the body,
    # and nothing is written to the stored format. A volume capture leaves it
    # False. CHDK and picamera2 take the format from the config on every
    # capture already; gphoto2 writes it under the camera lock and writes the
    # camera's own value back after the capture
    # (GPhoto2Backend._require_format_locked), or refuses before the shutter
    # (CaptureFormatUnavailableError). A file in another format is refused
    # afterwards (app.core.quick_scan.refuse_what_is_not_jpeg).
    image_format_required = False

    # Not a dataclass field either. True for a page, a retake and a colour
    # card shot (app.api.cameras_capture_records._capture_configs, app.core.colour_card): the
    # capture is taken only in the format stored for the body. gphoto2 sets
    # that format under the camera lock and refuses before the shutter
    # (CaptureFormatNotSetError) when the camera refuses it or when the body's
    # identity is ambiguous, so the format cannot be read. A test capture, the focus check and a
    # quick scan leave it False. CHDK and picamera2 take the format from the
    # config on every capture and ignore it.
    stored_format_required = False

    # Not a dataclass field either. The exposure settings (capture.exposure.
    # KEYS) whose value on the camera Captua could not read for this capture,
    # so their null in the record means "not known", not "left to the
    # camera". Only gphoto2 sets it (_record_held_exposure); CHDK and the Pi
    # cameras read nothing back and never name a setting here.
    exposure_unread = ()

    def to_dict(self):
        """Convert to dictionary for logging/serialization.

        white_balance is left out while it is None (no white balance chosen
        for the unit), so a capture's manifest record is as it was before the
        field existed until an administrator chooses one; focus_absolute is
        left out while it is None too, so only a capture taken at a position
        Captua set records it. exposure_unread is
        added, as a list, only when it names a setting, so a record with
        every setting read or left to the camera is as it was before the key
        existed; a record without it has nothing unread.
        """
        out = asdict(self)
        if out.get("white_balance") is None:
            out.pop("white_balance", None)
        if out.get("focus_absolute") is None:
            out.pop("focus_absolute", None)
        if self.exposure_unread:
            out["exposure_unread"] = list(self.exposure_unread)
        return out
    
    @classmethod
    def from_dict(cls, data: dict):
        """Create from dictionary (e.g., from JSON config file, or a capture record's `config`).

        A record's exposure_unread is put back on the instance, not passed
        to the constructor.
        """
        data = dict(data)
        unread = data.pop("exposure_unread", None)
        config = cls(**data)
        if unread:
            config.exposure_unread = list(unread)
        return config
    
    def __repr__(self):
        return f"CameraConfig(cam{self.camera_index}, {self.img_size[0]}x{self.img_size[1]}, awb={self.awb})"


# The rotations a body can be given (CameraRegistry.VALID_ORIENTATIONS).
_VALID_ROTATIONS = (0, 90, 180, 270)


def recorded_rotation(camera_config) -> Optional[int]:
    """The clockwise rotation, in degrees, recorded beside an image this config captured.

    One of 0, 90, 180, 270, the unit CameraConfig.rotate_deg and the
    registry's per-body `orientation` hold, or None for any other value,
    which capture.service_files._apply_rotation does not apply either. Recorded in the capture
    record's `files` entries, on RecordImage, and in an export's
    metadata.json, because a RAW master does not carry it in its own EXIF.
    """
    deg = getattr(camera_config, "rotate_deg", 0) or 0
    if type(deg) is not int:
        return None
    deg %= 360
    return deg if deg in _VALID_ROTATIONS else None


def save_camera_configs(filepath: str, configs: dict):
    """
    Save camera configurations to a JSON file.
    
    Args:
        filepath: Path to save the JSON file.
        configs: Dict mapping camera names/IDs to CameraConfig objects.
        
    Example:
        configs = {
            "left_camera": CameraConfig(camera_index=0, vflip=True),
            "right_camera": CameraConfig(camera_index=1, hflip=True)
        }
        save_camera_configs("camera_setup.json", configs)
    """
    import json
    data = {name: config.to_dict() for name, config in configs.items()}
    with open(filepath, 'w') as f:
        json.dump(data, f, indent=2)
    subprocess_logger.info(f"Saved camera configs to {filepath}")


def load_camera_configs(filepath: str) -> dict:
    """
    Load camera configurations from a JSON file.
    
    Args:
        filepath: Path to the JSON file.
        
    Returns:
        Dict mapping camera names/IDs to CameraConfig objects.
        
    Example:
        configs = load_camera_configs("camera_setup.json")
        path1, path2, capture_id, pair_id = dual_capture_image(
            "myproject",
            cam1_config=configs["left_camera"],
            cam2_config=configs["right_camera"],
            filename_index="co-ahr-con-t055-img_0001",
        )
    """
    import json
    with open(filepath, 'r') as f:
        data = json.load(f)
    configs = {name: CameraConfig.from_dict(cfg) for name, cfg in data.items()}
    subprocess_logger.info(f"Loaded {len(configs)} camera configs from {filepath}")
    return configs