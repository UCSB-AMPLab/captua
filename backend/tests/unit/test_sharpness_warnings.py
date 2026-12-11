"""NEH-302: a picture markedly less sharp than its camera's earlier pictures in the volume is flagged.

This suite pins the third warning of NEH-302 through the capture routes:
each captured image's score is stored on it (record_images.sharpness), and
a picture whose score falls below LESS_SHARP_FRACTION of the median of its
camera's earlier scored pictures in the volume, counted from the
operator's last confirmation of the cameras' pages and once MIN_EARLIER
of them are scored, puts a `sharpness` warning, naming its page's role, in
the record's focal_length_warnings. A new warning opens the same notice as
the focal length warnings, refuses the volume's next capture with the same
409 focal_length_notice_open, and is closed by the same dismissal. A run
of less sharp pictures raises one notice; a retake that is still less
sharp raises another, because a replaced picture is not one of the
earlier pictures. A page with no detail is never judged.

No camera is attached: the capture routes are given fakes that write the
pages drawn in test_sharpness_score.

Run with: python -m pytest tests/unit/test_sharpness_warnings.py

Version: 0.5.0
"""

from datetime import datetime, timedelta, timezone

import pytest

import capture.service as capture_service
import capture.project_manager as project_manager_module

from .test_sharpness_score import blank_page, blurred_page, sharp_page


SHARP = "sharp"
BLURRED = "blurred"
BLANK = "blank"
_PAGES = {SHARP: sharp_page, BLURRED: blurred_page, BLANK: blank_page}


def _user(username, role):
    from app.models.user import User
    return User(username=username, email=f"{username}@example.com",
                hashed_password="x", role=role, is_active=True)


class _Rig:
    """Fake cameras: each capture writes, for camera 0 and 1, the page set for it."""

    def __init__(self, monkeypatch, tmp_path):
        self.page = {0: SHARP, 1: SHARP}
        self.n = 0
        self.confirmed_at = None
        cache = {}
        rig = self

        def write(index):
            rig.n += 1
            kind = rig.page[index]
            if kind not in cache:
                cache[kind] = _PAGES[kind]()
            path = tmp_path / f"cap_{rig.n}_c{index}.jpg"
            path.write_bytes(cache[kind])
            return str(path)

        def fake_config(camera_index, resolution="high", registry=None):
            return {"camera_index": camera_index, "rotate_deg": 0}, "hw"

        def fake_single(project_name, camera_config, check_camera=False, include_resolution=False,
                        volume_name=None, stem=None, filename_index=None, root=None):
            return write(camera_config.camera_index), f"cap-{rig.n}", None

        def fake_dual(project_name, cam1_config, cam2_config, check_camera=False, include_resolution=False,
                      stagger_ms=0, volume_name=None, stem=None, filename_index=None, root=None, roles=None):
            a, b = write(cam1_config.camera_index), write(cam2_config.camera_index)
            return a, b, f"cap-{rig.n}", f"pair-{rig.n}"

        from app.api import cameras_capture as cameras_api
        monkeypatch.setattr(capture_service, "is_camera_connected", lambda idx: True)
        monkeypatch.setattr(capture_service, "single_capture_image", fake_single)
        monkeypatch.setattr(capture_service, "dual_capture_image", fake_dual)
        monkeypatch.setattr(capture_service, "camera_model", lambda idx: None)
        monkeypatch.setattr(cameras_api, "_refuse_a_capture_while_camera_setup_is_needed", lambda: None)
        monkeypatch.setattr(cameras_api, "_refuse_a_capture_while_a_lens_reads_af", lambda indices, allowed: None)
        monkeypatch.setattr(cameras_api, "_setup_confirmed_at", lambda: rig.confirmed_at)
        monkeypatch.setattr(project_manager_module, "default_camera_config_from_registry", fake_config)


@pytest.fixture
def rig(monkeypatch, tmp_path):
    return _Rig(monkeypatch, tmp_path)


@pytest.fixture
def volume(db_session, test_project):
    from app.models.volume import Volume
    v = Volume(name="V", project_id=test_project.id, filename_stem="co-test-v")
    db_session.add(v)
    db_session.commit()
    return v


@pytest.fixture
def api(client):
    from app.main import app
    from app.api.auth import get_current_user
    app.dependency_overrides[get_current_user] = lambda: _user("op", "operator")
    return client


def _dual(api, project, volume, rig, cam0=SHARP, cam1=SHARP, **extra):
    rig.page = {0: cam0, 1: cam1}
    return api.post("/cameras/capture/dual", json={
        "project_name": project.name, "volume_id": volume.id, "left_camera_index": 0, **extra})


def _single(api, project, volume, rig, page=SHARP, **extra):
    rig.page = {0: page, 1: SHARP}
    return api.post("/cameras/capture", json={
        "project_name": project.name, "camera_index": 0, "volume_id": volume.id, **extra})


def _ok(resp):
    assert resp.status_code == 200, resp.text
    assert resp.json()["success"], resp.json()
    return resp.json()["record_id"]


def _record(db_session, record_id):
    from app.models.record import Record
    db_session.expire_all()
    return db_session.get(Record, record_id)


def _kinds(db_session, record_id):
    return [(w["kind"], w.get("role")) for w in (_record(db_session, record_id).focal_length_warnings or [])]


def _notice(api, volume):
    resp = api.get("/cameras/focal-length-notice", params={"volume_id": volume.id})
    assert resp.status_code == 200, resp.text
    return resp.json()["notice"]


def _dismiss(api, volume):
    resp = api.post("/cameras/focal-length-notice/dismiss", json={"volume_id": volume.id})
    assert resp.status_code == 200, resp.text
    return resp.json()["dismissed"]


def _sharp_pairs(api, project, volume, rig, n):
    for _ in range(n):
        _ok(_dual(api, project, volume, rig))


@pytest.mark.unit
def test_each_captured_image_stores_its_score(api, db_session, test_project, volume, rig):
    from app.models.record import RecordImage
    rid = _ok(_dual(api, test_project, volume, rig, SHARP, BLANK))
    rows = dict(db_session.query(RecordImage.role, RecordImage.sharpness)
                .filter(RecordImage.record_id == rid).all())
    assert rows["left"] is not None and rows["left"] > 0
    assert rows["right"] is None


@pytest.mark.unit
def test_no_warning_before_enough_earlier_pictures(api, db_session, test_project, volume, rig):
    from app.core.sharpness import MIN_EARLIER
    _sharp_pairs(api, test_project, volume, rig, MIN_EARLIER - 1)
    rid = _ok(_dual(api, test_project, volume, rig, SHARP, BLURRED))
    assert _kinds(db_session, rid) == []
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_a_less_sharp_picture_is_flagged_and_holds_the_next_capture(api, db_session, test_project, volume, rig):
    from app.core.sharpness import MIN_EARLIER
    _sharp_pairs(api, test_project, volume, rig, MIN_EARLIER)
    rid = _ok(_dual(api, test_project, volume, rig, SHARP, BLURRED))
    [warning] = _record(db_session, rid).focal_length_warnings
    assert warning["kind"] == "sharpness"
    # Camera 1 took the right page.
    assert warning["role"] == "right"
    assert 0 < warning["score"] < warning["baseline"]

    notice = _notice(api, volume)
    assert notice["record_id"] == rid
    assert [{k: v for k, v in w.items() if v is not None} for w in notice["warnings"]] == [warning]

    refused = _dual(api, test_project, volume, rig)
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "focal_length_notice_open"

    assert _dismiss(api, volume) == 1
    assert _notice(api, volume) is None
    _ok(_dual(api, test_project, volume, rig))
    # The flag stays after the dismissal.
    assert _kinds(db_session, rid) == [("sharpness", "right")]


@pytest.mark.unit
def test_sharp_pictures_are_never_flagged(api, db_session, test_project, volume, rig):
    from app.core.sharpness import MIN_EARLIER
    _sharp_pairs(api, test_project, volume, rig, MIN_EARLIER)
    for _ in range(3):
        rid = _ok(_dual(api, test_project, volume, rig))
        assert _kinds(db_session, rid) == []
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_a_blank_page_is_never_judged(api, db_session, test_project, volume, rig):
    from app.core.sharpness import MIN_EARLIER
    _sharp_pairs(api, test_project, volume, rig, MIN_EARLIER)
    rid = _ok(_dual(api, test_project, volume, rig, BLANK, BLANK))
    assert _kinds(db_session, rid) == []
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_a_run_of_less_sharp_pictures_raises_one_notice(api, db_session, test_project, volume, rig):
    from app.core.sharpness import MIN_EARLIER
    _sharp_pairs(api, test_project, volume, rig, MIN_EARLIER)
    _ok(_dual(api, test_project, volume, rig, BLURRED, SHARP))
    _dismiss(api, volume)
    rid = _ok(_dual(api, test_project, volume, rig, BLURRED, SHARP))
    # Flagged, without a new notice.
    assert _kinds(db_session, rid) == [("sharpness", "left")]
    assert _record(db_session, rid).focal_length_notice_at is None
    assert _notice(api, volume) is None
    # Sharp again, then less sharp again: a new notice.
    _ok(_dual(api, test_project, volume, rig))
    again = _ok(_dual(api, test_project, volume, rig, BLURRED, SHARP))
    assert _notice(api, volume)["record_id"] == again


@pytest.mark.unit
def test_a_retake_that_is_still_less_sharp_raises_a_new_notice(api, db_session, test_project, volume, rig):
    from app.core.sharpness import MIN_EARLIER
    _sharp_pairs(api, test_project, volume, rig, MIN_EARLIER)
    rid = _ok(_dual(api, test_project, volume, rig, SHARP, BLURRED))
    _dismiss(api, volume)
    assert _ok(_dual(api, test_project, volume, rig, SHARP, BLURRED, record_id=rid)) == rid
    assert _notice(api, volume)["record_id"] == rid
    _dismiss(api, volume)
    # Retaken sharp: the flag goes.
    _ok(_dual(api, test_project, volume, rig, record_id=rid))
    assert _kinds(db_session, rid) == []
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_the_earlier_pictures_are_counted_from_the_last_set_up_confirmation(api, db_session, test_project,
                                                                            volume, rig):
    from app.core.sharpness import MIN_EARLIER
    from app.models.record import RecordImage
    _sharp_pairs(api, test_project, volume, rig, MIN_EARLIER)
    # The operator confirms the cameras' pages after those captures.
    rig.confirmed_at = datetime.now(timezone.utc) + timedelta(seconds=1)
    db_session.query(RecordImage).update({RecordImage.created_at: datetime.now(timezone.utc) - timedelta(hours=1)})
    db_session.commit()
    rid = _ok(_dual(api, test_project, volume, rig, SHARP, BLURRED))
    assert _kinds(db_session, rid) == []
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_each_camera_is_compared_with_its_own_pictures(api, db_session, test_project, volume, rig):
    """A camera whose pictures are all soft is not flagged against the sharper camera."""
    from app.core.sharpness import MIN_EARLIER
    for _ in range(MIN_EARLIER + 2):
        rid = _ok(_dual(api, test_project, volume, rig, SHARP, BLURRED))
        assert _kinds(db_session, rid) == []
    assert _notice(api, volume) is None


@pytest.mark.unit
def test_a_single_camera_picture_is_judged(api, db_session, test_project, volume, rig):
    from app.core.sharpness import MIN_EARLIER
    for _ in range(MIN_EARLIER):
        _ok(_single(api, test_project, volume, rig))
    rid = _ok(_single(api, test_project, volume, rig, BLURRED))
    assert _kinds(db_session, rid) == [("sharpness", "single")]
    assert _single(api, test_project, volume, rig).status_code == 409


@pytest.mark.unit
def test_exchanging_the_pages_exchanges_the_warnings_role():
    from app.core.page_exchange import _exchanged_warnings
    warnings = [{"kind": "sharpness", "role": "right", "score": 0.1, "baseline": 0.5},
                {"kind": "sharpness", "role": "single", "score": 0.1, "baseline": 0.5}]
    assert _exchanged_warnings(warnings) == [
        {"kind": "sharpness", "role": "left", "score": 0.1, "baseline": 0.5},
        {"kind": "sharpness", "role": "single", "score": 0.1, "baseline": 0.5}]


@pytest.mark.unit
def test_a_failed_score_never_fails_the_capture(api, db_session, test_project, volume, rig, monkeypatch):
    from app.core import sharpness
    from app.models.record import RecordImage

    def boom(path):
        raise RuntimeError("no")

    monkeypatch.setattr(sharpness, "score_image", boom)
    rid = _ok(_dual(api, test_project, volume, rig))
    assert [s for (s,) in db_session.query(RecordImage.sharpness).filter(RecordImage.record_id == rid)] == [None, None]
