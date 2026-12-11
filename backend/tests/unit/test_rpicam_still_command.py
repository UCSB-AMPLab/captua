"""This suite pins RpicamBackend.capture_image: the rpicam-still command it
builds from a CameraConfig, flag by flag and in order, the keyword arguments
it passes to subprocess.run, the (path, None) pair it returns, and what it
logs and raises when rpicam-still exits with an error or times out.

subprocess.run is replaced; no camera is needed.

Version: 0.5.0
"""

import logging
import subprocess

import pytest

from capture.camera import CameraConfig


class _Run:
    def __init__(self, exc=None):
        self.exc = exc
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        if self.exc is not None:
            raise self.exc
        return subprocess.CompletedProcess(argv, 0)


def _driver(monkeypatch, exc=None):
    from capture.backends.subprocess_backend import RpicamBackend

    run = _Run(exc)
    monkeypatch.setattr(subprocess, "run", run)
    return RpicamBackend(logging.getLogger("test-rpicam-still")), run


BASE = [
    "rpicam-still", "-o", "/x/a.jpg", "--width", "3840", "--height", "2160",
    "--quality", "93", "--awb", "indoor", "--buffer-count", "2", "--camera", "1",
]


@pytest.mark.unit
def test_default_config(monkeypatch, caplog):
    driver, run = _driver(monkeypatch)
    caplog.set_level(logging.INFO, logger="test-rpicam-still")
    from pathlib import Path

    out = driver.capture_image(Path("/x/a.jpg"), CameraConfig(camera_index=1))

    assert out == ("/x/a.jpg", None)
    assert run.calls == [(
        BASE + ["-t", "50", "-n", "--autofocus-on-capture"],
        {"check": True, "capture_output": False, "text": False, "timeout": 10},
    )]
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [
        ("INFO", "Executing command: " + " ".join(BASE + ["-t", "50", "-n", "--autofocus-on-capture"])),
        ("INFO", "Image captured successfully: /x/a.jpg"),
    ]


@pytest.mark.unit
def test_every_flag_in_order(monkeypatch):
    driver, run = _driver(monkeypatch)
    config = CameraConfig(
        camera_index=1, timeout=0, nopreview=True, vflip=True, hflip=True,
        autofocus_on_capture=True, thumbnail=True, zsl=True, lens_position=2.5,
        encoding="png", raw=True,
    )
    driver.capture_image("/x/a.jpg", config, capture_output=True)
    argv, kwargs = run.calls[0]
    assert argv == BASE + [
        "--immediate", "-n", "--vflip", "--hflip", "--autofocus-on-capture",
        "--thumb", "320:240:70", "--zsl", "--lens-position", "2.5",
        "--encoding", "png", "--raw",
    ]
    assert kwargs == {"check": True, "capture_output": True, "text": True, "timeout": 10}


@pytest.mark.unit
def test_no_optional_flags(monkeypatch):
    driver, run = _driver(monkeypatch)
    config = CameraConfig(
        camera_index=1, timeout=7, nopreview=False, autofocus_on_capture=False, lens_position=0.0,
    )
    driver.capture_image("/x/a.jpg", config)
    assert run.calls[0][0] == BASE + ["-t", "7", "--lens-position", "0.0"]


@pytest.mark.unit
def test_config_without_lens_position_attribute(monkeypatch):
    driver, run = _driver(monkeypatch)

    class Bare:
        camera_index = 1
        img_size = (3840, 2160)
        quality = 93
        awb = "indoor"
        buffer_count = 2
        timeout = 50
        nopreview = False
        vflip = hflip = autofocus_on_capture = thumbnail = zsl = raw = False
        encoding = "jpg"

    driver.capture_image("/x/a.jpg", Bare())
    assert run.calls[0][0] == BASE + ["-t", "50"]


@pytest.mark.unit
@pytest.mark.parametrize("capture_output, logged", [
    (True, "Error capturing image: boom on stderr"),
    (False, "Error capturing image (exit code: 3)"),
])
def test_rpicam_exits_with_an_error(monkeypatch, caplog, capture_output, logged):
    err = subprocess.CalledProcessError(3, ["rpicam-still"], stderr="boom on stderr")
    driver, _run = _driver(monkeypatch, err)
    caplog.set_level(logging.INFO, logger="test-rpicam-still")

    with pytest.raises(RuntimeError) as info:
        driver.capture_image("/x/a.jpg", CameraConfig(camera_index=1), capture_output=capture_output)

    assert str(info.value) == f"Failed to capture image: {err}"
    assert info.value.__context__ is err
    assert [(r.levelname, r.getMessage()) for r in caplog.records][1:] == [("ERROR", logged)]


@pytest.mark.unit
def test_rpicam_times_out(monkeypatch, caplog):
    err = subprocess.TimeoutExpired(["rpicam-still"], 10)
    driver, _run = _driver(monkeypatch, err)
    caplog.set_level(logging.INFO, logger="test-rpicam-still")

    with pytest.raises(RuntimeError, match="^Image capture timed out$"):
        driver.capture_image("/x/a.jpg", CameraConfig(camera_index=1))

    assert [(r.levelname, r.getMessage()) for r in caplog.records][1:] == [
        ("ERROR", "Image capture timed out after 10s"),
    ]


@pytest.mark.unit
def test_other_errors_pass_through_and_the_locks_are_released(monkeypatch):
    driver, run = _driver(monkeypatch, OSError("no such file"))
    with pytest.raises(OSError, match="no such file"):
        driver.capture_image("/x/a.jpg", CameraConfig(camera_index=1))
    # The per-camera lock and the gate were released: a second capture runs.
    run.exc = None
    assert driver.capture_image("/x/b.jpg", CameraConfig(camera_index=1)) == ("/x/b.jpg", None)
    assert not driver._camera_lock(1).locked()
