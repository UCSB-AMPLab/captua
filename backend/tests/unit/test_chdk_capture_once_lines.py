"""This suite pins ChdkBackend._capture_image_once line by line: the exact
messages of the refusals made before the shutter, the identity it hands
body_identified, the stage a failure is reported at, the class and text of
each error it raises, and every log line it writes, with its level, for a
JPEG capture, a RAW capture, an empty shot, a timeout at each stage, a PTP
failure, a body gone from the bus and a DNG the library cannot assemble.

The clock it times the capture with is replaced by one that moves half a
second per reading, so the durations in the lines are fixed. Two tests
replace it with one that moves only while a file is written, so the time
in the line is shown to run from the shutter until the files are written.

Version: 0.5.0
"""

import errno
import itertools
import logging

import pytest

from capture.backends import chdk_capture, chdk_errors
from capture.backends.errors import CaptureTimeoutError
from capture.camera import CameraConfig

from .chdk_fakes import Body, DngError, PTPError, make_backend, make_pychdk
from .test_chdk_raw_capture import DNG, _raw_body

pytestmark = pytest.mark.unit

LOGGER = "test-chdk-once"
EVEN_CARD = b"EVEN\nid=aaaaaaaaaaaa\n"
JPEG = b"\xff\xd8\xff\xe0 pretend this is a page \xff\xd9"
PORT = "usb:001,004"


def _backend(monkeypatch, body):
    backend = make_backend(monkeypatch, make_pychdk(body), logger_name=LOGGER)
    backend.list_devices()
    ticks = itertools.count(0)
    monkeypatch.setattr(chdk_capture.time, "perf_counter", lambda: 10.0 + 0.5 * next(ticks))
    return backend


def _lines(caplog):
    """The lines _capture_image_once writes itself: those about body 0's capture."""
    return [
        (r.levelname, r.getMessage()) for r in caplog.records
        if r.name == LOGGER and r.getMessage().startswith(f"[chdk] body 0 ({PORT}): ")
    ]


def _config(**kw):
    return CameraConfig(camera_index=0, **kw)


def test_a_jpeg_capture(monkeypatch, tmp_path, caplog):
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    backend = _backend(monkeypatch, body)
    seen = []
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    out = backend._capture_image_once(tmp_path / "page.jpg", _config(), body_identified=seen.append)

    assert out == (str(tmp_path / "page.jpg"), None)
    assert seen == ["canon325b_AAA111"]
    assert _lines(caplog) == [(
        "INFO",
        f"[chdk] body 0 ({PORT}): remote capture ok, {len(JPEG)} bytes in 0.50s "
        "from shutter to disk, saved as page.jpg",
    )]


def test_a_raw_capture(monkeypatch, tmp_path, caplog):
    body = _raw_body()
    backend = _backend(monkeypatch, body)
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    out = backend._capture_image_once(tmp_path / "page.jpg", _config(image_format="RAW+JPEG"))

    assert out == (str(tmp_path / "page.dng"), None)
    assert _lines(caplog) == [(
        "INFO",
        f"[chdk] body 0 ({PORT}): remote capture ok, DNG of {len(DNG)} bytes and JPEG of "
        f"{len(body.image)} bytes in 0.50s from shutter to disk, saved as page.dng with "
        "page_preview.jpg",
    )]


def _clock_moved_by_writes(monkeypatch, backend, seconds_per_write):
    """A clock that stands still except while atomic_write runs."""
    now = [100.0]
    monkeypatch.setattr(chdk_capture.time, "perf_counter", lambda: now[0])
    real_write = chdk_capture.atomic_write

    def slow_write(path, write):
        real_write(path, write)
        now[0] += seconds_per_write

    monkeypatch.setattr(chdk_capture, "atomic_write", slow_write)


@pytest.mark.parametrize("config, seconds", [
    (_config(), "1.50s"),
    (_config(image_format="RAW+JPEG"), "3.00s"),
])
def test_the_time_from_shutter_to_disk_includes_the_write(monkeypatch, tmp_path, caplog, config, seconds):
    body = _raw_body() if config.image_format == "RAW+JPEG" else Body(
        serial="AAA111", card=EVEN_CARD, image=JPEG)
    backend = _backend(monkeypatch, body)
    _clock_moved_by_writes(monkeypatch, backend, 1.5)
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    backend._capture_image_once(tmp_path / "page.jpg", config)

    [(_level, line)] = _lines(caplog)
    assert f" in {seconds} from shutter to disk" in line


def test_a_body_with_no_identity_of_its_own_is_named_by_position(monkeypatch, tmp_path):
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    backend = _backend(monkeypatch, body)
    held = backend._body_at(0)
    held.identity_clash = "canon325b_AAA111"
    monkeypatch.setattr(backend, "_in_use", _in_use_returning(held))
    seen = []

    backend._capture_image_once(tmp_path / "page.jpg", _config(),
                                body_identified=lambda *a: seen.append(a))

    assert seen == [(None, f"{held.slug}_idx0")]


def _in_use_returning(body):
    import contextlib

    @contextlib.contextmanager
    def in_use(*args, **kwargs):
        with body.lock:
            yield body

    return in_use


def test_a_format_chdk_does_not_take(monkeypatch, tmp_path):
    backend = _backend(monkeypatch, Body(serial="AAA111", card=EVEN_CARD, image=JPEG))
    with pytest.raises(RuntimeError) as info:
        backend._capture_image_once(tmp_path / "page.jpg", _config(image_format="TIFF"))
    assert str(info.value) == (
        f"A CHDK camera captures {' or '.join(chdk_capture._IMAGE_FORMATS)}, not TIFF. "
        "Choose one of those for this camera.")


@pytest.mark.parametrize("name, shown", [("page.cr2", ".cr2"), ("page", "a file with no suffix")])
def test_a_name_that_is_not_a_jpeg(monkeypatch, tmp_path, name, shown):
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    backend = _backend(monkeypatch, body)
    with pytest.raises(RuntimeError) as info:
        backend._capture_image_once(tmp_path / name, _config())
    assert str(info.value) == (
        f"CHDK remote capture returns a JPEG, so it cannot be saved as {shown} ({name}). "
        "The camera's configured encoding and the name the capture service chose have to "
        "agree, and this backend must not choose a different one: the service checks that "
        "the name it picked is free, and a name chosen here would not have been checked.")
    assert body.shots == []


def test_raw_on_a_library_without_it(monkeypatch, tmp_path):
    body = _raw_body(old_library=True)
    backend = _backend(monkeypatch, body)
    seen = []
    with pytest.raises(RuntimeError) as info:
        backend._capture_image_once(tmp_path / "page.jpg", _config(image_format="RAW+JPEG"),
                                    body_identified=seen.append)
    assert str(info.value) == (
        f"RAW capture on {PORT} needs pychdk {chdk_capture._PYCHDK_DNG_VERSION} or later, whose "
        "shoot() returns the DNG and the JPEG of one exposure. The installed pychdk does "
        "not have it. Capture in JPEG, or update pychdk.")
    # The body is identified before the refusal, and stays open.
    assert seen == ["canon325b_AAA111"]
    assert backend._body_at(0) is not None


@pytest.mark.parametrize("image, dng, raw", [(b"", None, False), (JPEG, b"", True)])
def test_an_empty_shot(monkeypatch, tmp_path, caplog, image, dng, raw):
    kwargs = {"image": image} if not raw else {"image": image, "dng": dng}
    body = _raw_body(**kwargs) if raw else Body(serial="AAA111", card=EVEN_CARD, **kwargs)
    backend = _backend(monkeypatch, body)
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    with pytest.raises(RuntimeError) as info:
        backend._capture_image_once(
            tmp_path / "page.jpg", _config(image_format="RAW+JPEG" if raw else None))

    assert type(info.value) is RuntimeError
    assert str(info.value) == f"CHDK capture on {PORT} returned no image data"
    assert _lines(caplog) == [
        ("ERROR", f"[chdk] body 0 ({PORT}): remote capture returned no bytes after 0.50s"),
    ]
    assert backend._body_at(0) is None
    assert (1, 4) in backend._evicted


def test_a_timeout_switching_to_record_mode(monkeypatch, tmp_path, caplog):
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG,
                mode_error=TimeoutError("Script still running after 5s"))
    backend = _backend(monkeypatch, body)
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    with pytest.raises(CaptureTimeoutError) as info:
        backend._capture_image_once(tmp_path / "page.jpg", _config())

    assert str(info.value) == f"{PORT}: switching to record mode timed out after 0.5s"
    assert isinstance(info.value.__cause__, TimeoutError)
    assert _lines(caplog) == [(
        "ERROR",
        f"[chdk] body 0 ({PORT}): switching to record mode timed out after 0.50s "
        "(Script still running after 5s)",
    )]
    assert backend._body_at(0) is None
    assert body.shots == []


def test_a_timeout_entering_alt_mode_on_a_second_capture(monkeypatch, tmp_path, caplog):
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    backend = _backend(monkeypatch, body)
    backend._capture_image_once(tmp_path / "one.jpg", _config())

    def alt(_body):
        raise TimeoutError("alt never came")

    monkeypatch.setattr(backend, "_assert_alt", alt)
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    caplog.clear()

    with pytest.raises(CaptureTimeoutError) as info:
        backend._capture_image_once(tmp_path / "two.jpg", _config())

    assert str(info.value) == f"{PORT}: entering ALT mode timed out after 0.5s"
    assert _lines(caplog) == [(
        "ERROR",
        f"[chdk] body 0 ({PORT}): entering ALT mode timed out after 0.50s (alt never came)",
    )]
    assert len(body.shots) == 1


def test_a_timeout_in_the_remote_capture(monkeypatch, tmp_path, caplog):
    body = Body(serial="AAA111", card=EVEN_CARD,
                shoot_error=TimeoutError("Remote capture did not complete"))
    backend = _backend(monkeypatch, body)
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    with pytest.raises(CaptureTimeoutError) as info:
        backend._capture_image_once(tmp_path / "page.jpg", _config())

    assert str(info.value) == f"{PORT}: remote capture timed out after 0.5s"
    assert _lines(caplog) == [(
        "ERROR",
        f"[chdk] body 0 ({PORT}): remote capture timed out after 0.50s "
        "(Remote capture did not complete)",
    )]


def test_a_ptp_failure(monkeypatch, tmp_path, caplog):
    body = Body(serial="AAA111", card=EVEN_CARD, shoot_error=PTPError(0x2002))
    backend = _backend(monkeypatch, body)
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    with pytest.raises(RuntimeError) as info:
        backend._capture_image_once(tmp_path / "page.jpg", _config())

    assert type(info.value) is RuntimeError
    assert str(info.value) == (
        f"CHDK capture failed on {PORT} during remote capture with PTP 0x2002: PTP error 0x2002")
    assert isinstance(info.value.__cause__, PTPError)
    assert _lines(caplog) == [(
        "ERROR",
        f"[chdk] body 0 ({PORT}): remote capture failed with PTP 0x2002 after 0.50s: "
        "PTP error 0x2002",
    )]
    assert backend._body_at(0) is None


def test_a_body_gone_from_the_bus(monkeypatch, tmp_path, caplog):
    body = Body(serial="AAA111", card=EVEN_CARD,
                shoot_error=OSError(errno.ENODEV, "No such device"))
    backend = _backend(monkeypatch, body)
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    with pytest.raises(chdk_errors._BodyGoneError) as info:
        backend._capture_image_once(tmp_path / "page.jpg", _config())

    assert info.value.identity == "canon325b_AAA111"
    assert str(info.value) == (
        f"CHDK capture failed on {PORT} during remote capture with OSError: "
        "[Errno 19] No such device")
    assert _lines(caplog) == [(
        "ERROR",
        f"[chdk] body 0 ({PORT}): remote capture failed with OSError after 0.50s: "
        "[Errno 19] No such device",
    )]


def test_a_dng_the_library_cannot_assemble(monkeypatch, tmp_path, caplog):
    body = _raw_body(shoot_error=DngError("raw length 3 is not 9"))
    backend = _backend(monkeypatch, body)
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    with pytest.raises(chdk_errors.IncompleteCaptureError) as info:
        backend._capture_image_once(tmp_path / "page.jpg", _config(image_format="RAW+JPEG"))

    assert "its raw data could not be assembled into a DNG (raw length 3 is not 9)" in str(info.value)
    lines = _lines(caplog)
    assert lines[0][0] == "ERROR"
    assert lines[0][1].startswith(
        f"[chdk] body 0 ({PORT}): remote capture refused, its raw data could not be "
        "assembled into a DNG (raw length 3 is not 9): no file in ")
    # The refusal raises before the failure line and the eviction.
    assert not any("failed with" in m for _, m in lines)
    assert not list(tmp_path.iterdir())
