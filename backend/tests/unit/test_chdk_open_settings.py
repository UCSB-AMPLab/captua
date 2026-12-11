"""The settings the unit sets on each CHDK body when it opens it (NEH-365).

The shooting mode, ND filter, flash, JPEG quality and picture size are set from one table,
_OPEN_SETTINGS, once per opened body, after the clock, and each is read back.
The table names the Lua that sets and reads a setting and the value the read
must answer. A setting the camera refuses (a script error) or reads back
otherwise is logged and named in the device row's settings_unconfirmed, and
the capture goes on. A timeout fails the operation, as it does for the zoom
and the clock, so nothing more is sent to a body that has just timed out.

The table's entries in most tests here are the test's own, to exercise the
machinery; the shipped entries, read off two A2500s, are tested in
test_chdk_a2500_settings.py.

Version: 0.5.0
"""

import logging

import pytest

from capture.backends import chdk_open_settings
from capture.backends.errors import CaptureTimeoutError
from capture.camera import CameraConfig

from .chdk_fakes import Body, make_backend, make_pychdk


EVEN_CARD = b"EVEN\nid=aaaaaaaaaaaa\n"
JPEG = b"\xff\xd8\xff\xe0 page \xff\xd9"

ND = chdk_open_settings._OpenSetting("nd_filter", "test_set_nd(2)", "return (test_get_nd())", 2)
FLASH = chdk_open_settings._OpenSetting("flash", "test_set_flash(2)", "return (test_get_flash())", 2)


def _config(index=0):
    return CameraConfig(camera_index=index)


def _body(values, refuse=()):
    """A body whose test settings answer from `values`; scripts in `refuse` fail."""
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    real = body._answer

    def answer(code):
        for name in ("nd", "flash"):
            if code == f"test_set_{name}(2)":
                if name in refuse:
                    raise RuntimeError(f"Script error in {code!r}: unknown function")
                values.setdefault(f"{name}_follows", True)
                if values[f"{name}_follows"]:
                    values[name] = 2
                return None
            if code == f"return (test_get_{name}())":
                return values.get(name)
        return real(code)

    body._answer = answer
    return body


def _backend(monkeypatch, body, table=(ND, FLASH)):
    monkeypatch.setattr(chdk_open_settings, "_OPEN_SETTINGS", table)
    backend = make_backend(monkeypatch, make_pychdk(body))
    backend.list_devices()
    return backend


def _row(backend):
    return next(r for r in backend.list_devices() if r["index"] == 0)


@pytest.mark.unit
def test_each_setting_is_set_and_read_back_once_per_opened_body_after_the_clock(
    monkeypatch, tmp_path
):
    body = _body({"nd": 0, "flash": 1})
    backend = _backend(monkeypatch, body)

    backend.capture_image(tmp_path / "one.jpg", _config())
    backend.capture_image(tmp_path / "two.jpg", _config())

    calls = body.lua_calls
    sent = [c for c in calls if c.startswith(("test_set", "return (test_get"))]
    assert sent == [ND.set_lua, ND.read_lua, FLASH.set_lua, FLASH.read_lua]
    clock = max(i for i, c in enumerate(calls) if "os.date" in c)
    assert calls.index(ND.set_lua) > clock
    assert len(body.shots) == 2
    assert _row(backend)["settings_unconfirmed"] == []


@pytest.mark.unit
def test_a_value_that_does_not_read_back_is_logged_and_reported_and_capture_goes_on(
    monkeypatch, tmp_path, caplog
):
    body = _body({"nd": 0, "nd_follows": False, "flash": 1})
    backend = _backend(monkeypatch, body)

    with caplog.at_level(logging.INFO):
        backend.capture_image(tmp_path / "one.jpg", _config())

    assert len(body.shots) == 1
    assert _row(backend)["settings_unconfirmed"] == ["nd_filter"]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("nd_filter" in w and "0" in w for w in warnings), warnings


@pytest.mark.unit
def test_a_setting_the_camera_refuses_is_reported_and_the_next_is_still_sent(
    monkeypatch, tmp_path, caplog
):
    body = _body({"nd": 0, "flash": 1}, refuse=("nd",))
    backend = _backend(monkeypatch, body)

    with caplog.at_level(logging.INFO):
        backend.capture_image(tmp_path / "one.jpg", _config())

    assert len(body.shots) == 1
    assert FLASH.set_lua in body.lua_calls
    assert ND.read_lua not in body.lua_calls
    assert _row(backend)["settings_unconfirmed"] == ["nd_filter"]


@pytest.mark.unit
def test_a_timeout_fails_the_operation_and_sends_nothing_more(monkeypatch, tmp_path):
    body = _body({"nd": 0, "flash": 1})
    real = body._answer

    def time_out(code):
        if code == ND.set_lua:
            raise TimeoutError("Script did not complete within 10.0s")
        return real(code)

    body._answer = time_out
    backend = _backend(monkeypatch, body)

    with pytest.raises(CaptureTimeoutError):
        backend.capture_image(tmp_path / "one.jpg", _config())

    assert body.lua_calls[-1] == ND.set_lua
    assert body.shots == []


@pytest.mark.unit
def test_the_shipped_table_puts_the_mode_first_and_holds_one_entry_per_key():
    # Every entry's Lua and value were read off two A2500s; the values sent
    # are pinned in test_chdk_a2500_settings.py.
    assert [s.key for s in chdk_open_settings._OPEN_SETTINGS] == list(chdk_open_settings._OPEN_SETTING_KEYS)
    assert chdk_open_settings._OPEN_SETTING_KEYS == (
        "shooting_mode", "nd_filter", "flash", "jpeg_quality", "picture_size"
    )
    assert all(s.set_lua and s.read_lua and s.wanted is not None for s in chdk_open_settings._OPEN_SETTINGS)


@pytest.mark.unit
def test_with_the_shipped_table_every_setting_is_confirmed_on_an_a2500(monkeypatch, tmp_path):
    body = Body(serial="AAA111", card=EVEN_CARD, image=JPEG)
    backend = make_backend(monkeypatch, make_pychdk(body))
    backend.list_devices()

    backend.capture_image(tmp_path / "one.jpg", _config())

    assert sum(c.startswith(("props=", "cnf=", "capmode=")) for c in body.lua_calls) == 10
    assert _row(backend)["settings_unconfirmed"] == []


@pytest.mark.unit
def test_the_device_route_carries_settings_unconfirmed():
    from app.api.cameras_devices import _device_infos

    rows = _device_infos([
        {"index": 0, "hardware_id": "a", "model": "m", "settings_unconfirmed": ["flash"]},
        {"index": 1, "hardware_id": "b", "model": "m"},
    ], None)
    assert [r.settings_unconfirmed for r in rows] == [["flash"], []]
