"""This suite pins, step by step, five pieces of GPhoto2Backend and
_PTPSession: how _build_port_map lays detected bodies out on indices and
prunes its caches, how settle_exposure writes, reads back and reports the
unit's exposure, how capture_image resolves a capture's format and names the
body before the shutter (and, for a capture that must be JPEG, reads the
camera's format, writes JPEG and sets the format back; on a body with a
chosen exposure, reads the exposure once more and sets back a value changed
on the camera, hold_unit_exposure), and the order of every lock, claim, read, release
and publication _identify_unknown_ports and _enumerate_port_map make for
each port, with the rows and log lines they produce.

The backend is built without its constructor, and every step these methods
delegate (sessions, brief claims, serial learning, pins) is replaced by a
recorder, so each trace is the method's own decisions. No camera and no
python-gphoto2 are needed.

Version: 0.5.0
"""

import contextlib
import logging
import threading
import types

import pytest

import capture.backends.gphoto2_backend as gb
from capture.backends import gphoto2_exposure, gphoto2_init, gphoto2_ports, gphoto2_ptp_session, usb_topology
from capture.backends.base import normalise_image_format
from capture.backends.errors import CameraNotAnsweringError, CameraNotConnectedError, CaptureFormatUnavailableError

pytestmark = pytest.mark.unit

LOGGER = "test.gphoto2.steps"


def _logs(caplog):
    return [(r.levelname, r.getMessage()) for r in caplog.records if r.name == LOGGER]


def _bare_backend():
    backend = object.__new__(gb.GPhoto2Backend)
    backend.logger = logging.getLogger(LOGGER)
    backend._map_lock = threading.Lock()
    backend._port_map = {}
    backend._logged_port_map = None
    backend._pins = {}
    backend._serial_by_port = {}
    backend._roles_by_port = {}
    backend._body_model_by_port = {}
    backend._usb_attachments = {}
    backend._last_detected = []
    backend._last_scan_at = None
    backend._log_lines = None
    return backend


# ---------------------------------------------------------------------------
# _build_port_map
# ---------------------------------------------------------------------------


class _Occupy:
    def __init__(self):
        self.calls = []

    def occupy(self, index, port, serial):
        self.calls.append((index, port, serial))


def test_build_port_map_lays_out_by_pin_then_lowest_free_index(caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    backend = _bare_backend()
    backend._log_lines = _Occupy()
    pins = {2: "S9", 0: "S2", 6: "S2"}
    serial_by_port = {"p1": "S1", "p2": "S2", "p3": "S3", "p4": "S2", "gone": "S8"}
    backend._body_model_by_port = {"p1": ("m", "S1", "b"), "gone": ("m", "S8", "b")}
    backend._roles_by_port = {"p2": ("hw", "left"), "gone": ("hw", "right")}
    detected = [("M1", "p1"), ("M2", "p2"), ("M3", "p3"), ("M4", "p4"), ("M5", "p5")]

    port_map = backend._build_port_map(pins, serial_by_port, detected)

    assert port_map == {1: ("M1", "p1"), 0: ("M2", "p2"), 3: ("M3", "p3"),
                        4: ("M4", "p4"), 5: ("M5", "p5")}
    assert list(port_map) == [1, 0, 3, 4, 5]
    # The caches passed in and held are pruned in place.
    assert serial_by_port == {"p1": "S1", "p2": "S2", "p3": "S3", "p4": "S2"}
    assert backend._body_model_by_port == {"p1": ("m", "S1", "b")}
    assert backend._roles_by_port == {"p2": ("hw", "left")}
    assert backend._log_lines.calls == [
        (1, "p1", "S1"), (0, "p2", "S2"), (3, "p3", "S3"), (4, "p4", "S2"), (5, "p5", None),
    ]
    assert _logs(caplog) == [
        ("INFO", "[gphoto2] Detected camera 0: M2 on p2"),
        ("INFO", "[gphoto2] Detected camera 1: M1 on p1"),
        ("INFO", "[gphoto2] Detected camera 3: M3 on p3"),
        ("INFO", "[gphoto2] Detected camera 4: M4 on p4"),
        ("INFO", "[gphoto2] Detected camera 5: M5 on p5"),
    ]
    # A detection passed in is not remembered.
    assert backend._last_detected == [] and backend._last_scan_at is None


def test_build_port_map_with_no_pins_is_positional():
    backend = _bare_backend()
    port_map = backend._build_port_map({}, {}, [("A", "p1"), ("B", "p2")])
    assert port_map == {0: ("A", "p1"), 1: ("B", "p2")}


def test_build_port_map_detects_when_given_no_detection(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    backend = _bare_backend()
    events = []

    class Camera:
        @staticmethod
        def autodetect():
            events.append("autodetect")
            return [["A", "p1"], ["B", "p2"]]

    @contextlib.contextmanager
    def unattributed():
        events.append("enter unattributed")
        yield
        events.append("leave unattributed")

    monkeypatch.setattr(gphoto2_init, "gp", types.SimpleNamespace(Camera=Camera), raising=False)
    monkeypatch.setattr(gb.camera_log_lines, "unattributed", unattributed)
    monkeypatch.setattr(gphoto2_init, "_usb_attachment", lambda port: ("att", port))
    monkeypatch.setattr(gphoto2_init, "_monotonic", lambda: 42.0)

    port_map = backend._build_port_map({}, {})

    assert events == ["enter unattributed", "autodetect", "leave unattributed"]
    assert port_map == {0: ("A", "p1"), 1: ("B", "p2")}
    assert backend._usb_attachments == {"p1": ("att", "p1"), "p2": ("att", "p2")}
    assert backend._last_detected == [("A", "p1"), ("B", "p2")]
    assert backend._last_scan_at == 42.0


def test_build_port_map_with_nothing_detected_warns(caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    backend = _bare_backend()
    backend._logged_port_map = {0: ("A", "p1")}
    serial_by_port = {"p1": "S1"}

    assert backend._build_port_map({0: "S1"}, serial_by_port, []) == {}
    assert serial_by_port == {}
    assert _logs(caplog) == [
        ("INFO", "[gphoto2] Camera 0: A on p1 is no longer detected"),
        ("WARNING", "[gphoto2] No cameras detected by autodetect()."),
    ]


# ---------------------------------------------------------------------------
# _PTPSession.settle_exposure
# ---------------------------------------------------------------------------


def _session(monkeypatch, events, read, *, refuse=(), readback=None, readback_fails=False):
    session = object.__new__(gphoto2_ptp_session._PTPSession)
    session.port = "usb:001,004"
    session._label = "Camera 0 (left)"
    session._logger = logging.getLogger(LOGGER)
    session.exposure_read = dict(read)
    session.exposure_choices = {"iso": ["100", "200"], "aperture": ["4"]}

    def set_config(widget, value):
        events.append(("set", widget, value))
        return widget not in refuse

    class Cam:
        def get_config(self):
            events.append(("get_config",))
            if readback_fails:
                raise RuntimeError("busy")
            return "cfg"

    @contextlib.contextmanager
    def wait_log(port, reason):
        events.append(("wait", port, reason))
        yield {}

    session._set_config = set_config
    session._cam = Cam()
    monkeypatch.setattr(gphoto2_init, "_wait_log", wait_log)
    monkeypatch.setattr(gphoto2_exposure, "_exposure_of", lambda cfg: (dict(readback or {}), {"iso": ["400"]}))
    return session


def test_settle_exposure_with_nothing_chosen(monkeypatch):
    events = []
    for chosen in (None, {}, {"iso": None, "other": "x"}):
        session = _session(monkeypatch, events, {"iso": "100"})
        session.settle_exposure(chosen)
        assert session.exposure_unconfirmed == [] and session.exposure_set == {}
    assert events == []


def test_settle_exposure_writes_reads_back_and_reports(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _session(
        monkeypatch, events,
        read={"white_balance": "Daylight", "iso": "100", "shutter_speed": "1/60"},
        refuse={"shutterspeed"},
        readback={"white_balance": "Daylight", "iso": "200", "shutter_speed": "1/60", "aperture": "5.6"},
    )
    chosen = {"aperture": "8", "shutter_speed": "1/125", "iso": "200", "white_balance": "Daylight"}

    session.settle_exposure(chosen)

    # Written in KEYS order, the one already held skipped; read back once.
    assert events == [
        ("set", "iso", "200"),
        ("set", "shutterspeed", "1/125"),
        ("set", "aperture", "8"),
        ("wait", "usb:001,004", "exposure read-back"),
        ("get_config",),
    ]
    assert session.exposure_read == {
        "white_balance": "Daylight", "iso": "200", "shutter_speed": "1/60", "aperture": "5.6"}
    assert session.exposure_choices == {"iso": ["400"], "aperture": ["4"]}
    assert session.exposure_set == {"white_balance": "Daylight", "iso": "200"}
    # The open's read-back is what confirms a setting for the check.
    assert session.exposure_confirmed == {"white_balance": "Daylight", "iso": "200"}
    assert session.exposure_unconfirmed == ["shutter_speed", "aperture"]
    assert _logs(caplog) == [
        ("WARNING", "[gphoto2] Camera 0 (left): shutter_speed was not set to '1/125': "
                    "the camera refused it; captures go on with the camera's own setting"),
        ("WARNING", "[gphoto2] Camera 0 (left): aperture was not set to '8': "
                    "the camera reads '5.6'; captures go on with the camera's own setting"),
        ("INFO", "[gphoto2] Camera 0 (left): exposure set by the unit: "
                 "white_balance='Daylight', iso='200'"),
    ]


def test_settle_exposure_when_the_read_back_fails(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _session(monkeypatch, events, read={"iso": "100", "aperture": "8"}, readback_fails=True)

    session.settle_exposure({"iso": "200", "aperture": "8", "white_balance": "Auto"})

    assert events == [
        ("set", "whitebalance", "Auto"),
        ("set", "iso", "200"),
        ("wait", "usb:001,004", "exposure read-back"),
        ("get_config",),
    ]
    # What was read at open stands; a setting written is unconfirmed, one
    # already held is set.
    assert session.exposure_read == {"iso": "100", "aperture": "8"}
    assert session.exposure_set == {"aperture": "8"}
    assert session.exposure_unconfirmed == ["white_balance", "iso"]
    assert [m for _, m in _logs(caplog)] == [
        "[gphoto2] Camera 0 (left): white_balance was not set to 'Auto': it could not be "
        "read back; captures go on with the camera's own setting",
        "[gphoto2] Camera 0 (left): iso was not set to '200': it could not be read back; "
        "captures go on with the camera's own setting",
        "[gphoto2] Camera 0 (left): exposure set by the unit: aperture='8'",
    ]


def test_settle_exposure_with_nothing_confirmed_logs_no_summary(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _session(monkeypatch, events, read={}, refuse={"iso"}, readback={})
    session.settle_exposure({"iso": "200"})
    assert session.exposure_set == {}
    assert [lvl for lvl, _ in _logs(caplog)] == ["WARNING"]


def test_settle_exposure_when_the_camera_returns_no_settings_tree(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _session(monkeypatch, events, read={"iso": "100", "aperture": "8"})
    monkeypatch.undo()
    session._cam = types.SimpleNamespace(get_config=lambda: None)
    monkeypatch.setattr(gphoto2_init, "_wait_log", lambda port, reason: contextlib.nullcontext())

    session.settle_exposure({"iso": "200", "aperture": "8"})

    # A None tree is not a read: what was read at open stands, as when the
    # fetch raises, and a setting written is unconfirmed.
    assert session.exposure_read == {"iso": "100", "aperture": "8"}
    assert session.exposure_choices == {"iso": ["100", "200"], "aperture": ["4"]}
    assert session.exposure_set == {"aperture": "8"}
    assert session.exposure_unconfirmed == ["iso"]


# ---------------------------------------------------------------------------
# capture_image
# ---------------------------------------------------------------------------


class _CaptureSession:
    def __init__(self, events, stored_format=None, model="Canon EOS"):
        self.events = events
        self.stored_format = stored_format
        self.model = model

    def apply_dslr_config(self, config, **kwargs):
        self.events.append(("apply", getattr(config, "image_format", "?"), kwargs))
        self.config = config

    def capture(self, output_path, **kwargs):
        from pathlib import Path

        self.events.append(("capture", kwargs))
        return 1.234, Path(output_path).with_suffix(".cr2")


def _capture_backend(monkeypatch, session, hw_id="canon_S1", mismatch=None, fail=None):
    backend = _bare_backend()
    events = session.events
    monkeypatch.setattr(
        gphoto2_init, "gp", types.SimpleNamespace(GPhoto2Error=type("GPhoto2Error", (Exception,), {})),
        raising=False)
    backend._sessions = {0: session}
    backend._get_camera_lock = lambda index: _RecLock(events, index)

    def get_or_open(index):
        events.append(("open", index))
        if fail is not None:
            raise fail
        return session

    backend._get_or_open_session = get_or_open
    backend._body_hardware_id = lambda index, s: hw_id
    backend._preview_attempt = lambda: (7, 0.0)
    backend._end_preview_failure_run_at = lambda index, n: events.append(("end_run", index, n))
    backend._check_produced_format = lambda index, s, intended, path: (
        events.append(("check", intended, path.name)) or mismatch)
    backend._write_camera_log_lines = lambda index, s, exc: events.append(("log_lines", index, type(exc).__name__))
    backend._close_session = lambda index: events.append(("close", index))
    backend._system_log = lambda **row: events.append(("system_log", row))
    return backend


class _RecLock:
    def __init__(self, events, index):
        self.events, self.index = events, index

    def __enter__(self):
        self.events.append(("lock", self.index))

    def __exit__(self, *a):
        self.events.append(("unlock", self.index))


def _cfg(image_format=None):
    from capture.camera import CameraConfig

    return CameraConfig(camera_index=0, image_format=image_format)


def test_capture_with_a_stored_format_and_none_named(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _CaptureSession(events, stored_format="RAW")
    backend = _capture_backend(monkeypatch, session)
    seen = []

    def identified(*args):
        seen.append(*args)
        events.append(("identified",) + args)

    out = backend.capture_image("/x/a.jpg", _cfg(), focus_check=True, body_identified=identified)

    assert out == ("/x/a.cr2", None)
    assert seen == ["canon_S1"]
    assert events == [
        ("lock", 0), ("open", 0),
        # Once, under the lock, after the open and before the shutter.
        ("identified", "canon_S1"),
        ("apply", None, {"image_format": "RAW"}),
        ("capture", {"focus_check": True}),
        ("end_run", 0, 7),
        ("check", "RAW", "a.cr2"),
        ("unlock", 0),
    ]
    assert _logs(caplog) == [("INFO", "[gphoto2] Camera 0: captured a.cr2 in 1.23s")]


def test_capture_with_a_named_format_and_none_stored(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _CaptureSession(events, stored_format=None)
    backend = _capture_backend(monkeypatch, session, hw_id=None)
    seen = []
    config = _cfg("raw")

    backend.capture_image(
        "/x/a.jpg", config,
        body_identified=lambda *a: (seen.append(a), events.append(("identified",) + a)),
    )

    assert seen == [(None, gphoto2_ports._hardware_id("Canon EOS", "idx0"))]
    assert events[2] == ("identified", None, gphoto2_ports._hardware_id("Canon EOS", "idx0"))
    assert events[3:6] == [("apply", None, {}), ("capture", {}), ("end_run", 0, 7)]
    assert events[6] == ("check", None, "a.cr2")
    # The caller's config is left as it was; a copy carries the cleared format.
    assert config.image_format == "raw" and session.config is not config
    assert _logs(caplog)[0] == (
        "INFO",
        f"[gphoto2] Camera 0: the capture's format {normalise_image_format('raw') or 'raw'} "
        "was not applied: the session holds no stored format for this body, so the capture "
        "is taken in the format the camera holds",
    )


def test_capture_with_a_named_format_and_a_stored_one(monkeypatch):
    events = []
    session = _CaptureSession(events, stored_format="JPEG")
    backend = _capture_backend(monkeypatch, session)
    config = _cfg("RAW")
    backend.capture_image("/x/a.jpg", config)
    assert events[2] == ("apply", "RAW", {"image_format": "JPEG"})
    assert session.config is config
    assert events[5] == ("check", "RAW", "a.cr2")


def test_capture_with_an_unknown_body_ignores_the_stored_format(monkeypatch):
    events = []
    session = _CaptureSession(events, stored_format="RAW")
    backend = _capture_backend(monkeypatch, session, hw_id=None)
    backend.capture_image("/x/a.jpg", _cfg())
    assert events[2] == ("apply", None, {})
    assert events[5] == ("check", None, "a.cr2")


def test_capture_writes_a_format_mismatch_after_the_lock(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _CaptureSession(events, stored_format="RAW")
    backend = _capture_backend(monkeypatch, session, mismatch={"kind": "format"})
    backend.capture_image("/x/a.jpg", _cfg())
    assert events[-2:] == [("unlock", 0), ("system_log", {"kind": "format"})]

    events.clear()

    def failing_log(**row):
        events.append(("system_log", row))
        raise OSError("db locked")

    backend._system_log = failing_log
    assert backend.capture_image("/x/a.jpg", _cfg()) == ("/x/a.cr2", None)
    assert events[-4:] == [("system_log", {"kind": "format"}), ("lock", 0), ("close", 0), ("unlock", 0)]
    assert _logs(caplog)[-1] == (
        "WARNING",
        "[gphoto2] Camera 0: the system log row for a capture format mismatch was not "
        "written (OSError('db locked'))",
    )


def test_capture_open_failures(monkeypatch):
    events = []
    session = _CaptureSession(events)
    backend = _capture_backend(monkeypatch, session, fail=CameraNotConnectedError("no body"))
    with pytest.raises(CameraNotConnectedError):
        backend.capture_image("/x/a.jpg", _cfg())
    assert events == [("lock", 0), ("open", 0), ("unlock", 0)]

    events.clear()
    backend = _capture_backend(monkeypatch, session, fail=ValueError("odd"))
    with pytest.raises(ValueError):
        backend.capture_image("/x/a.jpg", _cfg())
    assert events == [("lock", 0), ("open", 0), ("log_lines", 0, "ValueError"), ("unlock", 0)]


def test_capture_failure_closes_and_reports(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []

    class Failing(_CaptureSession):
        def capture(self, output_path, **kwargs):
            self.events.append(("capture", kwargs))
            raise gb.CaptureTimeoutError("no file in 30s")

    session = Failing(events, stored_format="RAW")
    backend = _capture_backend(monkeypatch, session)
    with pytest.raises(RuntimeError) as info:
        backend.capture_image("/x/a.jpg", _cfg())
    assert str(info.value) == "DSLR capture failed: no file in 30s"
    assert events[-3:] == [("log_lines", 0, "CaptureTimeoutError"), ("close", 0), ("unlock", 0)]
    assert _logs(caplog)[-1] == (
        "ERROR", "[gphoto2] Camera 0: capture timed out: no file in 30s; session closed")

    events.clear()

    class Other(_CaptureSession):
        def capture(self, output_path, **kwargs):
            raise KeyError("x")

    backend = _capture_backend(monkeypatch, Other(events, stored_format="RAW"))
    with pytest.raises(KeyError):
        backend.capture_image("/x/a.jpg", _cfg())
    assert events[-3:] == [("log_lines", 0, "KeyError"), ("close", 0), ("unlock", 0)]


# --- a capture that requires its format (a quick scan) -------------------------


class _QuickSession(_CaptureSession):
    """A live session whose imageformat widget is read and written; its capture produces `.jpg` on "L", else `.cr2`."""

    def __init__(self, events, held, stored_format=None, refuse=(), unreadable=False):
        super().__init__(events, stored_format=stored_format)
        self.held = held
        self.refuse = set(refuse)
        self.unreadable = unreadable
        self.imageformat_set = None
        self.opened_imageformat = None
        self._cam = object()

    def _get_config(self, key):
        self.events.append(("read", key))
        return None if self.unreadable else self.held

    def _set_config(self, key, value):
        self.events.append(("set", key, value))
        if value in self.refuse:
            return False
        self.held = value
        return True

    def capture(self, output_path, **kwargs):
        from pathlib import Path

        self.events.append(("capture", kwargs))
        suffix = ".jpg" if self.held == "L" else ".cr2"
        return 1.234, Path(output_path).with_suffix(suffix)


def _quick_cfg():
    config = _cfg("JPEG")
    config.image_format_required = True
    return config


def _quick_backend(monkeypatch, session, hw_id="canon_S1", adopts=None):
    """_capture_backend, with _adopt_format recorded: it answers `adopts`."""
    backend = _capture_backend(monkeypatch, session, hw_id=hw_id)

    def adopt(index, s, hardware_id):
        session.events.append(("adopt", hardware_id, s.opened_imageformat))
        return adopts

    backend._adopt_format = adopt
    return backend


def _restore_failed(held, stored):
    return (
        f"camera 0 held imageformat={held!r} before a capture that had to be JPEG and could not be "
        f"set back to it; the session was closed and dropped, so the next session open sets the "
        f"stored format {stored}"
    )


def test_a_required_format_is_written_before_the_shutter_and_set_back_after(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _QuickSession(events, held="RAW", stored_format="RAW+JPEG")
    backend = _quick_backend(monkeypatch, session)
    config = _quick_cfg()

    out = backend.capture_image("/x/a.jpg", config, body_identified=lambda *a: events.append(("identified",) + a))

    assert out == ("/x/a.jpg", None)
    assert events == [
        ("lock", 0), ("open", 0),
        ("identified", "canon_S1"),
        ("read", "imageformat"),
        ("set", "imageformat", "L"),
        ("apply", "JPEG", {"image_format": "RAW+JPEG"}),
        ("capture", {}),
        ("end_run", 0, 7),
        ("check", "JPEG", "a.jpg"),
        ("set", "imageformat", "RAW"),
        ("unlock", 0),
    ]
    # The caller's configuration is the one applied; the session records what it set last.
    assert session.config is config and session.imageformat_set == "RAW"
    assert _logs(caplog) == [
        ("INFO", "[gphoto2] Camera 0: imageformat set to 'L' for a capture that must be JPEG; "
                 "the camera held 'RAW'"),
        ("INFO", "[gphoto2] Camera 0: captured a.jpg in 1.23s"),
        ("INFO", "[gphoto2] Camera 0: imageformat set back to 'RAW'"),
    ]


def test_with_nothing_stored_the_cameras_value_is_adopted_before_any_write(monkeypatch):
    events = []
    session = _QuickSession(events, held="RAW", stored_format=None)
    backend = _quick_backend(monkeypatch, session, adopts="RAW+JPEG")

    assert backend.capture_image("/x/a.jpg", _quick_cfg()) == ("/x/a.jpg", None)

    assert events[2:6] == [
        ("read", "imageformat"),
        # The adoption is given the value just read, as an open gives it the value read at open.
        ("adopt", "canon_S1", "RAW"),
        ("set", "imageformat", "L"),
        ("apply", "JPEG", {}),
    ]
    assert events[-2:] == [("set", "imageformat", "RAW"), ("unlock", 0)]
    assert session.stored_format == "RAW+JPEG"


@pytest.mark.parametrize("hw_id, adopts, problem", [
    (None, None, "the body has no identity, so no capture format can be stored for it"),
    ("canon_S1", None, "no capture format is stored for the body and the camera's imageformat='RAW + L' "
                       "is not one Captua adopts"),
])
def test_a_required_format_with_no_stored_format_to_return_to_is_refused_before_any_write(
        monkeypatch, caplog, hw_id, adopts, problem):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    held = "RAW" if hw_id is None else "RAW + L"
    session = _QuickSession(events, held=held, stored_format=None)
    backend = _quick_backend(monkeypatch, session, hw_id=hw_id, adopts=adopts)

    with pytest.raises(CaptureFormatUnavailableError) as info:
        backend.capture_image("/x/a.jpg", _quick_cfg())

    assert info.value.reason == CaptureFormatUnavailableError.NOT_CHOSEN
    assert not [e for e in events if e[0] in ("set", "apply", "capture", "close")]
    assert events[-1] == ("unlock", 0)
    assert _logs(caplog) == [
        ("WARNING", "[gphoto2] Camera 0: a capture that must be JPEG was refused before the "
                    f"shutter: {problem}"),
    ]


def test_a_required_format_the_camera_holds_is_neither_written_nor_set_back(monkeypatch):
    """Nothing is written, so neither an identity nor a stored format is needed."""
    events = []
    session = _QuickSession(events, held="L", stored_format=None)
    backend = _quick_backend(monkeypatch, session, hw_id=None)

    backend.capture_image("/x/a.jpg", _quick_cfg())

    assert events == [
        ("lock", 0), ("open", 0),
        ("read", "imageformat"),
        ("apply", "JPEG", {}),
        ("capture", {}),
        ("end_run", 0, 7),
        ("check", "JPEG", "a.jpg"),
        ("unlock", 0),
    ]
    assert session.imageformat_set == "L"


def test_a_required_format_is_refused_before_the_shutter_when_the_camera_cannot_be_read(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _QuickSession(events, held="RAW", unreadable=True)
    backend = _quick_backend(monkeypatch, session)

    with pytest.raises(CaptureFormatUnavailableError) as info:
        backend.capture_image("/x/a.jpg", _quick_cfg())

    assert info.value.reason == CaptureFormatUnavailableError.UNAVAILABLE
    assert events == [("lock", 0), ("open", 0), ("read", "imageformat"), ("unlock", 0)]
    assert _logs(caplog) == [
        ("WARNING", "[gphoto2] Camera 0: a capture that must be JPEG was refused before the "
                    "shutter: the camera's imageformat could not be read"),
    ]


def test_a_required_format_the_camera_refuses_is_set_back_and_refused_before_the_shutter(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _QuickSession(events, held="RAW", stored_format="RAW+JPEG", refuse={"L"})
    backend = _quick_backend(monkeypatch, session)

    with pytest.raises(CaptureFormatUnavailableError) as info:
        backend.capture_image("/x/a.jpg", _quick_cfg())

    assert info.value.reason == CaptureFormatUnavailableError.UNAVAILABLE
    assert events == [
        ("lock", 0), ("open", 0),
        ("read", "imageformat"),
        ("set", "imageformat", "L"),
        ("set", "imageformat", "RAW"),
        ("unlock", 0),
    ]
    assert _logs(caplog) == [
        ("WARNING", "[gphoto2] Camera 0: a capture that must be JPEG was refused before the "
                    "shutter: the camera refused imageformat='L'"),
        ("INFO", "[gphoto2] Camera 0: imageformat set back to 'RAW'"),
    ]


def test_a_refused_format_whose_set_back_fails_closes_the_session(monkeypatch):
    events = []
    session = _QuickSession(events, held="RAW", stored_format="RAW+JPEG", refuse={"L", "RAW"})
    backend = _quick_backend(monkeypatch, session)

    with pytest.raises(CaptureFormatUnavailableError):
        backend.capture_image("/x/a.jpg", _quick_cfg())

    assert events[3:] == [
        ("set", "imageformat", "L"),
        ("set", "imageformat", "RAW"),
        ("close", 0),
        ("unlock", 0),
        ("system_log", {
            "level": "ERR", "action": "capture_format_restore_failed", "subject": "camera 0",
            "detail": _restore_failed("RAW", "RAW+JPEG"),
        }),
    ]


def test_a_set_back_that_fails_after_the_capture_closes_the_session_and_is_logged(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _QuickSession(events, held="RAW", stored_format="RAW+JPEG", refuse={"RAW"})
    backend = _quick_backend(monkeypatch, session)

    # The picture was taken in JPEG and is returned.
    assert backend.capture_image("/x/a.jpg", _quick_cfg()) == ("/x/a.jpg", None)

    detail = _restore_failed("RAW", "RAW+JPEG")
    assert events[-5:] == [
        ("check", "JPEG", "a.jpg"),
        ("set", "imageformat", "RAW"),
        ("close", 0),
        ("unlock", 0),
        ("system_log", {"level": "ERR", "action": "capture_format_restore_failed",
                        "subject": "camera 0", "detail": detail}),
    ]
    assert _logs(caplog)[-1] == ("ERROR", f"[gphoto2] Camera 0: {detail}")


def test_a_set_back_that_raises_after_the_capture_closes_the_session_and_keeps_the_picture(monkeypatch):
    events = []

    class Raising(_QuickSession):
        def _set_config(self, key, value):
            if value == "RAW":
                self.events.append(("set", key, value))
                raise AttributeError("'NoneType' object has no attribute 'get_config'")
            return super()._set_config(key, value)

    session = Raising(events, held="RAW", stored_format="RAW+JPEG")
    backend = _quick_backend(monkeypatch, session)
    assert backend.capture_image("/x/a.jpg", _quick_cfg()) == ("/x/a.jpg", None)
    assert [e[0] for e in events[-4:]] == ["set", "close", "unlock", "system_log"]


def test_a_failed_capture_that_required_its_format_sets_it_back_before_the_close(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []

    class Failing(_QuickSession):
        def capture(self, output_path, **kwargs):
            self.events.append(("capture", kwargs))
            raise gb.CaptureTimeoutError("no file in 30s")

    session = Failing(events, held="RAW", stored_format="RAW+JPEG")
    backend = _quick_backend(monkeypatch, session)
    with pytest.raises(RuntimeError) as info:
        backend.capture_image("/x/a.jpg", _quick_cfg())
    assert str(info.value) == "DSLR capture failed: no file in 30s"
    assert events[3:] == [
        ("set", "imageformat", "L"),
        ("apply", "JPEG", {"image_format": "RAW+JPEG"}),
        ("capture", {}),
        ("log_lines", 0, "CaptureTimeoutError"),
        ("set", "imageformat", "RAW"),
        ("close", 0),
        ("unlock", 0),
    ]

    # A set-back that fails there too is written to the system log once the lock is released.
    events.clear()
    session = Failing(events, held="RAW", stored_format="RAW+JPEG", refuse={"RAW"})
    backend = _quick_backend(monkeypatch, session)
    with pytest.raises(RuntimeError) as info:
        backend.capture_image("/x/a.jpg", _quick_cfg())
    assert str(info.value) == "DSLR capture failed: no file in 30s"
    assert [e[0] for e in events[-4:]] == ["set", "close", "unlock", "system_log"]
    assert events[-1][1]["action"] == "capture_format_restore_failed"


@pytest.mark.parametrize("error", [gb.CaptureTimeoutError("no file in 30s"), KeyboardInterrupt()])
def test_a_capture_whose_session_closed_itself_raises_its_own_error_and_drops_the_session(
        monkeypatch, error):
    """_close_failed_capture closes the session inside capture(): no write is tried on it."""
    events = []

    class ClosedOnFailure(_QuickSession):
        def capture(self, output_path, **kwargs):
            self.events.append(("capture", kwargs))
            self._cam = None
            raise error

    session = ClosedOnFailure(events, held="RAW", stored_format="RAW+JPEG")
    backend = _quick_backend(monkeypatch, session)
    interrupt = isinstance(error, KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt if interrupt else RuntimeError) as info:
        backend.capture_image("/x/a.jpg", _quick_cfg())
    row = ("system_log", {"level": "ERR", "action": "capture_format_restore_failed", "subject": "camera 0",
                          "detail": _restore_failed("RAW", "RAW+JPEG")})
    if interrupt:
        assert events[-4:] == [("capture", {}), ("close", 0), ("unlock", 0), row]
    else:
        assert str(info.value) == "DSLR capture failed: no file in 30s"
        assert events[-5:] == [("capture", {}), ("log_lines", 0, "CaptureTimeoutError"), ("close", 0),
                               ("unlock", 0), row]
    assert ("set", "imageformat", "RAW") not in events


def test_a_restore_row_that_cannot_be_written_leaves_the_capture_as_it_is(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _QuickSession(events, held="RAW", stored_format="RAW+JPEG", refuse={"RAW"})
    backend = _quick_backend(monkeypatch, session)

    def failing_log(**row):
        events.append(("system_log", row["action"]))
        raise OSError("db locked")

    backend._system_log = failing_log
    assert backend.capture_image("/x/a.jpg", _quick_cfg()) == ("/x/a.jpg", None)
    assert events[-3:] == [("close", 0), ("unlock", 0), ("system_log", "capture_format_restore_failed")]
    assert _logs(caplog)[-1] == (
        "WARNING",
        "[gphoto2] Camera 0: the system log row for a capture format that was not set back was "
        "not written (OSError('db locked'))",
    )


def test_a_capture_without_a_required_format_reads_and_writes_no_format(monkeypatch):
    """The same session, asked for a volume capture: no read, no write of imageformat by capture_image."""
    events = []
    session = _QuickSession(events, held="RAW", stored_format="RAW+JPEG")
    backend = _quick_backend(monkeypatch, session)
    backend.capture_image("/x/a.jpg", _cfg())
    assert not [e for e in events if e[0] in ("read", "set", "adopt")]


# --- an exposure changed on the camera while its session is open --------------


def _holding(monkeypatch, events, reads, **kw):
    """A _session whose unit exposure is ISO 100 and aperture 8, set by it; each fetch reads the next of `reads`."""
    session = _session(monkeypatch, events, read={"iso": "100", "aperture": "8"}, **kw)
    session.exposure_wanted = {"iso": "100", "aperture": "8"}
    session.exposure_set = {"iso": "100", "aperture": "8"}
    session.exposure_confirmed = {"iso": "100", "aperture": "8"}
    session.exposure_unconfirmed = []
    reads = list(reads)
    monkeypatch.setattr(gphoto2_exposure, "_exposure_of", lambda cfg: (reads.pop(0), {}))
    return session


def test_hold_unit_exposure_with_nothing_changed_fetches_once(monkeypatch):
    events = []
    session = _holding(monkeypatch, events, [{"iso": "100", "aperture": "8", "shutter_speed": "1/60"}])

    found = session.hold_unit_exposure(_cfg())

    assert events == [("wait", "usb:001,004", "exposure check"), ("get_config",)]
    assert found == gphoto2_exposure._HeldExposure(held={"iso": "100", "aperture": "8"})
    assert session.exposure_read == {"iso": "100", "aperture": "8", "shutter_speed": "1/60"}


def test_hold_unit_exposure_sets_back_what_was_changed_and_reads_it_back(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _holding(monkeypatch, events, [
        {"iso": "800", "aperture": "11"},
        {"iso": "800", "aperture": "8"},
    ], refuse={"iso"})
    config = _cfg()
    config.aperture = "8"

    found = session.hold_unit_exposure(config)

    # Written in KEYS order after the one fetch, then read back once.
    assert events == [
        ("wait", "usb:001,004", "exposure check"), ("get_config",),
        ("set", "iso", "100"),
        ("set", "aperture", "8"),
        ("wait", "usb:001,004", "exposure read-back"), ("get_config",),
    ]
    assert found == gphoto2_exposure._HeldExposure(
        held={"iso": "800", "aperture": "8"},
        changed={"iso": "800", "aperture": "11"},
        set_back={"aperture": "8"},
        not_set_back={"iso": ("100", "the camera refused it")},
    )
    # exposure_set decides nothing in the check; it holds the targets, so
    # apply_dslr_config leaves them to the check.
    assert session.exposure_set == {"iso": "100", "aperture": "8"}
    assert session.exposure_unconfirmed == ["iso"]
    assert _logs(caplog) == [
        ("WARNING", "[gphoto2] Camera 0 (left): iso had been changed on the camera to '800' and was "
                    "not set back to '100': the camera refused it; captures go on with the camera's "
                    "own setting"),
        ("WARNING", "[gphoto2] Camera 0 (left): aperture had been changed on the camera to '11'; "
                    "set back to '8' before the capture"),
    ]
    assert gphoto2_exposure._exposure_set_back_row(0, found) == {
        "level": "ERR", "action": "capture_exposure_not_set_back", "subject": "camera 0",
        "detail": "camera 0 held iso='800', aperture='11', changed on the camera; Captua set aperture "
                  "back to '8' before the capture; iso could not be set back to '100' (the camera "
                  "refused it), so captures go on with the camera's own setting",
    }


def test_hold_unit_exposure_writes_an_unconfirmed_setting_off_its_target_with_no_row(monkeypatch):
    events = []
    session = _holding(monkeypatch, events, [
        {"iso": "800", "aperture": "8"},
        {"iso": "800", "aperture": "8"},
        {"iso": "800", "aperture": "8"},
        {"iso": "100", "aperture": "8"},
    ])
    session.exposure_unconfirmed = ["iso"]

    found = session.hold_unit_exposure(_cfg())
    assert events == [
        ("wait", "usb:001,004", "exposure check"), ("get_config",),
        ("set", "iso", "100"),
        ("wait", "usb:001,004", "exposure read-back"), ("get_config",),
    ]
    assert found.changed == {} and found.held == {"iso": "800", "aperture": "8"}
    assert session.exposure_unconfirmed == ["iso"]

    # Taken at the next capture: confirmed, still no row.
    found = session.hold_unit_exposure(_cfg())
    assert found.changed == {} and found.held == {"iso": "100", "aperture": "8"}
    assert session.exposure_unconfirmed == []


def test_hold_unit_exposure_counts_a_change_only_for_a_value_it_had_read_on_the_camera(monkeypatch):
    """A value written but never confirmed by the check or the open is written again, with no row.

    exposure_read showing the target, as a settings read leaves it, does not make it confirmed.
    """
    events = []
    session = _holding(monkeypatch, events, [{"iso": "800", "aperture": "8"}, {"iso": "100", "aperture": "8"}])
    session.exposure_confirmed = {"aperture": "8"}

    found = session.hold_unit_exposure(_cfg())

    assert found.changed == {} and found.held == {"iso": "100", "aperture": "8"}
    assert [e for e in events if e[0] == "set"] == [("set", "iso", "100")]


def test_hold_unit_exposure_records_nothing_known_when_the_read_back_fails(monkeypatch):
    events = []
    session = _holding(monkeypatch, events, [{"iso": "800", "aperture": "8"}])
    fetches = []

    class Cam:
        def get_config(self):
            fetches.append(1)
            events.append(("get_config",))
            if len(fetches) > 1:
                raise RuntimeError("busy")
            return "cfg"

    session._cam = Cam()
    found = session.hold_unit_exposure(_cfg())

    assert found.not_set_back == {"iso": ("100", "it could not be read back")}
    # What the camera holds after the write is not known.
    assert found.held == {"iso": None, "aperture": "8"}
    config = types.SimpleNamespace(iso=100, aperture="8")
    gphoto2_exposure._record_held_exposure(config, found.held)
    assert config.iso is None and config.aperture == "8"


def test_hold_unit_exposure_when_the_camera_cannot_be_read(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    session = _holding(monkeypatch, events, [], readback_fails=True)

    found = session.hold_unit_exposure(_cfg())

    assert events == [("wait", "usb:001,004", "exposure check"), ("get_config",)]
    # Nothing known of the camera: every setting with a target is recorded as None.
    assert found == gphoto2_exposure._HeldExposure(held={"iso": None, "aperture": None})
    assert session.exposure_read == {"iso": "100", "aperture": "8"}
    assert _logs(caplog) == [
        ("WARNING", "[gphoto2] Camera 0 (left): the exposure could not be read before the capture; "
                    "it was not compared with the unit's"),
    ]


_SET_BACK = gphoto2_exposure._HeldExposure(
    held={"iso": "100", "aperture": "8"}, changed={"iso": "800"}, set_back={"iso": "100"})
_SET_BACK_ROW = {
    "level": "WARN", "action": "capture_exposure_set_back", "subject": "camera 0",
    "detail": "camera 0 held iso='800', changed on the camera; Captua set iso back to '100' "
              "before the capture",
}


class _ExposureSession(_CaptureSession):
    """A _CaptureSession that holds a chosen exposure; its check answers `found`."""

    def __init__(self, events, found=_SET_BACK, **kwargs):
        super().__init__(events, **kwargs)
        self.exposure_wanted = {"iso": "100", "aperture": "8"}
        self.found = found

    def hold_unit_exposure(self, config):
        self.events.append(("hold exposure", getattr(config, "image_format", "?")))
        return self.found


def test_capture_with_a_chosen_exposure_checks_it_after_the_settings_and_logs_after_the_lock(monkeypatch):
    events = []
    session = _ExposureSession(events, stored_format=None)
    backend = _capture_backend(monkeypatch, session, hw_id=None)
    config = _cfg("raw")

    backend.capture_image("/x/a.jpg", config, body_identified=lambda *a: events.append(("identified",)))

    assert events == [
        ("lock", 0), ("open", 0),
        ("identified",),
        ("apply", None, {}),
        # One check, on the configuration applied, before the shutter.
        ("hold exposure", None),
        ("capture", {}),
        ("end_run", 0, 7),
        ("check", None, "a.cr2"),
        ("unlock", 0),
        ("system_log", _SET_BACK_ROW),
    ]
    # The caller's configuration, not the copy applied, records what the camera held.
    assert config.iso == 100 and config.aperture == "8" and config.image_format == "raw"


def test_capture_with_a_chosen_exposure_and_nothing_changed_writes_no_row(monkeypatch):
    events = []
    session = _ExposureSession(events, found=gphoto2_exposure._HeldExposure(held={"iso": "Auto"}), stored_format="RAW")
    backend = _capture_backend(monkeypatch, session)
    config = _cfg()
    config.iso = 100

    backend.capture_image("/x/a.jpg", config)

    assert [e[0] for e in events] == ["lock", "open", "apply", "hold exposure", "capture", "end_run",
                                     "check", "unlock"]
    assert config.iso is None


def test_a_failed_capture_still_writes_the_exposure_row_after_the_lock(monkeypatch):
    events = []

    class Failing(_ExposureSession):
        def capture(self, output_path, **kwargs):
            self.events.append(("capture", kwargs))
            raise gb.CaptureTimeoutError("no file in 30s")

    backend = _capture_backend(monkeypatch, Failing(events, stored_format="RAW"))
    with pytest.raises(RuntimeError):
        backend.capture_image("/x/a.jpg", _cfg())
    assert events[-5:] == [
        ("capture", {}), ("log_lines", 0, "CaptureTimeoutError"), ("close", 0), ("unlock", 0),
        ("system_log", _SET_BACK_ROW),
    ]


def test_an_exposure_row_that_cannot_be_written_leaves_the_capture_as_it_is(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    events = []
    backend = _capture_backend(monkeypatch, _ExposureSession(events, stored_format="RAW"))

    def failing_log(**row):
        events.append(("system_log", row["action"]))
        raise OSError("db locked")

    backend._system_log = failing_log
    assert backend.capture_image("/x/a.jpg", _cfg()) == ("/x/a.cr2", None)
    assert events[-2:] == [("unlock", 0), ("system_log", "capture_exposure_set_back")]
    assert _logs(caplog)[-1] == (
        "WARNING",
        "[gphoto2] Camera 0: the system log row for an exposure changed on the camera was not "
        "written (OSError('db locked'))",
    )


def test_a_quick_scan_with_a_chosen_exposure_sets_its_format_then_checks_the_exposure(monkeypatch):
    events = []

    class Quick(_QuickSession):
        exposure_wanted = {"iso": "100"}

        def hold_unit_exposure(self, config):
            self.events.append(("hold exposure", config.image_format))
            return _SET_BACK

    session = Quick(events, held="RAW", stored_format="RAW+JPEG")
    backend = _quick_backend(monkeypatch, session)

    assert backend.capture_image("/x/a.jpg", _quick_cfg()) == ("/x/a.jpg", None)
    assert events == [
        ("lock", 0), ("open", 0),
        ("read", "imageformat"),
        ("set", "imageformat", "L"),
        ("apply", "JPEG", {"image_format": "RAW+JPEG"}),
        ("hold exposure", "JPEG"),
        ("capture", {}),
        ("end_run", 0, 7),
        ("check", "JPEG", "a.jpg"),
        ("set", "imageformat", "RAW"),
        ("unlock", 0),
        ("system_log", _SET_BACK_ROW),
    ]


# ---------------------------------------------------------------------------
# _identify_unknown_ports and _enumerate_port_map
# ---------------------------------------------------------------------------


class _Cfg:
    def __init__(self, serial, fail=False):
        self.serial, self.fail = serial, fail

    def get_child_by_name(self, name):
        assert name == "serialnumber"
        if self.fail:
            raise RuntimeError("busy")
        return types.SimpleNamespace(get_value=lambda: f"  {self.serial}  ")


class _Cam:
    def __init__(self, events, port, serial="", fail=False):
        self.events, self.port, self.serial, self.fail = events, port, serial, fail

    def get_config(self):
        self.events.append(("get_config", self.port))
        if self.fail:
            raise RuntimeError("busy")
        return _Cfg(self.serial)


class _Sess:
    def __init__(self, events, port, serial="", reread=None, model="Canon EOS"):
        self.port, self.serial, self.model = port, serial, model
        self._cam = _Cam(events, port, reread or "", fail=reread is None)


class _IdxLock:
    def __init__(self, events, index, not_answering=False):
        self.events, self.index, self.not_answering = events, index, not_answering

    def __enter__(self):
        self.acquire()

    def __exit__(self, *a):
        self.release()

    def acquire(self):
        if self.not_answering:
            self.events.append(("lock refused", self.index))
            raise CameraNotAnsweringError(self.index)
        self.events.append(("lock", self.index))

    def release(self):
        self.events.append(("unlock", self.index))


def _walk_backend(monkeypatch, port_map, *, sessions=(), brief=None, current_map=None,
                  learn=lambda i, p, s: True, not_answering=(), serial_by_port=None,
                  pins=None, contradicts=()):
    """`sessions`: index -> _Sess matching the map. `brief`: port -> (actual port,
    serial or Exception, raise on read) for the brief claim."""
    events = []
    backend = _bare_backend()
    backend._port_map = dict(port_map)
    backend._serial_by_port = dict(serial_by_port or {})
    backend._pins = dict(pins or {})
    sessions = dict(sessions)
    brief = dict(brief or {})
    backend._get_camera_lock = lambda i: _IdxLock(events, i, i in not_answering)

    def matches(i):
        events.append(("matches?", i))
        return sessions.get(i)

    def get_port_map():
        events.append(("map",))
        return dict(current_map if current_map is not None else port_map)

    def brief_camera(i, model, port):
        events.append(("brief", i, model, port))
        actual, serial, read_fails = brief[port]
        if isinstance(serial, BaseException):
            raise serial
        return _Cam(events, actual, serial, fail=read_fails), actual

    @contextlib.contextmanager
    def wait_log(port, reason):
        events.append(("wait", port, reason))
        yield {}

    @contextlib.contextmanager
    def unattributed():
        events.append(("unattributed",))
        yield

    backend._session_matches_map = matches
    backend._get_port_map = get_port_map
    backend._brief_camera = brief_camera
    backend._record_port_move = lambda old, new: events.append(("move", old, new))
    backend._finish_identification = lambda cam, port, i: events.append(("finish", port, i))
    backend._release_port = lambda i, port: events.append(("release", i, port))
    backend._learn_serial = lambda i, p, s: events.append(("learn", i, p, s)) or learn(i, p, s)
    backend._set_stored_format_when_identified = lambda i, s: events.append(("stored_format", i))
    backend._pinned_serial_confirmed_by_port = lambda i, p: (
        events.append(("pinned_confirmed", i, p)) or "")
    backend._contradicts_pins = lambda i, s: i in contradicts
    monkeypatch.setattr(gphoto2_init, "_wait_log", wait_log)
    monkeypatch.setattr(gb.camera_log_lines, "unattributed", unattributed)
    monkeypatch.setattr(gphoto2_exposure, "_exposure_of", lambda cfg: ({"iso": "100"}, {"iso": ["100"]}))
    monkeypatch.setattr(gphoto2_exposure, "_session_exposure", lambda s: {"from": s.port})
    monkeypatch.setattr(usb_topology, "from_gphoto2_port", lambda port, sysfs_root=None: f"topo-{port}")
    return backend, events


def test_identify_unknown_ports_every_path(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    port_map = {
        0: ("M", "known"),          # serial already known: skipped
        1: ("M", "s-ok"),           # session holds a serial
        2: ("M", "s-reread"),       # session without one; the re-read answers
        3: ("M", "s-none"),         # session without one; the re-read fails
        4: ("M", "moved"),          # no session; the map moved on
        5: ("M", "b-ok"),           # brief claim reads a serial after a reset move
        6: ("M", "b-held"),         # brief claim refused: another index holds it
        7: ("M", "b-fail"),         # brief claim opens; the read fails
        8: ("M", "b-err"),          # brief claim cannot open
    }
    current = dict(port_map)
    current[4] = ("M", "elsewhere")
    backend, events = _walk_backend(
        monkeypatch, port_map,
        serial_by_port={"known": "S0"},
        sessions={1: _Sess([], "s-ok-port", "S1"), 2: None, 3: None},
        current_map=current,
        brief={"b-ok": ("b-ok-new", "S5", False),
               "b-held": (None, gphoto2_init._PortClaimedError("b-held", 0, "Camera 0"), False),
               "b-fail": ("b-fail", "", True),
               "b-err": (None, RuntimeError("init failed"), False)},
        learn=lambda i, p, s: i == 5,
    )
    sess2 = _Sess(events, "s-reread-port", "", reread="S2")
    sess3 = _Sess(events, "s-none-port", "", reread=None)
    backend._session_matches_map = lambda i: events.append(("matches?", i)) or {
        1: _Sess(events, "s-ok-port", "S1"), 2: sess2, 3: sess3}.get(i)

    assert backend._identify_unknown_ports() is True

    assert sess2.serial == "S2" and sess3.serial == ""
    assert events == [
        ("lock", 1), ("matches?", 1), ("learn", 1, "s-ok-port", "S1"), ("unlock", 1),
        ("lock", 2), ("matches?", 2), ("get_config", "s-reread-port"),
        ("learn", 2, "s-reread-port", "S2"), ("stored_format", 2), ("unlock", 2),
        ("lock", 3), ("matches?", 3), ("get_config", "s-none-port"), ("unlock", 3),
        ("lock", 4), ("matches?", 4), ("map",), ("unlock", 4),
        ("lock", 5), ("matches?", 5), ("map",), ("brief", 5, "M", "b-ok"),
        ("move", "b-ok", "b-ok-new"), ("wait", "b-ok-new", "identification read"),
        ("get_config", "b-ok-new"), ("finish", "b-ok-new", 5), ("release", 5, "b-ok-new"),
        ("unattributed",), ("learn", 5, "b-ok-new", "S5"), ("unlock", 5),
        ("lock", 6), ("matches?", 6), ("map",), ("brief", 6, "M", "b-held"),
        ("release", 6, "b-held"), ("unattributed",), ("unlock", 6),
        ("lock", 7), ("matches?", 7), ("map",), ("brief", 7, "M", "b-fail"),
        ("move", "b-fail", "b-fail"), ("wait", "b-fail", "identification read"),
        ("get_config", "b-fail"), ("finish", "b-fail", 7), ("release", 7, "b-fail"),
        ("unattributed",), ("unlock", 7),
        ("lock", 8), ("matches?", 8), ("map",), ("brief", 8, "M", "b-err"),
        ("release", 8, "b-err"), ("unattributed",), ("unlock", 8),
    ]
    assert _logs(caplog) == [
        ("INFO", "[gphoto2] Camera 3: no serial could be read from s-none; it stays provisional"),
        ("INFO", "[gphoto2] Camera 6: identification skipped for b-held: held by index 0"),
        ("INFO", "[gphoto2] Camera 7: no serial could be read from b-fail; it stays provisional"),
        ("INFO", "[gphoto2] Camera 8: no serial could be read from b-err; it stays provisional"),
    ]


def test_identify_unknown_ports_learns_nothing(monkeypatch):
    backend, events = _walk_backend(monkeypatch, {0: ("M", "p")}, serial_by_port={"p": "S"})
    assert backend._identify_unknown_ports() is False
    assert events == []


def test_identify_survives_a_failing_finish(monkeypatch):
    backend, events = _walk_backend(monkeypatch, {0: ("M", "p")}, brief={"p": ("p", "S", False)})

    def finish(cam, port, i):
        events.append(("finish", port, i))
        raise RuntimeError("exit failed")

    backend._finish_identification = finish
    assert backend._identify_unknown_ports() is True
    assert events[-5:] == [("finish", "p", 0), ("release", 0, "p"), ("unattributed",),
                           ("learn", 0, "p", "S"), ("unlock", 0)]


def test_enumerate_port_map_every_path(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    port_map = {
        0: ("M0", "na"),          # init hung: built from the cache
        1: ("M1", "s-ok"),        # session with a serial
        2: ("M2", "s-reread"),    # session re-read answers
        3: ("M3", "s-none"),      # session re-read fails: no serial
        4: ("M4", "moved"),       # no session; the map moved on: left out
        5: ("M5", "b-ok"),        # brief read after a reset move
        6: ("M6", "b-held"),      # brief claim refused: left out
        7: ("M7", "b-err"),       # brief claim cannot open: no serial
        8: ("M8", "contra"),      # contradicts the pins: left out
    }
    current = dict(port_map)
    current[4] = ("M4", "elsewhere")
    backend, events = _walk_backend(
        monkeypatch, port_map, not_answering={0}, serial_by_port={"na": "S0"},
        current_map=current, pins={0: "S0", 1: "S1", 5: "S9"}, contradicts={8},
        brief={"b-ok": ("b-ok-new", "S5", False),
               "b-held": (None, gphoto2_init._PortClaimedError("b-held", 1, "Camera 1"), False),
               "b-err": (None, RuntimeError("init failed"), False),
               "contra": ("contra", "SX", False)},
        learn=lambda i, p, s: i == 2,
    )
    sessions = {1: _Sess(events, "s-ok-port", "S1", model="Body1"),
                2: _Sess(events, "s-reread-port", "", reread="S2"),
                3: _Sess(events, "s-none-port", "", reread=None)}
    backend._session_matches_map = lambda i: events.append(("matches?", i)) or sessions.get(i)

    rows, learned = backend._enumerate_port_map(port_map)

    assert learned is True
    assert sessions[1].serial == "S1" and sessions[2].serial == "S2"
    assert events == [
        ("lock refused", 0),
        ("lock", 1), ("matches?", 1), ("learn", 1, "s-ok-port", "S1"), ("unlock", 1),
        ("lock", 2), ("matches?", 2), ("get_config", "s-reread-port"),
        ("learn", 2, "s-reread-port", "S2"), ("stored_format", 2), ("unlock", 2),
        ("lock", 3), ("matches?", 3), ("get_config", "s-none-port"), ("unlock", 3),
        ("pinned_confirmed", 3, "s-none-port"),
        ("lock", 4), ("matches?", 4), ("map",), ("unlock", 4),
        ("lock", 5), ("matches?", 5), ("map",), ("brief", 5, "M5", "b-ok"),
        ("move", "b-ok", "b-ok-new"), ("wait", "b-ok-new", "identification read"),
        ("get_config", "b-ok-new"), ("finish", "b-ok-new", 5), ("release", 5, "b-ok-new"),
        ("unattributed",), ("learn", 5, "b-ok-new", "S5"), ("unlock", 5),
        ("lock", 6), ("matches?", 6), ("map",), ("brief", 6, "M6", "b-held"),
        ("release", 6, "b-held"), ("unattributed",), ("unlock", 6),
        ("lock", 7), ("matches?", 7), ("map",), ("brief", 7, "M7", "b-err"),
        ("release", 7, "b-err"), ("unattributed",), ("unlock", 7),
        ("pinned_confirmed", 7, "b-err"),
        ("lock", 8), ("matches?", 8), ("map",), ("brief", 8, "M8", "contra"),
        ("move", "contra", "contra"), ("wait", "contra", "identification read"),
        ("get_config", "contra"), ("finish", "contra", 8), ("release", 8, "contra"),
        ("unattributed",), ("learn", 8, "contra", "SX"), ("unlock", 8),
    ]

    def row(idx, model, port, serial, role, not_answering, exposure):
        return {
            "index": idx, "model": model,
            "hardware_id": gphoto2_ports._hardware_id(model, serial or f"idx{idx}"),
            "serial": serial or None, "location": f"USB {port}", "port": port,
            "has_aperture_control": True, "supports_zoom": False,
            "usb_port": f"topo-{port}", "role_guess": role,
            "role_guess_source": "gphoto2_pin" if role else None,
            "not_answering": not_answering, "exposure": exposure,
        }

    assert rows == [
        row(0, "M0", "na", "S0", "left", True, None),
        row(1, "Body1", "s-ok-port", "S1", "right", False, {"from": "s-ok-port"}),
        row(2, "Canon EOS", "s-reread-port", "S2", None, False, {"from": "s-reread-port"}),
        row(3, "Canon EOS", "s-none-port", "", None, False, {"from": "s-none-port"}),
        row(5, "M5", "b-ok-new", "S5", None, False,
            {"read": {"iso": "100"}, "choices": {"iso": ["100"]}, "unconfirmed": []}),
        row(7, "M7", "b-err", "", None, False, None),
    ]
    assert _logs(caplog) == [
        ("INFO", "[gphoto2] Camera 6: listing skipped for b-held: held by index 1"),
        ("WARNING", "[gphoto2] Camera 8: body 'SX' on contra contradicts the pins; leaving this row out"),
    ]


def test_enumerate_brief_read_that_fails_keeps_the_exposure_read_before_it(monkeypatch):
    backend, events = _walk_backend(monkeypatch, {0: ("M", "p")}, brief={"p": ("p", "S", False)})

    class HalfCfg(_Cfg):
        def get_child_by_name(self, name):
            raise RuntimeError("no serial widget")

    class HalfCam(_Cam):
        def get_config(self):
            self.events.append(("get_config", self.port))
            return HalfCfg("")

    backend._brief_camera = lambda i, m, p: (events.append(("brief", i, m, p)) or HalfCam(events, p), p)
    rows, learned = backend._enumerate_port_map({0: ("M", "p")})
    assert learned is False
    assert rows[0]["serial"] is None
    assert rows[0]["exposure"] == {"read": {"iso": "100"}, "choices": {"iso": ["100"]}, "unconfirmed": []}
    assert ("learn", 0, "p", "") not in events
    assert events[-2:] == [("unlock", 0), ("pinned_confirmed", 0, "p")]
