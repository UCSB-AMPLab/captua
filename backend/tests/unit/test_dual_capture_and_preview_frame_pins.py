"""dual_capture_image and capture_preview_frame, pinned as they behave.

dual_capture_image starts camera 0's capture, waits the stagger, starts
camera 1's, and collects both outcomes, so one camera's failure never hides
the other's. When either fails, the files of the camera that answered are
removed, then every file carrying each failed or answering camera's name,
except those of a camera refused with FileExistsError (the file there is
not this capture's); a file that cannot be removed is logged. One
RuntimeError names every failure, sorted by camera index. When both answer,
one manifest record is written for the pair, one line is logged, and the
JPEG of each camera is returned with the record's capture and pair ids.
Roles that are not two are refused before either camera is started.

capture_preview_frame refuses an unknown resolution and a camera that is
not connected, uses a backend's native preview when it has one, and
otherwise takes a frame at a fixed per-camera path, under a per-camera lock,
twice at most: each failure is logged and the backend's cached camera reset,
the file is removed after every attempt, and the second failure is raised
as a RuntimeError chained to its cause.

The backends here are fakes: no camera is attached when these run.

    python -m pytest tests/unit/test_dual_capture_and_preview_frame_pins.py

Version: 0.5.0
"""

import contextvars
import io
import re
import threading
import time as _time
from pathlib import Path
from types import SimpleNamespace

import pytest

import capture.service as capture_service
import capture.service_log as service_log
import capture.service_preview as service_preview
from capture.backends.errors import CameraNotConnectedError
from capture.backends.picamera2_backend import Picamera2Backend
from capture.camera import CameraConfig, IMG_SIZES
from capture.project_manager import image_output_dir

INDEX = "proj-img_0001"


def _jpeg() -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (8, 6), (10, 20, 30)).save(buf, format="JPEG")
    return buf.getvalue()


def _orientation(path: Path):
    import piexif
    return piexif.load(str(path))["0th"].get(piexif.ImageIFD.Orientation)


_PROBE = contextvars.ContextVar("pin_probe", default="unset")


class _Backend:
    """Writes a JPEG per camera, or fails as `modes[index]` says.

    "ok" writes the JPEG; "fail" raises at once; "write_then_fail" writes the
    JPEG and its `_preview.jpg` before raising.
    """

    def __init__(self, events, modes=None):
        self.events = events
        self.modes = modes or {}
        self.first_started = threading.Event()
        self.probes = {}

    def capture_image(self, output_path, camera_config, capture_output=False):
        idx = camera_config.camera_index
        self.events.append(("capture", idx))
        self.probes[idx] = _PROBE.get()
        self.first_started.set()
        mode = self.modes.get(idx, "ok")
        path = Path(output_path)
        if mode == "fail":
            raise RuntimeError(f"boom{idx}")
        path.write_bytes(_jpeg())
        if mode == "write_then_fail":
            path.with_name(path.stem + "_preview.jpg").write_bytes(b"preview")
            raise RuntimeError(f"late{idx}")
        return str(path), {"SensorTimestamp": idx}


@pytest.fixture
def events():
    return []


@pytest.fixture
def unit(monkeypatch, tmp_path, events):
    """A fake backend, a recording sleep, the manifest and the log recorded."""
    unit = SimpleNamespace(events=events, backend=_Backend(events), records=[],
                           generated=[], infos=[], warnings=[], root=tmp_path)
    monkeypatch.setattr(capture_service, "get_backend", lambda: unit.backend)
    monkeypatch.setattr(capture_service, "is_camera_connected", lambda idx: True)

    def sleep(seconds):
        # Wait for camera 0 to have started, so the recorded order is the
        # order of the starts, not of the thread scheduler.
        unit.backend.first_started.wait(2)
        events.append(("sleep", seconds))

    monkeypatch.setattr(capture_service, "time", SimpleNamespace(
        time=_time.time, sleep=sleep, perf_counter=_time.perf_counter))

    real_generate = capture_service.generate_manifest_record

    def generate(**kwargs):
        unit.generated.append(kwargs)
        return real_generate(**kwargs)

    monkeypatch.setattr(capture_service, "generate_manifest_record", generate)
    monkeypatch.setattr(capture_service, "append_manifest_record",
                        lambda root, record: unit.records.append((root, record)))
    monkeypatch.setattr(service_log.subprocess_logger, "info",
                        lambda msg, *a, **k: unit.infos.append(msg))
    monkeypatch.setattr(service_log.subprocess_logger, "warning",
                        lambda msg, *a, **k: unit.warnings.append(msg))
    return unit


def _dual(unit, cam0=None, cam1=None, **kwargs):
    kwargs.setdefault("check_camera", False)
    kwargs.setdefault("filename_index", INDEX)
    kwargs.setdefault("root", unit.root)
    return capture_service.dual_capture_image(
        "proj", cam0 or CameraConfig(camera_index=0), cam1 or CameraConfig(camera_index=1),
        **kwargs)


def _out(unit):
    return image_output_dir("proj", None, None, unit.root)


def _files(unit):
    out = _out(unit)
    return sorted(p.name for p in out.rglob("*") if p.is_file()) if out.exists() else []


# --------------------------------------------------------------------------
# dual_capture_image: success
# --------------------------------------------------------------------------

@pytest.mark.unit
def test_camera_0_starts_then_the_stagger_then_camera_1(unit):
    _dual(unit, stagger_ms=20)

    assert unit.events == [("capture", 0), ("sleep", 0.02), ("capture", 1)]


@pytest.mark.unit
def test_no_stagger_means_no_sleep(unit):
    _dual(unit, stagger_ms=0)

    assert ("sleep", 0.0) not in unit.events
    assert sorted(unit.events) == [("capture", 0), ("capture", 1)]


@pytest.mark.unit
def test_each_cameras_thread_runs_in_a_copy_of_the_callers_context(unit):
    token = _PROBE.set("request")
    try:
        _dual(unit, stagger_ms=0)
    finally:
        _PROBE.reset(token)

    assert unit.backend.probes == {0: "request", 1: "request"}


@pytest.mark.unit
def test_both_answer_returns_each_jpeg_and_the_records_ids(unit):
    p0, p1, capture_id, pair_id = _dual(unit, stagger_ms=0)

    out = _out(unit)
    assert p0 == str(out / f"{INDEX}_c0.jpg")
    assert p1 == str(out / f"{INDEX}_c1.jpg")
    assert pair_id == INDEX
    assert len(unit.records) == 1
    root, record = unit.records[0]
    assert root == unit.root / "proj"
    assert record.capture_id == capture_id
    assert record.pair_id == INDEX


@pytest.mark.unit
def test_both_answer_hands_the_manifest_record_what_each_camera_returned(unit):
    cam0, cam1 = CameraConfig(camera_index=0), CameraConfig(camera_index=1)
    _dual(unit, cam0, cam1, stagger_ms=15, roles=["verso", "recto"])

    (kwargs,) = unit.generated
    out = _out(unit)
    assert kwargs["project_name"] == "proj"
    assert kwargs["pair_id"] == INDEX
    assert kwargs["img_paths"] == [str(out / f"{INDEX}_c0.jpg"), str(out / f"{INDEX}_c1.jpg")]
    assert kwargs["roles"] == ["verso", "recto"]
    assert kwargs["cam_configs"][0] is cam0 and kwargs["cam_configs"][1] is cam1
    assert len(kwargs["times"]) == 2 and all(isinstance(t, float) for t in kwargs["times"])
    assert kwargs["stagger"] == 15
    assert kwargs["metadata_by_index"] == {0: {"SensorTimestamp": 0}, 1: {"SensorTimestamp": 1}}
    assert kwargs["project_root"] == unit.root / "proj"


@pytest.mark.unit
def test_both_answer_logs_one_line_with_each_time_the_wall_time_and_the_ids(unit):
    _p0, _p1, capture_id, _pair = _dual(unit, stagger_ms=20)

    lines = [m for m in unit.infos if m.startswith("Parallel capture")]
    assert len(lines) == 1
    assert re.fullmatch(
        r"Parallel capture: cam0=\d+\.\d{3}s, cam1=\d+\.\d{3}s, pair_wall=\d+\.\d{3}s, "
        rf"stagger=20ms, capture_id={re.escape(capture_id)}, pair_id={INDEX}",
        lines[0],
    )
    assert unit.warnings == []


@pytest.mark.unit
def test_include_resolution_names_each_file_with_its_cameras_size(unit):
    cam0 = CameraConfig(camera_index=0, img_size=(1920, 1080))
    cam1 = CameraConfig(camera_index=1, img_size=(4624, 3472))

    p0, p1, _c, _p = _dual(unit, cam0, cam1, stagger_ms=0, include_resolution=True)

    assert Path(p0).name == f"{INDEX}_c0_1920x1080.jpg"
    assert Path(p1).name == f"{INDEX}_c1_4624x3472.jpg"


@pytest.mark.unit
def test_each_camera_gets_its_own_rotation(unit):
    cam0 = CameraConfig(camera_index=0, rotate_deg=90)
    cam1 = CameraConfig(camera_index=1, rotate_deg=270)

    p0, p1, _c, _p = _dual(unit, cam0, cam1, stagger_ms=0)

    assert _orientation(Path(p0)) == 6  # 90 deg clockwise
    assert _orientation(Path(p1)) == 8  # 270 deg clockwise


@pytest.mark.unit
def test_a_missing_filename_index_is_refused_before_any_camera(unit):
    with pytest.raises(ValueError, match="needs a filename_index"):
        _dual(unit, filename_index=None)
    assert unit.events == []


@pytest.mark.unit
@pytest.mark.parametrize("missing,asked", [(0, [0]), (1, [0, 1])])
def test_check_camera_asks_camera_0_first_and_stops_at_the_first_missing(
        unit, monkeypatch, missing, asked):
    seen = []
    monkeypatch.setattr(capture_service, "is_camera_connected",
                        lambda idx: seen.append(idx) or idx != missing)

    with pytest.raises(RuntimeError) as exc:
        _dual(unit, check_camera=True, stagger_ms=0)

    assert type(exc.value) is RuntimeError
    assert str(exc.value) == f"Camera {missing} is not connected."
    assert seen == asked
    assert unit.events == []


# --------------------------------------------------------------------------
# dual_capture_image: failures
# --------------------------------------------------------------------------

def _fail(unit, **kwargs):
    with pytest.raises(RuntimeError) as exc:
        _dual(unit, stagger_ms=0, **kwargs)
    assert type(exc.value) is RuntimeError
    return exc.value


@pytest.mark.unit
def test_camera_0_fails_camera_1s_files_are_removed(unit):
    unit.backend.modes = {0: "fail"}

    err = _fail(unit)

    assert str(err) == "Dual capture failed on camera(s) cam0: boom0"
    assert err.__cause__ is None
    assert _files(unit) == []
    assert unit.records == [] and unit.generated == []
    assert unit.warnings == []


@pytest.mark.unit
def test_camera_1_fails_camera_0s_files_are_removed(unit):
    unit.backend.modes = {1: "fail"}

    err = _fail(unit)

    assert str(err) == "Dual capture failed on camera(s) cam1: boom1"
    assert _files(unit) == []
    assert unit.records == []


@pytest.mark.unit
def test_both_fail_names_both_sorted_by_camera(unit):
    unit.backend.modes = {0: "fail", 1: "fail"}

    err = _fail(unit)

    assert str(err) == "Dual capture failed on camera(s) cam0: boom0; cam1: boom1"
    assert _files(unit) == []


@pytest.mark.unit
def test_a_camera_that_wrote_before_failing_has_its_files_and_sidecar_removed(unit):
    unit.backend.modes = {1: "write_then_fail"}

    err = _fail(unit)

    assert str(err) == "Dual capture failed on camera(s) cam1: late1"
    assert _files(unit) == []


@pytest.mark.unit
def test_a_camera_that_wrote_a_name_with_its_resolution_before_failing_has_it_removed(unit):
    unit.backend.modes = {1: "write_then_fail"}
    cam0 = CameraConfig(camera_index=0, img_size=(1920, 1080))
    cam1 = CameraConfig(camera_index=1, img_size=(4624, 3472))

    err = _fail(unit, cam0=cam0, cam1=cam1, include_resolution=True)

    assert str(err) == "Dual capture failed on camera(s) cam1: late1"
    assert _files(unit) == []


@pytest.mark.unit
def test_a_camera_refused_because_its_name_is_taken_keeps_that_file(unit):
    out = _out(unit)
    out.mkdir(parents=True)
    (out / f"{INDEX}_c1.jpg").write_bytes(b"not this capture's")

    err = _fail(unit)

    assert str(err).startswith("Dual capture failed on camera(s) cam1: A file named ")
    assert _files(unit) == [f"{INDEX}_c1.jpg"]
    assert (out / f"{INDEX}_c1.jpg").read_bytes() == b"not this capture's"


@pytest.mark.unit
def test_the_answering_cameras_output_goes_first_then_each_cameras_name(unit, monkeypatch):
    unit.backend.modes = {0: "fail"}
    order = []
    monkeypatch.setattr(capture_service, "_unlink_capture_output",
                        lambda path: order.append(("unlink", Path(path).name)))

    def carrying(output_dir, name_stem):
        order.append(("carrying", output_dir, name_stem))
        return []

    monkeypatch.setattr(capture_service, "files_carrying", carrying)

    _fail(unit)

    out = _out(unit)
    assert order == [
        ("unlink", f"{INDEX}_c1.jpg"),
        ("carrying", out, f"{INDEX}_c0"),
        ("carrying", out, f"{INDEX}_c1"),
    ]


@pytest.mark.unit
def test_a_file_that_cannot_be_removed_is_logged_and_the_error_still_raised(unit, monkeypatch):
    unit.backend.modes = {0: "fail", 1: "fail"}

    class _Stuck:
        def __init__(self, name):
            self.name = name

        def unlink(self, missing_ok=False):
            raise OSError("busy")

        def __str__(self):
            return f"/stuck/{self.name}"

    monkeypatch.setattr(capture_service, "files_carrying",
                        lambda output_dir, name_stem: [_Stuck(name_stem)])

    err = _fail(unit)

    assert str(err) == "Dual capture failed on camera(s) cam0: boom0; cam1: boom1"
    assert unit.warnings == [
        f"Could not remove /stuck/{INDEX}_c0 after a failed dual capture",
        f"Could not remove /stuck/{INDEX}_c1 after a failed dual capture",
    ]


# --------------------------------------------------------------------------
# capture_preview_frame
# --------------------------------------------------------------------------

class _NoResetBackend:
    """No native preview (NotImplementedError); capture_image fails `fails` times."""

    def __init__(self, fails=0):
        self.fails = fails
        self.calls = []
        self.resets = []

    def capture_preview(self, camera_index):
        self.calls.append(("native", camera_index))
        raise NotImplementedError

    def capture_image(self, output_path, config, capture_output=False):
        self.calls.append(("capture", Path(output_path), config))
        if self.fails:
            self.fails -= 1
            Path(output_path).write_bytes(b"half")
            raise RuntimeError("no frame")
        Path(output_path).write_bytes(b"\xff\xd8frame")
        return str(output_path), None


class _FallbackBackend(_NoResetBackend):
    def reset_camera(self, camera_index):
        self.resets.append(camera_index)


class _PiBackend(Picamera2Backend):
    def __init__(self, fails=0):
        self.fails = fails
        self.calls = []
        self.resets = []

    def capture_preview(self, camera_index, img_size=None, tmp_path=None):
        self.calls.append((camera_index, img_size, tmp_path))
        if self.fails:
            self.fails -= 1
            raise RuntimeError("lores failed")
        return b"\xff\xd8lores"

    def reset_camera(self, camera_index):
        self.resets.append(camera_index)


@pytest.fixture
def preview(monkeypatch, tmp_path):
    state = SimpleNamespace(warnings=[], tmp=tmp_path)
    monkeypatch.setattr(service_preview, "_PREVIEW_TMP_DIR", tmp_path)
    monkeypatch.setattr(capture_service, "is_camera_connected", lambda idx: True)
    monkeypatch.setattr(service_log.subprocess_logger, "warning",
                        lambda msg, *a, **k: state.warnings.append(msg))

    def use(backend):
        monkeypatch.setattr(capture_service, "get_backend", lambda: backend)
        return backend

    state.use = use
    return state


@pytest.mark.unit
def test_preview_unknown_resolution_names_the_known_ones():
    with pytest.raises(ValueError) as exc:
        service_preview.capture_preview_frame(0, "bogus")
    assert str(exc.value) == (
        f"Unknown resolution 'bogus'; expected one of {sorted(IMG_SIZES)}")


@pytest.mark.unit
def test_preview_of_a_camera_not_connected(preview, monkeypatch):
    monkeypatch.setattr(capture_service, "is_camera_connected", lambda idx: False)
    with pytest.raises(CameraNotConnectedError) as exc:
        service_preview.capture_preview_frame(1)
    assert str(exc.value) == "Camera 1 is not connected"


@pytest.mark.unit
def test_preview_without_native_falls_back_to_a_small_capture(preview):
    backend = preview.use(_FallbackBackend())

    data = service_preview.capture_preview_frame(1, "high")

    assert data == b"\xff\xd8frame"
    assert backend.calls[0] == ("native", 1)
    (_kind, path, config) = backend.calls[1]
    assert path == preview.tmp / "captua_preview_c1.jpg"
    assert (config.camera_index, config.img_size, config.autofocus_on_capture, config.timeout,
            config.denoise_frames, config.quality, config.encoding, config.raw) == (
        1, (1280, 720), False, 0, 0, 75, "jpg", False)
    assert not path.exists()
    assert preview.warnings == [] and backend.resets == []


@pytest.mark.unit
def test_preview_retries_once_resetting_the_camera(preview):
    backend = preview.use(_FallbackBackend(fails=1))

    data = service_preview.capture_preview_frame(0)

    assert data == b"\xff\xd8frame"
    assert [c[0] for c in backend.calls] == ["native", "capture", "capture"]
    assert backend.resets == [0]
    assert preview.warnings == [
        "Preview capture failed for camera 0 (attempt 1/2): no frame"]
    assert not (preview.tmp / "captua_preview_c0.jpg").exists()


@pytest.mark.unit
def test_preview_second_failure_is_raised_chained(preview):
    backend = preview.use(_FallbackBackend(fails=2))

    with pytest.raises(RuntimeError) as exc:
        service_preview.capture_preview_frame(0)

    assert type(exc.value) is RuntimeError
    assert str(exc.value) == "Preview capture failed for camera 0: no frame"
    assert str(exc.value.__cause__) == "no frame"
    assert backend.resets == [0, 0]
    assert preview.warnings == [
        "Preview capture failed for camera 0 (attempt 1/2): no frame",
        "Preview capture failed for camera 0 (attempt 2/2): no frame",
    ]
    assert not (preview.tmp / "captua_preview_c0.jpg").exists()


@pytest.mark.unit
def test_preview_failure_without_reset_camera_still_retries(preview):
    backend = preview.use(_NoResetBackend(fails=1))
    assert not hasattr(backend, "reset_camera")

    assert service_preview.capture_preview_frame(0) == b"\xff\xd8frame"
    assert [c[0] for c in backend.calls] == ["native", "capture", "capture"]


@pytest.mark.unit
def test_preview_on_picamera2_rides_on_the_still_and_retries(preview):
    backend = preview.use(_PiBackend(fails=1))

    data = service_preview.capture_preview_frame(0, "low")

    assert data == b"\xff\xd8lores"
    tmp = preview.tmp / "captua_preview_c0.jpg"
    assert backend.calls == [(0, IMG_SIZES["low"], tmp), (0, IMG_SIZES["low"], tmp)]
    assert backend.resets == [0]
    assert preview.warnings == [
        "Preview capture failed for camera 0 (attempt 1/2): lores failed"]


@pytest.mark.unit
def test_preview_holds_the_cameras_lock_while_it_takes_the_frame(preview):
    held = []

    class _LockProbe(_FallbackBackend):
        def capture_image(self, output_path, config, capture_output=False):
            held.append(service_preview._get_preview_lock(0).locked())
            return super().capture_image(output_path, config, capture_output)

    preview.use(_LockProbe())
    service_preview.capture_preview_frame(0)

    assert held == [True]
    assert not service_preview._get_preview_lock(0).locked()


@pytest.mark.unit
@pytest.mark.parametrize("roles", [["left"], ["left", "right", "left"]])
def test_dual_capture_refuses_roles_that_are_not_two_before_any_capture(unit, roles):
    with pytest.raises(ValueError, match=f"{len(roles)} roles"):
        _dual(unit, roles=roles)
    assert unit.events == []
    assert unit.records == []
    assert not _out(unit).exists() or list(_out(unit).iterdir()) == []
