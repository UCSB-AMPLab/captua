"""This suite pins Picamera2Backend._capture_image_locked and
_extract_archival_metadata: the calls made to the camera between its
configuration and the frame (controls, manual focus, the denoise and
auto-exposure waits, autofocus), the order of those calls, the files saved
for a plain and a multi-format capture, the fallback to the JPEG alone when
the raw buffer cannot be saved, the release of the request on every path,
what is returned, every log line with its level, and the RuntimeError that
wraps any failure.

The configuration step (_ensure_configured), the camera lookup and the
unzoomed frame are replaced by recording stubs; picamera2 itself is never
imported.

Version: 0.5.0
"""

import logging
from pathlib import Path

import pytest

import capture.backends.picamera2_backend as pb
from capture.camera import CameraConfig

pytestmark = pytest.mark.unit

LOGGER = "test.picamera2.steps"


class _Request:
    def __init__(self, events, metadata, fail_save=False, fail_buffer=False):
        self.events = events
        self.metadata = metadata
        self.fail_save = fail_save
        self.fail_buffer = fail_buffer

    def get_metadata(self):
        self.events.append(("get_metadata",))
        return dict(self.metadata)

    def save(self, name, path):
        self.events.append(("save", name, Path(path).name))
        if self.fail_save:
            raise OSError("disk full")
        Path(path).write_bytes(b"jpeg:" + name.encode())

    def make_buffer(self, name):
        self.events.append(("make_buffer", name))
        if self.fail_buffer:
            raise ValueError("no raw stream")
        return b"raw:" + name.encode()

    def release(self):
        self.events.append(("release",))


class _Picam:
    def __init__(self, events, request, af_result=True):
        self.events = events
        self.request = request
        self.af_result = af_result

    def set_controls(self, controls):
        self.events.append(("set_controls", dict(controls)))

    def autofocus_cycle(self):
        self.events.append(("autofocus_cycle",))
        if isinstance(self.af_result, Exception):
            raise self.af_result
        return self.af_result

    def capture_request(self):
        self.events.append(("capture_request",))
        return self.request


def _backend(monkeypatch, *, needs_reconfigure=True, rect=(0, 0, 100, 80), metadata=None,
             af_result=True, fail_save=False, fail_buffer=False, fail_get=False):
    events = []
    monkeypatch.setattr(pb, "Picamera2", object)
    backend = pb.Picamera2Backend(logging.getLogger(LOGGER))
    request = _Request(events, metadata if metadata is not None else {"ExposureTime": 5},
                       fail_save, fail_buffer)
    picam = _Picam(events, request, af_result)

    def get_camera(index):
        events.append(("get_camera", index))
        if fail_get:
            raise RuntimeError("camera gone")
        return picam

    def ensure_configured(p, config):
        events.append(("ensure_configured", config.camera_index))
        return needs_reconfigure

    def unzoomed_rect(p, index):
        events.append(("unzoomed_rect", index))
        return rect

    def unzoomed_request(p, r):
        events.append(("unzoomed_request", r))
        return request

    monkeypatch.setattr(backend, "_get_camera", get_camera)
    monkeypatch.setattr(backend, "_ensure_configured", ensure_configured)
    monkeypatch.setattr(backend, "_unzoomed_rect", unzoomed_rect)
    monkeypatch.setattr(backend, "_capture_unzoomed_request", unzoomed_request)
    monkeypatch.setattr(pb.time, "sleep", lambda s: events.append(("sleep", round(s, 6))))
    return backend, events


def _logs(caplog):
    return [(r.levelname, r.getMessage()) for r in caplog.records if r.name == LOGGER]


def _config(**kw):
    base = dict(camera_index=1, awb="indoor", autofocus_on_capture=True, lens_position=None,
                denoise_frames=10, timeout=50, encoding="jpg", raw=False, quality=93)
    base.update(kw)
    return CameraConfig(**base)


def test_a_plain_capture_with_every_step(monkeypatch, caplog, tmp_path):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    backend, events = _backend(monkeypatch, metadata={"ExposureTime": 5, "Lux": 3})
    out = tmp_path / "a.jpg"

    result = backend._capture_image_locked(out, _config(lens_position=2.5))

    assert result == (out, {"ExposureTime": 5, "Lux": 3.0})
    assert result[0] is out
    assert out.read_bytes() == b"jpeg:main"
    assert events == [
        ("get_camera", 1),
        ("ensure_configured", 1),
        ("set_controls", {"AwbMode": 1, "AfMode": 1}),
        ("set_controls", {"LensPosition": 2.5}),
        ("sleep", 0.33),
        ("autofocus_cycle",),
        ("sleep", 0.05),
        ("unzoomed_rect", 1),
        ("unzoomed_request", (0, 0, 100, 80)),
        ("get_metadata",),
        ("save", "main", "a.part.jpg"),
        ("release",),
    ]
    assert _logs(caplog) == [
        ("DEBUG", "Setting manual focus: LensPosition=2.5"),
        ("DEBUG", "Temporal denoise warmup: skipping 10 frames (0.33s)"),
        ("DEBUG", "Triggering autofocus for camera 1"),
        ("DEBUG", "Autofocus succeeded"),
        ("DEBUG", "Waiting 50ms for AE stabilization"),
        ("INFO", f"Capturing image to: {out}"),
        ("DEBUG", "Saved JPEG with quality=93"),
        ("DEBUG", "Captured metadata: {'ExposureTime': 5, 'Lux': 3.0}"),
        ("INFO", f"Image captured successfully: {out}"),
    ]


def test_no_optional_steps(monkeypatch, caplog, tmp_path):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    backend, events = _backend(monkeypatch, needs_reconfigure=False, rect=None, metadata={})
    out = str(tmp_path / "a.png")

    result = backend._capture_image_locked(
        out, _config(awb="weird", autofocus_on_capture=False, timeout=0, encoding="png"))

    assert result == (out, {})
    assert events == [
        ("get_camera", 1),
        ("ensure_configured", 1),
        ("set_controls", {"AfMode": 0}),
        ("unzoomed_rect", 1),
        ("capture_request",),
        ("get_metadata",),
        ("save", "main", "a.part.png"),
        ("release",),
    ]
    assert _logs(caplog) == [
        ("INFO", f"Capturing image to: {out}"),
        ("DEBUG", "Saved PNG with quality=93"),
        ("DEBUG", "Captured metadata: {}"),
        ("INFO", f"Image captured successfully: {out}"),
    ]


def test_denoise_waits_only_after_a_reconfigure_and_with_frames(monkeypatch, tmp_path):
    backend, events = _backend(monkeypatch, needs_reconfigure=True)
    backend._capture_image_locked(tmp_path / "a.jpg", _config(denoise_frames=0, autofocus_on_capture=False))
    assert [e for e in events if e[0] == "sleep"] == [("sleep", 0.05)]


def test_a_failed_autofocus_is_a_warning_and_the_capture_goes_on(monkeypatch, caplog, tmp_path):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    backend, events = _backend(monkeypatch, af_result=False)
    backend._capture_image_locked(tmp_path / "a.jpg", _config())
    assert ("WARNING", "Autofocus failed for camera 1") in _logs(caplog)
    assert ("release",) in events


def test_a_multiformat_capture_saves_the_jpeg_then_the_raw(monkeypatch, caplog, tmp_path):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    backend, events = _backend(monkeypatch, needs_reconfigure=False)
    out = tmp_path / "a.jpg"

    result = backend._capture_image_locked(out, _config(raw=True, autofocus_on_capture=False, timeout=0))

    raw = tmp_path / "a.raw"
    assert result == ((str(out), str(raw)), {"ExposureTime": 5})
    assert raw.read_bytes() == b"raw:raw"
    assert events[-4:] == [
        ("get_metadata",),
        ("save", "main", "a.part.jpg"),
        ("make_buffer", "raw"),
        ("release",),
    ]
    assert _logs(caplog)[-4:] == [
        ("DEBUG", "Saved JPEG: a.jpg"),
        ("DEBUG", "Saved raw buffer: a.raw"),
        ("DEBUG", "Captured metadata: {'ExposureTime': 5}"),
        ("INFO", f"Image captured successfully: {(str(out), str(raw))}"),
    ]


def test_a_raw_buffer_that_cannot_be_saved_leaves_the_jpeg_alone(monkeypatch, caplog, tmp_path):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    backend, events = _backend(monkeypatch, needs_reconfigure=False, fail_buffer=True)
    out = tmp_path / "a.jpg"

    result = backend._capture_image_locked(out, _config(raw=True, autofocus_on_capture=False, timeout=0))

    assert result == (str(out), {"ExposureTime": 5})
    assert out.exists() and not (tmp_path / "a.raw").exists()
    assert _logs(caplog)[-4:] == [
        ("DEBUG", "Saved JPEG: a.jpg"),
        ("WARNING", "Failed to save raw buffer: no raw stream, continuing with JPEG only"),
        ("DEBUG", "Captured metadata: {'ExposureTime': 5}"),
        ("INFO", f"Image captured successfully: {out}"),
    ]
    assert events[-1] == ("release",)


@pytest.mark.parametrize("raw", [False, True])
def test_a_failed_save_releases_the_request_and_is_wrapped(monkeypatch, caplog, tmp_path, raw):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    backend, events = _backend(monkeypatch, fail_save=True)

    with pytest.raises(RuntimeError, match="^Picamera2 capture failed: disk full$") as info:
        backend._capture_image_locked(tmp_path / "a.jpg", _config(raw=raw))

    assert isinstance(info.value.__context__, OSError)
    assert events[-2:] == [("save", "main", "a.part.jpg"), ("release",)]
    assert not (tmp_path / "a.part.jpg").exists()
    assert _logs(caplog)[-1] == ("ERROR", "Failed to capture image: disk full")


@pytest.mark.parametrize("where", ["get", "af"])
def test_a_failure_before_the_frame_is_wrapped(monkeypatch, caplog, tmp_path, where):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    kwargs = {"fail_get": True} if where == "get" else {"af_result": RuntimeError("camera gone")}
    backend, events = _backend(monkeypatch, **kwargs)

    with pytest.raises(RuntimeError, match="^Picamera2 capture failed: camera gone$"):
        backend._capture_image_locked(tmp_path / "a.jpg", _config())

    assert ("capture_request",) not in events and ("release",) not in events
    assert _logs(caplog)[-1] == ("ERROR", "Failed to capture image: camera gone")


def test_archival_metadata_keeps_and_converts_each_known_field():
    backend = object.__new__(pb.Picamera2Backend)
    metadata = {
        "ExposureTime": 1000, "AnalogueGain": 2, "DigitalGain": 1, "LensPosition": 3,
        "FocusFoM": 77, "ColourGains": (1.5, 2.5), "ColourTemperature": 5000,
        "SensorTimestamp": 123, "SensorBlackLevels": (4096, 4096, 4096, 4096), "Lux": 12,
        "Unrelated": "dropped",
    }
    out = backend._extract_archival_metadata(metadata)
    assert out == {
        "ExposureTime": 1000, "AnalogueGain": 2.0, "DigitalGain": 1.0, "LensPosition": 3.0,
        "FocusFoM": 77, "ColourGains": [1.5, 2.5], "ColourTemperature": 5000,
        "SensorTimestamp": 123, "SensorBlackLevels": [4096, 4096, 4096, 4096], "Lux": 12.0,
    }
    assert list(out) == [
        "ExposureTime", "AnalogueGain", "DigitalGain", "LensPosition", "FocusFoM",
        "ColourGains", "ColourTemperature", "SensorTimestamp", "SensorBlackLevels", "Lux",
    ]
    assert [type(out[k]) for k in ("AnalogueGain", "DigitalGain", "LensPosition", "Lux")] == [float] * 4
    assert backend._extract_archival_metadata({}) == {}
    assert backend._extract_archival_metadata({"FocusFoM": None, "ColourTemperature": None}) == {
        "FocusFoM": None, "ColourTemperature": None}


def test_archival_metadata_raises_on_a_bad_value():
    backend = object.__new__(pb.Picamera2Backend)
    with pytest.raises(TypeError):
        backend._extract_archival_metadata({"AnalogueGain": None})
    with pytest.raises(TypeError):
        backend._extract_archival_metadata({"ColourGains": None})
