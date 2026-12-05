"""Quick scan, slice 6: the administrator's view of everyone's uncollected pictures.

A. The list: every session on the unit, with its owner's username, its
   pictures' number and size, its state and the date its pictures are
   removed, with the totals; no picture is named. An administrator only:
   an operator, a reviewer and a quick-scan-only account are refused, and
   an operator still sees nothing of other people's sessions on their own
   routes.
B. Opening a session's pictures: the administrator reads the session, its
   thumbnails and its pictures through the same readers as the owner, and
   each opening of a session is written once to the system log, with who
   opened whose; the thumbnails and pictures read after it add no line.
C. Deleting: through remove_session under the row lock, refused while a
   capture is in flight, logged with who deleted whose.
D. A person who cannot reach their pictures: deleted (the session keeps the
   username and is listed), turned reviewer, or deactivated.

    python -m pytest tests/unit/test_quick_scan_admin.py

Version: 0.5.0
"""

import pytest

from tests.unit.test_quick_scan import (  # noqa: F401  (fixtures)
    _capture, _logs, _start, _user, cams, people,
)


def _row(db, sid):
    from app.models.quick_scan import QuickScanSession
    db.expire_all()
    return db.get(QuickScanSession, sid)


def _two_sessions(client, people):
    ana_h = people["operator"][1]
    ana_sid = _start(client, ana_h)["id"]
    assert _capture(client, ana_h, ana_sid).status_code == 200
    # Ana gives the cameras up, so Otto can take his pictures (app.core.camera_hold).
    assert client.post("/quick-scan/session/finish", headers=ana_h).status_code == 200
    otto_h = people["other"][1]
    otto_sid = _start(client, otto_h)["id"]
    assert _capture(client, otto_h, otto_sid, cameras="left").status_code == 200
    return ana_sid, otto_sid


# ---------------------------------------------------------------------------
# A. The list
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_an_administrator_lists_every_session_with_its_figures_and_date(client, db_session, people, cams):
    ana_sid, otto_sid = _two_sessions(client, people)
    resp = client.get("/quick-scan/sessions", headers=people["admin"][1])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    rows = {r["id"]: r for r in body["sessions"]}
    assert set(rows) == {ana_sid, otto_sid}
    assert rows[ana_sid]["owner_username"] == "ana" and rows[ana_sid]["count"] == 2
    assert rows[otto_sid]["owner_username"] == "otto" and rows[otto_sid]["count"] == 1
    assert rows[ana_sid]["owner_id"] == people["operator"][0].id
    assert rows[ana_sid]["state"] == "open" and rows[ana_sid]["expires_after"] == "capture"
    assert rows[ana_sid]["expires_at"] and body["time_zone"]
    assert body["count"] == 3 and body["bytes"] == sum(r["bytes"] for r in rows.values()) > 0
    assert "images" not in rows[ana_sid]


@pytest.mark.unit
@pytest.mark.parametrize("who", ["operator", "reviewer", "plain"])
def test_only_an_administrator_reaches_the_admin_routes(client, db_session, people, cams, who):
    ana_sid, otto_sid = _two_sessions(client, people)
    h = people[who][1]
    assert client.get("/quick-scan/sessions", headers=h).status_code == 403
    for path in (f"/quick-scan/sessions/{otto_sid}/admin", f"/quick-scan/sessions/{otto_sid}/admin/images/1/file",
                 f"/quick-scan/sessions/{otto_sid}/admin/images/1/thumbnail"):
        assert client.get(path, headers=h).status_code == 403, path
    assert client.delete(f"/quick-scan/sessions/{otto_sid}/admin", headers=h).status_code == 403
    assert _row(db_session, otto_sid) is not None


@pytest.mark.unit
def test_a_quick_scan_only_account_reaches_none_of_them(client, db_session, people, cams):
    ana_sid, otto_sid = _two_sessions(client, people)
    _, h = _user(db_session, "vera", "quick_scan")
    assert client.get("/quick-scan/sessions", headers=h).status_code == 403
    assert client.get(f"/quick-scan/sessions/{otto_sid}/admin", headers=h).status_code == 403
    assert client.delete(f"/quick-scan/sessions/{otto_sid}/admin", headers=h).status_code == 403


@pytest.mark.unit
def test_an_operator_still_sees_nothing_of_another_persons_session(client, db_session, people, cams):
    ana_sid, otto_sid = _two_sessions(client, people)
    h = people["operator"][1]
    assert client.get("/quick-scan/session", headers=h).json()["session"]["id"] == ana_sid
    assert client.get(f"/quick-scan/sessions/{otto_sid}/images/1/file", headers=h).status_code == 404


# ---------------------------------------------------------------------------
# B. Opening a session's pictures
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_opening_a_session_is_logged_once_and_its_pictures_are_read(client, db_session, people, cams):
    ana_sid, otto_sid = _two_sessions(client, people)
    h = people["admin"][1]
    resp = client.get(f"/quick-scan/sessions/{ana_sid}/admin", headers=h)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["owner_username"] == "ana" and [i["seq"] for i in body["images"]] == [1, 2]
    for seq in (1, 2):
        thumb = client.get(f"/quick-scan/sessions/{ana_sid}/admin/images/{seq}/thumbnail", headers=h)
        assert thumb.status_code == 200 and thumb.content[:2] == b"\xff\xd8"
        picture = client.get(f"/quick-scan/sessions/{ana_sid}/admin/images/{seq}/file", headers=h)
        assert picture.status_code == 200 and picture.content[:2] == b"\xff\xd8"
    assert _logs(db_session, "quick_scan_opened_by_admin") == [("jefa", "ana", "2 pictures")]
    assert client.get(f"/quick-scan/sessions/{ana_sid}/admin/images/9/file", headers=h).status_code == 404
    assert client.get(f"/quick-scan/sessions/{'f' * 32}/admin", headers=h).status_code == 404
    # Opening it is reading it: nothing changes for its owner.
    assert _row(db_session, ana_sid).downloaded_at is None


@pytest.mark.unit
def test_a_picture_replaced_by_a_symlink_is_not_served_to_the_administrator(client, db_session, people, cams,
                                                                            override_projects_root, tmp_path):
    ana_sid, _ = _two_sessions(client, people)
    secret = tmp_path / "secret.jpg"
    secret.write_bytes(b"\xff\xd8secret")
    picture = override_projects_root / ".captua-quick-scan" / ana_sid / "0001.jpg"
    picture.unlink()
    picture.symlink_to(secret)
    resp = client.get(f"/quick-scan/sessions/{ana_sid}/admin/images/1/file", headers=people["admin"][1])
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# C. Deleting
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_an_administrator_deletes_a_session_and_it_is_logged(client, db_session, people, cams,
                                                             override_projects_root):
    ana_sid, otto_sid = _two_sessions(client, people)
    resp = client.delete(f"/quick-scan/sessions/{otto_sid}/admin", headers=people["admin"][1])
    assert resp.status_code == 200 and resp.json() == {"removed": 1}
    assert _row(db_session, otto_sid) is None
    assert not (override_projects_root / ".captua-quick-scan" / otto_sid).exists()
    [(actor, subject, detail)] = _logs(db_session, "quick_scan_deleted_by_admin")
    assert (actor, subject) == ("jefa", "otto") and detail.startswith("1 pictures")
    assert _row(db_session, ana_sid) is not None
    assert client.get("/quick-scan/session", headers=people["other"][1]).json() == {"session": None}
    assert client.delete(f"/quick-scan/sessions/{otto_sid}/admin", headers=people["admin"][1]).status_code == 404


@pytest.mark.unit
def test_a_delete_is_refused_while_a_capture_is_in_flight(client, db_session, people, cams):
    from app.core import quick_scan as qs
    ana_sid, _ = _two_sessions(client, people)
    qs.capture_started(ana_sid)
    try:
        resp = client.delete(f"/quick-scan/sessions/{ana_sid}/admin", headers=people["admin"][1])
    finally:
        qs.capture_ended(ana_sid)
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "quick_scan_capture_running"
    assert _row(db_session, ana_sid).state == "open"
    assert _logs(db_session, "quick_scan_deleted_by_admin") == []


@pytest.mark.unit
def test_a_session_being_removed_is_answered_409(client, db_session, people, cams):
    ana_sid, _ = _two_sessions(client, people)
    row = _row(db_session, ana_sid)
    row.state = "removing"
    db_session.commit()
    h = people["admin"][1]
    assert client.get(f"/quick-scan/sessions/{ana_sid}/admin", headers=h).status_code == 409
    resp = client.delete(f"/quick-scan/sessions/{ana_sid}/admin", headers=h)
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "quick_scan_removing"
    listed = client.get("/quick-scan/sessions", headers=h).json()["sessions"]
    assert [r["state"] for r in listed if r["id"] == ana_sid] == ["removing"]


# ---------------------------------------------------------------------------
# D. A person who cannot reach their pictures
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_a_deleted_persons_session_keeps_the_username_and_is_listed(client, db_session, people, cams):
    ana_sid, otto_sid = _two_sessions(client, people)
    otto = people["other"][0]
    h = people["admin"][1]
    assert client.delete(f"/auth/users/{otto.id}", headers=h).status_code == 200
    row = _row(db_session, otto_sid)
    assert row.owner_id is None and row.owner_username == "otto" and row.state == "open"
    listed = {r["id"]: r for r in client.get("/quick-scan/sessions", headers=h).json()["sessions"]}
    assert listed[otto_sid]["owner_id"] is None and listed[otto_sid]["owner_username"] == "otto"
    assert client.get(f"/quick-scan/sessions/{otto_sid}/admin/images/1/file", headers=h).status_code == 200
    # A new account with the same username does not get them.
    _, new_h = _user(db_session, "otto", "operator", quick_scan=True)
    assert client.get("/quick-scan/session", headers=new_h).json() == {"session": None}
    assert client.get(f"/quick-scan/sessions/{otto_sid}/images/1/file", headers=new_h).status_code == 404


@pytest.mark.unit
def test_a_person_turned_reviewer_or_deactivated_reaches_their_pictures_through_the_administrator_only(
        client, db_session, people, cams):
    ana_sid, otto_sid = _two_sessions(client, people)
    ana, ana_h = people["operator"]
    otto, otto_h = people["other"]
    admin_h = people["admin"][1]
    assert client.patch(f"/auth/users/{ana.id}/role", headers=admin_h, json={"role": "reviewer"}).status_code == 200
    assert client.patch(f"/auth/users/{otto.id}/active?is_active=false", headers=admin_h).status_code == 200
    assert client.get(f"/quick-scan/sessions/{ana_sid}/images/1/file", headers=ana_h).status_code == 403
    assert client.get(f"/quick-scan/sessions/{otto_sid}/images/1/file", headers=otto_h).status_code in (401, 403)
    for sid in (ana_sid, otto_sid):
        assert client.get(f"/quick-scan/sessions/{sid}/admin/images/1/file", headers=admin_h).status_code == 200


# ---------------------------------------------------------------------------
# E. Rulings of 5 December: the full picture is logged, the ZIP for recovery,
#    and an administrator's own session is not logged
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_each_full_picture_is_logged_with_its_number_and_thumbnails_are_not(client, db_session, people, cams):
    ana_sid, _ = _two_sessions(client, people)
    h = people["admin"][1]
    for seq in (1, 2):
        assert client.get(f"/quick-scan/sessions/{ana_sid}/admin/images/{seq}/thumbnail", headers=h).status_code == 200
    assert _logs(db_session, "quick_scan_picture_opened_by_admin") == []
    assert client.get(f"/quick-scan/sessions/{ana_sid}/admin/images/2/file", headers=h).status_code == 200
    assert client.get(f"/quick-scan/sessions/{ana_sid}/admin/images/2/file", headers=h).status_code == 200
    assert client.get(f"/quick-scan/sessions/{ana_sid}/admin/images/1/file", headers=h).status_code == 200
    assert _logs(db_session, "quick_scan_picture_opened_by_admin") == [
        ("jefa", "ana", "picture 2"), ("jefa", "ana", "picture 2"), ("jefa", "ana", "picture 1")]
    assert client.get(f"/quick-scan/sessions/{ana_sid}/admin/images/9/file", headers=h).status_code == 404
    assert len(_logs(db_session, "quick_scan_picture_opened_by_admin")) == 3


@pytest.mark.unit
def test_the_administrators_zip_is_a_copy_that_changes_nothing(client, db_session, people, cams,
                                                               override_projects_root):
    import io
    import zipfile
    ana_sid, _ = _two_sessions(client, people)
    before = _row(db_session, ana_sid)
    revision, folder = before.revision, sorted(p.name for p in
                                               (override_projects_root / ".captua-quick-scan" / ana_sid).iterdir())
    resp = client.get(f"/quick-scan/sessions/{ana_sid}/admin/download", headers=people["admin"][1])
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
    assert len(names) == 2 and all(n.endswith(("_0001.jpg", "_0002.jpg")) for n in names)
    after = _row(db_session, ana_sid)
    assert after.downloaded_at is None and after.revision == revision and after.state == "open"
    assert sorted(p.name for p in (override_projects_root / ".captua-quick-scan" / ana_sid).iterdir()) == folder
    assert _logs(db_session, "quick_scan_downloaded_by_admin") == [("jefa", "ana", "2 pictures")]
    # The owner's confirmation still needs the owner's own download.
    resp = client.post(f"/quick-scan/sessions/{ana_sid}/collected", headers=people["operator"][1])
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "quick_scan_not_downloaded"
    from app.core import quick_scan as qs
    assert qs.streaming(ana_sid) is False


@pytest.mark.unit
def test_an_administrator_reading_their_own_session_writes_no_log_line(client, db_session, people, cams):
    h = people["admin"][1]
    sid = _start(client, h)["id"]
    assert _capture(client, h, sid).status_code == 200
    assert client.get(f"/quick-scan/sessions/{sid}/admin", headers=h).status_code == 200
    assert client.get(f"/quick-scan/sessions/{sid}/admin/images/1/file", headers=h).status_code == 200
    assert client.get(f"/quick-scan/sessions/{sid}/admin/download", headers=h).status_code == 200
    for action in ("quick_scan_opened_by_admin", "quick_scan_picture_opened_by_admin",
                   "quick_scan_downloaded_by_admin"):
        assert _logs(db_session, action) == [], action


@pytest.mark.unit
@pytest.mark.parametrize("who", ["operator", "reviewer"])
def test_only_an_administrator_downloads_another_persons_zip(client, db_session, people, cams, who):
    _, otto_sid = _two_sessions(client, people)
    assert client.get(f"/quick-scan/sessions/{otto_sid}/admin/download", headers=people[who][1]).status_code == 403
