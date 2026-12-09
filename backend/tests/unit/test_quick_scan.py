"""Quick scan, slice 1: an operator or administrator takes JPEG pictures and downloads them.

Quick scan writes no record, image, volume or manifest. Its pictures are
kept under `<projects root>/.captua-quick-scan/<session id>/` until the
person who took them downloads them and confirms, or removes them.

A. The switch: off by default, set by an administrator for an
   administrator or an operator only, logged, and never sent to Fisqua.
B. Who may use it: the flag is needed, a reviewer is refused, and another
   person's session answers 404.
C. Capture: JPEG files numbered in reading order, the even/verso page (the
   right camera's picture) before the odd/recto page (the left camera's); a repeated
   client_capture_id is answered from the stored pictures; a RAW product is
   refused and removed; the reserve refuses; a changed root refuses.
D. Nothing reaches the volume side: no record, image, volume or manifest;
   nothing in the upload, the freeable list or the activity totals; the
   integrity check skips the folder.
E. Download and removal: the ZIP renumbers densely; downloaded_at is set
   only once the stream is complete; collected is refused before a
   download; removal deletes only the named files.
F. The camera configuration: CHDK and picamera2 are asked for JPEG with no
   raw, and the stored format is not touched.

    python -m pytest tests/unit/test_quick_scan.py

Version: 0.5.0
"""

import io
import zipfile
from pathlib import Path

import pytest

import capture.project_manager as project_manager_module
import capture.service as capture_service

UUID_A = "11111111-1111-4111-8111-111111111111"
UUID_B = "22222222-2222-4222-8222-222222222222"


def _jpeg_bytes(colour=(200, 180, 160)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), colour).save(buf, format="JPEG")
    return buf.getvalue()


class _FakeBackend:
    """Two bodies: hw-a at index 0, hw-b at index 1. Writes a real JPEG, or a `.cr2` and its preview for RAW."""

    def __init__(self):
        self.raw = False
        self.configs = []
        self.fail = set()

    def list_devices(self):
        return [{"hardware_id": "hw-a", "index": 0, "usb_port": None},
                {"hardware_id": "hw-b", "index": 1, "usb_port": None}]

    def capture_image(self, output_path, camera_config, capture_output=False):
        out = Path(output_path)
        self.configs.append(camera_config)
        if camera_config.camera_index in self.fail:
            out.write_bytes(_jpeg_bytes())
            raise RuntimeError("the camera failed")
        if self.raw:
            out = out.with_suffix(".cr2")
            out.write_bytes(b"raw bytes")
            out.with_name(out.stem + "_preview.jpg").write_bytes(_jpeg_bytes())
            return out, None
        out.write_bytes(_jpeg_bytes((camera_config.camera_index * 100, 10, 10)))
        return out, None


class _FakeRegistry:
    """hw-b, at index 1, is the left camera (role "right": it photographs the odd/recto page); hw-a, at index 0,
    the right camera (role "left", the even/verso page). A role names the page, not the camera."""

    def get_role_records(self, ids):
        roles = {"hw-a": "left", "hw-b": "right"}
        return {i: {"role": roles.get(i), "role_confirmed_at": "2026-12-01T00:00:00",
                    "usb_port_at_confirmation": None} for i in ids}

    def get_confirmed_pair(self):
        return {"left": "hw-a", "right": "hw-b"}


@pytest.fixture
def cams(monkeypatch):
    import app.api.cameras_devices as cameras_devices
    b = _FakeBackend()
    monkeypatch.setattr(capture_service, "get_backend", lambda: b)
    monkeypatch.setattr(capture_service, "is_camera_connected", lambda idx: True)
    monkeypatch.setattr(cameras_devices, "_get_camera_registry", lambda: _FakeRegistry())
    monkeypatch.setattr(project_manager_module, "default_camera_config_from_registry",
                        lambda camera_index, resolution="high", registry=None: (
                            {"camera_index": camera_index, "rotate_deg": 0, "image_format": "RAW",
                             "raw": True}, "hw"))
    return b


def _user(db, name, role, quick_scan=False):
    from app.core.security import create_access_token
    from app.models.user import User
    u = User(username=name, hashed_password="x", role=role, is_active=True, quick_scan=quick_scan)
    db.add(u)
    db.commit()
    db.refresh(u)
    return u, {"Authorization": f"Bearer {create_access_token(str(u.id))}"}


@pytest.fixture
def people(client, db_session):
    out = {}
    out["admin"] = _user(db_session, "jefa", "admin", quick_scan=True)
    out["operator"] = _user(db_session, "ana", "operator", quick_scan=True)
    out["plain"] = _user(db_session, "beto", "operator")
    out["reviewer"] = _user(db_session, "rita", "reviewer")
    out["other"] = _user(db_session, "otto", "operator", quick_scan=True)
    return out


def _start(client, headers):
    resp = client.post("/quick-scan/session", headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _capture(client, headers, sid, cameras="both", client_capture_id=None):
    body = {"cameras": cameras}
    if client_capture_id:
        body["client_capture_id"] = client_capture_id
    return client.post(f"/quick-scan/sessions/{sid}/capture", headers=headers, json=body)


def _logs(db, action):
    from app.models.system_log import SystemLog
    db.expire_all()
    return [(r.actor, r.subject, r.detail) for r in db.query(SystemLog).filter(SystemLog.action == action).all()]


# ---------------------------------------------------------------------------
# A. The switch
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_quick_scan_is_off_by_default(client, db_session):
    u, h = _user(db_session, "nueva", "operator")
    assert u.quick_scan is False
    assert client.get("/users/me", headers=h).json()["quick_scan"] is False


@pytest.mark.unit
def test_an_administrator_switches_it_on_and_off_for_an_operator(client, db_session, people, monkeypatch):
    from app.api import auth
    sent = []
    monkeypatch.setattr(auth, "_operators_changed", lambda tasks: sent.append(1))
    plain, _ = people["plain"]
    h = people["admin"][1]
    resp = client.patch(f"/auth/users/{plain.id}/quick-scan", headers=h, json={"enabled": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["quick_scan"] is True
    assert client.patch(f"/auth/users/{plain.id}/quick-scan", headers=h, json={"enabled": True}).status_code == 200
    assert client.patch(f"/auth/users/{plain.id}/quick-scan", headers=h, json={"enabled": False}).json()[
        "quick_scan"] is False
    assert _logs(db_session, "user_quick_scan_changed") == [("jefa", "beto", "on"), ("jefa", "beto", "off")]
    # The flag is no field of Fisqua's operator list: nothing is sent.
    assert sent == []


@pytest.mark.unit
def test_the_switch_is_refused_for_a_reviewer_the_testing_account_and_a_non_administrator(
        client, db_session, people):
    h = people["admin"][1]
    rita, _ = people["reviewer"]
    resp = client.patch(f"/auth/users/{rita.id}/quick-scan", headers=h, json={"enabled": True})
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "quick_scan_not_for_role"
    tester, _ = _user(db_session, "pruebas", "testing")
    resp = client.patch(f"/auth/users/{tester.id}/quick-scan", headers=h, json={"enabled": True})
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "testing_account"
    plain, _ = people["plain"]
    resp = client.patch(f"/auth/users/{plain.id}/quick-scan", headers=people["operator"][1], json={"enabled": True})
    assert resp.status_code == 403
    assert client.patch("/auth/users/99999/quick-scan", headers=h, json={"enabled": True}).status_code == 404


@pytest.mark.unit
def test_a_role_change_to_reviewer_clears_the_flag(client, db_session, people):
    ana, _ = people["operator"]
    resp = client.patch(f"/auth/users/{ana.id}/role", headers=people["admin"][1], json={"role": "reviewer"})
    assert resp.status_code == 200
    assert resp.json()["quick_scan"] is False


@pytest.mark.unit
def test_operators_body_carries_no_flag(db_session, people):
    from app.core.fisqua_queue import operators_body
    body = operators_body(db_session, mode="offline")
    assert "quick_scan" not in repr(body)
    from app.core import fisqua_contract as fc
    assert sorted(o[fc.F_USERNAME] for o in body[fc.F_OPERATORS]) == ["ana", "beto", "jefa", "otto"]


# ---------------------------------------------------------------------------
# B. Who may use it
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_without_the_flag_no_session_is_started_and_a_reviewer_reaches_nothing(client, db_session, people, cams):
    h = people["plain"][1]
    assert client.get("/quick-scan/session", headers=h).json() == {"session": None}
    assert client.post("/quick-scan/session", headers=h).status_code == 403
    assert _capture(client, h, "a" * 32).status_code == 403
    h = people["reviewer"][1]
    assert client.get("/quick-scan/session", headers=h).status_code == 403
    assert client.post("/quick-scan/session", headers=h).status_code == 403
    assert _capture(client, h, "a" * 32).status_code == 403
    assert client.get(f"/quick-scan/sessions/{'a' * 32}/download", headers=h).status_code == 403


@pytest.mark.unit
def test_the_session_is_null_until_one_is_started_and_only_one_is_open(client, db_session, people, cams):
    h = people["operator"][1]
    assert client.get("/quick-scan/session", headers=h).json() == {"session": None}
    session = _start(client, h)
    assert len(session["id"]) == 32 and session["count"] == 0 and session["downloaded_at"] is None
    assert client.get("/quick-scan/session", headers=h).json()["session"]["id"] == session["id"]
    resp = client.post("/quick-scan/session", headers=h)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "quick_scan_session_open"


@pytest.mark.unit
def test_another_persons_session_is_not_found_on_every_route(client, db_session, people, cams):
    sid = _start(client, people["operator"][1])["id"]
    assert _capture(client, people["operator"][1], sid).status_code == 200
    h = people["other"][1]
    for method, path in (("POST", f"/quick-scan/sessions/{sid}/capture"),
                         ("GET", f"/quick-scan/sessions/{sid}/images/1/thumbnail"),
                         ("GET", f"/quick-scan/sessions/{sid}/images/1/file"),
                         ("DELETE", f"/quick-scan/sessions/{sid}/images/1"),
                         ("GET", f"/quick-scan/sessions/{sid}/download"),
                         ("POST", f"/quick-scan/sessions/{sid}/collected"),
                         ("POST", f"/quick-scan/sessions/{sid}/discard")):
        kwargs = {"json": {"cameras": "both"}} if path.endswith("capture") else {}
        resp = client.request(method, path, headers=h, **kwargs)
        assert resp.status_code == 404, (method, path, resp.text)
    # The administrator too: in this slice no route opens another person's pictures.
    resp = client.get(f"/quick-scan/sessions/{sid}/images/1/file", headers=people["admin"][1])
    assert resp.status_code == 404
    assert client.get("/quick-scan/session", headers=people["operator"][1]).json()["session"]["count"] == 2


# ---------------------------------------------------------------------------
# C. Capture
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_dual_capture_numbers_in_reading_order_and_writes_jpeg(client, db_session, people, cams,
                                                                 override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    resp = _capture(client, h, sid)
    assert resp.status_code == 200, resp.text
    images = resp.json()["images"]
    assert [(i["seq"], i["side"], i["capture_no"]) for i in images] == [(1, "right", 1), (2, "left", 1)]
    folder = override_projects_root / ".captua-quick-scan" / sid
    assert sorted(p.name for p in folder.iterdir() if p.is_file()) == ["0001.jpg", "0002.jpg"]
    # Reading order: 0001 is the even/verso page, the right camera's, index 0 on this unit;
    # 0002 the odd/recto page, the left camera's, index 1.
    assert (folder / "0001.jpg").read_bytes() == _jpeg_bytes((0, 10, 10))
    assert (folder / "0002.jpg").read_bytes() == _jpeg_bytes((100, 10, 10))
    assert sorted(p.name for p in (folder / "thumbnails").iterdir()) == ["0001.jpg", "0002.jpg"]
    resp = _capture(client, h, sid, cameras="right")
    assert [(i["seq"], i["side"], i["capture_no"]) for i in resp.json()["images"]] == [(3, "right", 2)]
    assert cams.configs[-1].camera_index == 0
    session = client.get("/quick-scan/session", headers=h).json()["session"]
    assert session["count"] == 3 and session["bytes"] > 0
    assert client.get(f"/quick-scan/sessions/{sid}/images/3/file", headers=h).content == _jpeg_bytes((0, 10, 10))
    assert client.get(f"/quick-scan/sessions/{sid}/images/3/thumbnail", headers=h).status_code == 200


@pytest.mark.unit
def test_a_repeated_client_capture_id_is_answered_from_the_stored_pictures(client, db_session, people, cams):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    first = _capture(client, h, sid, client_capture_id=UUID_A).json()
    shots = len(cams.configs)
    again = _capture(client, h, sid, client_capture_id=UUID_A)
    assert again.status_code == 200
    assert [i["seq"] for i in again.json()["images"]] == [i["seq"] for i in first["images"]]
    assert len(cams.configs) == shots
    assert [i["seq"] for i in _capture(client, h, sid, client_capture_id=UUID_B).json()["images"]] == [3, 4]


@pytest.mark.unit
def test_a_raw_product_is_refused_and_removed(client, db_session, people, cams, override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    cams.raw = True
    resp = _capture(client, h, sid)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "quick_scan_not_jpeg"
    folder = override_projects_root / ".captua-quick-scan" / sid
    assert [p for p in folder.rglob("*") if p.is_file()] == []
    assert client.get("/quick-scan/session", headers=h).json()["session"]["count"] == 0


@pytest.mark.unit
def test_a_failed_camera_leaves_no_file_and_no_row(client, db_session, people, cams, override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    cams.fail = {0}
    resp = _capture(client, h, sid)
    assert resp.status_code == 500
    assert resp.json()["detail"]["code"] == "quick_scan_capture_failed"
    folder = override_projects_root / ".captua-quick-scan" / sid
    assert [p for p in folder.rglob("*") if p.is_file()] == []
    cams.fail = set()
    # The refused capture reserved 1 and 2 before the shutter; numbers are never given twice.
    assert [i["seq"] for i in _capture(client, h, sid).json()["images"]] == [3, 4]


@pytest.mark.unit
@pytest.mark.parametrize("failing,named", [
    ({0}, ["right"]),
    ({1}, ["left"]),
    ({0, 1}, ["right", "left"]),
], ids=["right_camera", "left_camera", "both"])
def test_a_failed_capture_names_the_cameras_that_failed(client, db_session, people, cams, failing, named):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    cams.fail = failing
    resp = _capture(client, h, sid)
    assert resp.status_code == 500
    detail = resp.json()["detail"]
    assert detail["code"] == "quick_scan_capture_failed"
    assert detail["cameras"] == named


@pytest.mark.unit
def test_a_failed_one_camera_capture_names_that_camera(client, db_session, people, cams):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    cams.fail = {1}
    resp = _capture(client, h, sid, cameras="left")
    assert resp.status_code == 500
    assert resp.json()["detail"]["cameras"] == ["left"]


@pytest.mark.unit
def test_the_storage_reserve_refuses_before_the_shutter(client, db_session, people, cams, monkeypatch):
    import shutil
    from app.core.config import settings
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    monkeypatch.setattr(settings, "STORAGE_RESERVE_GB", 5)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(100, 99, 10 ** 9))
    resp = _capture(client, h, sid)
    assert resp.status_code == 507
    assert resp.json()["detail"]["code"] == "storage_reserve"
    assert cams.configs == []
    monkeypatch.setattr(settings, "STORAGE_RESERVE_GB", 0)
    # The refused capture reserved 1 and 2 before the shutter; numbers are never given twice.
    assert [i["seq"] for i in _capture(client, h, sid).json()["images"]] == [3, 4]


@pytest.mark.unit
def test_a_capture_after_the_projects_root_changed_is_refused(client, db_session, people, cams, monkeypatch,
                                                               tmp_path):
    from app.models.quick_scan import QuickScanSession
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    db_session.get(QuickScanSession, sid).root = str(tmp_path / "elsewhere")
    db_session.commit()
    resp = _capture(client, h, sid)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "quick_scan_root_changed"
    assert cams.configs == []


@pytest.mark.unit
def test_a_capture_is_refused_while_the_cameras_need_set_up(client, db_session, people, cams, monkeypatch):
    import app.api.cameras_devices as cameras_devices

    class _NoRoles(_FakeRegistry):
        def get_role_records(self, ids):
            return {i: {} for i in ids}

    monkeypatch.setattr(cameras_devices, "_get_camera_registry", lambda: _NoRoles())
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    resp = _capture(client, h, sid)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "camera_setup_needed"


@pytest.mark.unit
def test_a_session_is_limited_to_9999_pictures(client, db_session, people, cams):
    from app.models.quick_scan import QuickScanSession
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    db_session.get(QuickScanSession, sid).next_seq = 9999
    db_session.commit()
    resp = _capture(client, h, sid)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "quick_scan_full"
    assert [i["seq"] for i in _capture(client, h, sid, cameras="left").json()["images"]] == [9999]


# ---------------------------------------------------------------------------
# D. Nothing reaches the volume side
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_nothing_is_written_to_the_volume_tables_or_any_manifest(client, db_session, people, cams,
                                                                 override_projects_root):
    from app.models.volume import Volume
    from app.models.record import Record, RecordImage
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    for model in (Record, RecordImage, Volume):
        assert db_session.query(model).count() == 0, model
    assert list(override_projects_root.rglob("*.jsonl")) == []


@pytest.mark.unit
def test_nothing_is_offered_for_upload_or_freeing_or_counted_in_activity(client, db_session, people, cams):
    from app.core import offsite_freeable
    from app.core import image_upload_keys
    from app.core import image_upload_cards
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    assert image_upload_keys.pending_work(db_session) == []
    assert image_upload_cards.colour_card_work(db_session) == []
    assert offsite_freeable.freeable_volumes(db_session)["volumes"] == []
    admin_h = people["admin"][1]
    assert all(day.get("captured", 0) == 0 for day in client.get("/activity/daily", headers=admin_h).json())
    assert client.get("/activity/volumes", headers=admin_h).json() == []


@pytest.mark.unit
def test_the_integrity_check_skips_the_quick_scan_folder(client, db_session, people, cams, override_projects_root):
    from app.core import integrity
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    found = list(integrity._iter_image_files(override_projects_root.resolve()))
    assert found == []


# ---------------------------------------------------------------------------
# E. Download and removal
# ---------------------------------------------------------------------------

def _zip_names(content):
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        return [(i.filename, i.compress_type) for i in zf.infolist()], {i.filename: zf.read(i) for i in zf.infolist()}


@pytest.mark.unit
def test_the_zip_renumbers_densely_and_sets_downloaded_at_when_complete(client, db_session, people, cams,
                                                                         monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.core import quick_scan
    from app.models.quick_scan import QuickScanSession
    monkeypatch.setattr(quick_scan, "unit_zone", lambda: ZoneInfo("America/Bogota"))
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    db_session.get(QuickScanSession, sid).started_at = datetime(2026, 12, 4, 15, 30, 5)
    db_session.commit()
    for _ in range(2):
        assert _capture(client, h, sid).status_code == 200
    assert client.delete(f"/quick-scan/sessions/{sid}/images/2", headers=h).status_code == 200
    assert client.get("/quick-scan/session", headers=h).json()["session"]["downloaded_at"] is None
    resp = client.get(f"/quick-scan/sessions/{sid}/download", headers=h)
    assert resp.status_code == 200
    assert "quick-scan_20261204-103005.zip" in resp.headers["content-disposition"]
    names, data = _zip_names(resp.content)
    folder = "quick-scan_20261204-103005"
    assert [n for n, _ in names] == [f"{folder}/{folder}_000{i}.jpg" for i in (1, 2, 3)]
    assert {c for _, c in names} == {zipfile.ZIP_STORED}
    assert data[f"{folder}/{folder}_0002.jpg"] == client.get(
        f"/quick-scan/sessions/{sid}/images/3/file", headers=h).content
    assert client.get("/quick-scan/session", headers=h).json()["session"]["downloaded_at"] is not None


@pytest.mark.unit
def test_an_interrupted_stream_leaves_downloaded_at_unset(client, db_session, people, cams):
    from app.core import quick_scan_download
    from app.models.quick_scan import QuickScanSession
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    session = db_session.get(QuickScanSession, sid)
    stream = quick_scan_download.zip_stream(session, chunk_size=16)
    next(stream)
    stream.close()
    db_session.expire_all()
    assert db_session.get(QuickScanSession, sid).downloaded_at is None


@pytest.mark.unit
def test_collected_is_refused_before_a_download_and_removes_the_files_after(
        client, db_session, people, cams, override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    resp = client.post(f"/quick-scan/sessions/{sid}/collected", headers=h)
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "quick_scan_not_downloaded"
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    resp = client.post(f"/quick-scan/sessions/{sid}/collected", headers=h)
    assert resp.status_code == 200, resp.text
    assert resp.json()["removed"] == 2
    assert not (override_projects_root / ".captua-quick-scan" / sid).exists()
    assert client.get("/quick-scan/session", headers=h).json() == {"session": None}
    [(actor, subject, detail)] = _logs(db_session, "quick_scan_collected")
    assert (actor, subject) == ("ana", "ana") and "2 pictures" in detail and "download" in detail
    # A new session can be started.
    _start(client, h)


@pytest.mark.unit
def test_discard_removes_only_the_named_files(client, db_session, people, cams, override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    # One quick scan holds the cameras at a time (app.core.camera_hold): the first person finishes.
    assert client.post("/quick-scan/session/finish", headers=h).status_code == 200
    other = _start(client, people["other"][1])["id"]
    assert _capture(client, people["other"][1], other).status_code == 200
    folder = override_projects_root / ".captua-quick-scan" / sid
    (folder / "notes.txt").write_text("not a picture of this session")
    resp = client.post(f"/quick-scan/sessions/{sid}/discard", headers=h)
    assert resp.status_code == 200
    assert sorted(p.name for p in folder.rglob("*")) == ["notes.txt"]
    assert sorted(p.name for p in (override_projects_root / ".captua-quick-scan" / other).iterdir()
                  if p.is_file()) == ["0001.jpg", "0002.jpg"]
    assert len(_logs(db_session, "quick_scan_discarded")) == 1


@pytest.mark.unit
def test_removal_does_not_follow_a_symlinked_file(client, db_session, people, cams, override_projects_root,
                                                  tmp_path):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(b"keep me")
    master = override_projects_root / ".captua-quick-scan" / sid / "0001.jpg"
    master.unlink()
    master.symlink_to(outside)
    client.post(f"/quick-scan/sessions/{sid}/discard", headers=h)
    assert outside.read_bytes() == b"keep me"


@pytest.mark.unit
def test_deleting_one_picture_removes_its_files_and_leaves_a_gap(client, db_session, people, cams,
                                                                 override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    resp = client.delete(f"/quick-scan/sessions/{sid}/images/1", headers=h)
    assert resp.status_code == 200
    assert [i["seq"] for i in resp.json()["images"]] == [2]
    folder = override_projects_root / ".captua-quick-scan" / sid
    assert sorted(p.name for p in folder.rglob("*.jpg")) == ["0002.jpg", "0002.jpg"]
    assert client.delete(f"/quick-scan/sessions/{sid}/images/1", headers=h).status_code == 404
    assert [i["seq"] for i in _capture(client, h, sid, cameras="left").json()["images"]] == [3]


# ---------------------------------------------------------------------------
# F. The camera configuration
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_every_camera_is_asked_for_jpeg_with_no_raw_and_the_format_is_required(client, db_session, people, cams):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    assert len(cams.configs) == 2
    for config in cams.configs:
        # CHDK reads image_format; picamera2 reads raw and encoding.
        assert (config.image_format, config.raw, config.encoding) == ("JPEG", False, "jpg")
        assert config.image_format_required is True
        assert "image_format_required" not in config.to_dict()


@pytest.mark.unit
def test_a_volume_config_does_not_require_its_format():
    from capture.camera import CameraConfig
    assert CameraConfig(camera_index=0).image_format_required is False


@pytest.mark.unit
def test_quick_scan_capture_writes_no_manifest_and_unlinks_a_failed_members_files(tmp_path, cams):
    from capture.camera import CameraConfig
    from capture.service import quick_scan_capture
    a, b = CameraConfig(camera_index=0), CameraConfig(camera_index=1)
    paths = quick_scan_capture([a, b], [tmp_path / "0001.jpg", tmp_path / "0002.jpg"])
    assert [p.name for p in paths] == ["0001.jpg", "0002.jpg"]
    cams.fail = {1}
    with pytest.raises(RuntimeError):
        quick_scan_capture([a, b], [tmp_path / "0003.jpg", tmp_path / "0004.jpg"])
    assert sorted(p.name for p in tmp_path.iterdir()) == ["0001.jpg", "0002.jpg"]


# ---------------------------------------------------------------------------
# G. The independent verification of slice 1 (round 1)
# ---------------------------------------------------------------------------

def _folder(root, sid):
    return root / ".captua-quick-scan" / sid


def _decoys(where: Path):
    (where / "thumbnails").mkdir(parents=True, exist_ok=True)
    for p in (where / "0001.jpg", where / "0002.jpg", where / "thumbnails" / "0001.jpg",
              where / "thumbnails" / "0002.jpg"):
        p.write_bytes(b"ARCHIVAL")


def _intact(where: Path):
    return all((where / n).read_bytes() == b"ARCHIVAL"
               for n in ("0001.jpg", "0002.jpg", "thumbnails/0001.jpg", "thumbnails/0002.jpg"))


def _session_row(db, sid):
    from app.models.quick_scan import QuickScanSession
    db.expire_all()
    return db.get(QuickScanSession, sid)


# Item 1: the collected guard rests on the UPDATEs, not on the row lock.

@pytest.mark.unit
def test_a_capture_after_a_download_needs_another_download(client, db_session, people, cams):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    assert _capture(client, h, sid).status_code == 200
    resp = client.post(f"/quick-scan/sessions/{sid}/collected", headers=h)
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "quick_scan_not_downloaded"


@pytest.mark.unit
def test_a_deletion_after_a_download_needs_another_download(client, db_session, people, cams):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    assert client.delete(f"/quick-scan/sessions/{sid}/images/1", headers=h).status_code == 200
    assert client.post(f"/quick-scan/sessions/{sid}/collected", headers=h).status_code == 409


@pytest.mark.unit
def test_a_capture_while_a_stream_is_open_leaves_the_download_unrecorded(client, db_session, people, cams):
    from app.core import quick_scan_download
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    stream = quick_scan_download.zip_stream(_session_row(db_session, sid), chunk_size=16)
    next(stream)
    assert _capture(client, h, sid).status_code == 200
    for _ in stream:
        pass
    assert _session_row(db_session, sid).downloaded_at is None
    assert client.post(f"/quick-scan/sessions/{sid}/collected", headers=h).status_code == 409


@pytest.mark.unit
def test_a_capture_that_began_before_a_download_and_commits_after_it_clears_it(
        client, db_session, people, cams, override_projects_root):
    """The verifier's interleaving on SQLite: the capture loads the row, a whole download completes, the capture
    commits. The capture's UPDATE clears downloaded_at, so collected answers 409 and removes nothing."""
    from app.core import quick_scan as qs
    from app.core.db import SessionLocal
    from app.models.user import User
    h = people["operator"][1]
    ana = people["operator"][0]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    x = SessionLocal()
    sess = qs.owned_session(x, x.get(User, ana.id), sid)
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    assert _session_row(db_session, sid).downloaded_at is not None
    seqs, capture_no = qs.reserve_numbers(x, sess, 1)
    out = qs.session_dir(sess) / qs.picture_name(seqs[0])
    out.write_bytes(_jpeg_bytes())
    qs.store_picture(x, sess, seqs[0], capture_no, "left", out, None)
    qs.touch(x, sess)
    x.commit()
    x.close()
    assert _session_row(db_session, sid).downloaded_at is None
    assert client.post(f"/quick-scan/sessions/{sid}/collected", headers=h).status_code == 409
    assert sorted(p.name for p in _folder(override_projects_root, sid).glob("*.jpg")) == [
        "0001.jpg", "0002.jpg", "0003.jpg"]


# Item 2: an orphan file never blocks a session.

@pytest.mark.unit
def test_a_crash_after_the_shutter_leaves_the_number_used_and_the_next_capture_goes_on(
        client, db_session, people, cams, override_projects_root, monkeypatch):
    from fastapi.testclient import TestClient
    from app.core import quick_scan as qs
    from app.main import app
    h = people["operator"][1]
    sid = _start(client, h)["id"]

    def crash(*args, **kwargs):
        raise RuntimeError("the process stopped here")

    with monkeypatch.context() as m:
        m.setattr(qs, "store_picture", crash)
        resp = TestClient(app, raise_server_exceptions=False).post(
            f"/quick-scan/sessions/{sid}/capture", headers=h, json={"cameras": "left"})
        assert resp.status_code == 500
    # The tests share one database session; a crashed process keeps nothing it had not committed.
    db_session.rollback()
    folder = _folder(override_projects_root, sid)
    assert (folder / "0001.jpg").is_file()
    resp = _capture(client, h, sid, cameras="left")
    assert resp.status_code == 200, resp.text
    assert [i["seq"] for i in resp.json()["images"]] == [2]


@pytest.mark.unit
def test_removal_also_takes_orphans_matching_the_names_and_keeps_anything_else(
        client, db_session, people, cams, override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    folder = _folder(override_projects_root, sid)
    (folder / "0007.jpg").write_bytes(b"orphan")
    (folder / "thumbnails" / "0007.jpg").write_bytes(b"orphan thumbnail")
    (folder / "0008.cr2").write_bytes(b"not a name of the session's")
    resp = client.post(f"/quick-scan/sessions/{sid}/discard", headers=h)
    assert resp.status_code == 200 and resp.json()["removed"] == 2
    assert sorted(p.name for p in folder.rglob("*") if p.is_file()) == ["0008.cr2"]
    [(_, _, detail)] = _logs(db_session, "quick_scan_discarded")
    assert "2 pictures" in detail and "2 orphan file(s)" in detail and "1 file(s) left" in detail


@pytest.mark.unit
def test_the_removal_log_detail_lists_each_count_in_order(client, db_session, people, cams,
                                                          override_projects_root):
    import re
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    folder = _folder(override_projects_root, sid)
    (folder / "0001.jpg").unlink()
    (folder / "0007.jpg").write_bytes(b"orphan")
    (folder / "0008.cr2").write_bytes(b"not a name of the session's")
    resp = client.post(f"/quick-scan/sessions/{sid}/discard", headers=h)
    assert resp.status_code == 200 and resp.json()["removed"] == 1
    [(_, _, detail)] = _logs(db_session, "quick_scan_discarded")
    assert re.fullmatch(r"1 pictures, \d+ bytes, discard; 1 missing; 1 orphan file\(s\) removed; "
                        r"1 file\(s\) left on the unit", detail), detail


@pytest.mark.unit
def test_the_removal_log_detail_of_a_clean_removal_is_counts_bytes_and_how(client, db_session, people, cams):
    import re
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    resp = client.post(f"/quick-scan/sessions/{sid}/discard", headers=h)
    assert resp.status_code == 200 and resp.json()["removed"] == 2
    [(_, _, detail)] = _logs(db_session, "quick_scan_discarded")
    assert re.fullmatch(r"2 pictures, [1-9]\d* bytes, discard", detail), detail


# Item 3: removal refuses a root the unit does not know; a missing file is reported as missing.

@pytest.mark.unit
def test_removal_refuses_a_session_whose_root_is_not_a_configured_root(
        client, db_session, people, cams, tmp_path):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    other_root = tmp_path / "not-a-configured-root"
    _decoys(other_root / ".captua-quick-scan" / sid)
    row = _session_row(db_session, sid)
    row.root = str(other_root)
    db_session.commit()
    resp = client.post(f"/quick-scan/sessions/{sid}/discard", headers=h)
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "quick_scan_root_unknown"
    assert _intact(other_root / ".captua-quick-scan" / sid)
    assert _session_row(db_session, sid).state == "open"
    assert len(_logs(db_session, "quick_scan_remove_refused")) == 1


@pytest.mark.unit
def test_a_missing_file_is_reported_as_missing_not_as_removed(client, db_session, people, cams,
                                                             override_projects_root):
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    (_folder(override_projects_root, sid) / "0001.jpg").unlink()
    resp = client.post(f"/quick-scan/sessions/{sid}/discard", headers=h)
    assert resp.status_code == 200 and resp.json()["removed"] == 1
    [(_, _, detail)] = _logs(db_session, "quick_scan_discarded")
    assert "1 pictures" in detail and "1 missing" in detail


# Item 4: no check-then-use on paths.

@pytest.mark.unit
@pytest.mark.parametrize("swapped", ["session", "thumbnails", "quick_scan_dir"])
def test_a_folder_replaced_by_a_symlink_is_never_followed(client, db_session, people, cams,
                                                          override_projects_root, tmp_path, swapped):
    import shutil
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    folder = _folder(override_projects_root, sid)
    outside = tmp_path / "archive"
    if swapped == "session":
        shutil.rmtree(folder)
        _decoys(outside / "vol1")
        folder.symlink_to(outside / "vol1", target_is_directory=True)
        decoys = outside / "vol1"
    elif swapped == "thumbnails":
        shutil.rmtree(folder / "thumbnails")
        _decoys(outside / "thumbs")
        (folder / "thumbnails").symlink_to(outside / "thumbs" / "thumbnails", target_is_directory=True)
        decoys = outside / "thumbs"
    else:
        qs_dir = override_projects_root / ".captua-quick-scan"
        shutil.rmtree(qs_dir)
        _decoys(outside / sid)
        qs_dir.symlink_to(outside, target_is_directory=True)
        decoys = outside / sid
    assert client.get(f"/quick-scan/sessions/{sid}/images/1/file", headers=h).status_code == 404
    assert client.get(f"/quick-scan/sessions/{sid}/images/1/thumbnail", headers=h).status_code == 404
    resp = client.post(f"/quick-scan/sessions/{sid}/discard", headers=h)
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "quick_scan_folder_refused"
    assert _intact(decoys)
    assert _session_row(db_session, sid).state == "open"


@pytest.mark.unit
def test_a_picture_replaced_by_a_symlink_is_neither_served_nor_zipped(client, db_session, people, cams,
                                                                     override_projects_root, tmp_path):
    from app.core import quick_scan as qs, quick_scan_download
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(b"NOT A QUICK SCAN PICTURE")
    master = _folder(override_projects_root, sid) / "0001.jpg"
    master.unlink()
    master.symlink_to(outside)
    assert client.get(f"/quick-scan/sessions/{sid}/images/1/file", headers=h).status_code == 404
    resp = client.get(f"/quick-scan/sessions/{sid}/download", headers=h)
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "quick_scan_picture_unreadable"
    assert b"NOT A QUICK SCAN PICTURE" not in resp.content
    with pytest.raises(qs.QuickScanRefused):
        quick_scan_download.zip_stream(_session_row(db_session, sid))
    assert _session_row(db_session, sid).downloaded_at is None


# Item 5: the layout scan does not read the quick scan folder as a project.

@pytest.mark.unit
def test_the_layout_scan_skips_the_quick_scan_folder(client, db_session, people, cams, override_projects_root):
    from app.core.volume_layout_plan import _unreferenced_in_volume_dirs
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    assert _unreferenced_in_volume_dirs(db_session, override_projects_root, {}, set()) == []


# Item 6: a removal a crash interrupted is open again at start.

@pytest.mark.unit
def test_a_session_left_removing_is_open_again_at_start(client, db_session, people, cams):
    import inspect
    import app.main as main
    from app.core import quick_scan_removal
    h = people["operator"][1]
    sid = _start(client, h)["id"]
    row = _session_row(db_session, sid)
    row.state = "removing"
    db_session.commit()
    assert client.get("/quick-scan/session", headers=h).json() == {"session": None}
    assert quick_scan_removal.reopen_interrupted_removals(db_session) == 1
    assert client.get("/quick-scan/session", headers=h).json()["session"]["id"] == sid
    assert "reopen_interrupted_removals" in inspect.getsource(main.lifespan)


# Item 7: the owner keeps reaching their pictures with the switch off.

@pytest.mark.unit
def test_with_the_switch_off_the_owner_still_collects_but_takes_no_picture(client, db_session, people, cams):
    h = people["operator"][1]
    ana = people["operator"][0]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    resp = client.patch(f"/auth/users/{ana.id}/quick-scan", headers=people["admin"][1], json={"enabled": False})
    assert resp.status_code == 200
    assert client.get("/quick-scan/session", headers=h).json()["session"]["id"] == sid
    assert client.get(f"/quick-scan/sessions/{sid}/images/1/file", headers=h).status_code == 200
    assert client.get(f"/quick-scan/sessions/{sid}/images/1/thumbnail", headers=h).status_code == 200
    assert _capture(client, h, sid).status_code == 403
    assert client.post("/quick-scan/session", headers=h).status_code == 403
    assert client.delete(f"/quick-scan/sessions/{sid}/images/2", headers=h).status_code == 200
    assert client.get(f"/quick-scan/sessions/{sid}/download", headers=h).status_code == 200
    assert client.post(f"/quick-scan/sessions/{sid}/collected", headers=h).status_code == 200
    sid = _start(client, people["other"][1])["id"]
    assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=h).status_code == 404


@pytest.mark.unit
def test_with_the_switch_off_the_owner_discards_their_pictures_and_finishes(client, db_session, people, cams):
    """NEH-491: the screen of a person whose switch is off offers Remove without collecting."""
    h = people["operator"][1]
    ana = people["operator"][0]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    resp = client.patch(f"/auth/users/{ana.id}/quick-scan", headers=people["admin"][1], json={"enabled": False})
    assert resp.status_code == 200
    assert client.post("/quick-scan/session/finish", headers=h).status_code == 200
    assert client.post(f"/quick-scan/sessions/{sid}/discard", headers=h).json() == {"removed": 2}
    assert client.get("/quick-scan/session", headers=h).json() == {"session": None}


@pytest.mark.unit
def test_two_captures_reserved_at_the_same_moment_get_different_capture_numbers(client, db_session, people, cams):
    """Each reservation takes its capture number with its picture numbers, under the row lock, and commits it."""
    from app.core import quick_scan as qs
    from app.core.db import SessionLocal
    from app.models.user import User
    h = people["operator"][1]
    ana = people["operator"][0]
    sid = _start(client, h)["id"]
    x, y = SessionLocal(), SessionLocal()
    try:
        first = qs.reserve_numbers(x, qs.owned_session(x, x.get(User, ana.id), sid), 2)
        second = qs.reserve_numbers(y, qs.owned_session(y, y.get(User, ana.id), sid), 2)
    finally:
        x.close()
        y.close()
    assert first == ([1, 2], 1)
    assert second == ([3, 4], 2)
    assert [i["capture_no"] for i in _capture(client, h, sid).json()["images"]] == [3, 3]
