"""The files a record or image delete removes, and the order it removes them in (NEH-262, NEH-263).

Lists an image's master, its siblings and thumbnail (_image_files_to_unlink),
and its reduced preview and temporary full-size files
(_derived_files_to_unlink); unlinks them only after the delete commits
(_unlink_after_commit); and builds the delete's JSON body, which names any
file left on disk (_delete_response).

Used by the delete routes in app.api.records_crud and app.api.records_images.

Tests: python -m pytest tests/unit/test_delete_unlinks_after_commit.py tests/unit/test_multiformat_capture.py
tests/unit/test_record_delete_sidecar.py

Version: 0.5.0
"""

from typing import Iterable, List, Optional
from sqlalchemy.orm import Session
from pathlib import Path


from app.models.record import RecordImage
from app.core.paths import (
	is_raw_suffix, preview_sidecar_of, raw_buffer_of, raw_sidecar_of, resolve_within_storage,
	same_file,
)
from app.api.records_access import logger


def _image_files_to_unlink(
	raw_path: Optional[str],
	raw_thumbnail_path: Optional[str],
	sibling_paths: Iterable[Optional[str]] = (),
	db: Optional[Session] = None,
) -> List[Path]:
	"""The files on the card an image row's delete removes: master, `_preview.jpg` and `.raw` sidecars, thumbnail.

	Nothing is unlinked here. The delete handlers call this while they hold the
	record's row lock, commit the row deletion, and only then pass the list to
	`_unlink_after_commit` (NEH-262). Unlinking first would leave, after a failed
	commit, rows pointing at masters that are already gone.

	A RAW capture occupies two files on the card: the master the row points at,
	and a JPEG preview the RAW backend writes as `<stem>_preview.jpg`, beside it
	in the name-based layout and in the volume's `previews/` in the stem layout,
	which is what the review UI and the thumbnail generator can read. Removing
	only the master leaves the preview with nothing referencing it, about 2.3 MB
	per capture; on the Rionegro unit 2,403 such previews hold 5.5 GB of a 115 GB
	card that reached 100% on 2026-10-14 and stopped capture (NEH-257). They also
	make the card unreadable as evidence: a preview with no master and no row
	looks, on the filesystem, exactly like a master that was lost.

	The sidecar's name is derived from the *resolved* path, so it stays inside
	the storage roots `resolve_within_storage` confines the master to; a row
	pointing outside them loses neither file. The name is the whole rule, with
	no suffix check: a JPEG master's `_preview.jpg` is an orphan in the
	same way, and a suffix list here would be a second copy of the backends'
	RAW formats to keep in step.

	Because the name comes from the stem, two masters of one frame that differ
	only in extension — `folio.jpg` and `folio.CR2`, which a multi-format
	capture writes — name the same sidecar, and deleting either would take the
	preview the other still needs. `sibling_paths` carries the stored paths of
	the rows that will survive this delete; the sidecar is left out of the list
	if any of them resolves to a master naming it. The master is in the list
	either way, since the row pointing at it is going.

	The thumbnail is included only when its stored path resolves inside the
	storage roots, the same confinement the master gets.

	The sidecar's name comes from `preview_sidecar_of` in app/core/paths.py,
	which every site that derives it shares (NEH-264). `capture/service.py`
	uses it too when it rolls back a capture that never reached the manifest;
	that rollback and these handlers share the name rule and nothing else.

	A multi-format capture (Picamera2Backend with raw) also writes the raw
	sensor buffer beside its JPEG master as `<stem>.raw` (NEH-261). The JPEG
	is the row's image and the raw file has no row of its own, so it is found
	from the master by `raw_sidecar_of`, the name the backend writes it under.
	Every master names one; a master without a raw buffer names a file that
	does not exist, and `_unlink_after_commit` skips a missing file. A
	capture's name is free under every suffix when it is taken
	(capture_name_taken), so a `<stem>.raw` beside the master belongs to the
	same capture. The claim goes through `raw_buffer_of`: a RAW master
	(`f.CR2`) claims no `f.raw`, a `.raw` that does not exist is not listed,
	and a `.raw` that is the same file as any row's master, in this record
	or any other (`db` is queried by name for the candidates), is that row's
	file and is not listed. It is also kept when it is the same file as a
	surviving sibling's own buffer.
	"""
	paths: List[Path] = []
	master = resolve_within_storage(raw_path)
	if master is not None:
		paths.append(master)
		siblings = [
			sibling
			for sibling in (resolve_within_storage(s) for s in sibling_paths)
			if sibling is not None
		]
		preview = preview_sidecar_of(master)
		if not any(preview_sidecar_of(sibling) == preview for sibling in siblings):
			paths.append(preview)
		# The raw buffer only through raw_buffer_of: never for a RAW master,
		# and never a `.raw` that any row, in any record, has as its master.
		# Ownership is decided by file identity (raw_buffer_of), against the
		# siblings and every row stored under the buffer's name.
		from app.core.storage_ops import raw_buffer_candidate_names, rows_master_paths_named
		candidate = raw_sidecar_of(master)
		owners = siblings + rows_master_paths_named(db, raw_buffer_candidate_names(candidate))
		buffer = raw_buffer_of(master, owners)
		if buffer is not None and not any(
				not is_raw_suffix(sibling) and same_file(raw_sidecar_of(sibling), buffer) for sibling in siblings):
			paths.append(buffer)
	thumbnail = resolve_within_storage(raw_thumbnail_path)
	if thumbnail is not None:
		paths.append(thumbnail)
	return paths


def _derived_files_to_unlink(img: RecordImage) -> List[Path]:
	"""The image's reduced preview (app.core.reduced_preview) and its temporary full-size files (app.core.full_size_fetch).

	Each is named after the image's id, so no other row can share it. Like
	the files _image_files_to_unlink lists, they are unlinked only after the
	delete commits; a name that is not there is skipped.
	"""
	from app.core import full_size_fetch, reduced_preview

	paths: List[Path] = []
	reduced = reduced_preview.path_of(img.id, img.file_path)
	if reduced is not None:
		paths.append(reduced)
	paths.extend(full_size_fetch.files_of(img.id))
	return paths


def _unlink_after_commit(paths: Iterable[Path]) -> List[str]:
	"""Unlink files whose rows a committed transaction has already removed (NEH-262).

	Called only after the commit succeeds. A file that cannot be unlinked is
	logged at WARNING with its path and the next one is tried; the request still
	succeeds, because the rows are gone and cannot be brought back from here.
	That leaves a file on the card with no row, which can be found and removed
	later. The opposite order would leave a row pointing at a master that no
	longer exists, which cannot be repaired. A file already missing is not an error.

	Returns the names of the files that could not be unlinked, in order, so the
	handler can report them to the client (NEH-263); empty when every file went.
	"""
	not_removed: List[str] = []
	for path in paths:
		try:
			path.unlink(missing_ok=True)
		except OSError as e:
			logger.warning(f"Row deleted but file could not be unlinked, left on disk: {path}: {e}")
			not_removed.append(path.name)
	return not_removed


def _delete_response(detail: str, not_removed: List[str]) -> dict:
	"""A delete endpoint's JSON body: `detail`, plus `not_removed` only when a file stayed on disk."""
	body = {"detail": detail}
	if not_removed:
		body["not_removed"] = not_removed
	return body
