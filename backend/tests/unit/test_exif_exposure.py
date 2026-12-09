"""NEH-503: the shutter speed and aperture a camera chose itself are taken from the captured file.

A DSLR in a mode that chooses its own exposure (P on a Canon EOS Rebel T7)
holds no shutter speed or aperture before the shutter, so the capture's
camera_settings row had neither. The file's EXIF has both (ExposureTime in
seconds, FNumber), and the row takes them where it has none. A value the row
already holds, chosen by the unit or held by the camera at the shutter, is
kept. The shutter speed is written as the camera names its choices: "1/60"
below 0.3 s, a decimal from there ("0.8", "1.3", "30").

The masters are a JPEG and a CR2 read the way a capture reads them
(_image_size_and_exif). A setting Captua could not read stays named in the
capture's exposure_unread (NEH-486), which the row never held.

Run with: python -m pytest tests/unit/test_exif_exposure.py

Version: 0.5.0
"""

import io
import types

import pytest

from capture.camera import CameraConfig

from .test_focal_length_warnings import _cr2_bytes

EXPOSURE_TIME = 0x829A
F_NUMBER = 0x829D


def _jpeg_bytes(exposure=None, f_number=None):
    from PIL import Image
    from PIL.TiffImagePlugin import IFDRational
    exif = Image.Exif()
    exif[0x010F] = "Canon"
    sub = exif.get_ifd(0x8769)
    if exposure is not None:
        sub[EXPOSURE_TIME] = IFDRational(*exposure)
    if f_number is not None:
        sub[F_NUMBER] = IFDRational(*f_number)
    buf = io.BytesIO()
    Image.new("RGB", (8, 6)).save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def _master(tmp_path, kind, exposure=None, f_number=None):
    if kind == "jpeg":
        path = tmp_path / "IMG_0001.jpg"
        path.write_bytes(_jpeg_bytes(exposure, f_number))
    else:
        path = tmp_path / "IMG_0001.CR2"
        rationals = {}
        if exposure is not None:
            rationals[EXPOSURE_TIME] = exposure
        if f_number is not None:
            rationals[F_NUMBER] = f_number
        path.write_bytes(_cr2_bytes(None, rationals=rationals))
    return path


class _Db:
    def __init__(self):
        self.rows = []

    def add(self, row):
        self.rows.append(row)


def _settings_row(monkeypatch, path, config):
    """The CameraSettings row _add_capture_settings writes for `path`, taken with `config`."""
    import capture.service as capture_service
    from app.api.cameras_capture_records import _add_capture_settings, _image_size_and_exif
    from app.models.camera import CameraSettings

    monkeypatch.setattr(capture_service, "camera_model", lambda idx: None)
    _w, _h, exif_dict = _image_size_and_exif(path)
    db = _Db()
    _add_capture_settings(db, types.SimpleNamespace(id=1), config, exif_dict, path)
    (row,) = [r for r in db.rows if isinstance(r, CameraSettings)]
    return row


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["jpeg", "cr2"])
def test_a_row_takes_the_exposure_the_camera_chose_from_the_file(monkeypatch, tmp_path, kind):
    path = _master(tmp_path, kind, exposure=(1, 60), f_number=(56, 10))

    row = _settings_row(monkeypatch, path, CameraConfig(camera_index=0))

    assert (row.shutter_speed, row.aperture) == ("1/60", 5.6)


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["jpeg", "cr2"])
def test_a_value_the_row_holds_is_kept(monkeypatch, tmp_path, kind):
    path = _master(tmp_path, kind, exposure=(1, 60), f_number=(56, 10))
    config = CameraConfig(camera_index=0, shutter_speed="1/125", aperture="8")

    row = _settings_row(monkeypatch, path, config)

    assert (row.shutter_speed, row.aperture) == ("1/125", 8.0)


@pytest.mark.unit
def test_each_setting_is_filled_alone(monkeypatch, tmp_path):
    path = _master(tmp_path, "jpeg", exposure=(1, 60), f_number=(56, 10))

    row = _settings_row(monkeypatch, path, CameraConfig(camera_index=0, shutter_speed="1/125"))

    assert (row.shutter_speed, row.aperture) == ("1/125", 5.6)


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["jpeg", "cr2"])
def test_a_file_without_the_tags_leaves_the_row_empty(monkeypatch, tmp_path, kind):
    path = _master(tmp_path, kind)

    row = _settings_row(monkeypatch, path, CameraConfig(camera_index=0))

    assert (row.shutter_speed, row.aperture) == (None, None)


@pytest.mark.unit
def test_an_unread_setting_stays_named_in_the_capture_record(monkeypatch, tmp_path):
    path = _master(tmp_path, "jpeg", exposure=(1, 60), f_number=(56, 10))
    config = CameraConfig(camera_index=0)
    config.exposure_unread = ["shutter_speed", "aperture"]
    before = config.to_dict()

    row = _settings_row(monkeypatch, path, config)

    assert row.shutter_speed == "1/60"
    assert config.to_dict() == before
    assert before["exposure_unread"] == ["shutter_speed", "aperture"]


@pytest.mark.unit
@pytest.mark.parametrize("text, named", [
    ("0.016666666666666666", "1/60"),
    ("0.008", "1/125"),
    ("0.00025", "1/4000"),
    ("0.25", "1/4"),
    ("0.3333333333333333", "0.3"),
    ("0.8", "0.8"),
    ("1.0", "1"),
    ("1.3", "1.3"),
    ("30.0", "30"),
    ("0", None),
    ("-1", None),
    ("nan", None),
    ("junk", None),
    (None, None),
])
def test_an_exposure_time_is_named_as_the_camera_names_its_choices(text, named):
    from app.core.unit_exposure import exif_exposure_columns

    assert exif_exposure_columns({"ExposureTime": text})["shutter_speed"] == named


@pytest.mark.unit
@pytest.mark.parametrize("text, number", [("5.6", 5.6), ("8.0", 8.0), ("0", None), ("junk", None), (None, None)])
def test_an_f_number_is_the_aperture(text, number):
    from app.core.unit_exposure import exif_exposure_columns

    assert exif_exposure_columns({"FNumber": text})["aperture"] == number
