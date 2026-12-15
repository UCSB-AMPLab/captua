"""The /volumes router: every volume route, registered in the order the application matches them.

main.py includes `router` under /volumes. The handlers live in sibling
modules, by concern:

* app.api.volumes_create: creating a volume, and the helpers the other
  volume modules share.
* app.api.volumes_read: lists, counts, one volume, its offsite state,
  hierarchy and capture manifest.
* app.api.volumes_update: changing a volume.
* app.api.volumes_offsite: keeping a volume on the unit, adopting captures
  into it, and freeing and restoring it.
* app.api.volumes_records: moving a volume's records, their order, missing
  openings and renumbering.
* app.api.volumes_delete: deleting a volume.
* app.api.volumes_handover: promoting, taking back, exchanging pages and
  the status history.
* app.api.volumes_export: the BagIt export and the copy to a USB drive.
* app.api.volumes_access: the role checks and the routes' logger.

Each handler is registered here with the path, method, response model and
dependencies it is served with. FastAPI matches routes in the order they
were added, and many paths overlap with a parameter (/count and /to-send
before /{volume_id}), so the order of the registrations is the order of
matching.

Tests: python -m pytest tests/unit/test_api.py tests/unit/test_testing_space_access.py

Version: 0.5.0
"""

from fastapi import APIRouter
from typing import List

from app.schemas.volume import AdoptPlanRead, AdoptResultRead, VolumeRead, VolumeWithChildren
from app.schemas.record import RecordListRead, RecordStatusChangeRead
from app.api.volumes_create import create_volume
from app.api.volumes_read import (
    count_volumes, export_capture_manifest, get_volume, get_volume_hierarchy,
    get_volume_offsite_state, list_volumes, list_volumes_to_send,
)
from app.api.volumes_update import update_volume
from app.api.volumes_offsite import (
    adopt_into, free_volume, keep_volume_on_unit, offsite_job_status, plan_adopt_into,
    plan_free_volume, release_volume_from_unit, restore_volume,
)
from app.api.volumes_records import (
    mark_missing_openings, move_volume_records, renumber_images, set_record_order,
)
from app.api.volumes_delete import delete_volume
from app.api.volumes_handover import (
    exchange_pages, list_volume_status_changes, plan_exchange_pages, promote_volume,
    take_back_volume,
)
from app.api.volumes_export import (
    download_volume_export, export_status, export_volume_bagit, start_usb_copy, usb_copy_status,
)

router = APIRouter()

router.post("/", response_model=VolumeRead, status_code=201)(create_volume)
router.get("/", response_model=List[VolumeRead])(list_volumes)
router.get("/count")(count_volumes)
# Declared before /{volume_id}, which would otherwise take "to-send" for an id.
router.get("/to-send")(list_volumes_to_send)
router.get("/{volume_id}", response_model=VolumeRead)(get_volume)
router.get("/{volume_id}/offsite")(get_volume_offsite_state)
router.post("/{volume_id}/release-from-unit")(release_volume_from_unit)
router.post("/{volume_id}/keep-on-unit")(keep_volume_on_unit)
router.get("/{source_id}/adopt-into/{target_id}", response_model=AdoptPlanRead)(plan_adopt_into)
router.post("/{source_id}/adopt-into/{target_id}", response_model=AdoptResultRead)(adopt_into)
router.get("/{volume_id}/offsite/free")(plan_free_volume)
router.post("/{volume_id}/offsite/free", status_code=202)(free_volume)
router.post("/{volume_id}/offsite/restore", status_code=202)(restore_volume)
router.get("/{volume_id}/offsite/jobs/{job_id}")(offsite_job_status)
router.get("/{volume_id}/capture-manifest")(export_capture_manifest)
router.get("/{volume_id}/hierarchy", response_model=VolumeWithChildren)(get_volume_hierarchy)
router.patch("/{volume_id}", response_model=VolumeRead)(update_volume)
router.post("/{volume_id}/move-records", status_code=200)(move_volume_records)
router.delete("/{volume_id}", status_code=204)(delete_volume)
router.patch("/{volume_id}/records/reorder", status_code=200)(set_record_order)
router.post("/{volume_id}/records/missing-opening", response_model=List[RecordListRead])(mark_missing_openings)
router.post("/{volume_id}/images/renumber", status_code=200)(renumber_images)
router.post("/{volume_id}/promote", status_code=200)(promote_volume)
router.post("/{volume_id}/take-back", status_code=200)(take_back_volume)
router.get("/{volume_id}/exchange-pages")(plan_exchange_pages)
router.post("/{volume_id}/exchange-pages", status_code=200)(exchange_pages)
router.get("/{volume_id}/status-changes", response_model=List[RecordStatusChangeRead])(list_volume_status_changes)
router.post("/{volume_id}/export", status_code=202)(export_volume_bagit)
router.get("/{volume_id}/export/status/{job_id}")(export_status)
router.post("/{volume_id}/usb-copy", status_code=202)(start_usb_copy)
router.get("/{volume_id}/usb-copy/status/{job_id}")(usb_copy_status)
router.get("/{volume_id}/export/download")(download_volume_export)
