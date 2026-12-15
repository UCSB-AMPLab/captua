"""This suite pins the refusal of a page role change on one image (PATCH /records/images/{id}) while its volume is in review.

The role of an image is what Fisqua reads as its page. A change through the
image update route is refused, as an exchange of the volume's pages is
(app.core.page_exchange), when the image's record is in review or its volume
has a manifest that can still be sent; its sequence can still be changed.

Version: 0.5.0
"""

import pytest

from tests.unit.test_page_exchange import _as, _outbox, _record, _volume
from tests.unit.test_volume_layout_by_stem import capture_settings  # noqa: F401


def _image(db, rec, role):
    from app.models.record import RecordImage

    return db.query(RecordImage).filter(RecordImage.record_id == rec.id, RecordImage.role == role).one()


@pytest.mark.unit
@pytest.mark.parametrize("setup", ["in_review", "ready", "sending"])
def test_a_role_change_in_a_volume_in_review_is_refused(client, db_session, capture_settings,
                                                        override_projects_root, setup):
    from app.models.record import RecordImage

    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)],
                  status="in_review" if setup == "in_review" else "captured", root=override_projects_root)
    if setup != "in_review":
        _outbox(db_session, vol, setup)
    img = _image(db_session, rec, "left")

    resp = _as(client, "admin").patch(f"/records/images/{img.id}", json={"role": "right"})

    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "volume_in_review"
    db_session.expire_all()
    assert db_session.get(RecordImage, img.id).role == "left"


@pytest.mark.unit
def test_a_sequence_change_in_a_volume_in_review_is_kept(client, db_session, capture_settings,
                                                         override_projects_root):
    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], status="in_review",
                  root=override_projects_root)
    img = _image(db_session, rec, "left")

    resp = _as(client, "admin").patch(f"/records/images/{img.id}", json={"sequence": 4, "role": "left"})

    assert resp.status_code == 200, resp.text
    assert (resp.json()["sequence"], resp.json()["role"]) == (4, "left")


@pytest.mark.unit
@pytest.mark.parametrize("state", [None, "delivered", "withdrawn"])
def test_a_role_change_outside_review_is_made(client, db_session, capture_settings, override_projects_root, state):
    vol = _volume(db_session)
    rec = _record(db_session, vol, 1, [("left", 1, True), ("right", 1, True)], status="approved",
                  root=override_projects_root)
    if state:
        _outbox(db_session, vol, state)
    img = _image(db_session, rec, "left")

    resp = _as(client, "admin").patch(f"/records/images/{img.id}", json={"role": "right"})

    assert resp.status_code == 200, resp.text
    assert resp.json()["role"] == "right"
