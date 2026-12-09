"""The settings set on a Canon PowerShot A2500 under CHDK when it is opened (NEH-365, NEH-346).

Each opened body is put in P, then given the ND filter out, the flash off,
the highest JPEG quality and the largest picture size, then the unit's white
balance and ISO when an administrator chose them, each set and read back
with the Lua read off two A2500s (CHDK 1.5.1, firmware 100a) on 8 December
2026. The shooting mode goes first because setting it makes the camera load
that mode's own white balance. A setting the camera refuses or reads back
otherwise is named in the device row, and the capture goes on.

The fake body (chdk_fakes.Body._answer_setting) holds these settings as the
camera does, so the Lua strings below are what the backend sends.

Version: 0.5.0
"""

import pytest

from capture.backends import chdk_open_settings
from capture.camera import CameraConfig
from capture.camera_registry import CameraRegistry
from app.core.unit_exposure import camera_settings_columns

from .chdk_fakes import Body, make_backend, make_pychdk


EVEN_CARD = b"EVEN\nid=aaaaaaaaaaaa\n"
JPEG = b"\xff\xd8\xff\xe0 page \xff\xd9"
CHOSEN = {"white_balance": "Daylight", "iso": "100", "shutter_speed": "1/125", "aperture": None}

MODE_SET = "capmode=require('capmode') capmode.set('P')"
MODE_READ = "capmode=require('capmode') return capmode.get_name()"
ND_SET = 'cnf=require("gen/cnf_core") set_config_value(cnf.nd_filter_state,2)'
ND_READ = 'cnf=require("gen/cnf_core") return get_config_value(cnf.nd_filter_state)'
FLASH_SET = 'props=require("propcase") set_prop(props.FLASH_MODE,2)'
FLASH_READ = 'props=require("propcase") return get_prop(props.FLASH_MODE)'
QUALITY_SET = 'props=require("propcase") set_prop(props.QUALITY,0)'
QUALITY_READ = 'props=require("propcase") return get_prop(props.QUALITY)'
SIZE_SET = 'props=require("propcase") set_prop(props.RESOLUTION,0)'
SIZE_READ = 'props=require("propcase") return get_prop(props.RESOLUTION)'
WB_READ = 'props=require("propcase") return get_prop(props.WB_MODE)'
ISO_READ = "return get_iso_mode()"

FIXED = [
    MODE_SET, MODE_READ, ND_SET, ND_READ, FLASH_SET, FLASH_READ,
    QUALITY_SET, QUALITY_READ, SIZE_SET, SIZE_READ,
]


def _wb_set(n):
    return f'props=require("propcase") set_prop(props.WB_MODE,{n})'


def _iso_set(n):
    return f"set_iso_mode({n})"


SETTING_SCRIPTS = set(FIXED) | {WB_READ, ISO_READ} | {_wb_set(n) for n in range(8)} | {
    _iso_set(n) for n in range(8)
}


@pytest.fixture
def registry(tmp_path):
    return CameraRegistry(registry_path=tmp_path / "cameras.json")


def _open(monkeypatch, registry=None, **body_args):
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG, **body_args)
    backend = make_backend(monkeypatch, make_pychdk(body), registry=registry)
    backend.list_devices()
    return backend, body


def _sent(body):
    return [c for c in body.lua_calls if c in SETTING_SCRIPTS]


def _row(backend):
    return next(r for r in backend.list_devices() if r["index"] == 0)


def _capture(monkeypatch, backend, registry, path):
    """A capture as the capture service makes it: its configuration from the registry."""
    import capture.service as service
    from capture.project_manager import default_camera_config_from_registry

    monkeypatch.setattr(service, "_backend", backend)
    config, _hw = default_camera_config_from_registry(0, "medium", registry=registry)
    camera_config = CameraConfig(**config)
    backend.capture_image(path, camera_config)
    return camera_config


# --- The fixed settings (NEH-365) ---------------------------------------------


@pytest.mark.unit
def test_opening_puts_the_body_in_p_first_then_sets_the_four_fixed_settings_in_record_mode(
    monkeypatch, tmp_path
):
    backend, body = _open(monkeypatch)

    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))
    backend.capture_image(tmp_path / "two.jpg", CameraConfig(camera_index=0))

    assert _sent(body) == FIXED
    assert body.lua_calls.index(MODE_SET) > max(
        i for i, c in enumerate(body.lua_calls) if "get_mode" in c
    )
    assert body.settings["mode"] == "P"
    assert (body.settings["nd_filter_state"], body.settings["FLASH_MODE"]) == (2, 2)
    assert (body.settings["QUALITY"], body.settings["RESOLUTION"]) == (0, 0)
    assert len(body.shots) == 2
    assert _row(backend)["settings_unconfirmed"] == []


@pytest.mark.unit
def test_the_settings_are_sent_again_when_the_body_is_opened_again(monkeypatch, tmp_path):
    backend, body = _open(monkeypatch)
    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))
    held = backend._body_at(0)

    backend._evict(held, "test")
    backend.list_devices()
    backend.capture_image(tmp_path / "two.jpg", CameraConfig(camera_index=0))

    assert _sent(body) == FIXED + FIXED


@pytest.mark.unit
def test_a_setting_that_reads_back_otherwise_is_named_and_the_capture_goes_on(monkeypatch, tmp_path):
    backend, body = _open(monkeypatch)
    body.settings_ignored.add("QUALITY")

    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))

    assert len(body.shots) == 1
    assert _row(backend)["settings_unconfirmed"] == ["jpeg_quality"]


@pytest.mark.unit
def test_a_mode_the_camera_refuses_is_named_and_the_other_settings_are_still_sent(
    monkeypatch, tmp_path
):
    backend, body = _open(monkeypatch)
    body.settings_refused.add("mode")

    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))

    assert len(body.shots) == 1
    assert MODE_READ not in body.lua_calls
    assert _sent(body) == FIXED[:1] + FIXED[2:]
    assert _row(backend)["settings_unconfirmed"] == ["shooting_mode"]


# --- White balance and ISO from the unit (NEH-346) ----------------------------


@pytest.mark.unit
@pytest.mark.parametrize("name, number", [
    ("Auto", 0), ("Daylight", 1), ("Cloudy", 2), ("Tungsten", 3),
    ("Fluorescent", 4), ("Fluorescent H", 5),
])
def test_each_white_balance_offered_has_its_number(name, number):
    setting = chdk_open_settings._EXPOSURE_OPEN_SETTINGS["white_balance"](name)
    assert (setting.key, setting.set_lua, setting.read_lua, setting.wanted) == (
        "white_balance", _wb_set(number), WB_READ, number
    )


@pytest.mark.unit
@pytest.mark.parametrize("name, number", [
    ("Auto", 0), ("100", 1), ("200", 2), ("400", 3), ("800", 4), ("1600", 5),
])
def test_each_iso_offered_has_its_number(name, number):
    setting = chdk_open_settings._EXPOSURE_OPEN_SETTINGS["iso"](name)
    assert (setting.key, setting.set_lua, setting.read_lua, setting.wanted) == (
        "iso", _iso_set(number), ISO_READ, number
    )


@pytest.mark.unit
def test_the_unit_white_balance_and_iso_follow_the_fixed_settings(monkeypatch, tmp_path, registry):
    registry.set_exposure({**CHOSEN, "white_balance": "Tungsten", "iso": "400"}, "admin")
    backend, body = _open(monkeypatch, registry)

    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))

    assert _sent(body) == FIXED + [_wb_set(3), WB_READ, _iso_set(3), ISO_READ]
    assert (body.settings["WB_MODE"], body.settings["iso_mode"]) == (3, 3)
    assert backend.exposure_keys() == ("white_balance", "iso")


@pytest.mark.unit
def test_a_stored_value_the_a2500_has_no_number_for_is_not_set_and_is_named(
    monkeypatch, tmp_path, registry
):
    registry.set_exposure({**CHOSEN, "white_balance": "Shadow"}, "admin")
    backend, body = _open(monkeypatch, registry)

    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))

    assert len(body.shots) == 1
    assert not any("WB_MODE," in c for c in body.lua_calls)
    row = _row(backend)
    assert row["exposure"]["unconfirmed"] == ["white_balance"]
    assert row["settings_unconfirmed"] == []
    assert row["exposure"]["read"] == {"iso": "100"}


@pytest.mark.unit
def test_the_device_row_offers_the_a2500_choices_and_what_was_read_back(
    monkeypatch, tmp_path, registry
):
    registry.set_exposure(CHOSEN, "admin")
    backend, _body = _open(monkeypatch, registry)
    before = _row(backend)["exposure"]

    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))

    choices = {
        "white_balance": ["Auto", "Daylight", "Cloudy", "Tungsten", "Fluorescent", "Fluorescent H"],
        "iso": ["Auto", "100", "200", "400", "800", "1600"],
    }
    assert before == {"read": {}, "choices": choices, "unconfirmed": []}
    expected = {"read": {"white_balance": "Daylight", "iso": "100"}, "choices": choices, "unconfirmed": []}
    assert _row(backend)["exposure"] == expected
    assert backend.held_exposure() == {0: {**expected, "hardware_id": "canon325b_AAA111"}}


@pytest.mark.unit
def test_a_value_the_camera_does_not_keep_is_unconfirmed_and_reads_as_the_camera_has_it(
    monkeypatch, tmp_path, registry
):
    registry.set_exposure(CHOSEN, "admin")
    backend, body = _open(monkeypatch, registry)
    body.settings["WB_MODE"] = 3
    body.settings_ignored.add("WB_MODE")

    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))

    exposure = _row(backend)["exposure"]
    assert exposure["unconfirmed"] == ["white_balance"]
    assert exposure["read"]["white_balance"] == "Tungsten"
    assert len(body.shots) == 1


@pytest.mark.unit
def test_a_changed_unit_exposure_reaches_an_open_body_without_a_capture(
    monkeypatch, tmp_path, registry
):
    registry.set_exposure(CHOSEN, "admin")
    backend, body = _open(monkeypatch, registry)
    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))
    shots = len(body.shots)

    registry.set_exposure({**CHOSEN, "white_balance": "Cloudy", "iso": "200"}, "admin")
    backend.settle_unit_exposure()

    assert (body.settings["WB_MODE"], body.settings["iso_mode"]) == (2, 2)
    assert _sent(body)[-14:] == FIXED + [_wb_set(2), WB_READ, _iso_set(2), ISO_READ]
    assert _row(backend)["exposure"]["read"] == {"white_balance": "Cloudy", "iso": "200"}
    assert len(body.shots) == shots


@pytest.mark.unit
def test_a_body_not_yet_in_record_mode_takes_a_changed_exposure_when_it_gets_there(
    monkeypatch, tmp_path, registry
):
    registry.set_exposure(CHOSEN, "admin")
    backend, body = _open(monkeypatch, registry)

    registry.set_exposure({**CHOSEN, "white_balance": "Cloudy"}, "admin")
    backend.settle_unit_exposure()
    assert _sent(body) == []

    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))
    assert body.settings["WB_MODE"] == 2


@pytest.mark.unit
def test_a_timeout_while_setting_a_changed_exposure_closes_the_body(
    monkeypatch, tmp_path, registry
):
    registry.set_exposure(CHOSEN, "admin")
    backend, body = _open(monkeypatch, registry)
    backend.capture_image(tmp_path / "one.jpg", CameraConfig(camera_index=0))
    real = body._answer

    def time_out(code):
        if code == MODE_SET:
            raise TimeoutError("Script did not complete within 10.0s")
        return real(code)

    body._answer = time_out
    backend.settle_unit_exposure()

    assert backend._body_at(0) is None


# --- What a capture records ---------------------------------------------------


@pytest.mark.unit
def test_a_capture_records_the_white_balance_and_iso_set_on_the_body(
    monkeypatch, tmp_path, registry
):
    registry.set_exposure(CHOSEN, "admin")
    backend, body = _open(monkeypatch, registry)

    camera_config = _capture(monkeypatch, backend, registry, tmp_path / "one.jpg")

    assert "market_iso" not in body.shots[-1]
    assert body.shots[-1]["shutter_speed"] == pytest.approx(1 / 125)
    assert camera_settings_columns(camera_config) == {
        "iso": 100, "aperture": None, "shutter_speed": "1/125", "white_balance": "Daylight"
    }
    assert "exposure_unread" not in camera_config.to_dict()


@pytest.mark.unit
def test_a_capture_records_no_white_balance_the_body_did_not_confirm(
    monkeypatch, tmp_path, registry
):
    registry.set_exposure(CHOSEN, "admin")
    backend, body = _open(monkeypatch, registry)
    body.settings_refused.add("WB_MODE")

    camera_config = _capture(monkeypatch, backend, registry, tmp_path / "one.jpg")

    columns = camera_settings_columns(camera_config)
    assert (columns["white_balance"], columns["iso"]) == (None, 100)
    assert camera_config.to_dict()["exposure_unread"] == ["white_balance"]


@pytest.mark.unit
def test_with_nothing_chosen_a_capture_records_no_white_balance_or_iso(
    monkeypatch, tmp_path, registry
):
    backend, body = _open(monkeypatch, registry)

    camera_config = _capture(monkeypatch, backend, registry, tmp_path / "one.jpg")

    columns = camera_settings_columns(camera_config)
    assert (columns["white_balance"], columns["iso"]) == (None, None)
    assert not any("WB_MODE," in c or "set_iso_mode" in c for c in body.lua_calls)
