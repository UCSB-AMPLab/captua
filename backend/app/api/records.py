"""The /records router: every record route, registered in the order the application matches them.

main.py includes `router` under /records. This module holds the router and
the annotation routes (GET and POST /{rec_id}/annotations, DELETE
/annotations/{annotation_id}). The other handlers live in sibling modules,
by concern:

* app.api.records_crud: creating, listing, reading, changing and deleting
  records, and the records to retake.
* app.api.records_images: the upload and a record's images.
* app.api.records_media: an image's master, preview, thumbnail, reduced
  preview and full size.
* app.api.records_status: a record under its lock, status changes,
  rejection and missing pages.
* app.api.records_unlink: the files a delete removes after its commit.
* app.api.records_access: the role checks and the routes' logger.

Each handler is registered here with the path, method, response model and
dependencies it is served with. FastAPI matches routes in the order they
were added, and several paths overlap with a parameter (/count and
/{rec_id}, /images/... and /{rec_id}/...), so the order of the
registrations is the order of matching.

Tests: python -m pytest tests/unit/test_api.py tests/unit/test_annotation_delete_creator_check.py

Version: 0.5.0
"""

from fastapi import APIRouter, Depends, HTTPException
from typing import List
from sqlalchemy.orm import Session

from app.api.deps import get_db_dependency

from app.models.record import Record, RecordAnnotation
from app.models.user import User
from app.schemas.record import (
	RecordListRead, RecordRead, RecordImageRead, RecordAnnotationCreate, RecordAnnotationRead,
	RecordRejectionRead, RecordToRetake,
)
from app.core.audit import log_event
from app.api.records_access import allow_read_only
from app.api.records_status import (
	bulk_update_status, close_missing_record, list_record_rejections, mark_record_missing_page,
	reject_record, update_record_status,
)
from app.api.records_crud import (
	count_records, count_records_to_retake, create_record, delete_record, get_record, list_records,
	list_records_to_retake, summarise_records_to_retake, update_record,
)
from app.api.records_images import (
	add_image_to_record, delete_image, get_image, list_record_images, update_image,
)
from app.api.records_media import (
	download_image_file, fetch_image_full_size, get_image_full_size_file, get_image_full_size_status,
	get_image_preview, get_image_reduced_preview, get_image_thumbnail,
)

router = APIRouter()


router.post("/", response_model=RecordRead)(create_record)
router.get("/", response_model=List[RecordListRead])(list_records)
router.get("/count")(count_records)
router.get("/to-retake", response_model=List[RecordToRetake])(list_records_to_retake)
router.get("/to-retake/count")(count_records_to_retake)
router.get("/to-retake/summary")(summarise_records_to_retake)
router.get("/{rec_id}", response_model=RecordRead)(get_record)
router.patch("/{rec_id}", response_model=RecordRead)(update_record)
router.delete("/{rec_id}")(delete_record)
router.post("/{rec_id}/images", response_model=RecordImageRead)(add_image_to_record)
router.get("/{rec_id}/images", response_model=List[RecordImageRead])(list_record_images)
router.get("/images/{img_id}", response_model=RecordImageRead)(get_image)
router.patch("/images/{img_id}", response_model=RecordImageRead)(update_image)
router.delete("/images/{img_id}")(delete_image)
router.get("/images/{img_id}/file")(download_image_file)
router.get("/images/{img_id}/preview")(get_image_preview)
router.get("/images/{img_id}/thumbnail")(get_image_thumbnail)
router.get("/images/{img_id}/reduced")(get_image_reduced_preview)
router.get("/images/{img_id}/full-size")(get_image_full_size_status)
router.post("/images/{img_id}/full-size", status_code=202)(fetch_image_full_size)
router.get("/images/{img_id}/full-size/file")(get_image_full_size_file)


# ==============================================================================
# Annotation endpoints (QA "Anotaciones" tab: flagged errors + notes)
# ==============================================================================

@router.get("/{rec_id}/annotations", response_model=List[RecordAnnotationRead])
def list_record_annotations(
	rec_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""List all annotations for a record, newest first."""
	rec = db.query(Record).filter(Record.id == rec_id).first()
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")

	annotations = (
		db.query(RecordAnnotation)
		.filter(RecordAnnotation.record_id == rec_id)
		.order_by(RecordAnnotation.created_at.desc())
		.all()
	)
	return [RecordAnnotationRead.model_validate(a) for a in annotations]


@router.post("/{rec_id}/annotations", response_model=RecordAnnotationRead)
def create_record_annotation(
	rec_id: int,
	payload: RecordAnnotationCreate,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""Add an annotation (flagged error and/or note) to a record."""
	rec = db.query(Record).filter(Record.id == rec_id).first()
	if not rec:
		raise HTTPException(status_code=404, detail="Record not found")

	annotation = RecordAnnotation(
		record_id=rec_id,
		error_types=payload.error_types,
		note=payload.note,
		created_by=current_user.username,
	)
	db.add(annotation)
	db.commit()
	db.refresh(annotation)
	return RecordAnnotationRead.model_validate(annotation)


@router.delete("/annotations/{annotation_id}")
def delete_record_annotation(
	annotation_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""Delete a single annotation.

	Operators and reviewers may only delete annotations they created; admins
	may delete any. If created_by is NULL (legacy row with no owner recorded),
	ownership cannot be enforced, so the delete is allowed.
	"""
	annotation = db.query(RecordAnnotation).filter(RecordAnnotation.id == annotation_id).first()
	if not annotation:
		raise HTTPException(status_code=404, detail="Annotation not found")

	if (
		annotation.created_by
		and annotation.created_by != current_user.username
		and current_user.role != "admin"
	):
		raise HTTPException(
			status_code=403,
			detail="Only the annotation's creator or an admin can delete it"
		)

	record_id = annotation.record_id
	db.delete(annotation)
	db.commit()
	log_event(db, level="INFO", category="activity", action="annotation_deleted",
	          actor=current_user.username, subject=f"record {record_id} annotation {annotation_id}")
	return {"detail": "Annotation deleted"}


router.patch("/{rec_id}/status", response_model=RecordRead)(update_record_status)
router.post("/bulk-status", response_model=List[RecordListRead])(bulk_update_status)
router.post("/{rec_id}/reject", response_model=RecordRead)(reject_record)
router.post("/{rec_id}/missing-page", response_model=RecordRead)(mark_record_missing_page)
router.post("/{rec_id}/close-missing", response_model=RecordRead)(close_missing_record)
router.get("/{rec_id}/rejections", response_model=List[RecordRejectionRead])(list_record_rejections)
