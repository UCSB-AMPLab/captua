"""The raw EXIF text of an image is returned for one record or one image, never in a list of records.

`exif_data.raw_exif` holds the whole EXIF dictionary of a picture, several
kilobytes. The routes that return many records (GET /records/, a project's
records, POST /records/bulk-status) leave it out of each image's `exif_data`;
GET /records/{id}, GET /records/{id}/images and GET /records/images/{id} keep it.

Run with: python -m pytest tests/unit/test_raw_exif_in_responses.py

Version: 0.5.0
"""

import pytest

from tests.unit.test_record_status_history import _client_as

RAW = "{'Make': 'Canon', 'MakerNote': '" + "x" * 4000 + "'}"


def _record_with_exif(db_session, project, title="folio 1"):
    from app.models.record import ExifData, Record, RecordImage
    rec = Record(title=title, status="captured", capture_mode="single", project_id=project.id)
    db_session.add(rec)
    db_session.commit()
    img = RecordImage(record_id=rec.id, filename=f"{rec.id}.jpg", file_path=f"/{rec.id}.jpg",
                      format="jpg", role="single", is_current=True)
    db_session.add(img)
    db_session.commit()
    db_session.add(ExifData(record_image_id=img.id, make="Canon", raw_exif=RAW))
    db_session.commit()
    db_session.refresh(rec)
    return rec, img


def _exif_of_first_image(record_json):
    return record_json["images"][0]["exif_data"]


@pytest.mark.unit
def test_the_records_list_leaves_out_raw_exif(client, db_session, test_project):
    rec, _ = _record_with_exif(db_session, test_project)
    resp = _client_as(client, "op", "operator").get("/records/")
    assert resp.status_code == 200, resp.text
    exif = _exif_of_first_image([r for r in resp.json() if r["id"] == rec.id][0])
    assert exif["make"] == "Canon"
    assert "raw_exif" not in exif


@pytest.mark.unit
def test_a_projects_records_leave_out_raw_exif(client, db_session, test_project):
    rec, _ = _record_with_exif(db_session, test_project)
    resp = _client_as(client, "op", "operator").get(f"/projects/{test_project.id}/records")
    assert resp.status_code == 200, resp.text
    exif = _exif_of_first_image([r for r in resp.json() if r["id"] == rec.id][0])
    assert exif["make"] == "Canon"
    assert "raw_exif" not in exif


@pytest.mark.unit
def test_bulk_status_leaves_out_raw_exif(client, db_session, test_project):
    rec, _ = _record_with_exif(db_session, test_project)
    resp = _client_as(client, "op", "operator").post(
        "/records/bulk-status", json={"record_ids": [rec.id], "status": "in_review"})
    assert resp.status_code == 200, resp.text
    assert "raw_exif" not in _exif_of_first_image(resp.json()[0])


@pytest.mark.unit
def test_one_record_keeps_raw_exif(client, db_session, test_project):
    rec, _ = _record_with_exif(db_session, test_project)
    resp = _client_as(client, "op", "operator").get(f"/records/{rec.id}")
    assert resp.status_code == 200, resp.text
    assert _exif_of_first_image(resp.json())["raw_exif"] == RAW


@pytest.mark.unit
def test_the_images_of_a_record_keep_raw_exif(client, db_session, test_project):
    rec, _ = _record_with_exif(db_session, test_project)
    resp = _client_as(client, "op", "operator").get(f"/records/{rec.id}/images")
    assert resp.status_code == 200, resp.text
    assert resp.json()[0]["exif_data"]["raw_exif"] == RAW


@pytest.mark.unit
def test_one_image_keeps_raw_exif(client, db_session, test_project):
    _, img = _record_with_exif(db_session, test_project)
    resp = _client_as(client, "op", "operator").get(f"/records/images/{img.id}")
    assert resp.status_code == 200, resp.text
    assert resp.json()["exif_data"]["raw_exif"] == RAW


@pytest.mark.unit
def test_the_list_does_not_read_the_raw_exif_column(client, db_session, test_project):
    from sqlalchemy import event
    _record_with_exif(db_session, test_project)
    engine = db_session.get_bind()
    selects = []
    listener = lambda conn, cur, statement, *a: selects.append(statement)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        resp = _client_as(client, "op", "operator").get("/records/")
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    assert resp.status_code == 200, resp.text
    assert [s for s in selects if "exif_data" in s], selects
    assert not [s for s in selects if "raw_exif" in s], selects


@pytest.mark.unit
def test_the_list_is_smaller_by_the_raw_text(client, db_session, test_project):
    rec, _ = _record_with_exif(db_session, test_project)
    api = _client_as(client, "op", "operator")
    one = len(api.get(f"/records/{rec.id}").content)
    listed = len(api.get("/records/").content)
    print(f"one record with its image: {one} bytes; the same record in the list: {listed} bytes")
    assert one - listed >= len(RAW)
