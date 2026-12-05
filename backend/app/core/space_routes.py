"""Which space each route of the application reaches (NEH-391): one entry per route.

Every route of the application has exactly one entry in ROUTES, keyed by
its method and its full path template (the include prefix and the path,
as FastAPI matches it). An entry states:

* `testing`: whether the testing account is admitted to the route. The one
  RoleChecker (app.api.auth) admits the account where this is True and
  nowhere else; app.api.space.enforce_space refuses it with a 403 on every
  other route, and on a route that has no entry.
* `admin_reads_testing`: whether an administrator may name testing
  material on the route. Where it is False, an administrator reaches real
  work only.
* `targets`: every path, query or body field through which a request names
  material (a project, a volume, a record, an image, an annotation, a
  camera settings row, a project by name, a list of records, or a capture
  id). A body field is named by its field name in the route's body model,
  never by an alias, and read as the handler's validated model has it
  (app.api.space). Each is resolved to its spaces by app.core.testing_space.spaces_of,
  and a target in
  a space the caller does not reach is answered 404 `not_found`, as if it
  did not exist.
* `lists`: the model a list or count route lists. Its handler scopes the
  rows with app.core.testing_space.scope_query and takes the `space` query
  parameter; an administrator's targets on it are read in the space that
  parameter asks for.
* `public`: a route that needs no session. app.api.space.enforce_space
  leaves it alone.
* `quick_scan`: whether a quick-scan-only account (role `quick_scan`,
  NEH-354) is admitted to the route. As for the testing account, the one
  RoleChecker admits it where this is True and nowhere else, and
  enforce_space refuses it with a 403 on every other route, a route with
  no entry included. Its role is the capability: the account's quick scan
  switch is never read for it. For an administrator or an operator the
  switch is the RoleChecker's own check (`needs_quick_scan`, on starting a
  session and on a capture), whatever this field says.

How a reader sees that no route admits the quick-scan-only account by
default: the field defaults to False, and the only entries that set it are
QUICK_SCAN, the quick scan routes at the end of the table, and the few
reads its screen needs, each marked where it stands with a comment that
begins "Quick-scan-only account:". Where such a read carries more than
the account should see, its handler builds the account's answer from
named fields only (GET /system/unit, GET /network/status, GET
/cameras/devices, GET /cameras/setup, GET /cameras/capabilities), so a
field added to the full answer later does not reach it. Nothing else admits it: it is in
no RoleChecker's list, and a route outside this table cannot be reached
without a session check that refuses it. No route is served outside the
table: the backend mounts no static files and serves no websocket, and
nginx serves the backend under /api/ only (its update page holds no
material).

tests/unit/test_testing_space_access.py walks the application's routes and
fails when a route has no entry, an entry has no route, or a path, query
or body field named like material is not declared as a target. Its section
H lists the routes the quick-scan-only account is admitted to, sends that
account's request to every other route of the table (a route added later
included) and expects a 403, and fails when an object of app.routes is
neither a route of the table nor listed as served outside it.

Version: 0.5.0
"""

from __future__ import annotations

import weakref
from typing import Dict, NamedTuple, Optional, Tuple

PATH = "path"
QUERY = "query"
BODY = "body"

PROJECT = "project"
COLLECTION = "collection"
RECORD = "record"
IMAGE = "image"
ANNOTATION = "annotation"
CAMERA_SETTINGS = "camera_settings"
PROJECT_NAME = "project_name"
RECORD_LIST = "record_list"
CAPTURE = "capture"

# The role of a quick-scan-only account (NEH-354): admitted where an entry has quick_scan=True only.
QUICK_SCAN_ROLE = "quick_scan"

KINDS = frozenset({PROJECT, COLLECTION, RECORD, IMAGE, ANNOTATION, CAMERA_SETTINGS, PROJECT_NAME,
                   RECORD_LIST, CAPTURE})


class Target(NamedTuple):
    """A field through which a request names material: where it is, its name as the client sends it, its kind."""

    where: str
    name: str
    kind: str


class Entry(NamedTuple):
    """One route's place in the testing space's access rule."""

    testing: bool = False
    admin_reads_testing: bool = False
    targets: Tuple[Target, ...] = ()
    lists: Optional[str] = None
    public: bool = False
    quick_scan: bool = False


def _p(name, kind):
    return Target(PATH, name, kind)


def _q(name, kind):
    return Target(QUERY, name, kind)


def _b(name, kind):
    return Target(BODY, name, kind)


PUBLIC = Entry(public=True)
# A quick scan route the quick-scan-only account is admitted to.
QUICK_SCAN = Entry(quick_scan=True)

_REC = _p("rec_id", RECORD)
_IMG = _p("img_id", IMAGE)
_PROJ = _p("project_id", PROJECT)
_COL = _p("collection_id", COLLECTION)
_CAM_SETTINGS = _p("id", CAMERA_SETTINGS)

ROUTES: Dict[Tuple[str, str], Entry] = {
    # FastAPI's own documentation routes.
    ("GET", "/openapi.json"): PUBLIC,
    ("GET", "/docs"): PUBLIC,
    ("GET", "/docs/oauth2-redirect"): PUBLIC,
    ("GET", "/redoc"): PUBLIC,
    ("GET", "/health"): PUBLIC,

    # Records and their images.
    ("POST", "/records/"): Entry(testing=True, targets=(_b("project_id", PROJECT), _b("collection_id", COLLECTION))),
    ("GET", "/records/"): Entry(testing=True, lists="Record",
                                targets=(_q("project_id", PROJECT), _q("collection_id", COLLECTION))),
    ("GET", "/records/count"): Entry(testing=True, lists="Record",
                                     targets=(_q("project_id", PROJECT), _q("collection_id", COLLECTION))),
    ("GET", "/records/to-retake"): Entry(lists="Record"),
    ("GET", "/records/to-retake/count"): Entry(lists="Record"),
    ("GET", "/records/to-retake/summary"): Entry(lists="Record"),
    ("GET", "/records/{rec_id}"): Entry(testing=True, admin_reads_testing=True, targets=(_REC,)),
    ("PATCH", "/records/{rec_id}"): Entry(testing=True, targets=(
        _REC, _b("project_id", PROJECT), _b("collection_id", COLLECTION))),
    ("DELETE", "/records/{rec_id}"): Entry(testing=True, targets=(_REC,)),
    # capture_id names the capture the upload joins: the images and manifest lines that carry it.
    ("POST", "/records/{rec_id}/images"): Entry(testing=True, targets=(_REC, _q("capture_id", CAPTURE))),
    ("GET", "/records/{rec_id}/images"): Entry(testing=True, admin_reads_testing=True, targets=(_REC,)),
    ("GET", "/records/images/{img_id}"): Entry(testing=True, admin_reads_testing=True, targets=(_IMG,)),
    ("PATCH", "/records/images/{img_id}"): Entry(testing=True, targets=(_IMG,)),
    ("DELETE", "/records/images/{img_id}"): Entry(testing=True, targets=(_IMG,)),
    ("GET", "/records/images/{img_id}/file"): Entry(testing=True, admin_reads_testing=True, targets=(_IMG,)),
    ("GET", "/records/images/{img_id}/preview"): Entry(testing=True, admin_reads_testing=True, targets=(_IMG,)),
    ("GET", "/records/images/{img_id}/thumbnail"): Entry(testing=True, admin_reads_testing=True,
                                                         targets=(_IMG,)),
    ("GET", "/records/images/{img_id}/reduced"): Entry(testing=True, admin_reads_testing=True, targets=(_IMG,)),
    # A freed image's full size for a day (app.core.full_size_fetch). A testing volume has no
    # offsite copy, so the testing account starts no fetch; it may read that it has none.
    ("GET", "/records/images/{img_id}/full-size"): Entry(testing=True, admin_reads_testing=True, targets=(_IMG,)),
    ("POST", "/records/images/{img_id}/full-size"): Entry(targets=(_IMG,)),
    ("GET", "/records/images/{img_id}/full-size/file"): Entry(testing=True, admin_reads_testing=True,
                                                              targets=(_IMG,)),
    ("GET", "/records/{rec_id}/annotations"): Entry(testing=True, admin_reads_testing=True, targets=(_REC,)),
    ("POST", "/records/{rec_id}/annotations"): Entry(targets=(_REC,)),
    ("DELETE", "/records/annotations/{annotation_id}"): Entry(targets=(_p("annotation_id", ANNOTATION),)),
    ("PATCH", "/records/{rec_id}/status"): Entry(targets=(_REC,)),
    ("POST", "/records/bulk-status"): Entry(targets=(_b("record_ids", RECORD_LIST),)),
    ("POST", "/records/{rec_id}/reject"): Entry(targets=(_REC,)),
    ("POST", "/records/{rec_id}/missing-page"): Entry(testing=True, targets=(_REC,)),
    ("POST", "/records/{rec_id}/close-missing"): Entry(testing=True, targets=(_REC,)),
    ("GET", "/records/{rec_id}/rejections"): Entry(testing=True, admin_reads_testing=True, targets=(_REC,)),

    # Cameras. The testing account reads them and captures with them; it
    # changes nothing of their configuration.
    # Quick-scan-only account: the live panes and the set-up check of its screen read these four; the
    # first three answer it named fields only (app.api.cameras).
    ("GET", "/cameras/devices"): Entry(testing=True, quick_scan=True),
    ("GET", "/cameras/setup"): Entry(testing=True, quick_scan=True),
    ("PUT", "/cameras/roles"): Entry(),
    ("POST", "/cameras/rescan"): Entry(),
    ("POST", "/cameras/side/{camera_index}"): Entry(),
    ("GET", "/cameras/capabilities"): Entry(testing=True, quick_scan=True),
    ("GET", "/cameras/preview/{camera_index}"): Entry(testing=True, quick_scan=True),
    ("DELETE", "/cameras/preview/tmp"): Entry(),
    ("GET", "/cameras/focus/{camera_index}"): Entry(testing=True),
    ("POST", "/cameras/focus/{camera_index}"): Entry(),
    ("POST", "/cameras/focus-lock/{camera_index}"): Entry(),
    ("DELETE", "/cameras/focus-lock/{camera_index}"): Entry(),
    ("POST", "/cameras/settings/{camera_index}"): Entry(),
    ("POST", "/cameras/test-capture/{camera_index}"): Entry(testing=True),
    # The alignment card (NEH-462): the recorded alignment is read by
    # everyone, the camera check's reading is anyone's who may take test
    # captures, and the set-up step, which records, is an administrator's.
    ("GET", "/cameras/alignment"): Entry(testing=True),
    ("POST", "/cameras/alignment-check/{camera_index}"): Entry(testing=True),
    ("POST", "/cameras/alignment/{camera_index}"): Entry(),
    ("POST", "/cameras/capture"): Entry(testing=True, targets=(
        _b("project_name", PROJECT_NAME), _b("record_id", RECORD), _b("collection_id", COLLECTION))),
    ("POST", "/cameras/capture/dual"): Entry(testing=True, targets=(
        _b("project_name", PROJECT_NAME), _b("record_id", RECORD), _b("collection_id", COLLECTION),
        _b("after_record_id", RECORD))),
    # The answer is the stored capture's only when its record is in the caller's space; 404 otherwise.
    ("GET", "/cameras/capture-requests/{client_capture_id}"): Entry(testing=True),
    # A volume's focal length notice (app.core.focal_length), testing volumes included.
    ("GET", "/cameras/focal-length-notice"): Entry(testing=True, admin_reads_testing=True,
                                                    targets=(_q("collection_id", COLLECTION),)),
    ("POST", "/cameras/focal-length-notice/dismiss"): Entry(testing=True, admin_reads_testing=True,
                                                            targets=(_b("collection_id", COLLECTION),)),
    ("POST", "/cameras/calibrate"): Entry(),
    ("POST", "/cameras/calibrate/white-balance"): Entry(),
    ("POST", "/cameras/calibrate/white-balance/manual"): Entry(),
    # The unit's exposure (NEH-346, app.core.unit_exposure).
    ("GET", "/cameras/exposure"): Entry(),
    ("PUT", "/cameras/exposure"): Entry(),
    ("GET", "/cameras/dslr/{camera_index}/settings"): Entry(testing=True),
    ("PUT", "/cameras/dslr/{camera_index}/settings"): Entry(),
    ("PUT", "/cameras/{camera_index}/orientation"): Entry(),
    # The camera settings rows: each belongs to one image (record_image_id).
    ("POST", "/cameras/"): Entry(targets=(_b("record_image_id", IMAGE),)),
    ("GET", "/cameras/"): Entry(lists="CameraSettings"),
    ("GET", "/cameras/{id}"): Entry(targets=(_CAM_SETTINGS,)),
    ("PUT", "/cameras/settings/{id}"): Entry(targets=(_CAM_SETTINGS,)),
    ("DELETE", "/cameras/settings/{id}"): Entry(targets=(_CAM_SETTINGS,)),

    # Projects.
    ("POST", "/projects/"): Entry(testing=True),
    ("GET", "/projects/"): Entry(testing=True, lists="Project"),
    ("GET", "/projects/{project_id}"): Entry(testing=True, admin_reads_testing=True, targets=(_PROJ,)),
    # Places a record in a project outside every volume, which a testing record never is.
    ("POST", "/projects/{project_id}/add_record/{rec_id}"): Entry(targets=(_PROJ, _REC)),
    ("POST", "/projects/{project_id}/remove_record/{rec_id}"): Entry(targets=(_PROJ, _REC)),
    ("PUT", "/projects/{project_id}"): Entry(testing=True, targets=(_PROJ,)),
    ("POST", "/projects/{project_id}/move-collections"): Entry(testing=True, targets=(
        _PROJ, _b("target_project_id", PROJECT))),
    ("DELETE", "/projects/{project_id}"): Entry(testing=True, targets=(_PROJ,)),
    ("POST", "/projects/{project_id}/initialize"): Entry(targets=(_PROJ,)),
    ("GET", "/projects/{project_id}/records"): Entry(testing=True, admin_reads_testing=True, targets=(_PROJ,)),
    ("GET", "/projects/{project_id}/members"): Entry(targets=(_PROJ,)),
    ("POST", "/projects/{project_id}/members"): Entry(targets=(_PROJ,)),
    ("DELETE", "/projects/{project_id}/members/{user_id}"): Entry(targets=(_PROJ,)),

    # Volumes.
    ("POST", "/collections/"): Entry(testing=True, targets=(
        _b("project_id", PROJECT), _b("parent_collection_id", COLLECTION))),
    ("GET", "/collections/"): Entry(testing=True, lists="Collection", targets=(
        _q("project_id", PROJECT), _q("parent_collection_id", COLLECTION))),
    ("GET", "/collections/count"): Entry(testing=True, lists="Collection", targets=(
        _q("project_id", PROJECT), _q("parent_collection_id", COLLECTION))),
    ("GET", "/collections/to-send"): Entry(lists="Collection"),
    ("GET", "/collections/{collection_id}"): Entry(testing=True, admin_reads_testing=True, targets=(_COL,)),
    ("GET", "/collections/{collection_id}/offsite"): Entry(targets=(_COL,)),
    ("POST", "/collections/{collection_id}/release-from-unit"): Entry(targets=(_COL,)),
    ("POST", "/collections/{collection_id}/keep-on-unit"): Entry(targets=(_COL,)),
    ("GET", "/collections/{collection_id}/offsite/free"): Entry(targets=(_COL,)),
    ("POST", "/collections/{collection_id}/offsite/free"): Entry(targets=(_COL,)),
    ("POST", "/collections/{collection_id}/offsite/restore"): Entry(targets=(_COL,)),
    ("GET", "/collections/{collection_id}/offsite/jobs/{job_id}"): Entry(targets=(_COL,)),
    ("GET", "/collections/{collection_id}/capture-manifest"): Entry(targets=(_COL,)),
    # Colour card shots (app.core.colour_card): a testing volume answers as not enabled.
    ("GET", "/collections/{collection_id}/colour-card"): Entry(testing=True, admin_reads_testing=True,
                                                               targets=(_COL,)),
    ("POST", "/collections/{collection_id}/colour-card/sets"): Entry(testing=True, admin_reads_testing=True,
                                                                     targets=(_COL,)),
    ("POST", "/collections/{collection_id}/colour-card/sets/{set_id}/shots"): Entry(
        testing=True, admin_reads_testing=True, targets=(_COL,)),
    ("POST", "/collections/{collection_id}/colour-card/sets/{set_id}/complete"): Entry(
        testing=True, admin_reads_testing=True, targets=(_COL,)),
    ("POST", "/collections/{collection_id}/colour-card/skip"): Entry(testing=True, admin_reads_testing=True,
                                                                     targets=(_COL,)),
    ("GET", "/collections/{collection_id}/colour-card/shots/{shot_id}/preview"): Entry(
        testing=True, admin_reads_testing=True, targets=(_COL,)),
    ("GET", "/collections/{collection_id}/hierarchy"): Entry(testing=True, admin_reads_testing=True,
                                                            targets=(_COL,)),
    ("PATCH", "/collections/{collection_id}"): Entry(testing=True, targets=(
        _COL, _b("parent_collection_id", COLLECTION))),
    ("POST", "/collections/{collection_id}/move-records"): Entry(testing=True, targets=(
        _COL, _q("target_collection_id", COLLECTION))),
    ("DELETE", "/collections/{collection_id}"): Entry(testing=True, targets=(_COL,)),
    ("PATCH", "/collections/{collection_id}/records/reorder"): Entry(testing=True, targets=(
        _COL, _b("ordered_ids", RECORD_LIST))),
    ("POST", "/collections/{collection_id}/records/missing-opening"): Entry(testing=True, targets=(
        _COL, _b("afterRecordId", RECORD))),
    ("POST", "/collections/{collection_id}/images/renumber"): Entry(testing=True, targets=(_COL,)),
    ("POST", "/collections/{collection_id}/promote"): Entry(targets=(_COL,)),
    ("POST", "/collections/{collection_id}/take-back"): Entry(targets=(_COL,)),
    ("GET", "/collections/{collection_id}/exchange-pages"): Entry(targets=(_COL,)),
    ("POST", "/collections/{collection_id}/exchange-pages"): Entry(targets=(_COL,)),
    ("GET", "/collections/{collection_id}/status-changes"): Entry(testing=True, admin_reads_testing=True,
                                                                 targets=(_COL,)),
    # The export bags approved records only, and no route takes a testing
    # record to approved: no one exports a testing volume.
    ("POST", "/collections/{collection_id}/export"): Entry(targets=(_COL,)),
    ("GET", "/collections/{collection_id}/export/status/{job_id}"): Entry(targets=(_COL,)),
    ("GET", "/collections/{collection_id}/export/download"): Entry(targets=(_COL,)),
    # The adoption of a hand-made volume's captures into the volume Fisqua assigned: real work only,
    # both volumes. A testing volume is answered 404 here, and the plan refuses one besides
    # (app.core.adopt_captures, `source_testing_volume`, `target_testing_volume`).
    ("GET", "/collections/{source_id}/adopt-into/{target_id}"): Entry(targets=(
        _p("source_id", COLLECTION), _p("target_id", COLLECTION))),
    ("POST", "/collections/{source_id}/adopt-into/{target_id}"): Entry(targets=(
        _p("source_id", COLLECTION), _p("target_id", COLLECTION))),
    # The copy of a testing volume to a USB drive: the testing account and administrators,
    # who may name a testing volume here; the handler refuses a real volume to both.
    ("POST", "/collections/{collection_id}/usb-copy"): Entry(testing=True, admin_reads_testing=True,
                                                            targets=(_COL,)),
    ("GET", "/collections/{collection_id}/usb-copy/status/{job_id}"): Entry(
        testing=True, admin_reads_testing=True, targets=(_COL,)),

    # Sessions and users.
    ("GET", "/auth/setup/status"): PUBLIC,
    ("POST", "/auth/register"): PUBLIC,
    ("POST", "/auth/login"): PUBLIC,
    ("POST", "/auth/logout"): PUBLIC,
    ("POST", "/auth/refresh"): PUBLIC,
    ("POST", "/auth/password-reset"): PUBLIC,
    ("GET", "/auth/users"): Entry(),
    ("GET", "/auth/users/{user_id}"): Entry(),
    ("PATCH", "/auth/users/{user_id}/role"): Entry(),
    ("PATCH", "/auth/users/{user_id}/active"): Entry(),
    # An administrator switches quick scan on or off for an administrator or an operator.
    ("PATCH", "/auth/users/{user_id}/quick-scan"): Entry(),
    # An administrator gives another user a new password. The testing
    # account's is set through /system/testing only, and a user id names
    # no material.
    ("PUT", "/auth/users/{user_id}/password"): Entry(),
    ("DELETE", "/auth/users/{user_id}"): Entry(),
    # Quick-scan-only account: its own profile and its own language.
    ("GET", "/users/me"): Entry(testing=True, quick_scan=True),
    # The user's own language: a personal preference that names no material.
    ("PUT", "/users/me/language"): Entry(testing=True, quick_scan=True),

    # The unit.
    ("GET", "/system/logs"): Entry(),
    ("GET", "/system/integrity"): Entry(),
    ("GET", "/system/temperature"): Entry(testing=True),
    ("GET", "/system/catalogue-backup"): Entry(),
    # Quick-scan-only account: the capture key, in an answer of named keys (app.api.system.get_unit).
    ("GET", "/system/unit"): Entry(testing=True, quick_scan=True),
    ("PUT", "/system/unit"): Entry(),
    # Admin and operator; not the testing account.
    ("PUT", "/system/unit/capture-key"): Entry(),
    # Read by every role and the testing account; set by an admin.
    ("GET", "/system/timezone"): Entry(testing=True),
    ("PUT", "/system/timezone"): Entry(),
    ("GET", "/system/testing"): Entry(),
    ("PUT", "/system/testing"): Entry(),
    ("PATCH", "/system/testing/account"): Entry(),
    ("POST", "/system/testing/clear"): Entry(),
    # The USB drives a testing volume can be copied to.
    ("GET", "/system/testing/usb"): Entry(testing=True),
    # The offsite keys adoptions retired. A testing volume has no offsite key, so none is listed.
    ("GET", "/system/offsite/retired-keys"): Entry(),
    ("GET", "/system/offsite"): Entry(),
    ("POST", "/system/offsite"): Entry(),
    ("GET", "/system/offsite/template"): Entry(),
    ("POST", "/system/offsite/import"): Entry(),
    # A run of the offsite image upload now; the testing account starts none.
    ("POST", "/system/offsite/upload-run"): Entry(),
    # An unfinished adoption of captures and its repair (app.core.adopt_repair). A testing volume is never adopted.
    ("GET", "/system/adoption"): Entry(),
    ("POST", "/system/adoption/repair"): Entry(),
    # The outcome of an adoption a client named with its own id (app.core.adoption_requests).
    ("GET", "/system/adoption/requests/{request_id}"): Entry(),
    ("GET", "/system/pairing"): Entry(),
    ("POST", "/system/pairing"): Entry(),
    ("POST", "/system/pairing/renew"): Entry(),
    ("DELETE", "/system/pairing"): Entry(),
    ("GET", "/system/storage"): Entry(),
    # The real volumes that can be freed; the handler leaves testing volumes out.
    ("GET", "/system/storage/freeable"): Entry(),
    ("GET", "/system/storage/devices"): Entry(),
    ("POST", "/system/storage/mount"): Entry(),
    ("DELETE", "/system/storage/mount"): Entry(),
    ("POST", "/system/storage/activate"): Entry(),
    ("DELETE", "/system/storage/activate"): Entry(),
    ("POST", "/system/power"): Entry(testing=True),
    ("GET", "/system/camera-kind"): Entry(testing=True),
    ("PUT", "/system/camera-kind"): Entry(),
    ("DELETE", "/system/camera-kind"): Entry(),

    # Activity totals.
    ("GET", "/activity/collections"): Entry(lists="Collection", targets=(_q("project_id", PROJECT),)),
    ("GET", "/activity/daily"): Entry(lists="RecordImage"),

    # Digitisation lists. The listing joins each item to the volume with its stem.
    ("POST", "/imports/digitisation-list"): Entry(),
    ("GET", "/imports/digitisation-lists"): Entry(lists="Collection"),
    ("PUT", "/imports/digitisation-lists/{list_id}/items/{position}/done"): Entry(),
    ("GET", "/imports/digitisation-list/{list_id}/report"): Entry(),

    ("GET", "/fisqua/descriptions"): Entry(),

    # The network.
    # Quick-scan-only account: the unit's name and addresses, in a reduced answer (app.api.network.get_status).
    ("GET", "/network/status"): Entry(testing=True, quick_scan=True),
    ("GET", "/network/wifi"): Entry(testing=True),
    ("GET", "/network/wifi/join"): Entry(testing=True),
    ("POST", "/network/wifi/join"): Entry(),
    ("DELETE", "/network/wifi/saved/{uuid}"): Entry(),
    ("GET", "/network/tailscale"): Entry(testing=True),

    # Quick scan (app.api.quick_scan). Its pictures are no material of
    # either space; every handler answers 404 for a session that is not the
    # caller's. Quick-scan-only account: every route here (QUICK_SCAN).
    ("GET", "/quick-scan/session"): QUICK_SCAN,
    ("POST", "/quick-scan/session"): QUICK_SCAN,
    ("POST", "/quick-scan/sessions/{session_id}/capture"): QUICK_SCAN,
    ("GET", "/quick-scan/sessions/{session_id}/images/{seq}/thumbnail"): QUICK_SCAN,
    ("GET", "/quick-scan/sessions/{session_id}/images/{seq}/file"): QUICK_SCAN,
    ("DELETE", "/quick-scan/sessions/{session_id}/images/{seq}"): QUICK_SCAN,
    ("GET", "/quick-scan/sessions/{session_id}/download"): QUICK_SCAN,
    ("POST", "/quick-scan/sessions/{session_id}/collected"): QUICK_SCAN,
    ("POST", "/quick-scan/sessions/{session_id}/discard"): QUICK_SCAN,
    ("POST", "/quick-scan/session/finish"): QUICK_SCAN,
    # The copy of one's own pictures to a USB drive on the unit (app.core.usb_copy):
    # the drive list and the status are answers of named fields only.
    ("GET", "/quick-scan/usb-drives"): QUICK_SCAN,
    ("POST", "/quick-scan/sessions/{session_id}/usb-copy"): QUICK_SCAN,
    ("GET", "/quick-scan/sessions/{session_id}/usb-copy/status/{job_id}"): QUICK_SCAN,
    # An administrator releases the cameras a quick scan holds (app.core.camera_hold).
    ("POST", "/quick-scan/hold/release"): Entry(),
    # An administrator's view of everyone's quick scans (app.api.quick_scan_admin): the list, one
    # session's pictures, read only, and its deletion. Neither the quick-scan-only account nor
    # the testing account is admitted.
    ("GET", "/quick-scan/sessions"): Entry(),
    ("GET", "/quick-scan/sessions/{session_id}/admin"): Entry(),
    ("GET", "/quick-scan/sessions/{session_id}/admin/images/{seq}/thumbnail"): Entry(),
    ("GET", "/quick-scan/sessions/{session_id}/admin/images/{seq}/file"): Entry(),
    ("GET", "/quick-scan/sessions/{session_id}/admin/download"): Entry(),
    ("DELETE", "/quick-scan/sessions/{session_id}/admin"): Entry(),
}

for _entry in ROUTES.values():
    for _target in _entry.targets:
        assert _target.where in (PATH, QUERY, BODY) and _target.kind in KINDS, _target


# The application's route objects mapped to their full path templates, built
# from the application on first use and again when a route is not found.
_FULL_PATHS: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def _full_paths(app, rebuild: bool = False) -> dict:
    from fastapi.routing import iter_route_contexts

    paths = None if rebuild else _FULL_PATHS.get(app)
    if paths is None:
        # Keyed by id(): a route object defines __eq__ and is not hashable.
        # Each value holds its route, so no id is reused while the map lives.
        paths = {}
        for context in iter_route_contexts(app.routes):
            paths[id(context.original_route)] = (context.original_route, context.path)
        _FULL_PATHS[app] = paths
    return paths


def route_key(request) -> Optional[Tuple[str, str]]:
    """(method, full path template) of the route that matched `request`, or None when no route matched.

    FastAPI puts the matched route in the scope as the route object its
    router holds, whose `path` lacks the include prefix; the full template
    is the one the application's route contexts give for that object.
    """
    route = request.scope.get("route")
    app = request.scope.get("app")
    if route is None or app is None:
        return None
    found = _full_paths(app).get(id(route))
    if found is None or found[0] is not route:
        found = _full_paths(app, rebuild=True).get(id(route))
    if found is None or found[0] is not route:
        return None
    return request.method.upper(), found[1]


def entry_for(key: Optional[Tuple[str, str]]) -> Optional[Entry]:
    """The table's entry for a (method, path) key, or None when the route has none."""
    if key is None:
        return None
    return ROUTES.get(key)
