// Catalogue messages for the refusals a volume's records and files get from
// the backend while something else is changing the volume:
// - the 422 of a reorder whose list does not name every record of the volume
//   exactly once (REORDER_IDS_MESSAGE in app/core/record_sequence.py),
//   which happens when records were added or removed meanwhile;
// - the 409 of a reorder or a renumber while records kept being added to the
//   volume (VOLUME_CHANGED_MESSAGE in app/core/record_sequence.py);
// - the 409s of a request that moves, renames or deletes files while an
//   export or the offsite upload reads them (app/core/export_jobs.py,
//   EXPORT_IN_SUBTREE_MESSAGE in app/api/volumes.py and
//   EXPORT_IN_PROJECT_MESSAGE in app/api/projects.py), and the 409 of an
//   export asked for while files are being changed (FILES_CHANGING_MESSAGE);
// - the 409 of a move of records whose files are already stored offsite
//   under their volume (STORED_OFFSITE_MESSAGE in app/core/image_upload.py,
//   and the move-records refusal in app/api/volumes.py);
// - the 409s for a record Fisqua excluded (contract 1.6, app/api/records.py):
//   an image added to it, refused for every role, and a delete of the record
//   or of one of its images, refused for every role but admin;
// - the 409s for records Fisqua has published (contract §9.2,
//   app/core/published_records.py): a delete of one or of one of its
//   images, a change of an image's page role, an upload to one, marking one
//   of its pages missing, a move of
//   one out of its volume, and a reorder that changes their relative order,
//   refused for every role.
//
// The backend sends these as fixed English text with no code, so they are
// matched on status plus the exact text (or its fixed start), as
// capture-errors.ts does: a change on the backend falls through to the
// caller's generic message instead of being shown as the wrong one. No import
// of api.ts, so the tests run in plain node.
//
// Version: 0.3.0

import type { Messages } from './i18n';

const REORDER_IDS_MESSAGE = 'ordered_ids must name every record of the volume exactly once.';
const VOLUME_CHANGED_MESSAGE = 'The volume changed while it was being renumbered. Try again.';

const FILES_BEING_READ_MESSAGE =
	'Captua is preparing a file of this volume for the offsite copy. Try again in a moment.';
const EXPORT_RUNNING_MESSAGE =
	'An export of this volume is running. Wait for it to finish, then try again.';
const EXPORT_IN_SUBTREE_MESSAGE =
	'An export of this volume, or of a volume inside it, is running. Wait for it to finish, then try again.';
const EXPORT_IN_PROJECT_MESSAGE =
	'An export of a volume in this project is running. Wait for it to finish, then try again.';
const FILES_CHANGING_MESSAGE =
	'The files of this volume are being moved or renamed. Try the export again in a moment.';

// The 409 of PATCH /records/{id} that moves a record to another volume.
const STORED_OFFSITE_MESSAGE =
	"This record's files are already stored offsite under this volume, so it cannot be moved to another volume.";
// The start of the move-records 409; the rest carries the count and the ids.
const STORED_OFFSITE_MOVE =
	/^Cannot move: \d+ record\(s\) have files already stored offsite under this volume: /;

// The 409s for a record Fisqua excluded, from add_image_to_record and
// _locked_detail in app/api/records.py.
const UPLOAD_EXCLUDED_MESSAGE =
	"Cannot add an image to a record with status 'excluded': Fisqua excluded it from the volume.";
const DELETE_RECORD_EXCLUDED_MESSAGE =
	"Cannot delete a record with status 'excluded': Fisqua excluded it from the volume, and only an admin can delete it.";
const DELETE_IMAGE_EXCLUDED_MESSAGE =
	"Cannot delete an image from a record with status 'excluded': Fisqua excluded it from the volume, and only an admin can delete it.";

// The 409s for records Fisqua has published, from app/core/published_records.py.
const PUBLISHED_DELETE_MESSAGE =
	'Cannot delete a record that Fisqua has published: every later manifest of its volume must still hold it.';
const PUBLISHED_REORDER_MESSAGE =
	'Cannot change the order of records that Fisqua has published. New records can go anywhere between them.';
const PUBLISHED_ROLE_MESSAGE =
	"Fisqua has published this record, so Captua cannot change an image's page role. To change a page, capture the record again.";
const PUBLISHED_UPLOAD_MESSAGE =
	'Fisqua has published this record, so Captua cannot add an image to it. To change a page, capture the record again.';
const PUBLISHED_MISSING_PAGE_MESSAGE =
	'Fisqua has published this record, so Captua cannot mark one of its pages missing. To change a page, capture the record again.';
const PUBLISHED_IMAGE_DELETE_MESSAGE =
	'Cannot delete an image of a record that Fisqua has published. To replace an image, capture the record again.';
// The single-record move's 409 has this as its detail; move-records' has it
// as its message, with the ids in `blocking_record_ids`.
const PUBLISHED_MOVE_MESSAGE =
	'Cannot move a record that Fisqua has published out of its volume: every later manifest of the volume must still hold it.';

function refusal(error: unknown, status: number): string | null {
	if (!(error instanceof Error)) return null;
	return (error as Error & { status?: unknown }).status === status ? error.message : null;
}

/** Whether a reorder was refused because its list does not match the volume's records. */
export function isReorderStale(error: unknown): boolean {
	return refusal(error, 422) === REORDER_IDS_MESSAGE;
}

/** Whether a reorder or a renumber was refused because records kept being added to the volume. */
export function isVolumeBusy(error: unknown): boolean {
	return refusal(error, 409) === VOLUME_CHANGED_MESSAGE;
}

/** The message for a failed reorder. The caller reloads the order in every case. */
export function reorderErrorText(error: unknown, msgs: Messages): string {
	if (isReorderStale(error)) return msgs.vol_reorder_stale;
	if (isVolumeBusy(error)) return msgs.vol_err_volume_busy;
	if (refusal(error, 409) === PUBLISHED_REORDER_MESSAGE) return msgs.vol_reorder_published;
	return msgs.vol_reorder_error;
}

/** The message for a failed renumber. */
export function renumberErrorText(error: unknown, msgs: Messages): string {
	if (isVolumeBusy(error)) return msgs.vol_err_volume_busy;
	return msgs.vol_renumber_error;
}

/**
 * The message for a request refused because an export or the offsite upload
 * is reading the files it would change, or null for any other error. On the
 * projects page, `scope` 'project' words the offsite case for a volume of the
 * project, since the request there is about the project.
 */
export function fileHoldText(
	error: unknown,
	msgs: Messages,
	scope: 'volume' | 'project' = 'volume'
): string | null {
	switch (refusal(error, 409)) {
		case FILES_BEING_READ_MESSAGE:
			return scope === 'project'
				? msgs.vol_err_files_being_read_project
				: msgs.vol_err_files_being_read;
		case EXPORT_RUNNING_MESSAGE:
			return msgs.vol_err_export_running;
		case EXPORT_IN_SUBTREE_MESSAGE:
			return msgs.vol_err_export_in_subtree;
		case EXPORT_IN_PROJECT_MESSAGE:
			return msgs.vol_err_export_in_project;
		case FILES_CHANGING_MESSAGE:
			return msgs.vol_err_files_changing;
	}
	return null;
}

/**
 * How many records a move was refused for because their files are already
 * stored offsite under their volume, or null for any other error: 1 for the
 * single-record refusal, the length of `blocking_record_ids` for the
 * move-records one.
 */
export function storedOffsiteCount(error: unknown): number | null {
	const message = refusal(error, 409);
	if (message === null) return null;
	if (message === STORED_OFFSITE_MESSAGE) return 1;
	if (!STORED_OFFSITE_MOVE.test(message)) return null;
	const detail = (error as { detail?: unknown }).detail;
	const ids =
		typeof detail === 'object' && detail !== null
			? (detail as { blocking_record_ids?: unknown }).blocking_record_ids
			: undefined;
	return Array.isArray(ids) && ids.length > 0 ? ids.length : null;
}

/**
 * The message for an upload or a delete refused because Fisqua excluded the
 * record, or null for any other error.
 */
export function excludedRefusalText(error: unknown, msgs: Messages): string | null {
	switch (refusal(error, 409)) {
		case UPLOAD_EXCLUDED_MESSAGE:
			return msgs.err_upload_excluded;
		case DELETE_RECORD_EXCLUDED_MESSAGE:
		case DELETE_IMAGE_EXCLUDED_MESSAGE:
			return msgs.err_delete_excluded;
	}
	return null;
}

/**
 * The message for a delete of a record or of one of its images, a change of
 * an image's page role, an upload to the record, or marking one of its pages
 * missing, refused because Fisqua has published the record, or null for any
 * other error.
 */
export function publishedRefusalText(error: unknown, msgs: Messages): string | null {
	switch (refusal(error, 409)) {
		case PUBLISHED_DELETE_MESSAGE:
			return msgs.vol_delete_published;
		case PUBLISHED_IMAGE_DELETE_MESSAGE:
			return msgs.vol_delete_image_published;
		case PUBLISHED_ROLE_MESSAGE:
			return msgs.vol_role_published;
		case PUBLISHED_UPLOAD_MESSAGE:
			return msgs.vol_upload_published;
		case PUBLISHED_MISSING_PAGE_MESSAGE:
			return msgs.vol_missing_page_published;
	}
	return null;
}

/**
 * How many records a move was refused for because Fisqua has published them,
 * or null for any other error: 1 for the single-record refusal, the length
 * of `blocking_record_ids` for the move-records one.
 */
export function publishedMoveCount(error: unknown): number | null {
	if (refusal(error, 409) !== PUBLISHED_MOVE_MESSAGE) return null;
	const detail = (error as { detail?: unknown }).detail;
	const ids =
		typeof detail === 'object' && detail !== null
			? (detail as { blocking_record_ids?: unknown }).blocking_record_ids
			: undefined;
	return Array.isArray(ids) && ids.length > 0 ? ids.length : 1;
}
