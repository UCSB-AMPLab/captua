"""NEH-302: each capture's focal length is stored, and a camera whose zoom moved is flagged.

This suite pins the reading of FocalLength from a master's EXIF (a JPEG, a
CR2 read as the TIFF it is, a DNG through its preview), its storage on the
image's camera_settings row and on its exif_data row, which a CR2 master
has as a JPEG master does, and the two warnings drawn from it: the two
images of a pair taken at focal lengths 2 mm or more apart, and a camera
2 mm or more from its value at the start of the volume, counted from the
operator's last confirmation of the cameras' pages. A 1 mm difference is
never a warning, and a missing value never raises one. A new warning opens
a notice that refuses the volume's next capture with 409
focal_length_notice_open until an operator dismisses it; one dismissal
covers a camera until its focal length changes again.

No camera is attached: the capture routes are given fakes that write small
JPEGs, or CR2s, with the focal length each test names.

Run with: python -m pytest tests/unit/test_focal_length_warnings.py

Version: 0.5.0
"""

import io
import struct
from datetime import datetime, timedelta, timezone

import pytest

import capture.service as capture_service
import capture.project_manager as project_manager_module


# ---------------------------------------------------------------------------
# Files with EXIF
# ---------------------------------------------------------------------------

def _jpeg_bytes(focal=None):
    from PIL import Image
    img = Image.new("RGB", (8, 6))
    exif = Image.Exif()
    exif[0x010F] = "Canon"
    if focal is not None:
        exif.get_ifd(0x8769)[0x920A] = float(focal)
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def _cr2_bytes(focal=(23, 1), width=4, height=2, rationals=None):
    """A minimal CR2: the TIFF header with Canon's "CR" marker at byte 8 and
    IFD0 at byte 16, an uncompressed RGB strip, and an Exif sub-IFD holding
    FocalLength (a RATIONAL) when `focal` is given, and each further
    RATIONAL in `rationals` ({tag: (numerator, denominator)})."""
    pixels = bytes(width * height * 3)
    make = b"Canon\x00"

    def short(v):
        return struct.pack("<HH", v, 0)

    def long(v):
        return struct.pack("<I", v)

    sub = dict(rationals or {})
    if focal:
        sub[0x920A] = focal
    sub = sorted(sub.items())
    n0 = 11
    ifd0_at = 16
    exif_at = ifd0_at + 2 + n0 * 12 + 4
    nx = len(sub)
    bps_at = exif_at + 2 + nx * 12 + 4
    bps = struct.pack("<HHH", 8, 8, 8)
    make_at = bps_at + len(bps)
    rat_at = make_at + len(make)
    rat = b"".join(struct.pack("<II", *value) for _tag, value in sub)
    strip_at = rat_at + len(rat)
    entries = [
        (256, 3, 1, short(width)), (257, 3, 1, short(height)), (258, 3, 3, long(bps_at)),
        (259, 3, 1, short(1)), (262, 3, 1, short(2)), (271, 2, len(make), long(make_at)),
        (273, 4, 1, long(strip_at)), (277, 3, 1, short(3)), (278, 3, 1, short(height)),
        (279, 4, 1, long(len(pixels))), (0x8769, 4, 1, long(exif_at)),
    ]
    out = b"II*\x00" + long(ifd0_at) + b"CR\x02\x00" + long(0)
    out += struct.pack("<H", n0) + b"".join(struct.pack("<HHI", t, ty, c) + v for t, ty, c, v in entries) + long(0)
    out += struct.pack("<H", nx)
    for i, (tag, _value) in enumerate(sub):
        out += struct.pack("<HHI", tag, 5, 1) + long(rat_at + 8 * i)
    out += long(0)
    return out + bps + make + rat + pixels


@pytest.mark.unit
def test_a_jpegs_focal_length_is_read_in_millimetres(tmp_path):
    from app.core.focal_length import read_focal_length
    path = tmp_path / "a.jpg"
    path.write_bytes(_jpeg_bytes(27))
    assert read_focal_length(path) == 27.0


@pytest.mark.unit
def test_a_cr2s_focal_length_is_read_from_its_exif_sub_ifd(tmp_path):
    from PIL import Image
    from app.core.focal_length import read_focal_length
    path = tmp_path / "IMG_0001.CR2"
    path.write_bytes(_cr2_bytes((23, 1)))
    # What _image_size_and_exif relies on: PIL opens a CR2 as a TIFF, which has no _getexif.
    with Image.open(path) as img:
        assert img.format == "TIFF"
        assert not hasattr(img, "_getexif")
    assert read_focal_length(path) == 23.0


@pytest.mark.unit
def test_a_dngs_focal_length_is_read_from_its_preview(tmp_path):
    from app.core.focal_length import read_focal_length
    from app.core.paths import preview_sidecar_of
    master = tmp_path / "IMG_0002.dng"
    master.write_bytes(b"not read")
    preview_sidecar_of(master).write_bytes(_jpeg_bytes(18))
    assert read_focal_length(master) == 18.0


@pytest.mark.unit
@pytest.mark.parametrize("content", [None, _jpeg_bytes(None), _cr2_bytes(None), _jpeg_bytes(0), b"junk"],
                         ids=["no-file", "jpeg-no-tag", "cr2-no-tag", "zero", "unreadable"])
def test_a_missing_or_unusable_focal_length_is_none(tmp_path, content):
    from app.core.focal_length import read_focal_length
    path = tmp_path / "x.jpg"
    if content is not None:
        path.write_bytes(content)
    assert read_focal_length(path) is None


@pytest.mark.unit
def test_the_registry_gives_when_the_pair_was_confirmed(tmp_path, monkeypatch):
    from capture.camera_registry import CameraRegistry
    registry = CameraRegistry.__new__(CameraRegistry)
    registry.cameras = {"cameras": {}, "confirmed_pair": {
        "left": "a", "right": "b", "confirmed_at": "2026-12-01T10:00:00+00:00"}}
    assert registry.get_confirmed_pair_at() == datetime(2026, 12, 1, 10, tzinfo=timezone.utc)
    registry.cameras = {"cameras": {}, "confirmed_pair": {"left": "a", "right": "b", "confirmed_at": "?"}}
    assert registry.get_confirmed_pair_at() is None
    registry.cameras = {"cameras": {}}
    assert registry.get_confirmed_pair_at() is None


# ---------------------------------------------------------------------------
# The capture routes
# ---------------------------------------------------------------------------

def _user(username, role):
    from app.models.user import User
    return User(username=username, email=f"{username}@example.com",
                hashed_password="x", role=role, is_active=True)


def _client_as(client, username, role):
    from app.main import app
    from app.api.auth import get_current_user
    app.dependency_overrides[get_current_user] = lambda: _user(username, role)
    return client


class _Rig:
    """Fake cameras: each capture writes JPEGs with the focal lengths set for camera 0 and 1."""

    def __init__(self, monkeypatch, tmp_path):
        self.tmp = tmp_path
        self.focal = {0: None, 1: None}
        self.cr2 = False
        self.n = 0
        self.confirmed_at = None
        rig = self

        def write(index):
            rig.n += 1
            if rig.cr2:
                path = tmp_path / f"cap_{rig.n}_c{index}.cr2"
                focal = rig.focal[index]
                path.write_bytes(_cr2_bytes((focal, 1) if focal is not None else None))
            else:
                path = tmp_path / f"cap_{rig.n}_c{index}.jpg"
                path.write_bytes(_jpeg_bytes(rig.focal[index]))
            return str(path)

        def fake_config(camera_index, resolution="high", registry=None):
            return {"camera_index": camera_index, "rotate_deg": 0}, "hw"

        def fake_single(project_name, camera_config, check_camera=False, include_resolution=False,
                        volume_name=None, stem=None, filename_index=None, root=None):
            return write(camera_config.camera_index), f"cap-{rig.n}", None

        def fake_dual(project_name, cam1_config, cam2_config, check_camera=False, include_resolution=False,
                      stagger_ms=0, volume_name=None, stem=None, filename_index=None, root=None, roles=None):
            a, b = write(cam1_config.camera_index), write(cam2_config.camera_index)
            return a, b, f"cap-{rig.n}", f"pair-{rig.n}"

        from app.api import cameras_capture as cameras_api
        monkeypatch.setattr(capture_service, "is_camera_connected", lambda idx: True)
        monkeypatch.setattr(capture_service, "single_capture_image", fake_single)
        monkeypatch.setattr(capture_service, "dual_capture_image", fake_dual)
        monkeypatch.setattr(capture_service, "camera_model", lambda idx: None)
        monkeypatch.setattr(cameras_api, "_refuse_a_capture_while_camera_setup_is_needed", lambda: None)
        monkeypatch.setattr(cameras_api, "_refuse_a_capture_while_a_lens_reads_af", lambda indices, allowed: None)
        monkeypatch.setattr(cameras_api, "_setup_confirmed_at", lambda: rig.confirmed_at)
        monkeypatch.setattr(project_manager_module, "default_camera_config_from_registry", fake_config)


@pytest.fixture
def rig(monkeypatch, tmp_path):
    return _Rig(monkeypatch, tmp_path)


@pytest.fixture
def volume(db_session, test_project):
    from app.models.volume import Volume
    v = Volume(name="V", project_id=test_project.id, filename_stem="co-test-v")
    db_session.add(v)
    db_session.commit()
    return v


@pytest.fixture
def api(client):
    return _client_as(client, "op", "operator")


def _dual(api, project, volume, rig, cam0, cam1, **extra):
    rig.focal = {0: cam0, 1: cam1}
    return api.post("/cameras/capture/dual", json={
        "project_name": project.name, "volume_id": volume.id, "left_camera_index": 0, **extra})


def _single(api, project, volume, rig, focal, **extra):
    rig.focal = {0: focal, 1: None}
    return api.post("/cameras/capture", json={
        "project_name": project.name, "camera_index": 0, "volume_id": volume.id, **extra})


def _ok(resp):
    assert resp.status_code == 200, resp.text
    assert resp.json()["success"], resp.json()
    return resp.json()["record_id"]


def _record(db_session, record_id):
    from app.models.record import Record
    db_session.expire_all()
    return db_session.get(Record, record_id)


def _notice(api, volume):
    resp = api.get("/cameras/focal-length-notice", params={"volume_id": volume.id})
    assert resp.status_code == 200, resp.text
    return resp.json()["notice"]


def _dismiss(api, volume):
    resp = api.post("/cameras/focal-length-notice/dismiss", json={"volume_id": volume.id})
    assert resp.status_code == 200, resp.text
    return resp.json()["dismissed"]


@pytest.mark.unit
def test_a_dual_capture_stores_each_images_focal_length(api, db_session, test_project, volume, rig):
    from app.models.camera import CameraSettings
    from app.models.record import ExifData, RecordImage
    rid = _ok(_dual(api, test_project, volume, rig, 21, 22))
    rows = (db_session.query(RecordImage.role, CameraSettings.focal_length, ExifData.focal_length)
            .join(CameraSettings, CameraSettings.record_image_id == RecordImage.id)
            .join(ExifData, ExifData.record_image_id == RecordImage.id)
            .filter(RecordImage.record_id == rid).all())
    assert sorted(rows) == [("left", 21.0, "21"), ("right", 22.0, "22")]


@pytest.mark.unit
def test_a_cr2s_exif_is_read_from_its_ifd0_and_exif_sub_ifd(tmp_path):
    from app.api.cameras_capture_records import _image_size_and_exif
    path = tmp_path / "IMG_0001.CR2"
    path.write_bytes(_cr2_bytes((23, 1)))
    width, height, exif = _image_size_and_exif(path)
    assert (width, height) == (4, 2)
    assert exif["Make"] == "Canon"
    assert exif["FocalLength"] == "23.0"


def _exif_with_binary(fmt):
    """An 8x6 image in `fmt` whose EXIF holds a 9,000-byte XMLPacket in IFD0
    and, where PIL writes the Exif sub-IFD (a JPEG), a 50,000-byte MakerNote
    and a 4-byte ExifVersion: the large binary values a Canon CR2 carries,
    and a small one."""
    from PIL import Image
    exif = Image.Exif()
    exif[0x010F] = "Canon"
    exif[0x02BC] = b"<x/>" * 2250
    exif.get_ifd(0x8769)[0x927C] = b"\x01" * 50000
    exif.get_ifd(0x8769)[0x9000] = b"0231"
    buf = io.BytesIO()
    Image.new("RGB", (8, 6)).save(buf, fmt, exif=exif)
    return buf.getvalue()


@pytest.mark.unit
@pytest.mark.parametrize("name, fmt", [("IMG_0001.CR2", "TIFF"), ("IMG_0001.jpg", "JPEG")])
def test_a_large_binary_exif_value_is_recorded_by_its_length(tmp_path, name, fmt):
    from app.api.cameras_capture_records import _image_size_and_exif
    path = tmp_path / name
    path.write_bytes(_exif_with_binary(fmt))
    _w, _h, exif = _image_size_and_exif(path)
    assert exif["Make"] == "Canon"
    assert exif["XMLPacket"] == "<binary, 9000 bytes>"
    if fmt == "JPEG":
        assert exif["MakerNote"] == "<binary, 50000 bytes>"
        assert exif["ExifVersion"] == str(b"0231")
    assert len(str(exif)) < 1000


@pytest.mark.unit
@pytest.mark.parametrize("focal, stored", [(24, "24"), (None, None)])
def test_a_cr2_capture_stores_an_exif_row(api, db_session, test_project, volume, rig, focal, stored):
    from app.models.camera import CameraSettings
    from app.models.record import ExifData, RecordImage
    rig.cr2 = True
    rid = _ok(_single(api, test_project, volume, rig, focal))
    rows = (db_session.query(CameraSettings.focal_length, ExifData.focal_length, ExifData.raw_exif)
            .join(RecordImage, RecordImage.id == CameraSettings.record_image_id)
            .join(ExifData, ExifData.record_image_id == RecordImage.id)
            .filter(RecordImage.record_id == rid).all())
    assert [(cs, ex) for cs, ex, _raw in rows] == [(float(focal) if focal else None, stored)]
    assert "'Make': 'Canon'" in rows[0][2]


@pytest.mark.unit
def test_a_pair_2_mm_apart_is_flagged_and_holds_the_next_capture(api, db_session, test_project, volume, rig):
    rid = _ok(_dual(api, test_project, volume, rig, 21, 18))
    assert _record(db_session, rid).focal_length_warnings == [{"kind": "pair", "left": 21, "right": 18}]

    notice = _notice(api, volume)
    assert notice["record_id"] == rid
    assert notice["warnings"][0]["kind"] == "pair"

    refused = _dual(api, test_project, volume, rig, 21, 18)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "focal_length_notice_open"
    refused_single = _single(api, test_project, volume, rig, 21)
    assert refused_single.status_code == 409
    # A retake of the flagged record is held too.
    assert _dual(api, test_project, volume, rig, 21, 21, record_id=rid).status_code == 409

    assert _dismiss(api, volume) == 1
    assert _notice(api, volume) is None
    # The flag stays after the dismissal.
    assert _record(db_session, rid).focal_length_warnings == [{"kind": "pair", "left": 21, "right": 18}]


@pytest.mark.unit
def test_a_pair_1_mm_apart_is_never_flagged(api, db_session, test_project, volume, rig):
    for _ in range(3):
        rid = _ok(_dual(api, test_project, volume, rig, 33, 32))
        assert _record(db_session, rid).focal_length_warnings is None
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_one_dismissal_covers_a_volume_captured_at_two_zooms(api, db_session, test_project, volume, rig):
    _ok(_dual(api, test_project, volume, rig, 30, 18))
    _dismiss(api, volume)
    for _ in range(3):
        rid = _ok(_dual(api, test_project, volume, rig, 30, 18))
        record = _record(db_session, rid)
        # Flagged, without a new notice.
        assert record.focal_length_warnings == [{"kind": "pair", "left": 30, "right": 18}]
        assert record.focal_length_notice_at is None
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_a_camera_moved_since_the_start_of_the_volume_is_flagged(api, db_session, test_project, volume, rig):
    _ok(_dual(api, test_project, volume, rig, 21, 21))
    _ok(_dual(api, test_project, volume, rig, 21, 22))
    assert _notice(api, volume) is None

    rid = _ok(_dual(api, test_project, volume, rig, 21, 23))
    assert _record(db_session, rid).focal_length_warnings == [
        {"kind": "pair", "left": 21, "right": 23},
        {"kind": "volume", "role": "right", "start": 21, "now": 23},
    ]
    assert _notice(api, volume)["record_id"] == rid
    _dismiss(api, volume)

    # Unchanged since the dismissal: no new notice.
    _ok(_dual(api, test_project, volume, rig, 21, 23))
    assert _notice(api, volume) is None

    # Back at the start, and then moved again: a new notice.
    back = _ok(_dual(api, test_project, volume, rig, 21, 21))
    assert _record(db_session, back).focal_length_warnings is None
    again = _ok(_dual(api, test_project, volume, rig, 21, 23))
    assert _notice(api, volume)["record_id"] == again


@pytest.mark.unit
def test_a_camera_that_keeps_moving_is_noticed_again(api, db_session, test_project, volume, rig):
    _ok(_dual(api, test_project, volume, rig, 21, 21))
    _ok(_dual(api, test_project, volume, rig, 21, 23))
    _dismiss(api, volume)
    rid = _ok(_dual(api, test_project, volume, rig, 21, 25))
    assert _notice(api, volume)["record_id"] == rid


@pytest.mark.unit
def test_the_start_is_counted_from_the_last_set_up_confirmation(api, db_session, test_project, volume, rig):
    from app.models.record import RecordImage
    _ok(_dual(api, test_project, volume, rig, 18, 18))
    # The operator confirms the cameras' pages after that capture.
    rig.confirmed_at = datetime.now(timezone.utc) + timedelta(seconds=1)
    db_session.query(RecordImage).update({RecordImage.created_at: datetime.now(timezone.utc) - timedelta(hours=1)})
    db_session.commit()
    rid = _ok(_dual(api, test_project, volume, rig, 24, 24))
    # 24 is the new start: no drift from the 18 taken before the confirmation.
    assert _record(db_session, rid).focal_length_warnings is None
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_a_missing_focal_length_never_warns(api, db_session, test_project, volume, rig):
    _ok(_dual(api, test_project, volume, rig, None, None))
    rid = _ok(_dual(api, test_project, volume, rig, 21, None))
    assert _record(db_session, rid).focal_length_warnings is None
    rid = _ok(_dual(api, test_project, volume, rig, None, 30))
    assert _record(db_session, rid).focal_length_warnings is None
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_a_single_camera_moved_since_the_start_is_flagged(api, db_session, test_project, volume, rig):
    _ok(_single(api, test_project, volume, rig, 35))
    _ok(_single(api, test_project, volume, rig, 36))
    rid = _ok(_single(api, test_project, volume, rig, 40))
    assert _record(db_session, rid).focal_length_warnings == [
        {"kind": "volume", "role": "single", "start": 35, "now": 40}]
    assert _single(api, test_project, volume, rig, 40).status_code == 409


@pytest.mark.unit
def test_the_volume_view_reads_the_flag(api, db_session, test_project, volume, rig):
    rid = _ok(_dual(api, test_project, volume, rig, 30, 18))
    resp = api.get(f"/records/{rid}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["focal_length_warnings"] == [{"kind": "pair", "left": 30, "right": 18}]


@pytest.mark.unit
def test_a_reviewer_may_read_but_not_dismiss(client, api, db_session, test_project, volume, rig):
    _ok(_dual(api, test_project, volume, rig, 30, 18))
    reviewer = _client_as(client, "rev", "reviewer")
    assert _notice(reviewer, volume) is not None
    resp = reviewer.post("/cameras/focal-length-notice/dismiss", json={"volume_id": volume.id})
    assert resp.status_code == 403
    assert _notice(reviewer, volume) is not None


@pytest.mark.unit
def test_a_dismissal_names_who_and_when(api, db_session, test_project, volume, rig):
    rid = _ok(_dual(api, test_project, volume, rig, 30, 18))
    _dismiss(api, volume)
    record = _record(db_session, rid)
    assert record.focal_length_dismissed_by == "op"
    assert record.focal_length_dismissed_at is not None
    assert _dismiss(api, volume) == 0
