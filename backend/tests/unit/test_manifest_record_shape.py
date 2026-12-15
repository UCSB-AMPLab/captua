"""This suite pins the capture record generate_manifest_record builds: the
roles it assigns when none are given, the files entries for a plain master,
a RAW master with and without its preview sidecar, and a JPEG plus raw buffer
pair, their order, the cameras entries with metadata looked up by camera
index, and the timing dictionary. Paths, camera configurations and roles of
different lengths are refused before any file is read.

Version: 0.5.0
"""

import hashlib

import pytest

from capture.camera import CameraConfig
from capture.manifestHandler import generate_manifest_record


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _files(record):
    return [
        (f.role, f.relative_path, f.bytes, f.mimetype, f.sha256, f.rotate_deg)
        for f in record.files
    ]


@pytest.mark.unit
@pytest.mark.parametrize(
    "n, roles",
    [(1, ["single"]), (2, ["left", "right"]), (3, ["cam0", "cam1", "cam2"])],
)
def test_default_roles(tmp_path, n, roles):
    paths = [_file(tmp_path / f"a{i}.jpg", b"x" * (i + 1)) for i in range(n)]
    configs = [CameraConfig(camera_index=i) for i in range(n)]
    record = generate_manifest_record("p", paths, configs, project_root=tmp_path)
    assert [f.role for f in record.files] == roles
    assert record.timing == {}
    assert record.pair_id is None
    assert record.project_name == "p"


@pytest.mark.unit
def test_every_kind_of_file_entry(tmp_path):
    # camera 0: a JPEG plus raw buffer pair, the raw with a preview sidecar
    jpeg = _file(tmp_path / "images" / "main" / "f1.jpg", b"jpeg")
    raw = _file(tmp_path / "images" / "main" / "f1.CR2", b"rawbytes")
    raw_prev = _file(tmp_path / "images" / "main" / "f1_preview.jpg", b"prev")
    # camera 1: a RAW master outside the project root, with its sidecar
    outside = tmp_path.parent / (tmp_path.name + "-out")
    master = _file(outside / "f2.cr2", b"master!")
    master_prev = _file(outside / "f2_preview.jpg", b"pv")
    # camera 2: a JPEG pair whose raw buffer has no sidecar
    jpeg3 = _file(tmp_path / "x" / "f3.png", b"png")
    raw3 = _file(tmp_path / "x" / "f3.raw", b"r")
    # camera 3: a RAW master with no sidecar
    master4 = _file(tmp_path / "f4.NEF", b"nef")

    c0 = CameraConfig(camera_index=0, rotate_deg=90)
    c1 = CameraConfig(camera_index=1, rotate_deg=450)
    c2 = CameraConfig(camera_index=2, encoding="png", rotate_deg=45)
    c3 = CameraConfig(camera_index=3)

    record = generate_manifest_record(
        "proj",
        [(jpeg, raw), master, (jpeg3, raw3), master4],
        [c0, c1, c2, c3],
        times=[1.5, 2.5],
        pair_id="pair-1",
        stagger=0,
        roles=["left", "right", "cam2", "cam3"],
        metadata_by_index={1: {"ExposureTime": 10}, 3: {"x": 1}},
        project_root=tmp_path,
    )

    assert _files(record) == [
        ("left", "images/main/f1.jpg", 4, "image/jpg", _sha(b"jpeg"), 90),
        ("left_raw", "images/main/f1.CR2", 8, "application/octet-stream", _sha(b"rawbytes"), 90),
        ("left_preview", "images/main/f1_preview.jpg", 4, "image/jpeg", _sha(b"prev"), 90),
        ("right", "images/main/f2.cr2", 7, "image/x-canon-cr2", _sha(b"master!"), 90),
        ("right_preview", "images/main/f2_preview.jpg", 2, "image/jpeg", _sha(b"pv"), 90),
        ("cam2", "x/f3.png", 3, "image/png", _sha(b"png"), None),
        ("cam2_raw", "x/f3.raw", 1, "application/octet-stream", _sha(b"r"), None),
        ("cam3", "f4.NEF", 3, "application/octet-stream", _sha(b"nef"), 0),
    ]
    assert raw_prev.exists() and master_prev.exists()
    assert [(c.camera_index, c.camera_controls_metadata) for c in record.cameras] == [
        (0, None), (1, {"ExposureTime": 10}), (2, None), (3, {"x": 1}),
    ]
    assert record.cameras[2].config == c2.to_dict()
    assert record.timing == {"camera1_seconds": 1.5, "camera2_seconds": 2.5, "stagger_ms": 0}
    assert record.pair_id == "pair-1"


@pytest.mark.unit
@pytest.mark.parametrize("name, mimetype", [
    ("IMG_0001.CR2", "image/x-canon-cr2"), ("IMG_0001.cr2", "image/x-canon-cr2"),
    ("IMG_0001.dng", "image/x-adobe-dng"), ("IMG_0001.NEF", "application/octet-stream"),
    ("IMG_0001.jpg", "image/jpg"),
])
def test_a_masters_mimetype_is_taken_from_a_raw_suffix(tmp_path, name, mimetype):
    # The capture's encoding stays "jpg" when a body writes a RAW master;
    # a JPEG master keeps the type its encoding names.
    master = _file(tmp_path / name, b"m")
    record = generate_manifest_record("p", [master], [CameraConfig(camera_index=0)], project_root=tmp_path)
    assert record.files[0].mimetype == mimetype


@pytest.mark.unit
@pytest.mark.parametrize(
    "n_configs, roles, named",
    [(2, ["only"], "3 files, 2 cameras, 1 roles"),
     (3, ["a", "b"], "3 files, 3 cameras, 2 roles"),
     (2, None, "3 files, 2 cameras, 3 roles")],
)
def test_lists_of_different_lengths_are_refused(tmp_path, monkeypatch, n_configs, roles, named):
    import capture.manifestHandler as manifest_handler
    digests = []
    monkeypatch.setattr(manifest_handler, "compute_sha256", lambda p: digests.append(p) or "x")
    paths = [_file(tmp_path / f"a{i}.jpg", b"x") for i in range(3)]
    configs = [CameraConfig(camera_index=i) for i in range(n_configs)]
    with pytest.raises(ValueError, match=named):
        generate_manifest_record("p", paths, configs, roles=roles, project_root=tmp_path)
    assert digests == []


@pytest.mark.unit
def test_no_project_root_falls_back_to_images_main(tmp_path):
    p = _file(tmp_path / "deep" / "b.jpg", b"b")
    record = generate_manifest_record("p", [str(p)], [CameraConfig(camera_index=5)], stagger=12)
    assert _files(record) == [("single", "images/main/b.jpg", 1, "image/jpg", _sha(b"b"), 0)]
    assert record.timing == {"stagger_ms": 12}


@pytest.mark.unit
def test_missing_file_raises_before_any_record(tmp_path):
    with pytest.raises(FileNotFoundError):
        generate_manifest_record("p", [tmp_path / "gone.jpg"], [CameraConfig(camera_index=0)])
