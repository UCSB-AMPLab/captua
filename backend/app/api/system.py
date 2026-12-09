"""The /system router: every system route, registered in the order the application matches them.

main.py includes `router` under /system. This module holds the router and
the routes that read the unit's state: GET /logs, GET /integrity,
GET /temperature and GET /catalogue-backup. The other handlers live in
sibling modules, by concern:

* app.api.system_unit: the unit's mode, capture key and time zone.
* app.api.system_testing: the testing space and its account.
* app.api.system_storage: drives, mounts, the projects directory and the
  offsite upload run.
* app.api.system_offsite: pairing with Fisqua, the offsite settings and the
  retired keys.
* app.api.system_power: shutting down and restarting.
* app.api.system_adoption: an unfinished adoption and adoption requests.
* app.api.system_camera_kind: the kind of camera the unit drives.
* app.api.system_access: the role checks and the routes' logger.

Each handler is registered here with the path, method, response model and
dependencies it is served with, in the order the routes were added before
the handlers were moved, which is the order of matching.

Tests: python -m pytest tests/unit/test_api.py tests/unit/test_catalogue_backup.py
tests/unit/test_testing_space_access.py

Version: 0.5.0
"""

import re
import subprocess
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_db_dependency
from app.models.system_log import SystemLog
from app.models.user import User
from app.schemas.system_log import SystemLogOut
from app.api.system_access import allow_admin, allow_read_only
from app.api.system_unit import get_timezone, get_unit, put_capture_key, put_timezone, put_unit
from app.api.system_testing import (
    clear_testing, get_testing, list_testing_usb_drives, patch_testing_account, put_testing,
)
from app.api.system_storage import (
    activate_storage, get_storage_info, list_freeable_volumes, list_storage_devices, mount_device,
    reset_storage, start_offsite_upload_run, unmount_device,
)
from app.api.system_offsite import (
    RetiredKeysOut, cancel_pairing, get_offsite_settings, get_offsite_template, get_pairing,
    import_offsite_settings, renew_pairing, retired_offsite_keys, save_offsite_settings,
    start_pairing,
)
from app.api.system_camera_kind import delete_camera_kind, get_camera_kind, put_camera_kind
from app.api.system_power import power_control
from app.api.system_adoption import get_adoption_request, get_unfinished_adoption, repair_unfinished_adoption

router = APIRouter()


@router.get("/logs", response_model=list[SystemLogOut])
def get_system_logs(
    limit:    int            = Query(default=50, ge=1, le=500),
    category: Optional[str] = Query(default=None),
    level:    Optional[str] = Query(default=None),
    current_user: User    = Depends(allow_admin),
    db: Session           = Depends(get_db_dependency),
):
    """Return recent audit log entries, newest first. Admin-only."""
    query = db.query(SystemLog).order_by(SystemLog.created_at.desc())
    if category:
        query = query.filter(SystemLog.category == category)
    if level:
        query = query.filter(SystemLog.level == level)
    return query.limit(limit).all()


@router.get("/integrity")
def integrity_check(
    verify_hashes:  bool = Query(default=True, description="Recompute sha256 and compare against the capture manifest"),
    full: bool = Query(default=False, description="Hash every manifested file. Off by default: a full sweep re-hashes every capture, which is I/O-punishing on a unit holding tens of thousands of images"),
    max_hash_checks: int = Query(default=1000, ge=1, description="Upper bound on files hashed when not running a full sweep; a random sample is taken above this many eligible files"),
    current_user: User = Depends(allow_admin),
    db: Session        = Depends(get_db_dependency),
):
    """Reconcile the database against the image files and the capture manifest.

    Reports images whose files are missing, image files with no row or manifest
    reference, bytes that no longer match the capture-time sha256, and parentless
    records. Read-only and admin-only. Run after an SD re-clone or DB restore.

    Hash verification defaults to a bounded random sample; pass full=true for the
    exhaustive (and much slower) sweep.
    """
    from app.core.integrity import run_integrity_check
    from app.core import audit

    report = run_integrity_check(
        db,
        verify_hashes=verify_hashes,
        max_hash_checks=(None if full else max_hash_checks),
    )
    summary = report["summary"]
    audit.log_event(
        db,
        level="INFO" if summary["ok"] else "WARN",
        category="system",
        action="integrity_check",
        actor=current_user.username,
        detail=(
            f"missing_files={summary['missing_files']} orphan_files={summary['orphan_files']} "
            f"manifest_mismatches={summary['manifest_mismatches']} "
            f"hashes_checked={summary['hashes_checked']}/{summary['hashes_eligible']} "
            f"sampled={summary['hash_sampled']}"
        ),
    )
    return report


@router.get("/temperature")
def get_temperature(current_user: User = Depends(allow_read_only)):
    """Get Raspberry Pi CPU temperature via vcgencmd measure_temp.

    Returns temperature in Celsius, or available=False if vcgencmd is not
    present (e.g. development environment without camera hardware).
    """
    try:
        result = subprocess.run(
            ["vcgencmd", "measure_temp"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        # Output format: temp=47.2'C
        match = re.search(r"temp=([\d.]+)", result.stdout)
        if match:
            temperature = float(match.group(1))
            return {"temperature": temperature, "unit": "C", "available": True}
        return {"temperature": None, "unit": "C", "available": False}
    except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
        return {"temperature": None, "unit": "C", "available": False}


@router.get("/catalogue-backup")
def get_catalogue_backup_state(
    current_user: User = Depends(allow_read_only),
    db: Session      = Depends(get_db_dependency),
):
    """Report when the catalogue was last verified offsite (NEH-249), and the
    image upload's unit-level summary (NEH-227) under `images`.

    Read-only, and deliberately visible to every role that can see the rest of
    the system panel: a backup whose state nobody can see is a backup nobody
    knows has stopped. `last_verified_at` is null on a unit that has never
    completed a verified dump. The Rionegro unit was in that state for the
    six weeks before its card filled.

    `held` is true while the offsite upload hold file exists
    (app.core.offsite_hold): no dump is taken and no image is uploaded until
    it is removed. `hold_file` is its path. Both are under `images` too.

    `enabled`, `images.enabled` and `fisqua.configured` are the
    configuration's answers; `mode_allows`, `images.mode_allows` and
    `fisqua.mode_allows` are the unit mode's (app.core.unit_mode: offsite_on,
    link_on), so the interface can say that a configured unit sends nothing in
    its current mode (NEH-319). The top-level `mode_allows` is false in
    offline mode, where no catalogue dump is taken, so the age of the last
    verified dump says nothing about whether the copy has stopped.
    """
    from app.core import unit_mode
    from app.core.catalogue_backup import is_configured, last_verified_backup
    from app.core.fisqua_outbox_status import unit_fisqua_summary
    from app.core.image_upload_status import unit_upload_summary
    from app.core.offsite_hold import hold_state

    state = last_verified_backup(db)
    return {
        "enabled":          is_configured(),
        "mode_allows":      unit_mode.offsite_on(db),
        "last_verified_at": state["verified_at"] if state else None,
        "object":           state["object"] if state else None,
        "detail":           state["detail"] if state else None,
        **hold_state(),
        # Per-volume counts are on GET /volumes/{id}/offsite.
        "images":           unit_upload_summary(db),
        # Delivery to Fisqua: configured, whether the mode allows the link, environment,
        # the unit-level configuration error while Fisqua refuses the configuration,
        # the last send and poll.
        "fisqua":           unit_fisqua_summary(db),
    }


router.get("/unit")(get_unit)
router.put("/unit")(put_unit)
router.put("/unit/capture-key")(put_capture_key)
router.get("/timezone")(get_timezone)
router.put("/timezone")(put_timezone)
router.get("/testing")(get_testing)
router.put("/testing")(put_testing)
router.patch("/testing/account")(patch_testing_account)
router.post("/testing/clear")(clear_testing)
router.get("/testing/usb")(list_testing_usb_drives)
router.get("/pairing")(get_pairing)
router.post("/pairing")(start_pairing)
router.post("/pairing/renew")(renew_pairing)
router.delete("/pairing")(cancel_pairing)
router.get("/storage")(get_storage_info)
router.get("/storage/freeable")(list_freeable_volumes)
router.post("/offsite/upload-run", status_code=202)(start_offsite_upload_run)
router.get("/storage/devices")(list_storage_devices)
router.post("/storage/mount")(mount_device)
router.delete("/storage/mount")(unmount_device)
router.post("/storage/activate")(activate_storage)
router.delete("/storage/activate")(reset_storage)
router.get("/offsite")(get_offsite_settings)
router.get("/offsite/template")(get_offsite_template)
router.post("/offsite")(save_offsite_settings)
router.post("/offsite/import")(import_offsite_settings)
router.post("/power")(power_control)
router.get("/offsite/retired-keys", response_model=RetiredKeysOut)(retired_offsite_keys)
router.get("/adoption")(get_unfinished_adoption)
router.post("/adoption/repair")(repair_unfinished_adoption)
router.get("/adoption/requests/{request_id}")(get_adoption_request)
router.get("/camera-kind")(get_camera_kind)
router.put("/camera-kind")(put_camera_kind)
router.delete("/camera-kind")(delete_camera_kind)
