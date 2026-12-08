"""The unit's exposure: one white balance, ISO, shutter speed and aperture for every camera (NEH-346, NEH-412).

An administrator chooses the values once for the unit, from the choices the
cameras offer, and the unit stores them in the camera registry. Until then
nothing is stored and every camera keeps its own settings. A gphoto2 session
sets the chosen values when it opens and reads them back, offers each
widget's own list of choices, and names in its device row a value it could
not set; nothing of this stops a capture. Every capture's configuration
carries the values chosen at the time, so the image's camera_settings row and
the manifest hold them; a CHDK capture passes the ISO and shutter speed to
the camera. The colour card set's answer names, for each camera, the
settings it read as automatic, except those the unit chose.

The gphoto2 tests run a real _PTPSession against a fake libgphoto2 whose
widgets carry their own lists of choices, as test_gphoto2_stored_format.py
does without choices.

Version: 0.5.0
"""

import logging
import types
from pathlib import Path

import pytest

import capture.backends.gphoto2_backend as gb
import capture.backends.chdk_backend as cb
from capture import exposure
from capture.camera import CameraConfig
from capture.camera_registry import CameraRegistry
from app.core.unit_exposure import camera_settings_columns

from .chdk_fakes import Body, make_backend as make_chdk_backend, make_pychdk


ABILITIES = "Canon EOS 1500D"
PORT_A = "usb:001,004"
PORT_B = "usb:001,005"
SERIAL_A = "1111111"
SERIAL_B = "2222222"
HW_A = f"canoneos1500d_{SERIAL_A}"
HW_B = f"canoneos1500d_{SERIAL_B}"

WB_CHOICES = ["Auto", "AWB White", "Daylight", "Shadow", "Cloudy", "Tungsten", "Fluorescent", "Flash", "Manual"]
ISO_CHOICES = ["Auto", "100", "200", "400", "800"]
SHUTTER_CHOICES = ["auto", "1/60", "1/100", "1/125", "1/250"]
APERTURE_CHOICES = ["implicit auto", "5.6", "8", "11"]

CHOSEN = {"white_balance": "Daylight", "iso": "100", "shutter_speed": "1/125", "aperture": "8"}


class _GPhoto2Error(Exception):
    pass


class _Rig:
    def __init__(self):
        self.detected = []
        self.bodies = {}
        self.writes = []
        self.refused = {}
        self.ignored = set()

    def add(self, port, serial, auto=True):
        self.bodies[port] = {
            "capturetarget": "Internal RAM",
            "reviewtime": "None",
            "autopoweroff": "0",
            "flashmode": "Off",
            "focusmode": "Manual",
            "cameramodel": "Canon EOS Rebel T7",
            "serialnumber": f"  {serial}  ",
            "imageformat": "L",
            "whitebalance": "Auto" if auto else "Daylight",
            "iso": "Auto" if auto else "100",
            "shutterspeed": "auto" if auto else "1/125",
            "aperture": "implicit auto" if auto else "8",
        }
        self.detected.append((ABILITIES, port))

    def written(self, port, widget):
        return [change[widget] for p, change in self.writes if p == port and widget in change]


CHOICES = {
    "whitebalance": WB_CHOICES,
    "iso": ISO_CHOICES,
    "shutterspeed": SHUTTER_CHOICES,
    "aperture": APERTURE_CHOICES,
}


def _fake_gp(rig):
    class Widget:
        def __init__(self, config, name):
            self._config = config
            self._name = name

        def get_value(self):
            if self._name in self._config.pending:
                return self._config.pending[self._name]
            return rig.bodies[self._config.port][self._name]

        def set_value(self, value):
            self._config.pending[self._name] = value

        def count_choices(self):
            return len(CHOICES.get(self._name, []))

        def get_choice(self, i):
            return CHOICES[self._name][i]

    class Config:
        def __init__(self, port):
            self.port = port
            self.pending = {}

        def get_child_by_name(self, name):
            if name not in rig.bodies[self.port]:
                raise _GPhoto2Error(f"-2: no widget {name}")
            return Widget(self, name)

    class Camera:
        def __init__(self):
            self.port = None

        @staticmethod
        def autodetect():
            return list(rig.detected)

        def set_abilities(self, abilities):
            pass

        def set_port_info(self, info):
            self.port = info

        def wait_for_event(self, timeout_ms):
            return 1, None

        def init(self):
            pass

        def exit(self):
            pass

        def get_config(self):
            return Config(self.port)

        def set_config(self, cfg):
            for name, value in cfg.pending.items():
                if value in rig.refused.get((self.port, name), ()):
                    raise _GPhoto2Error(f"-1: {name}={value!r} refused")
            applied = {
                name: value for name, value in cfg.pending.items()
                if (self.port, name, value) not in rig.ignored
            }
            rig.bodies[self.port].update(applied)
            rig.writes.append((self.port, dict(cfg.pending)))

    class AbilitiesList:
        def load(self):
            pass

        def lookup_model(self, model):
            return 0

        def __getitem__(self, idx):
            return object()

    class PortInfoList:
        def load(self):
            pass

        def lookup_path(self, path):
            return path

        def __getitem__(self, path):
            return path

    return types.SimpleNamespace(
        GP_EVENT_TIMEOUT=1, GP_EVENT_FILE_ADDED=2,
        GPhoto2Error=_GPhoto2Error,
        Camera=Camera,
        CameraAbilitiesList=AbilitiesList,
        PortInfoList=PortInfoList,
    )


@pytest.fixture
def rig(monkeypatch, tmp_path):
    from app.core.config import settings

    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(settings, "PROJECTS_ROOT", str(root))
    rig = _Rig()

    def stub_capture(self, outpath, retry=None, retry_delay=None, focus_check=False):
        outpath.parent.mkdir(parents=True, exist_ok=True)
        outpath.write_bytes(b"jpeg")
        return 0.0, outpath

    monkeypatch.setattr(gb, "gp", _fake_gp(rig))
    monkeypatch.setattr(gb, "_GP_AVAILABLE", True)
    monkeypatch.setattr(gb._PTPSession, "capture", stub_capture)
    return rig


@pytest.fixture
def registry(tmp_path):
    return CameraRegistry(registry_path=tmp_path / "cameras.json")


@pytest.fixture
def backend(rig, registry):
    backend = gb.GPhoto2Backend(logging.getLogger("test-unit-exposure"))
    backend._registry_factory = lambda: CameraRegistry(registry_path=registry.registry_path)
    backend._system_log = lambda **row: None
    yield backend
    backend.cleanup()


def _capture(backend, tmp_path, index, **fields):
    config = types.SimpleNamespace(camera_index=index, **fields)
    path, _meta = backend.capture_image(tmp_path / f"cam{index}.jpg", config)
    return Path(path)


def _row(backend, index):
    return next(r for r in backend.list_devices() if r["index"] == index)


# --- the registry ------------------------------------------------------------


@pytest.mark.unit
def test_nothing_is_chosen_until_an_administrator_chooses(registry):
    assert registry.get_exposure() is None

    stored = registry.set_exposure({**CHOSEN, "aperture": None}, "admin")

    assert stored["white_balance"] == "Daylight"
    assert stored["aperture"] is None
    assert stored["set_by"] == "admin"
    assert CameraRegistry(registry_path=registry.registry_path).get_exposure() == stored


@pytest.mark.unit
def test_a_value_that_is_not_a_camera_choice_name_is_refused(registry):
    with pytest.raises(ValueError):
        registry.set_exposure({"iso": 100}, "admin")
    with pytest.raises(ValueError):
        registry.set_exposure({"white_balance": "x" * 65}, "admin")
    assert registry.get_exposure() is None


# --- reading a value as automatic --------------------------------------------


@pytest.mark.unit
def test_a_canon_body_on_automatic_exposure_reads_as_automatic():
    read = {"white_balance": "AWB White", "iso": "Auto", "shutter_speed": "auto", "aperture": "implicit auto"}

    assert exposure.automatic_keys(read) == ["white_balance", "iso", "shutter_speed", "aperture"]
    assert exposure.automatic_keys({**read, "iso": "100", "shutter_speed": "1/125"}) == [
        "white_balance", "aperture"
    ]


@pytest.mark.unit
def test_a_setting_the_unit_chose_as_the_camera_reads_it_is_not_called_automatic():
    read = {"white_balance": "Daylight", "iso": "Auto", "shutter_speed": "1/125", "aperture": "8"}

    assert exposure.automatic_keys(read, {**CHOSEN, "iso": "Auto"}) == []
    assert exposure.automatic_keys(read, CHOSEN) == ["iso"]


# --- a gphoto2 session --------------------------------------------------------


@pytest.mark.unit
def test_with_nothing_chosen_the_camera_keeps_its_own_settings(rig, backend, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=True)

    _capture(backend, tmp_path, 0)

    for widget in ("whitebalance", "iso", "shutterspeed", "aperture"):
        assert rig.written(PORT_A, widget) == []
    row = _row(backend, 0)
    assert row["exposure"]["read"] == {
        "white_balance": "Auto", "iso": "Auto", "shutter_speed": "auto", "aperture": "implicit auto"
    }
    assert row["exposure"]["unconfirmed"] == []


@pytest.mark.unit
def test_the_chosen_values_are_set_when_a_session_opens_and_read_back(rig, backend, registry, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=True)
    rig.add(PORT_B, SERIAL_B, auto=True)
    registry.set_exposure(CHOSEN, "admin")

    _capture(backend, tmp_path, 0)
    _capture(backend, tmp_path, 1)

    for port in (PORT_A, PORT_B):
        assert rig.bodies[port]["whitebalance"] == "Daylight"
        assert rig.bodies[port]["iso"] == "100"
        assert rig.bodies[port]["shutterspeed"] == "1/125"
        assert rig.bodies[port]["aperture"] == "8"
    for index in (0, 1):
        row = _row(backend, index)
        assert row["exposure"]["read"] == CHOSEN
        assert row["exposure"]["unconfirmed"] == []


@pytest.mark.unit
def test_the_choices_offered_are_the_cameras_own_lists(rig, backend, tmp_path):
    rig.add(PORT_A, SERIAL_A)

    brief = _row(backend, 0)
    _capture(backend, tmp_path, 0)
    opened = _row(backend, 0)

    for row in (brief, opened):
        assert row["exposure"]["choices"] == {
            "white_balance": WB_CHOICES,
            "iso": ISO_CHOICES,
            "shutter_speed": SHUTTER_CHOICES,
            "aperture": APERTURE_CHOICES,
        }


@pytest.mark.unit
def test_a_value_the_camera_refuses_is_reported_and_the_capture_goes_on(rig, backend, registry, tmp_path, caplog):
    rig.add(PORT_A, SERIAL_A, auto=True)
    rig.refused[(PORT_A, "whitebalance")] = {"Daylight"}
    rig.ignored.add((PORT_A, "iso", "100"))
    registry.set_exposure(CHOSEN, "admin")

    with caplog.at_level(logging.WARNING):
        path = _capture(backend, tmp_path, 0)

    assert path.exists()
    row = _row(backend, 0)
    assert row["exposure"]["unconfirmed"] == ["white_balance", "iso"]
    assert row["exposure"]["read"]["shutter_speed"] == "1/125"
    warnings = " ".join(r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    assert "white_balance" in warnings and "iso" in warnings


@pytest.mark.unit
def test_a_capture_writes_a_value_again_only_when_it_differs_from_the_one_set(rig, backend, registry, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=True)
    registry.set_exposure(CHOSEN, "admin")

    _capture(backend, tmp_path, 0, white_balance="Daylight", iso=100, shutter_speed="1/125", aperture="8")
    _capture(backend, tmp_path, 0, white_balance="Daylight", iso=100, shutter_speed="1/125", aperture="8")
    assert rig.written(PORT_A, "iso") == ["100"]
    assert rig.written(PORT_A, "whitebalance") == ["Daylight"]

    _capture(backend, tmp_path, 0, white_balance="Tungsten", iso=200)
    assert rig.written(PORT_A, "iso") == ["100", "200"]
    assert rig.written(PORT_A, "whitebalance") == ["Daylight", "Tungsten"]


@pytest.mark.unit
def test_a_change_of_choice_is_set_on_the_open_sessions(rig, backend, registry, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=False)
    _capture(backend, tmp_path, 0)

    registry.set_exposure({**CHOSEN, "white_balance": "Tungsten"}, "admin")
    backend.settle_unit_exposure()

    assert rig.bodies[PORT_A]["whitebalance"] == "Tungsten"
    assert backend.held_exposure()[0]["read"]["white_balance"] == "Tungsten"
    assert backend.held_exposure()[0]["hardware_id"] == HW_A


# --- a value changed on the camera while its session is open ----------------


TAKEN = {"white_balance": "Daylight", "iso": 100, "shutter_speed": "1/125", "aperture": "8"}


def _at_the_shutter(monkeypatch, rig, port):
    """Replace the shutter with one that records the camera's ISO when it fires."""
    seen = []

    def shutter(self, outpath, retry=None, retry_delay=None, focus_check=False):
        seen.append(rig.bodies[port]["iso"])
        outpath.parent.mkdir(parents=True, exist_ok=True)
        outpath.write_bytes(b"jpeg")
        return 0.0, outpath

    monkeypatch.setattr(gb._PTPSession, "capture", shutter)
    return seen


def _count_fetches(monkeypatch):
    fetched = []
    real = gb.gp.Camera.get_config

    def get_config(self):
        fetched.append(self.port)
        return real(self)

    monkeypatch.setattr(gb.gp.Camera, "get_config", get_config)
    return fetched


@pytest.mark.unit
def test_a_value_changed_on_the_camera_is_set_back_before_the_shutter(
        monkeypatch, rig, backend, registry, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=True)
    registry.set_exposure(CHOSEN, "admin")
    rows = []
    backend._system_log = lambda **row: rows.append(row)
    _capture(backend, tmp_path, 0, **TAKEN)
    assert rig.bodies[PORT_A]["iso"] == "100" and rows == []

    # Someone turns the body to ISO 800 while its session stays open.
    rig.bodies[PORT_A]["iso"] = "800"
    seen = _at_the_shutter(monkeypatch, rig, PORT_A)
    config = types.SimpleNamespace(camera_index=0, **TAKEN)
    backend.capture_image(tmp_path / "again.jpg", config)

    assert seen == ["100"]
    assert rig.written(PORT_A, "iso") == ["100", "100"]
    assert rows == [{
        "level": "WARN",
        "action": "capture_exposure_set_back",
        "subject": "camera 0",
        "detail": "camera 0 held iso='800', changed on the camera; Captua set iso back to "
                  "'100' before the capture",
    }]
    assert _row(backend, 0)["exposure"]["read"]["iso"] == "100"
    assert _row(backend, 0)["exposure"]["unconfirmed"] == []
    # The capture records what the camera held at the shutter.
    assert config.iso == 100

    # The next capture finds nothing changed: no write, no row.
    backend.capture_image(tmp_path / "third.jpg", types.SimpleNamespace(camera_index=0, **TAKEN))
    assert rig.written(PORT_A, "iso") == ["100", "100"] and len(rows) == 1


@pytest.mark.unit
def test_a_value_the_camera_will_not_take_back_is_reported_and_the_capture_goes_on(
        monkeypatch, rig, backend, registry, tmp_path, caplog):
    rig.add(PORT_A, SERIAL_A, auto=True)
    registry.set_exposure(CHOSEN, "admin")
    rows = []
    backend._system_log = lambda **row: rows.append(row)
    _capture(backend, tmp_path, 0, **TAKEN)

    rig.bodies[PORT_A]["iso"] = "800"
    rig.bodies[PORT_A]["aperture"] = "11"
    rig.refused[(PORT_A, "iso")] = {"100"}
    seen = _at_the_shutter(monkeypatch, rig, PORT_A)
    config = types.SimpleNamespace(camera_index=0, **TAKEN)
    with caplog.at_level(logging.WARNING):
        path, _meta = backend.capture_image(tmp_path / "again.jpg", config)

    assert Path(path).exists() and seen == ["800"]
    assert rig.bodies[PORT_A]["aperture"] == "8"
    assert rows == [{
        "level": "ERR",
        "action": "capture_exposure_not_set_back",
        "subject": "camera 0",
        "detail": "camera 0 held iso='800', aperture='11', changed on the camera; Captua set "
                  "aperture back to '8' before the capture; iso could not be set back to '100' "
                  "(the camera refused it), so captures go on with the camera's own setting",
    }]
    row = _row(backend, 0)
    assert row["exposure"]["read"]["iso"] == "800"
    assert row["exposure"]["unconfirmed"] == ["iso"]
    assert config.iso == 800 and config.aperture == "8"
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any(w.startswith("[gphoto2] Camera 0: iso had been changed on the camera to '800' and was not set back to '100'") for w in warnings)

    # The setting is now unconfirmed, as one refused at open is: the next
    # capture writes no row for it again.
    backend.capture_image(tmp_path / "third.jpg", types.SimpleNamespace(camera_index=0, **TAKEN))
    assert len(rows) == 1


@pytest.mark.unit
def test_a_value_the_camera_never_held_is_not_reported_as_changed_on_it(
        monkeypatch, rig, backend, registry, tmp_path):
    # The camera accepts the write of 1/125 and keeps its own value (a body
    # whose mode dial is not on M): settle_exposure leaves it unconfirmed.
    rig.add(PORT_A, SERIAL_A, auto=True)
    rig.ignored.add((PORT_A, "shutterspeed", "1/125"))
    registry.set_exposure(CHOSEN, "admin")
    rows = []
    backend._system_log = lambda **row: rows.append(row)

    backend.capture_image(tmp_path / "a0.jpg", types.SimpleNamespace(camera_index=0, **TAKEN))
    written = len(rig.written(PORT_A, "shutterspeed"))
    for n in range(1, 4):
        backend.capture_image(tmp_path / f"a{n}.jpg", types.SimpleNamespace(camera_index=0, **TAKEN))
        assert _row(backend, 0)["exposure"]["unconfirmed"] == ["shutter_speed"]
        # Written again on every capture that finds it off its target, once:
        # by the check, and not also by apply_dslr_config.
        assert len(rig.written(PORT_A, "shutterspeed")) == written + n

    assert rows == []


@pytest.mark.unit
def test_a_value_the_camera_refuses_is_tried_once_per_capture(monkeypatch, rig, backend, registry, tmp_path):
    """The check keeps exposure_set at the targets, so apply_dslr_config does not try the value a second time."""
    rows = _chosen_rig(rig, backend, registry)
    rig.refused[(PORT_A, "shutterspeed")] = {"1/125"}
    _take(backend, tmp_path, "a")
    tried = []
    real = gb.gp.Camera.set_config

    def set_config(self, cfg):
        if "shutterspeed" in cfg.pending:
            tried.append(cfg.pending["shutterspeed"])
        return real(self, cfg)

    monkeypatch.setattr(gb.gp.Camera, "set_config", set_config)
    for n in range(3):
        _take(backend, tmp_path, f"b{n}")
        assert tried == ["1/125"] * (n + 1)

    assert rows == []
    assert _row(backend, 0)["exposure"]["unconfirmed"] == ["shutter_speed"]


@pytest.mark.unit
def test_a_change_on_the_camera_that_cannot_be_set_back_is_reported_once(
        monkeypatch, rig, backend, registry, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=True)
    registry.set_exposure(CHOSEN, "admin")
    rows = []
    backend._system_log = lambda **row: rows.append(row)
    _capture(backend, tmp_path, 0, **TAKEN)

    # Turned on the body, and from now on the camera keeps its own value.
    rig.bodies[PORT_A]["shutterspeed"] = "1/60"
    rig.ignored.add((PORT_A, "shutterspeed", "1/125"))
    configs = [types.SimpleNamespace(camera_index=0, **TAKEN) for _ in range(4)]
    for n, config in enumerate(configs):
        backend.capture_image(tmp_path / f"b{n}.jpg", config)

    assert [r["action"] for r in rows] == ["capture_exposure_not_set_back"]
    assert _row(backend, 0)["exposure"]["unconfirmed"] == ["shutter_speed"]
    assert [c.shutter_speed for c in configs] == ["1/60"] * 4

    # Once the camera holds the chosen value again, it is confirmed, with no row.
    rig.ignored.clear()
    rig.bodies[PORT_A]["shutterspeed"] = "1/125"
    backend.capture_image(tmp_path / "c.jpg", types.SimpleNamespace(camera_index=0, **TAKEN))
    assert len(rows) == 1
    assert _row(backend, 0)["exposure"]["unconfirmed"] == []

    # And a later change on the camera is reported and set back again.
    rig.bodies[PORT_A]["shutterspeed"] = "1/60"
    backend.capture_image(tmp_path / "d.jpg", types.SimpleNamespace(camera_index=0, **TAKEN))
    assert [r["action"] for r in rows] == ["capture_exposure_not_set_back", "capture_exposure_set_back"]
    assert rig.bodies[PORT_A]["shutterspeed"] == "1/125"


def _shutter_speeds(monkeypatch, rig):
    """Replace the shutter with one that records the camera's shutter speed when it fires."""
    seen = []

    def shutter(self, outpath, retry=None, retry_delay=None, focus_check=False):
        seen.append(rig.bodies[PORT_A]["shutterspeed"])
        outpath.parent.mkdir(parents=True, exist_ok=True)
        outpath.write_bytes(b"jpeg")
        return 0.0, outpath

    monkeypatch.setattr(gb._PTPSession, "capture", shutter)
    return seen


def _fail_reads(monkeypatch, reason, times=1):
    """Make the session's next `times` exposure fetches for `reason` ("exposure check" or "exposure read-back") fail."""
    real = gb._PTPSession._read_back_exposure
    left = [times]

    def read(self, why="exposure read-back"):
        if why == reason and left[0] > 0:
            left[0] -= 1
            return None
        return real(self, why)

    monkeypatch.setattr(gb._PTPSession, "_read_back_exposure", read)


def _chosen_rig(rig, backend, registry):
    rig.add(PORT_A, SERIAL_A, auto=True)
    registry.set_exposure(CHOSEN, "admin")
    rows = []
    backend._system_log = lambda **row: rows.append(row)
    return rows


def _take(backend, tmp_path, name, make=None):
    config = (make or types.SimpleNamespace)(camera_index=0, **TAKEN)
    backend.capture_image(tmp_path / f"{name}.jpg", config)
    return config


@pytest.mark.unit
def test_a_change_between_the_open_and_the_first_capture_is_set_back(monkeypatch, rig, backend, registry, tmp_path):
    rows = _chosen_rig(rig, backend, registry)
    backend._get_or_open_session(0)
    rig.bodies[PORT_A]["shutterspeed"] = "1/60"
    seen = _shutter_speeds(monkeypatch, rig)

    _take(backend, tmp_path, "a")

    assert seen == ["1/125"]
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"]


@pytest.mark.unit
def test_a_check_that_cannot_read_the_camera_records_nothing_and_the_next_one_sets_back(
        monkeypatch, rig, backend, registry, tmp_path):
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a", CameraConfig)
    rig.bodies[PORT_A]["shutterspeed"] = "1/60"
    seen = _shutter_speeds(monkeypatch, rig)
    _fail_reads(monkeypatch, "exposure check")

    unread = _take(backend, tmp_path, "b", CameraConfig)
    after = _take(backend, tmp_path, "c", CameraConfig)

    assert seen == ["1/60", "1/125"]
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"]
    # What the camera held is not known: nothing is recorded, not the chosen values.
    assert (unread.white_balance, unread.iso, unread.shutter_speed, unread.aperture) == (None,) * 4
    assert camera_settings_columns(unread) == {
        "iso": None, "aperture": None, "shutter_speed": None, "white_balance": None}
    assert after.shutter_speed == "1/125"


@pytest.mark.unit
def test_the_capture_record_names_the_settings_that_could_not_be_read(
        monkeypatch, rig, backend, registry, tmp_path):
    from capture.manifestHandler import generate_manifest_record

    _chosen_rig(rig, backend, registry)
    read = _take(backend, tmp_path, "a", CameraConfig)
    _fail_reads(monkeypatch, "exposure check")
    unread = _take(backend, tmp_path, "b", CameraConfig)

    # Read at the check: the record is as it was before the field existed.
    assert "exposure_unread" not in read.to_dict()
    assert list(read.to_dict()) == list(CameraConfig(camera_index=0, white_balance="x").to_dict())
    # Not read: the values stay null and the field names the four settings.
    assert unread.to_dict()["exposure_unread"] == list(exposure.KEYS)
    assert unread.to_dict()["iso"] is None
    record = generate_manifest_record("p", [tmp_path / "b.jpg"], [unread], roles=["single"])
    assert record.cameras[0].config["exposure_unread"] == list(exposure.KEYS)


@pytest.mark.unit
def test_a_setting_unread_at_its_read_back_is_named_alone(monkeypatch, rig, backend, registry, tmp_path):
    _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a", CameraConfig)
    rig.bodies[PORT_A]["whitebalance"] = "Tungsten"
    _fail_reads(monkeypatch, "exposure read-back")

    config = _take(backend, tmp_path, "b", CameraConfig)

    assert config.to_dict()["exposure_unread"] == ["white_balance"]
    assert config.to_dict()["iso"] == 100


@pytest.mark.unit
def test_a_setting_left_to_the_camera_is_not_named_unread(rig, backend, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=True)

    config = CameraConfig(camera_index=0)
    backend.capture_image(tmp_path / "a.jpg", config)

    assert "exposure_unread" not in config.to_dict()
    assert "white_balance" not in config.to_dict()


@pytest.mark.unit
def test_a_configuration_read_from_a_record_with_the_field_is_accepted():
    data = {**CameraConfig(camera_index=1, iso=None).to_dict(), "exposure_unread": ["iso"]}

    config = CameraConfig.from_dict(data)

    assert config.camera_index == 1 and config.iso is None


@pytest.mark.unit
def test_a_change_while_a_setting_is_unconfirmed_writes_no_row(monkeypatch, rig, backend, registry, tmp_path):
    rows = _chosen_rig(rig, backend, registry)
    rig.ignored.add((PORT_A, "shutterspeed", "1/125"))
    _take(backend, tmp_path, "a")
    rig.bodies[PORT_A]["shutterspeed"] = "1/60"

    config = _take(backend, tmp_path, "b")

    assert rows == []
    assert config.shutter_speed == "1/60"
    assert _row(backend, 0)["exposure"]["unconfirmed"] == ["shutter_speed"]


@pytest.mark.unit
def test_a_reopened_session_sets_the_exposure_and_then_watches_it(monkeypatch, rig, backend, registry, tmp_path):
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a")
    backend._close_session(0)
    rig.bodies[PORT_A]["shutterspeed"] = "1/60"
    seen = _shutter_speeds(monkeypatch, rig)

    _take(backend, tmp_path, "b")
    rig.bodies[PORT_A]["shutterspeed"] = "1/250"
    _take(backend, tmp_path, "c")

    assert seen == ["1/125", "1/125"]
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"]


@pytest.mark.unit
def test_each_change_on_the_camera_is_one_row(monkeypatch, rig, backend, registry, tmp_path):
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a")
    seen = _shutter_speeds(monkeypatch, rig)

    rig.bodies[PORT_A]["shutterspeed"] = "1/60"
    _take(backend, tmp_path, "b")
    rig.bodies[PORT_A]["shutterspeed"] = "1/250"
    _take(backend, tmp_path, "c")
    # Turned away and back to the chosen value between two captures.
    rig.bodies[PORT_A]["shutterspeed"] = "1/125"
    _take(backend, tmp_path, "d")

    assert seen == ["1/125"] * 3
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"] * 2


@pytest.mark.unit
def test_a_value_the_camera_takes_later_is_written_as_soon_as_it_takes_it(
        monkeypatch, rig, backend, registry, tmp_path):
    # The mode dial is off M for two captures, then back on M; the camera holds "auto".
    rows = _chosen_rig(rig, backend, registry)
    rig.ignored.add((PORT_A, "shutterspeed", "1/125"))
    seen = _shutter_speeds(monkeypatch, rig)
    _take(backend, tmp_path, "a")
    _take(backend, tmp_path, "b")

    rig.ignored.clear()
    third = _take(backend, tmp_path, "c")

    assert seen == ["auto", "auto", "1/125"]
    assert third.shutter_speed == "1/125"
    assert rows == []
    assert _row(backend, 0)["exposure"]["unconfirmed"] == []


@pytest.mark.unit
def test_a_value_set_in_settings_that_the_camera_will_not_leave_is_unconfirmed_at_once(
        monkeypatch, rig, backend, registry, tmp_path):
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a")
    backend.apply_dslr_settings(0, {"shutter_speed": "1/250"})
    rig.ignored.add((PORT_A, "shutterspeed", "1/125"))
    seen = _shutter_speeds(monkeypatch, rig)

    configs = [_take(backend, tmp_path, f"b{n}") for n in range(3)]

    assert seen == ["1/250"] * 3
    assert [c.shutter_speed for c in configs] == ["1/250"] * 3
    assert rows == []
    assert _row(backend, 0)["exposure"]["unconfirmed"] == ["shutter_speed"]


@pytest.mark.unit
def test_a_set_back_that_cannot_be_read_back_records_no_white_balance(
        monkeypatch, rig, backend, registry, tmp_path):
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a", CameraConfig)
    rig.bodies[PORT_A]["whitebalance"] = "Tungsten"
    _fail_reads(monkeypatch, "exposure read-back")

    config = _take(backend, tmp_path, "b", CameraConfig)

    assert [r["action"] for r in rows] == ["capture_exposure_not_set_back"]
    assert config.white_balance is None
    # Not the Pi cameras' awb default.
    assert camera_settings_columns(config)["white_balance"] is None
    assert _row(backend, 0)["exposure"]["unconfirmed"] == ["white_balance"]

    # The next capture reads the camera at the chosen value: confirmed, no row.
    again = _take(backend, tmp_path, "c", CameraConfig)
    assert again.white_balance == "Daylight"
    assert len(rows) == 1 and _row(backend, 0)["exposure"]["unconfirmed"] == []


@pytest.mark.unit
def test_a_session_opened_while_the_drive_was_absent_takes_the_units_exposure_once_it_is_back(
        rig, backend, registry, tmp_path):
    # An ISO of "Auto" is not in a capture's configuration, so only the
    # session's own choice sets and checks it.
    rig.add(PORT_A, SERIAL_A, auto=False)
    registry.set_exposure({"iso": "Auto"}, "admin")
    drive = {"absent": True}

    def open_registry():
        opened = CameraRegistry(registry_path=registry.registry_path)
        if drive["absent"]:
            # As CameraRegistry reads under a projects root that cannot take writes.
            opened._write_refusal = "the projects drive is not connected"
            opened.cameras = {"cameras": {}, "version": "1.0"}
        return opened

    backend._registry_factory = open_registry
    backend._get_or_open_session(0)
    assert backend._sessions[0].exposure_wanted == {}
    assert rig.bodies[PORT_A]["iso"] == "100"
    # A capture while the drive is still absent goes on with the camera's own setting.
    backend.capture_image(tmp_path / "absent.jpg", types.SimpleNamespace(camera_index=0))
    assert rig.bodies[PORT_A]["iso"] == "100"

    drive["absent"] = False
    backend.capture_image(tmp_path / "a.jpg", types.SimpleNamespace(camera_index=0))

    assert backend._sessions[0].exposure_wanted == {"iso": "Auto"}
    assert rig.bodies[PORT_A]["iso"] == "Auto"
    assert _row(backend, 0)["exposure"]["unconfirmed"] == []


@pytest.mark.unit
def test_a_session_opened_with_nothing_chosen_watches_the_values_its_captures_carry(
        monkeypatch, rig, backend, registry, tmp_path):
    # The session opened while the projects drive was absent: the registry read
    # empty, so nothing was chosen at open. The drive is back, and the captures'
    # configuration carries ISO 100.
    rig.add(PORT_A, SERIAL_A, auto=True)
    rows = []
    backend._system_log = lambda **row: rows.append(row)
    backend._get_or_open_session(0)
    assert backend._sessions[0].exposure_wanted == {}
    backend.capture_image(tmp_path / "a.jpg", types.SimpleNamespace(camera_index=0, iso=100))
    assert rig.bodies[PORT_A]["iso"] == "100" and rows == []

    rig.bodies[PORT_A]["iso"] = "800"
    seen = _at_the_shutter(monkeypatch, rig, PORT_A)
    config = types.SimpleNamespace(camera_index=0, iso=100)
    backend.capture_image(tmp_path / "b.jpg", config)

    assert seen == ["100"]
    assert config.iso == 100
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"]


def _unreadable_once(monkeypatch, widget, reason="exposure check", missing=False):
    """Make `widget` unreadable in the tree of the session's next fetch for `reason`; the fetch itself succeeds.

    With `missing`, the widget is not found in that tree at all (its lookup
    fails), instead of found and unreadable.
    """
    real_read = gb._PTPSession._read_back_exposure
    real_get = gb.gp.Camera.get_config
    armed, left = [False], [1]

    def get_config(self):
        cfg = real_get(self)
        if not armed[0]:
            return cfg
        armed[0] = False
        child = cfg.get_child_by_name

        def get_child_by_name(name):
            if name == widget and missing:
                raise _GPhoto2Error(f"-105: {name} not found")
            found = child(name)
            if name == widget:
                def unreadable():
                    raise _GPhoto2Error(f"-1: {name} could not be read")
                found.get_value = unreadable
            return found

        cfg.get_child_by_name = get_child_by_name
        return cfg

    def read(self, why="exposure read-back"):
        if why == reason and left[0] > 0:
            left[0] -= 1
            armed[0] = True
        return real_read(self, why)

    monkeypatch.setattr(gb.gp.Camera, "get_config", get_config)
    monkeypatch.setattr(gb._PTPSession, "_read_back_exposure", read)


@pytest.mark.unit
@pytest.mark.parametrize("missing", [False, True], ids=["unreadable", "not_found"])
def test_a_confirmed_setting_that_could_not_be_read_once_is_not_reported_as_changed(
        monkeypatch, rig, backend, registry, tmp_path, missing):
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a")
    _unreadable_once(monkeypatch, "iso", missing=missing)
    seen = _at_the_shutter(monkeypatch, rig, PORT_A)

    unread = _take(backend, tmp_path, "b")

    # Written and read back as an off-target setting is; the read-back reads it.
    assert rows == []
    assert seen == ["100"]
    assert unread.iso == 100
    assert _row(backend, 0)["exposure"]["unconfirmed"] == []

    # The next capture is ordinary: no write, no row.
    writes = len(rig.written(PORT_A, "iso"))
    _take(backend, tmp_path, "c")
    assert len(rig.written(PORT_A, "iso")) == writes and rows == []

    # A real change after it is reported once.
    rig.bodies[PORT_A]["iso"] = "800"
    _take(backend, tmp_path, "d")
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"]


@pytest.mark.unit
@pytest.mark.parametrize("missing", [False, True], ids=["unreadable", "not_found"])
def test_a_setting_unread_at_the_check_and_at_the_read_back_is_recorded_as_none(
        monkeypatch, rig, backend, registry, tmp_path, missing, caplog):
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a")
    _unreadable_once(monkeypatch, "iso", missing=missing)
    _unreadable_once(monkeypatch, "iso", reason="exposure read-back", missing=missing)

    with caplog.at_level(logging.INFO):
        config = _take(backend, tmp_path, "b")

    assert rows == []
    assert config.iso is None
    assert _row(backend, 0)["exposure"]["unconfirmed"] == ["iso"]
    assert "changed on the camera" not in caplog.text

    # Read at its target by the next capture: confirmed again, no row.
    again = _take(backend, tmp_path, "c")
    assert again.iso == 100 and rows == []
    assert _row(backend, 0)["exposure"]["unconfirmed"] == []


@pytest.mark.unit
def test_a_setting_not_found_at_the_opens_read_back_is_unconfirmed_as_not_read(
        monkeypatch, rig, backend, registry, tmp_path, caplog):
    rig.add(PORT_A, SERIAL_A, auto=True)
    registry.set_exposure(CHOSEN, "admin")
    _unreadable_once(monkeypatch, "iso", reason="exposure read-back", missing=True)

    with caplog.at_level(logging.WARNING):
        backend._get_or_open_session(0)

    assert _row(backend, 0)["exposure"]["unconfirmed"] == ["iso"]
    warnings = " ".join(r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
    assert "iso was not set to '100': it could not be read back" in warnings
    assert "the camera reads None" not in warnings


@pytest.mark.unit
def test_a_settings_read_between_a_change_on_the_camera_and_a_capture_hides_nothing(
        monkeypatch, rig, backend, registry, tmp_path):
    # The capture controls, the refocus dialog and every colour card shot read the settings.
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a")
    rig.bodies[PORT_A]["iso"] = "800"
    assert backend.get_dslr_settings(0)["iso"] == "800"
    seen = _at_the_shutter(monkeypatch, rig, PORT_A)

    _take(backend, tmp_path, "b")

    assert seen == ["100"]
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"]


@pytest.mark.unit
def test_a_change_on_one_body_is_reported_for_that_body_only(monkeypatch, rig, backend, registry, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=True)
    rig.add(PORT_B, SERIAL_B, auto=True)
    registry.set_exposure(CHOSEN, "admin")
    rows = []
    backend._system_log = lambda **row: rows.append(row)
    for index in (0, 1):
        backend.capture_image(tmp_path / f"a{index}.jpg", types.SimpleNamespace(camera_index=index, **TAKEN))
    rig.bodies[PORT_B]["shutterspeed"] = "1/60"

    for name in ("b", "c"):
        for index in (0, 1):
            backend.capture_image(tmp_path / f"{name}{index}.jpg",
                                  types.SimpleNamespace(camera_index=index, **TAKEN))

    assert [(r["action"], r["subject"]) for r in rows] == [("capture_exposure_set_back", "camera 1")]
    assert rig.bodies[PORT_B]["shutterspeed"] == "1/125"


@pytest.mark.unit
def test_a_quick_scan_that_fails_after_setting_back_still_writes_the_row(
        monkeypatch, rig, backend, registry, tmp_path):
    rows = _chosen_rig(rig, backend, registry)
    rig.bodies[PORT_A]["imageformat"] = "RAW"
    registry.register_resolved(HW_A, {"model": ABILITIES}, 0)
    registry.update_image_format(HW_A, "RAW+JPEG")
    _take(backend, tmp_path, "a", CameraConfig)
    rows.clear()
    rig.bodies[PORT_A]["iso"] = "800"
    seen = []

    def failing(self, outpath, retry=None, retry_delay=None, focus_check=False):
        seen.append(rig.bodies[PORT_A]["iso"])
        raise gb.gp.GPhoto2Error("-110 busy")

    monkeypatch.setattr(gb._PTPSession, "capture", failing)
    config = CameraConfig(camera_index=0, image_format="JPEG", raw=False, encoding="jpg", **TAKEN)
    config.image_format_required = True
    with pytest.raises(RuntimeError):
        backend.capture_image(tmp_path / "q.jpg", config)

    assert seen == ["100"]
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"]
    assert rig.bodies[PORT_A]["imageformat"] == "RAW"


@pytest.mark.unit
def test_a_capture_value_other_than_the_units_is_taken_and_watched(monkeypatch, rig, backend, registry, tmp_path):
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a")
    seen = _at_the_shutter(monkeypatch, rig, PORT_A)

    other = types.SimpleNamespace(camera_index=0, **{**TAKEN, "iso": 400})
    backend.capture_image(tmp_path / "b.jpg", other)
    _take(backend, tmp_path, "c")
    rig.bodies[PORT_A]["iso"] = "800"
    _take(backend, tmp_path, "d")

    assert seen == ["400", "100", "100"]
    assert other.iso == 400
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"]


@pytest.mark.unit
def test_a_new_choice_of_the_unit_is_watched_from_then_on(monkeypatch, rig, backend, registry, tmp_path):
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a")
    registry.set_exposure({**CHOSEN, "iso": "200"}, "admin")
    backend.settle_unit_exposure()
    seen = _at_the_shutter(monkeypatch, rig, PORT_A)

    for name in ("b", "c"):
        if name == "c":
            rig.bodies[PORT_A]["iso"] = "800"
        backend.capture_image(tmp_path / f"{name}.jpg",
                              types.SimpleNamespace(camera_index=0, **{**TAKEN, "iso": 200}))

    assert seen == ["200", "200"]
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"]


@pytest.mark.unit
def test_a_format_named_with_none_stored_records_the_held_white_balance(rig, backend, registry, tmp_path):
    """_capture_format_locked copies the configuration; the caller's records what the camera held."""
    _chosen_rig(rig, backend, registry)
    config = CameraConfig(camera_index=0, image_format="RAW+JPEG", **TAKEN)

    backend.capture_image(tmp_path / "x.jpg", config)

    assert config.image_format == "RAW+JPEG"
    assert camera_settings_columns(config)["white_balance"] == "Daylight"


@pytest.mark.unit
def test_when_every_check_fails_a_change_is_not_set_back_and_nothing_is_recorded(
        monkeypatch, rig, backend, registry, tmp_path):
    """A known limit (module header): the device row keeps the last value read."""
    rows = _chosen_rig(rig, backend, registry)
    _take(backend, tmp_path, "a")
    _fail_reads(monkeypatch, "exposure check", times=3)
    rig.bodies[PORT_A]["iso"] = "800"
    seen = _at_the_shutter(monkeypatch, rig, PORT_A)

    configs = [_take(backend, tmp_path, f"b{n}", CameraConfig) for n in range(3)]

    assert seen == ["800"] * 3 and rows == []
    assert [camera_settings_columns(c)["iso"] for c in configs] == [None] * 3
    assert _row(backend, 0)["exposure"]["read"]["iso"] == "100"


@pytest.mark.unit
def test_a_dslr_capture_with_nothing_chosen_records_no_pi_white_balance(rig, backend, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=True)
    config = CameraConfig(camera_index=0)

    backend.capture_image(tmp_path / "a.jpg", config)

    assert camera_settings_columns(config)["white_balance"] is None


@pytest.mark.unit
def test_with_a_chosen_exposure_a_capture_fetches_the_settings_once_more(
        monkeypatch, rig, backend, registry, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=False)
    rig.add(PORT_B, SERIAL_B, auto=False)
    _capture(backend, tmp_path, 0)
    fetched = _count_fetches(monkeypatch)
    _capture(backend, tmp_path, 0)
    without = fetched.count(PORT_A)

    registry.set_exposure(CHOSEN, "admin")
    _capture(backend, tmp_path, 1, **TAKEN)
    fetched.clear()
    _capture(backend, tmp_path, 1, **TAKEN)

    assert without > 0
    assert fetched.count(PORT_B) == without + 1


@pytest.mark.unit
def test_with_nothing_chosen_a_capture_neither_writes_nor_records_the_exposure(rig, backend, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=False)
    _capture(backend, tmp_path, 0)
    rig.bodies[PORT_A]["iso"] = "800"
    config = types.SimpleNamespace(camera_index=0)

    backend.capture_image(tmp_path / "again.jpg", config)

    assert rig.written(PORT_A, "iso") == []
    assert not hasattr(config, "iso")


@pytest.mark.unit
def test_a_quick_scan_sets_its_format_and_the_exposure_back(monkeypatch, rig, backend, registry, tmp_path):
    rig.add(PORT_A, SERIAL_A, auto=True)
    rig.bodies[PORT_A]["imageformat"] = "RAW"
    registry.register_resolved(HW_A, {"model": ABILITIES}, 0)
    registry.update_image_format(HW_A, "RAW+JPEG")
    registry.set_exposure(CHOSEN, "admin")
    rows = []
    backend._system_log = lambda **row: rows.append(row)
    _capture(backend, tmp_path, 0, **TAKEN)
    # The stub shutter's file is a JPEG, so that capture logged a format mismatch.
    rows.clear()

    rig.bodies[PORT_A]["iso"] = "800"
    seen = []

    def shutter(self, outpath, retry=None, retry_delay=None, focus_check=False):
        seen.append((rig.bodies[PORT_A]["imageformat"], rig.bodies[PORT_A]["iso"]))
        outpath.parent.mkdir(parents=True, exist_ok=True)
        outpath.write_bytes(b"jpeg")
        return 0.0, outpath

    monkeypatch.setattr(gb._PTPSession, "capture", shutter)
    config = CameraConfig(camera_index=0, image_format="JPEG", raw=False, encoding="jpg", **TAKEN)
    config.image_format_required = True
    backend.capture_image(tmp_path / "quick.jpg", config)

    assert seen == [("L", "100")]
    assert rig.bodies[PORT_A]["imageformat"] == "RAW"
    assert [r["action"] for r in rows] == ["capture_exposure_set_back"]
    assert config.iso == 100


@pytest.mark.unit
def test_the_choices_follow_the_mode_dial_at_the_next_settings_read(monkeypatch, rig, backend):
    # In P a body offers one value for shutter speed and aperture; in M, its full lists.
    monkeypatch.setitem(CHOICES, "shutterspeed", ["auto"])
    monkeypatch.setitem(CHOICES, "aperture", ["implicit auto"])
    rig.add(PORT_A, SERIAL_A)
    backend.get_dslr_settings(0)
    assert backend.held_exposure()[0]["choices"]["shutter_speed"] == ["auto"]

    monkeypatch.setitem(CHOICES, "shutterspeed", SHUTTER_CHOICES[1:])
    monkeypatch.setitem(CHOICES, "aperture", APERTURE_CHOICES[1:])
    rig.bodies[PORT_A].update(shutterspeed="1/125", aperture="5.6")
    assert backend.get_dslr_settings(0)["shutter_speed"] == "1/125"

    held = backend.held_exposure()[0]
    assert held["read"]["shutter_speed"] == "1/125"
    assert held["choices"]["shutter_speed"] == SHUTTER_CHOICES[1:]
    assert held["choices"]["aperture"] == APERTURE_CHOICES[1:]


@pytest.mark.unit
def test_a_settings_change_reads_the_choices_again(monkeypatch, rig, backend):
    monkeypatch.setitem(CHOICES, "shutterspeed", ["auto"])
    rig.add(PORT_A, SERIAL_A)
    backend.get_dslr_settings(0)

    monkeypatch.setitem(CHOICES, "shutterspeed", SHUTTER_CHOICES[1:])
    rig.bodies[PORT_A]["shutterspeed"] = "1/125"
    backend.apply_dslr_settings(0, {"shutter_speed": "1/250"})

    assert backend.held_exposure()[0]["choices"]["shutter_speed"] == SHUTTER_CHOICES[1:]


@pytest.mark.unit
def test_a_refresh_reads_the_choices_of_the_open_sessions_only(monkeypatch, rig, backend):
    monkeypatch.setitem(CHOICES, "shutterspeed", ["auto"])
    rig.add(PORT_A, SERIAL_A)
    rig.add(PORT_B, SERIAL_B)
    backend.get_dslr_settings(0)
    monkeypatch.setitem(CHOICES, "shutterspeed", SHUTTER_CHOICES[1:])
    fetched = _count_fetches(monkeypatch)

    backend.refresh_exposure_choices()

    assert backend.held_exposure()[0]["choices"]["shutter_speed"] == SHUTTER_CHOICES[1:]
    assert fetched == [PORT_A]
    assert 1 not in backend._sessions


@pytest.mark.unit
def test_the_device_rows_do_not_read_the_choices_again(monkeypatch, rig, backend):
    monkeypatch.setitem(CHOICES, "shutterspeed", ["auto"])
    rig.add(PORT_A, SERIAL_A)
    backend.get_dslr_settings(0)
    monkeypatch.setitem(CHOICES, "shutterspeed", SHUTTER_CHOICES[1:])

    assert _row(backend, 0)["exposure"]["choices"]["shutter_speed"] == ["auto"]
    assert backend.held_exposure()[0]["choices"]["shutter_speed"] == ["auto"]


@pytest.mark.unit
def test_a_refresh_skips_a_camera_in_use_and_keeps_its_choices(monkeypatch, rig, backend):
    monkeypatch.setitem(CHOICES, "shutterspeed", ["auto"])
    rig.add(PORT_A, SERIAL_A)
    backend.get_dslr_settings(0)
    monkeypatch.setitem(CHOICES, "shutterspeed", SHUTTER_CHOICES[1:])
    fetched = _count_fetches(monkeypatch)
    lock = backend._get_camera_lock(0)

    lock.acquire()
    try:
        backend.refresh_exposure_choices(wait=False)
    finally:
        lock.release()

    assert fetched == []
    assert backend.held_exposure()[0]["choices"]["shutter_speed"] == ["auto"]


@pytest.mark.unit
def test_a_refresh_that_cannot_read_keeps_the_choices(monkeypatch, rig, backend):
    monkeypatch.setitem(CHOICES, "shutterspeed", ["auto"])
    rig.add(PORT_A, SERIAL_A)
    backend.get_dslr_settings(0)
    monkeypatch.setitem(CHOICES, "shutterspeed", SHUTTER_CHOICES[1:])

    def refused(self):
        raise _GPhoto2Error("-7: I/O")

    monkeypatch.setattr(gb.gp.Camera, "get_config", refused)
    backend.refresh_exposure_choices(wait=True)

    assert backend.held_exposure()[0]["choices"]["shutter_speed"] == ["auto"]


@pytest.mark.unit
def test_the_settings_read_includes_white_balance(rig, backend):
    rig.add(PORT_A, SERIAL_A, auto=False)

    assert backend.get_dslr_settings(0)["white_balance"] == "Daylight"


# --- every capture's configuration -------------------------------------------


@pytest.mark.unit
def test_a_capture_configuration_carries_the_values_chosen_now(monkeypatch, registry):
    from capture.project_manager import default_camera_config_from_registry

    config, _hw = default_camera_config_from_registry(0, "medium", registry=registry)
    assert not {"white_balance", "iso", "shutter_speed", "aperture"} & set(config)

    registry.set_exposure({**CHOSEN, "iso": "Auto"}, "admin")
    config, _hw = default_camera_config_from_registry(0, "medium", registry=registry)

    camera_config = CameraConfig(**config)
    assert camera_config.white_balance == "Daylight"
    assert camera_config.iso is None
    assert camera_config.shutter_speed == "1/125"
    assert camera_config.aperture == "8"
    assert camera_config.to_dict()["white_balance"] == "Daylight"


@pytest.mark.unit
def test_an_image_row_records_the_values_its_capture_was_taken_with():
    from app.core.unit_exposure import camera_settings_columns

    taken = CameraConfig(camera_index=0, white_balance="Daylight", iso=100, shutter_speed="1/125", aperture="8")
    assert camera_settings_columns(taken) == {
        "iso": 100, "aperture": 8.0, "shutter_speed": "1/125", "white_balance": "Daylight"
    }
    left_to_camera = CameraConfig(camera_index=0, awb="indoor")
    assert camera_settings_columns(left_to_camera) == {
        "iso": None, "aperture": None, "shutter_speed": None, "white_balance": "indoor"
    }


# --- The settings a capture's configuration carries, by backend (NEH-504) ------


@pytest.mark.unit
def test_each_backend_names_the_settings_a_capture_takes_from_the_unit():
    from capture.backends.subprocess_backend import RpicamBackend
    from capture.backends.picamera2_backend import Picamera2Backend

    assert gb.GPhoto2Backend.capture_exposure_keys(object.__new__(gb.GPhoto2Backend)) == exposure.KEYS
    assert cb.ChdkBackend.capture_exposure_keys(object.__new__(cb.ChdkBackend)) == ("iso", "shutter_speed")
    assert RpicamBackend.capture_exposure_keys(object.__new__(RpicamBackend)) == ()
    assert Picamera2Backend.capture_exposure_keys(object.__new__(Picamera2Backend)) == ()


@pytest.mark.unit
def test_a_pi_capture_records_none_of_an_exposure_chosen_for_other_cameras(monkeypatch, registry):
    """A unit that chose its exposure with DSLR bodies, then captures through rpicam-still."""
    import capture.service as service
    from capture.backends.subprocess_backend import RpicamBackend
    from capture.project_manager import default_camera_config_from_registry

    registry.set_exposure({"white_balance": "Daylight", "iso": "400", "shutter_speed": "1/60", "aperture": "8"}, "admin")
    monkeypatch.setattr(service, "_backend", object.__new__(RpicamBackend))
    monkeypatch.setattr("capture.project_manager._backend_focus_key", lambda: None)

    config, _hw = default_camera_config_from_registry(0, "medium", registry=registry)
    camera_config = CameraConfig(**config)

    assert camera_settings_columns(camera_config) == {
        "iso": None, "aperture": None, "shutter_speed": None, "white_balance": "indoor"
    }
    record = camera_config.to_dict()
    assert "white_balance" not in record
    assert (record["iso"], record["shutter_speed"], record["aperture"]) == (None, None, None)
    # The choice stays stored for the DSLR bodies.
    assert registry.get_exposure()["white_balance"] == "Daylight"


@pytest.mark.unit
def test_a_chdk_capture_records_only_the_iso_and_shutter_speed_it_takes(monkeypatch, tmp_path, registry):
    import capture.service as service
    from capture.project_manager import default_camera_config_from_registry

    registry.set_exposure(CHOSEN, "admin")
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    backend = make_chdk_backend(monkeypatch, make_pychdk(body))
    backend.list_devices()
    monkeypatch.setattr(service, "_backend", backend)

    config, _hw = default_camera_config_from_registry(0, "medium", registry=registry)
    camera_config = CameraConfig(**config)
    backend.capture_image(tmp_path / "one.jpg", camera_config)

    assert body.shots[-1]["market_iso"] == 100
    assert body.shots[-1]["shutter_speed"] == pytest.approx(1 / 125)
    columns = camera_settings_columns(camera_config)
    assert (columns["iso"], columns["shutter_speed"], columns["aperture"]) == (100, "1/125", None)
    assert columns["white_balance"] is None
    assert "white_balance" not in camera_config.to_dict()


@pytest.mark.unit
@pytest.mark.parametrize("chosen", [None, CHOSEN], ids=["nothing stored", "daylight stored"])
def test_a_chdk_capture_records_no_white_balance(monkeypatch, tmp_path, registry, chosen):
    """A CHDK body takes no `awb`, and no white balance from the unit."""
    import capture.service as service
    from capture.project_manager import default_camera_config_from_registry

    if chosen is not None:
        registry.set_exposure(chosen, "admin")
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    backend = make_chdk_backend(monkeypatch, make_pychdk(body))
    backend.list_devices()
    monkeypatch.setattr(service, "_backend", backend)

    config, _hw = default_camera_config_from_registry(0, "medium", registry=registry)
    camera_config = CameraConfig(**config)
    backend.capture_image(tmp_path / "one.jpg", camera_config)

    assert camera_settings_columns(camera_config)["white_balance"] is None
    assert "awb_ignored" not in camera_config.to_dict()


# --- CHDK ---------------------------------------------------------------------


EVEN_CARD = b"EVEN\nid=aaaaaaaaaaaa\n"
JPEG = b"\xff\xd8\xff\xe0 page \xff\xd9"


@pytest.mark.unit
def test_a_chdk_capture_passes_the_chosen_iso_and_shutter_speed(monkeypatch, tmp_path, registry):
    from capture.project_manager import default_camera_config_from_registry

    registry.set_exposure(CHOSEN, "admin")
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    backend = make_chdk_backend(monkeypatch, make_pychdk(body))
    backend.list_devices()

    config, _hw = default_camera_config_from_registry(0, "medium", registry=registry)
    backend.capture_image(tmp_path / "one.jpg", CameraConfig(**config))

    assert body.shots[-1]["market_iso"] == 100
    assert body.shots[-1]["shutter_speed"] == pytest.approx(1 / 125)


@pytest.mark.unit
def test_chdk_sets_nothing_on_opening_until_its_table_has_entries(monkeypatch, tmp_path, registry):
    registry.set_exposure(CHOSEN, "admin")
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    backend = make_chdk_backend(monkeypatch, make_pychdk(body), registry=registry)
    backend.list_devices()

    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))

    assert backend.exposure_keys() == ()
    row = next(r for r in backend.list_devices() if r["index"] == 0)
    assert row["exposure"] == {"read": {}, "choices": {}, "unconfirmed": []}


@pytest.mark.unit
def test_chdk_takes_the_chosen_value_through_its_table_of_opening_settings(monkeypatch, tmp_path, registry):
    registry.set_exposure(CHOSEN, "admin")
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    real = body._answer
    held = {}

    def answer(code):
        if code.startswith("test_set_wb("):
            held["wb"] = code[len("test_set_wb("):-1]
            return None
        if code == "return (test_get_wb())":
            return held.get("wb")
        return real(code)

    body._answer = answer
    table = {
        "white_balance": lambda value: cb._OpenSetting(
            "white_balance", f"test_set_wb({value})", "return (test_get_wb())", value
        )
    }
    monkeypatch.setattr(cb, "_EXPOSURE_OPEN_SETTINGS", table)
    backend = make_chdk_backend(monkeypatch, make_pychdk(body), registry=registry)
    backend.list_devices()

    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))

    assert "test_set_wb(Daylight)" in body.lua_calls
    assert backend.exposure_keys() == ("white_balance",)
    row = next(r for r in backend.list_devices() if r["index"] == 0)
    assert row["exposure"]["unconfirmed"] == []
    assert row["settings_unconfirmed"] == []


# --- GET and PUT /cameras/exposure --------------------------------------------


class _ExposureBackend:
    """Holds two open cameras with the given exposure; records settle calls."""

    def __init__(self, held, keys=exposure.KEYS):
        self._held = held
        self._keys = keys
        self.settled = 0
        self.refreshed = []

    def exposure_keys(self):
        return self._keys

    def held_exposure(self):
        return self._held

    def settle_unit_exposure(self):
        self.settled += 1

    def refresh_exposure_choices(self, wait=False):
        self.refreshed.append(wait)
        if self.on_refresh is not None:
            self.on_refresh(self._held)

    refreshed = None
    on_refresh = None

    def get_backend_name(self):
        return "gphoto2"


def _held(read=None, unconfirmed=()):
    choices = {"white_balance": WB_CHOICES, "iso": ISO_CHOICES,
               "shutter_speed": SHUTTER_CHOICES, "aperture": APERTURE_CHOICES}
    return {
        0: {"hardware_id": HW_A, "read": dict(read or {}), "choices": choices, "unconfirmed": list(unconfirmed)},
        1: {"hardware_id": HW_B, "read": dict(read or {}), "choices": choices, "unconfirmed": []},
    }


def _as(client, role):
    from app.main import app
    from app.api.auth import get_current_user
    from app.models.user import User

    app.dependency_overrides[get_current_user] = lambda: User(
        username=f"a-{role}", email=f"{role}@example.com", hashed_password="x", role=role, is_active=True
    )
    return client


def _install(monkeypatch, backend):
    import capture.service as capture_service

    monkeypatch.setattr(capture_service, "get_backend", lambda: backend)
    monkeypatch.setattr(capture_service, "_backend", backend)
    return backend


@pytest.mark.unit
def test_until_an_administrator_chooses_the_report_says_not_set(client, monkeypatch):
    _install(monkeypatch, _ExposureBackend(_held({"iso": "Auto"})))

    body = _as(client, "operator").get("/cameras/exposure").json()

    assert body["state"] == "not_set"
    assert body["values"] is None
    assert body["choices"]["white_balance"] == WB_CHOICES
    assert [c["index"] for c in body["cameras"]] == [0, 1]
    assert body["cameras"][0]["automatic"] == ["iso"]


@pytest.mark.unit
def test_an_administrator_chooses_from_the_cameras_choices(client, monkeypatch):
    backend = _install(monkeypatch, _ExposureBackend(_held()))
    api = _as(client, "admin")

    resp = api.put("/cameras/exposure", json=CHOSEN)

    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "set"
    assert resp.json()["values"] == CHOSEN
    assert resp.json()["set_by"] == "a-admin"
    assert backend.settled == 1
    assert CameraRegistry().get_exposure()["white_balance"] == "Daylight"


@pytest.mark.unit
def test_only_an_administrator_chooses(client, monkeypatch):
    _install(monkeypatch, _ExposureBackend(_held()))

    resp = _as(client, "operator").put("/cameras/exposure", json=CHOSEN)

    assert resp.status_code == 403
    assert CameraRegistry().get_exposure() is None


@pytest.mark.unit
def test_a_value_the_cameras_do_not_offer_is_refused(client, monkeypatch):
    _install(monkeypatch, _ExposureBackend(_held()))

    resp = _as(client, "admin").put("/cameras/exposure", json={**CHOSEN, "iso": "12800"})

    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "exposure_choice_refused"
    assert resp.json()["detail"]["settings"] == ["iso"]


@pytest.mark.unit
def test_a_setting_one_open_camera_does_not_have_is_not_offered(client, monkeypatch):
    held = _held()
    held[1] = {**held[1], "choices": {k: v for k, v in held[1]["choices"].items() if k != "aperture"}}
    _install(monkeypatch, _ExposureBackend(held))
    api = _as(client, "admin")

    body = api.get("/cameras/exposure").json()
    resp = api.put("/cameras/exposure", json=CHOSEN)

    assert "aperture" not in body["choices"]
    assert body["choices"]["iso"] == ISO_CHOICES
    assert resp.status_code == 422
    assert resp.json()["detail"]["settings"] == ["aperture"]
    assert CameraRegistry().get_exposure() is None


def _dial_to_m(held):
    for camera in held.values():
        camera["choices"] = {**camera["choices"], "shutter_speed": SHUTTER_CHOICES[1:]}


@pytest.mark.unit
def test_the_report_lists_the_choices_the_open_cameras_offer_now(client, monkeypatch):
    held = _held()
    for camera in held.values():
        camera["choices"] = {**camera["choices"], "shutter_speed": ["auto"]}
    backend = _install(monkeypatch, _ExposureBackend(held))
    backend.on_refresh = _dial_to_m

    body = _as(client, "operator").get("/cameras/exposure").json()

    assert body["choices"]["shutter_speed"] == SHUTTER_CHOICES[1:]
    assert backend.refreshed == [False]


@pytest.mark.unit
def test_the_report_reads_no_camera_while_a_restart_is_pending(client, monkeypatch):
    from app.core import unit_activity

    backend = _install(monkeypatch, _ExposureBackend(_held()))
    assert unit_activity.reserve_restart()
    try:
        resp = _as(client, "operator").get("/cameras/exposure")
    finally:
        unit_activity.release_restart()

    assert resp.status_code == 200
    assert backend.refreshed == []


@pytest.mark.unit
def test_the_report_reads_no_camera_while_another_persons_quick_scan_holds_them(client, monkeypatch):
    from app.core import camera_hold

    backend = _install(monkeypatch, _ExposureBackend(_held()))
    monkeypatch.setattr(camera_hold, "holder", lambda db, user=None: object())

    resp = _as(client, "operator").get("/cameras/exposure")

    assert resp.status_code == 200
    assert backend.refreshed == []


@pytest.mark.unit
def test_a_value_is_checked_against_the_choices_the_cameras_offer_now(client, monkeypatch):
    held = _held()
    for camera in held.values():
        camera["choices"] = {**camera["choices"], "shutter_speed": ["auto"]}
    backend = _install(monkeypatch, _ExposureBackend(held))
    backend.on_refresh = _dial_to_m

    resp = _as(client, "admin").put("/cameras/exposure", json=CHOSEN)

    assert resp.status_code == 200, resp.text
    assert backend.refreshed[0] is True


@pytest.mark.unit
def test_with_no_open_camera_a_value_cannot_be_chosen(client, monkeypatch):
    _install(monkeypatch, _ExposureBackend({}))

    resp = _as(client, "admin").put("/cameras/exposure", json=CHOSEN)

    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "exposure_choices_unknown"


@pytest.mark.unit
def test_a_camera_that_did_not_take_a_value_is_reported_with_its_role(client, monkeypatch):
    registry = CameraRegistry()
    for hw in (HW_A, HW_B):
        registry.register_resolved(hw, {"model": ABILITIES}, 0)
    registry.set_roles(HW_A, HW_B, ports={}, backend="gphoto2", confirmed_by="op")
    registry.set_exposure(CHOSEN, "admin")
    _install(monkeypatch, _ExposureBackend(_held({**CHOSEN, "iso": "400"}, unconfirmed=["iso"])))

    body = _as(client, "admin").get("/cameras/exposure").json()

    assert body["state"] == "set"
    left_page = body["cameras"][0]
    assert left_page["role"] == "left"
    assert left_page["unconfirmed"] == ["iso"]
    assert left_page["differs"] == ["iso"]


@pytest.mark.unit
def test_a_backend_that_sets_no_exposure_reports_unsupported(client, monkeypatch):
    _install(monkeypatch, _ExposureBackend({}, keys=()))

    body = _as(client, "admin").get("/cameras/exposure").json()

    assert body["state"] == "unsupported"
    assert body["settable"] == []


@pytest.mark.unit
def test_the_device_rows_mark_a_value_that_differs_from_the_choice(client, monkeypatch):
    CameraRegistry().set_exposure(CHOSEN, "admin")
    backend = _ExposureBackend({})
    rows = [
        {"index": 0, "model": ABILITIES, "hardware_id": HW_A,
         "exposure": {"read": CHOSEN, "choices": {}, "unconfirmed": []}},
        {"index": 1, "model": ABILITIES, "hardware_id": HW_B,
         "exposure": {"read": {**CHOSEN, "white_balance": "Auto"}, "choices": {}, "unconfirmed": []}},
    ]
    backend.list_devices = lambda: [dict(r) for r in rows]
    _install(monkeypatch, backend)

    devices = _as(client, "operator").get("/cameras/devices").json()

    assert devices[0]["exposure"]["differs"] == []
    assert devices[1]["exposure"]["differs"] == ["white_balance"]
    assert devices[1]["exposure"]["automatic"] == ["white_balance"]
    assert devices[1]["exposure"]["settable"] == list(exposure.KEYS)


# --- the colour card step (NEH-412) -------------------------------------------


@pytest.mark.unit
def test_a_colour_card_set_names_the_settings_a_camera_read_as_automatic(monkeypatch):
    from app.core import colour_card as cc

    cameras = [
        {"camera_index": 0, "settings": {"iso": "Auto", "shutter_speed": "auto", "aperture": "implicit auto"}},
        {"camera_index": 1, "settings": {"iso": "100", "shutter_speed": "1/125", "aperture": "8",
                                         "white_balance": "Daylight"}},
        {"camera_index": 2, "settings": None},
    ]
    monkeypatch.setattr(cc, "_unit_exposure", lambda: None)
    out = cc._cameras_with_automatic(cameras)
    assert [c["automatic"] for c in out] == [["iso", "shutter_speed", "aperture"], [], []]

    monkeypatch.setattr(cc, "_unit_exposure", lambda: {**CHOSEN, "iso": "Auto"})
    out = cc._cameras_with_automatic(cameras)
    assert out[0]["automatic"] == ["shutter_speed", "aperture"]
