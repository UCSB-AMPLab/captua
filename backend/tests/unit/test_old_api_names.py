"""This suite pins the refusal of a request that names a volume by its 0.4.0 name.

Release 0.5.0 renamed the entity "collection" to "volume" in the API. A
browser tab that loaded the 0.4.0 interface before the update keeps sending
the old names: as query parameters (`GET /records/?collection_id=7`) and as
keys of a JSON body (`POST /records/` with `collection_id`). FastAPI ignores
an unknown query parameter and the request models ignore an unknown key, so
a handler would answer such a request as if the name were absent: every
record of the space listed, a record created with no parent, a PATCH half
applied. Every route refuses it with 400 and the code
`page_from_earlier_version` before any handler runs
(app.core.old_api_names), and nothing is written.

Left alone: an ordinary 0.5.0 request; a key nested inside a JSON value,
where 0.4.0 never put one; a multipart upload and any other body that is not
JSON; the digitisation list from Fisqua, a multipart file whose contents
keep Fisqua's names; and a CORS preflight, which the middleware answers
before routing.

    python -m pytest tests/unit/test_old_api_names.py

Version: 0.5.0
"""

import json

import pytest

from tests.unit.test_record_move_offsite import _setup, admin  # noqa: F401  (fixture)
from tests.unit.test_capture_contract_naming import (  # noqa: F401  (fixtures)
    _client_as, _post as _capture, _upload, backend, upload_data, volume,
)
from tests.unit.test_list_import import (  # noqa: F401  (fixtures)
    VALID, _as, _load, _post as _post_list, projects_shown, reports_root,
)

CODE = "page_from_earlier_version"


def _refused(resp, *names):
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == CODE
    assert "earlier version of Captua" in detail["message"]
    assert set(names) <= set(detail["names"])


def _stored(db, rec):
    db.expire_all()
    return db.get(type(rec), rec.id)


# ---------------------------------------------------------------------------
# The three sequences of a 0.4.0 page left open across the update
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_the_old_gallery_filter_is_refused_rather_than_answered_with_every_record(admin, db_session):
    from app.models.record import Record

    a, b, rec, other = _setup(db_session, stored=False)
    in_b = Record(title="f9", volume_id=b.id, capture_mode="single")
    db_session.add(in_b)
    db_session.commit()

    _refused(admin.get("/records/", params={"collection_id": a.id}), "collection_id")
    _refused(admin.get("/records/count", params={"collection_id": a.id}), "collection_id")

    listed = admin.get("/records/", params={"volume_id": a.id})
    assert listed.status_code == 200, listed.text
    assert {r["id"] for r in listed.json()} == {rec.id, other.id}


@pytest.mark.unit
def test_an_old_record_create_is_refused_and_creates_nothing(admin, db_session):
    from app.models.record import Record

    a, _, _, _ = _setup(db_session, stored=False)
    before = db_session.query(Record).count()

    resp = admin.post("/records/", json={"title": "Folio 12", "capture_mode": "single", "collection_id": a.id})

    _refused(resp, "collection_id")
    db_session.expire_all()
    assert db_session.query(Record).count() == before


@pytest.mark.unit
def test_an_old_record_patch_is_refused_and_changes_nothing(admin, db_session):
    a, b, rec, _ = _setup(db_session, stored=False)

    resp = admin.patch(f"/records/{rec.id}", json={"title": "folio 2", "collection_id": b.id})

    _refused(resp, "collection_id")
    stored = _stored(db_session, rec)
    assert (stored.title, stored.volume_id) == ("f1", a.id)


# ---------------------------------------------------------------------------
# Every old name, on at least one route
# ---------------------------------------------------------------------------

@pytest.mark.unit
@pytest.mark.parametrize("name", ["collection_id", "parent_collection_id", "target_collection_id"])
def test_every_old_query_parameter_is_refused(admin, db_session, name):
    a, b, _, _ = _setup(db_session, stored=False)
    routes = {
        "collection_id": ("GET", "/records/", {}),
        "parent_collection_id": ("GET", "/volumes/count", {}),
        "target_collection_id": ("POST", f"/volumes/{a.id}/move-records", {"target_volume_id": b.id}),
    }
    method, path, params = routes[name]

    resp = admin.request(method, path, params={**params, name: b.id})

    _refused(resp, name)


@pytest.mark.unit
@pytest.mark.parametrize("name", ["collection_id", "parent_collection_id", "collection_type"])
def test_every_old_body_field_is_refused(admin, db_session, name):
    from app.models.volume import Volume

    a, b, _, _ = _setup(db_session, stored=False)
    value = "series" if name == "collection_type" else b.id

    resp = admin.patch(f"/volumes/{a.id}", json={"name": "Tomo 1 renamed", name: value})

    _refused(resp, name)
    db_session.expire_all()
    assert db_session.get(Volume, a.id).name == "Tomo 1"


@pytest.mark.unit
def test_an_old_volume_create_is_refused(admin, db_session):
    from app.models.volume import Volume

    a, _, _, _ = _setup(db_session, stored=False)
    before = db_session.query(Volume).count()

    resp = admin.post("/volumes/", json={"name": "Child", "parent_collection_id": a.id})

    _refused(resp, "parent_collection_id")
    db_session.expire_all()
    assert db_session.query(Volume).count() == before


@pytest.mark.unit
@pytest.mark.parametrize("dual", [False, True])
def test_an_old_capture_is_refused_before_the_shutter_fires(
        client, db_session, test_project, volume, backend, override_projects_root, dual):
    from app.models.capture_request import StoredCaptureRequest
    from app.models.record import Record

    payload = {"project_name": test_project.name, "collection_id": volume.id}
    if not dual:
        payload["camera_index"] = 0
    resp = _client_as(client).post("/cameras/capture/dual" if dual else "/cameras/capture", json=payload)

    _refused(resp, "collection_id")
    assert backend.requested == []
    assert db_session.query(Record).count() == 0
    assert db_session.query(StoredCaptureRequest).count() == 0


@pytest.mark.unit
def test_an_unauthenticated_old_request_is_refused_as_old_not_as_signed_out(client, db_session):
    """A 401 would sign the 0.4.0 page out; the old name is answered first."""
    _refused(client.get("/records/", params={"collection_id": 1}), "collection_id")


# ---------------------------------------------------------------------------
# What is left alone
# ---------------------------------------------------------------------------

@pytest.mark.unit
def test_ordinary_requests_with_the_volume_names_are_answered(admin, db_session):
    a, b, rec, _ = _setup(db_session, stored=False)

    created = admin.post("/records/", json={"title": "Folio 12", "capture_mode": "single", "volume_id": a.id})
    assert created.status_code in (200, 201), created.text
    assert created.json()["volume_id"] == a.id

    patched = admin.patch(f"/records/{rec.id}", json={"title": "folio 2", "volume_id": b.id})
    assert patched.status_code == 200, patched.text
    stored = _stored(db_session, rec)
    assert (stored.title, stored.volume_id) == ("folio 2", b.id)

    child = admin.post("/volumes/", json={"name": "Child", "filename_stem": "xx-test-003",
                                           "parent_volume_id": a.id})
    assert child.status_code in (200, 201), child.text
    assert admin.get("/volumes/count", params={"parent_volume_id": a.id}).json() == {"count": 1}


@pytest.mark.unit
def test_an_old_name_nested_inside_a_value_is_not_refused(admin, db_session):
    """0.4.0 put the old names at the top level of a body only; a volume's archival metadata is free-form."""
    from app.models.volume import Volume

    a, _, _, _ = _setup(db_session, stored=False)
    metadata = {"collection_id": "AGN-12", "collection_type": "fondo"}

    resp = admin.patch(f"/volumes/{a.id}", json={"archival_metadata": metadata})

    assert resp.status_code == 200, resp.text
    db_session.expire_all()
    assert db_session.get(Volume, a.id).archival_metadata == metadata


@pytest.mark.unit
def test_a_large_multipart_upload_is_not_read_for_old_names(
        client, db_session, test_project, volume, upload_data, override_projects_root):
    from app.models.record import Record

    rec = Record(title="r", volume_id=volume.id, capture_mode="single")
    db_session.add(rec)
    db_session.commit()
    content = b'{"collection_id": 1}' + b"\0" * (3 * 1024 * 1024)

    resp = _client_as(client).post(f"/records/{rec.id}/images",
                                   files={"file": ("page.jpg", content, "image/jpeg")})

    assert resp.status_code == 200, resp.text


@pytest.mark.unit
def test_the_digitisation_list_from_fisqua_is_still_imported(client, db_session, reports_root):
    """Fisqua's file is multipart; its contents keep Fisqua's names and are not read for old ones."""
    _as("op", "admin")
    doc = _load(VALID)
    doc["captuaCollectionId"] = 7
    doc["collection_id"] = 7

    resp = _post_list(client, doc)

    assert resp.status_code == 200, resp.text
    assert resp.json()["created"] == 4


@pytest.mark.unit
def test_the_kiosk_preflight_is_answered_whatever_the_query(client, db_session):
    from fastapi.testclient import TestClient
    from app.main import app

    kiosk = TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost:8000")
    pre = kiosk.options("/quick-scan/usb-drives?collection_id=1",
                        headers={"Origin": "http://localhost", "Access-Control-Request-Method": "GET",
                                 "Access-Control-Request-Headers": "content-type,x-requested-with"})

    assert pre.status_code == 200, pre.text
    assert pre.headers["access-control-allow-origin"] == "http://localhost"


# ---------------------------------------------------------------------------
# The check itself: which bodies it reads
# ---------------------------------------------------------------------------

def _request(method, headers, body=b"", route=None):
    from starlette.requests import Request

    reads = []

    async def receive():
        reads.append(True)
        return {"type": "http.request", "body": body, "more_body": False}

    scope = {"type": "http", "method": method, "path": "/x", "query_string": b"",
             "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}
    if route is not None:
        scope["route"] = route
    return Request(scope, receive), reads


@pytest.mark.unit
@pytest.mark.parametrize("method,headers", [
    ("POST", {"content-type": "application/octet-stream", "content-length": "20"}),
    ("POST", {"content-type": "multipart/form-data; boundary=x", "content-length": "20"}),
    ("GET", {"content-type": "application/json", "content-length": "20"}),
    ("POST", {"content-type": "application/json"}),
    ("POST", {"content-type": "application/json", "content-length": str(10 * 1024 * 1024)}),
])
def test_a_body_the_route_does_not_read_is_not_read_unless_small_and_json(method, headers):
    import asyncio
    from app.core.old_api_names import refuse_old_api_names

    request, reads = _request(method, headers, body=b'{"collection_id": 1}')

    asyncio.run(refuse_old_api_names(request))

    assert reads == []


@pytest.mark.unit
def test_a_small_json_body_on_a_route_without_a_body_is_read():
    import asyncio
    from fastapi import HTTPException
    from app.core.old_api_names import refuse_old_api_names

    body = json.dumps({"collection_id": 1}).encode()
    request, _ = _request("POST", {"content-type": "application/json", "content-length": str(len(body))}, body)

    with pytest.raises(HTTPException) as refused:
        asyncio.run(refuse_old_api_names(request))
    assert refused.value.status_code == 400
    assert refused.value.detail["code"] == CODE
