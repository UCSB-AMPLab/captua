"""The /records routes that serve an image's files: the master, its preview, thumbnail, reduced preview and full size.

GET /images/{img_id}/file, /preview, /thumbnail and /reduced, and GET and
POST /images/{img_id}/full-size with GET /images/{img_id}/full-size/file.

The handlers are registered on the router in app.api.records, in the order
the application matches them; this module has no router of its own.

Tests: python -m pytest tests/unit/test_image_file_and_preview.py tests/unit/test_reduced_preview.py
tests/unit/test_full_size_fetch.py

Version: 0.5.0
"""

from fastapi import Depends, HTTPException
from fastapi.responses import FileResponse
from typing import Optional
from sqlalchemy.orm import Session
from pathlib import Path

from app.api.deps import get_db_dependency

from app.models.record import RecordImage
from app.models.user import User
from app.core.paths import RAW_MEDIA_TYPES, is_raw_suffix, preview_sidecar_of, resolve_within_storage
from app.core.thumbnail import generate_thumbnail
from app.core.storage_override import refuse_writes_under_unusable_root
from app.api.records_access import allow_contributor, allow_read_only, logger


# Masters whose bytes a browser cannot display are recognised by
# `is_raw_suffix` (app/core/paths.py); the RAW backend writes a
# `<stem>_preview.jpg` sidecar for each one, where preview_sidecar_of places it
# (capture/backends/gphoto2_ptp_session.py).

# Masters a browser displays as they are, so they are their own preview.
_BROWSER_DISPLAYABLE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


# Content-Type for the stored master. A .cr2 or .dng carries its type from
# app.core.paths.RAW_MEDIA_TYPES, the one its capture record names; the
# other RAW suffixes have no registered type and go out as
# application/octet-stream, which every client saves as a file.
_MASTER_MEDIA_TYPES = {
	"jpg": "image/jpeg",
	"jpeg": "image/jpeg",
	"png": "image/png",
	"tiff": "image/tiff",
	"tif": "image/tiff",
	"webp": "image/webp",
	**{suffix.lstrip("."): media_type for suffix, media_type in RAW_MEDIA_TYPES.items()},
}


def _freed(db: Session, img: RecordImage, kind: str) -> HTTPException:
	"""410 for a file freed from the card (app.core.offsite_free), with its object key.

	410 Gone and not 404: the file was removed on purpose and is stored
	offsite, and a client must never read it as lost (NEH-248). Not a 409
	either: nothing the client can change in this request would make the
	file servable; an admin's restore of the volume does.
	"""
	from app.core.offsite_free import freed_detail

	return HTTPException(status_code=410, detail=freed_detail(db, img, kind))


def _image_row(db: Session, img_id: int) -> tuple[RecordImage, Path]:
	"""The image row and its master's resolved path (which may not exist), or a 404.

	A master whose stored path escapes the storage roots is reported as not
	found, the same as a missing file.
	"""
	img = db.query(RecordImage).filter(RecordImage.id == img_id).first()
	if not img:
		raise HTTPException(status_code=404, detail="Image not found")
	if not img.file_path:
		raise HTTPException(status_code=404, detail="Image has no associated file")
	file_path = resolve_within_storage(img.file_path)
	if file_path is None:
		raise HTTPException(status_code=404, detail="File not found on disk")
	return img, file_path


def _stored_master(db: Session, img_id: int) -> tuple[RecordImage, Path]:
	"""The image row and its master's resolved path, a 410 for a freed master, or a 404."""
	img, file_path = _image_row(db, img_id)
	if img.master_freed_at is not None:
		raise _freed(db, img, "capture")
	if not file_path.exists():
		raise HTTPException(status_code=404, detail="File not found on disk")
	return img, file_path


def _raw_preview_sidecar(master: Path) -> Optional[Path]:
	"""A RAW master's `_preview.jpg` sidecar, if it exists inside the storage roots.

	Returns None for a master that is not RAW, and for a sidecar that is
	missing or (through a symlink) resolves outside the storage roots.
	"""
	if not is_raw_suffix(master):
		return None
	sidecar = resolve_within_storage(str(preview_sidecar_of(master)))
	if sidecar is None or not sidecar.is_file():
		return None
	return sidecar


def download_image_file(
	img_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""Download the stored master, unchanged, under its own filename.

	A RAW master is sent as RAW bytes. Use `/images/{img_id}/preview` for
	something a browser can display.
	"""
	img, file_path = _stored_master(db, img_id)
	ext = file_path.suffix.lstrip(".").lower()
	media_type = _MASTER_MEDIA_TYPES.get(ext, "application/octet-stream")
	return FileResponse(
		path=file_path,
		filename=img.filename,
		media_type=media_type
	)


def get_image_preview(
	img_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""A browser-displayable image of the capture, sent inline.

	A JPEG, PNG or WebP master is its own preview. A RAW master is shown
	through its `_preview.jpg` sidecar, also when the master itself was
	freed from the card. Anything else (TIFF, a RAW master without a
	sidecar) is a 404: this endpoint never sends RAW bytes. A freed file is
	a 410 with its object key.
	"""
	img, file_path = _image_row(db, img_id)
	suffix = file_path.suffix.lower()

	if is_raw_suffix(file_path):
		if img.preview_freed_at is not None:
			raise _freed(db, img, "preview")
		if img.master_freed_at is None and not file_path.exists():
			raise HTTPException(status_code=404, detail="File not found on disk")
	else:
		img, file_path = _stored_master(db, img_id)

	if suffix in _BROWSER_DISPLAYABLE_SUFFIXES:
		ext = suffix.lstrip(".")
		return FileResponse(
			path=file_path,
			filename=img.filename,
			media_type=_MASTER_MEDIA_TYPES[ext],
			content_disposition_type="inline",
		)

	if is_raw_suffix(file_path):
		sidecar = _raw_preview_sidecar(file_path)
		if sidecar is None:
			raise HTTPException(
				status_code=404,
				detail="No JPEG preview exists for this RAW image",
			)
		return FileResponse(
			path=sidecar,
			filename=preview_sidecar_of(Path(img.filename)).name,
			media_type="image/jpeg",
			content_disposition_type="inline",
		)

	raise HTTPException(
		status_code=404,
		detail=f"No browser-displayable preview for {suffix or 'this'} images",
	)


def get_image_thumbnail(
	img_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""Download the thumbnail for an image. Generates it on demand if missing.

	For a RAW master the thumbnail is generated from its `_preview.jpg`
	sidecar when one exists, as capture does. Freeing keeps thumbnails; one
	that is missing for an image whose source was freed is a 410.
	"""
	img = db.query(RecordImage).filter(RecordImage.id == img_id).first()
	if not img:
		raise HTTPException(status_code=404, detail="Image not found")

	# If the thumbnail is missing, deleted, or outside storage, regenerate it from the source
	thumbnail_path = resolve_within_storage(img.thumbnail_path)
	if thumbnail_path is None or not thumbnail_path.exists():
		if not img.file_path:
			raise HTTPException(status_code=404, detail="Image has no source file for thumbnail generation")
		source_path = resolve_within_storage(img.file_path)
		# A RAW master's thumbnail is made from its preview, never from the
		# RAW (which Pillow cannot read), so a freed preview is a 410 whether
		# or not the master is on the card (a partial free or restore).
		if source_path is not None and is_raw_suffix(source_path) and img.preview_freed_at is not None:
			raise _freed(db, img, "preview")
		sidecar = _raw_preview_sidecar(source_path) if source_path is not None else None
		if source_path is not None and img.master_freed_at is not None and sidecar is None:
			raise _freed(db, img, "capture")
		if source_path is None or not (source_path.exists() or sidecar is not None):
			raise HTTPException(status_code=404, detail="Source image file not found on disk")
		thumb_source = sidecar or source_path
		# The thumbnail is written beside the source. A source under an
		# override root that cannot take writes is refused (503) before the
		# thumbnail's mkdir, rather than writing onto the SD card.
		refuse_writes_under_unusable_root([source_path])
		try:
			# Next to the source's directory: `<stem>/thumbnails/` for a master in
			# `<stem>/captures/`, `.../images/thumbnails/` for one in `.../images/main/`.
			thumbnails_dir = source_path.parent.parent / "thumbnails"
			generated = generate_thumbnail(thumb_source, thumbnails_dir)
			if generated:
				img.thumbnail_path = generated
				db.add(img)
				db.commit()
				thumbnail_path = Path(generated)
		except Exception as e:
			logger.warning(f"On-demand thumbnail generation failed for image {img_id}: {e}")
			raise HTTPException(status_code=500, detail="Failed to generate thumbnail")

	if thumbnail_path is None or not thumbnail_path.exists():
		raise HTTPException(status_code=404, detail="Thumbnail could not be generated")

	return FileResponse(
		path=thumbnail_path,
		filename=f"{Path(img.filename).stem}_thumb.jpg",
		media_type="image/jpeg"
	)


def get_image_reduced_preview(
	img_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""The image's reduced preview, a JPEG whose longer side is 1,600 px, sent inline.

	Made now when it is missing and its source (the master, or a RAW
	master's preview) is on the card (app.core.reduced_preview.ensure). A
	freed image keeps the one made before the free. 404 when there is none:
	an image in the name-based layout, a RAW master without a preview, an
	image freed before reduced previews were made.
	"""
	from app.core import reduced_preview

	img = db.query(RecordImage).filter(RecordImage.id == img_id).first()
	if not img:
		raise HTTPException(status_code=404, detail="Image not found")
	image_id, file_path, filename = img.id, img.file_path, img.filename
	db.commit()
	path = reduced_preview.ensure(image_id, file_path)
	if path is None:
		raise HTTPException(status_code=404, detail="No reduced preview exists for this image")
	return FileResponse(
		path=path,
		filename=f"{Path(filename).stem}_1600.jpg",
		media_type="image/jpeg",
		content_disposition_type="inline",
	)


def _full_size_refused(exc) -> HTTPException:
	return HTTPException(status_code=exc.status_code, detail=exc.as_detail())


def get_image_full_size_status(
	img_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""The temporary full-size file of a freed image (app.core.full_size_fetch): there, being fetched, failed, or none.

	`state` is `ready` (with `fetched_at`, `expires_at` and `bytes`),
	`fetching`, `failed` (with `error`: `code` and `message`) or `none`.
	`can_fetch` says whether this person may start a fetch now, and
	`refusal` why not.
	"""
	from app.core import full_size_fetch

	img = db.query(RecordImage).filter(RecordImage.id == img_id).first()
	if not img:
		raise HTTPException(status_code=404, detail="Image not found")
	return full_size_fetch.status(db, img, current_user.role)


def fetch_image_full_size(
	img_id: int,
	current_user: User = Depends(allow_contributor),
	db: Session = Depends(get_db_dependency)
):
	"""Fetch the full-size file of a freed image from the offsite copy, for 24 hours. Admin and operator.

	The fetch runs in the background; the answer is its status, as GET
	answers it. The file goes to a temporary place outside the volume's
	folder, so the image stays freed. Refused with 409 (`code`) for an image
	whose full-size file is on the card (`on_card`), a format a browser
	cannot show (`not_displayable`), an image with no verified offsite
	object (`not_stored_offsite`), a unit that cannot read the offsite copy
	(`no_read_remote`), offline mode (`off_in_this_mode`), the offsite hold
	(`offsite_held`), and while other fetches run (`busy`); with 507
	`storage_reserve` when the file would leave less free space than the
	storage reserve.
	"""
	from app.core import full_size_fetch

	img = db.query(RecordImage).filter(RecordImage.id == img_id).first()
	if not img:
		raise HTTPException(status_code=404, detail="Image not found")
	try:
		return full_size_fetch.start(db, img, current_user.role, current_user.username)
	except full_size_fetch.FetchRefused as exc:
		raise _full_size_refused(exc)


def get_image_full_size_file(
	img_id: int,
	current_user: User = Depends(allow_read_only),
	db: Session = Depends(get_db_dependency)
):
	"""The temporary full-size file of a freed image, sent inline; 404 when there is none or its 24 hours are over."""
	from app.core import full_size_fetch

	img = db.query(RecordImage).filter(RecordImage.id == img_id).first()
	if not img:
		raise HTTPException(status_code=404, detail="Image not found")
	present = full_size_fetch.temporary_file(db, img)
	filename = img.filename
	db.commit()
	if present is None:
		raise HTTPException(status_code=404, detail="No temporary full-size file exists for this image")
	path = present[0]
	# A RAW image's full-size file is its preview, named as the preview is.
	if is_raw_suffix(Path(filename)):
		filename = preview_sidecar_of(Path(filename)).name
	return FileResponse(
		path=path,
		filename=filename,
		media_type=_MASTER_MEDIA_TYPES.get(path.suffix.lstrip(".").lower(), "image/jpeg"),
		content_disposition_type="inline",
	)
