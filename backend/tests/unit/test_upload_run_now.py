"""An offsite upload run started on demand: POST /system/offsite/upload-run.

Uploads run on a cycle (OFFSITE_BACKUP_INTERVAL_SECONDS, 30 minutes by
default). The route starts a run of that same schedule now, through
ImageUploadScheduler.run_now, so it is the scheduled worker that runs it
and never a second one beside it. It answers 202 `started`, or 409 with a
code and nothing started: `upload_running` while a run is going,
`off_in_this_mode` when the unit's mode has the offsite copy off,
`offsite_held` while the hold file exists, `offsite_not_configured` when
the upload is not configured, and `upload_not_scheduled` when it is but no
schedule runs in this process. The administrator and the operator may
start one, as they may open Settings > Storage; the reviewer may not.
GET /system/catalogue-backup says under `images.running` whether a run is
going.

    python -m pytest tests/unit/test_upload_run_now.py

Version: 0.5.0
"""

import threading
import time

import pytest

from tests.unit.test_capture_manifest_export import _as
from tests.unit.test_upload_wake import LONG, scheduler  # noqa: F401  (fixture)

ROUTE = "/system/offsite/upload-run"


def _until(cond, seconds=1.0):
    deadline = time.monotonic() + seconds
    while not cond() and time.monotonic() < deadline:
        time.sleep(0.01)
    return cond()


@pytest.fixture
def unit(monkeypatch, scheduler, tmp_path):
    """The route's view of the unit: the scheduler running, the mode on, no hold."""
    from app.core import config, unit_mode
    from app.core import image_upload_schedule, image_upload_status
    # The route reads the scheduler from image_upload_schedule, the unit's summary from image_upload_status.
    monkeypatch.setattr(image_upload_schedule, "image_upload_scheduler", scheduler)
    monkeypatch.setattr(image_upload_status, "image_upload_scheduler", scheduler)
    monkeypatch.setattr(unit_mode, "offsite_on", lambda db: True)
    monkeypatch.setattr(config.settings, "OFFSITE_HOLD_FILE", str(tmp_path / "offsite-hold"))
    assert scheduler.start()
    return scheduler


# ---------------------------------------------------------------------------
# The scheduler
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_run_now_starts_a_run_of_the_schedule(db_session, scheduler):
    assert scheduler.start()
    assert scheduler.run_now() == "started"
    assert scheduler.ran.wait(1.0)
    assert scheduler.calls == ["upload", "fisqua"]


@pytest.mark.unit
def test_run_now_during_a_run_starts_nothing_more(db_session, scheduler):
    release = threading.Event()
    scheduler.gate["block"] = release
    scheduler.start()
    assert scheduler.run_now() == "started"
    assert _until(lambda: scheduler.calls == ["upload"])
    assert scheduler.run_in_progress()
    assert scheduler.run_now() == "running"
    release.set()
    assert _until(lambda: not scheduler.run_in_progress())
    time.sleep(0.3)
    assert scheduler.calls == ["upload", "fisqua"]


@pytest.mark.unit
def test_run_now_with_no_schedule_starts_nothing(db_session, monkeypatch):
    from app.core import image_upload_schedule
    monkeypatch.setattr(image_upload_schedule, "is_enabled", lambda: False)
    monkeypatch.setattr(image_upload_schedule, "sweep_staging", lambda: None)
    s = image_upload_schedule.ImageUploadScheduler()
    assert s.start() is False
    assert s.run_now() == "not_scheduled"
    assert not s.run_in_progress()


# ---------------------------------------------------------------------------
# The route
# ---------------------------------------------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize("role", ["admin", "operator"])
def test_the_admin_and_the_operator_start_a_run(client, db_session, unit, role):
    resp = _as(client, role).post(ROUTE)
    assert resp.status_code == 202, resp.text
    assert resp.json() == {"status": "started"}
    assert unit.ran.wait(1.0)
    assert unit.calls == ["upload", "fisqua"]


@pytest.mark.unit
def test_starting_a_run_is_logged_with_who(client, db_session, unit):
    from app.models.system_log import SystemLog
    _as(client, "operator", "ana").post(ROUTE)
    [row] = db_session.query(SystemLog).filter(SystemLog.action == "offsite_upload_run_requested").all()
    assert row.actor == "ana"


@pytest.mark.unit
def test_the_reviewer_may_not(client, db_session, unit):
    assert _as(client, "reviewer").post(ROUTE).status_code == 403
    time.sleep(0.2)
    assert unit.calls == []


@pytest.mark.unit
def test_a_run_going_is_reported_and_none_is_added(client, db_session, unit):
    release = threading.Event()
    unit.gate["block"] = release
    api = _as(client, "operator")
    assert api.post(ROUTE).status_code == 202
    assert _until(lambda: unit.calls == ["upload"])
    resp = api.post(ROUTE)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "upload_running"
    assert _as(client, "reviewer").get("/system/catalogue-backup").json()["images"]["running"] is True
    release.set()
    assert _until(lambda: not unit.run_in_progress())
    time.sleep(0.3)
    assert unit.calls == ["upload", "fisqua"]
    assert _as(client, "reviewer").get("/system/catalogue-backup").json()["images"]["running"] is False


@pytest.mark.unit
def test_a_mode_with_the_offsite_copy_off_refuses(client, db_session, unit, monkeypatch):
    from app.core import unit_mode
    monkeypatch.setattr(unit_mode, "offsite_on", lambda db: False)
    resp = _as(client, "admin").post(ROUTE)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "off_in_this_mode"
    time.sleep(0.2)
    assert unit.calls == []


@pytest.mark.unit
def test_the_hold_refuses(client, db_session, unit, tmp_path):
    (tmp_path / "offsite-hold").touch()
    resp = _as(client, "admin").post(ROUTE)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "offsite_held"
    time.sleep(0.2)
    assert unit.calls == []


@pytest.mark.unit
def test_an_unconfigured_upload_refuses(client, db_session, unit, monkeypatch):
    from app.core import image_upload_keys
    monkeypatch.setattr(image_upload_keys, "is_enabled", lambda: False)
    resp = _as(client, "admin").post(ROUTE)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "offsite_not_configured"


@pytest.mark.unit
def test_a_configured_upload_with_no_schedule_refuses(client, db_session, monkeypatch, tmp_path):
    from app.core import config, unit_mode
    from app.core import image_upload_schedule
    from app.core import image_upload_keys
    monkeypatch.setattr(image_upload_keys, "is_enabled", lambda: True)
    monkeypatch.setattr(unit_mode, "offsite_on", lambda db: True)
    monkeypatch.setattr(config.settings, "OFFSITE_HOLD_FILE", str(tmp_path / "offsite-hold"))
    monkeypatch.setattr(image_upload_schedule, "image_upload_scheduler", image_upload_schedule.ImageUploadScheduler())
    resp = _as(client, "admin").post(ROUTE)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "upload_not_scheduled"
