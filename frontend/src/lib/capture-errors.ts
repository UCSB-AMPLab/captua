// Catalogue messages for every error a capture or a retake gets from the
// backend (POST /cameras/capture and /cameras/capture/dual in
// app/api/cameras.py). The backend's English text is never shown: each known
// case has its own message, anything else gets lv_capture_error, and the
// caller logs the original error to the console.
//
// Two kinds of failure reach the capture screen:
// - a refused request, thrown by api.ts as an ApiError carrying `status`
//   and the backend's `detail` as its message: the 409s for no volume, no
//   stem, a retake into another volume and a retake of a record in review
//   or approved (app/core/volume_stem.py), the
//   409s for a name longer than a pair id, for numbers already on disk and
//   for a volume at its 9999-capture limit (app/core/capture_naming.py), the
//   404s for an unknown volume or record, and the 422s for a retake in the
//   wrong capture mode and for a resolution in the file name;
//   (and, from 0.2.0, the 409 with code `recapture_turn` for a capture that
//   would start an empty volume during the retake turn, in recapture-turn.ts),
//   and the 507 with code `storage_reserve` for a capture below the space
//   Captua keeps for its own work (app/core/storage_override.py), and the
//   409 `captures_adopted_away` for a volume a move of captures closed
//   (app/core/adopt_journal.py, NEH-419), and the two 409s of a page capture
//   the unit is not ready for (app/api/cameras.py): `camera_setup_needed`,
//   while the cameras' pages are not set or the backend could not list the
//   cameras (NEH-427), and `colour_card_pending`, for a new page while the
//   volume's colour card shots are due (NEH-425), and the 409 `lens_on_af`
//   while a lens reads AF (NEH-335, lens-af.ts), named by the page of the
//   camera that reads it, and the 409 `focal_length_notice_open` while the
//   volume's notice of a changed focal length is not closed (NEH-302,
//   focal-length.ts), and the 409 `camera_alignment_adjust` while a
//   camera's recorded alignment needs adjusting, with the 403
//   `alignment_override_admin_only` for an override from anyone but an
//   administrator (NEH-462, alignment.ts), and the 409
//   `quick_scan_holds_cameras` while another person's quick scan holds the
//   cameras, which names that person (NEH-354, quick-scan.ts), and the
//   503 `camera_not_answering` for a camera whose start has not returned
//   or whose USB resets are used up, named by the page it takes, or by its
//   number before the roles name the cameras (NEH-466, NEH-499);
// - a request answered 200 with `success: false`, which the capture screen
//   turns into a CaptureFailed carrying the backend's `error`, and its `code`
//   and `camera_index` when it sends them: a camera that is not connected,
//   a camera whose lens Captua could not set (code `focus_lens_not_set`,
//   NEH-500), named by the page it takes, a camera Captua could not set to
//   the capture format stored for it (code `capture_format_not_set`, or
//   `capture_format_body_unknown` for a body whose identity is ambiguous;
//   NEH-475), named as a camera that is not answering is, or the text of
//   whatever failed during the capture.
// A request that ended in a timeout is not a failure the backend reported:
// the capture screen asks the backend for the capture's id (capture-check.ts),
// and only what that check ends in reaches this file: a CaptureNotSaved when
// the backend says nothing was saved, a CaptureOutcomeUnknown when the check
// could not learn it.
//
// The backend texts are matched exactly or by their fixed start, so a change
// on the backend falls through to the generic message instead of being shown
// as the wrong one. No import of api.ts, so the tests run in plain node:
// errors are matched by shape (`status`, `message`), as volume-stem.ts does.
//
// Version: 0.5.0

import type { Messages } from './i18n';
import { isConflict, isVolumeRequired, isWrongRetakeVolume } from './volume-stem';
import { isRecaptureTurnRefusal } from './recapture-turn';
import { testingRefusalText } from './testing-space';
import { canFreeVolumes } from './unit-mode';
import { adoptedAwayText, isAdoptedAway } from './adoption';
import { lensAfCameras, lensAfSide } from './lens-af';
import { alignmentRefusal, isAlignmentOverrideRefused } from './alignment';
import { cameraHoldText } from './quick-scan';

// STEM_REQUIRED_DETAIL in app/core/volume_stem.py.
const STEM_REQUIRED_DETAIL =
	'This volume has no file name stem. Give it one before capturing into it.';

// CAPTURE_NAME_TOO_LONG_DETAIL in app/core/capture_naming.py: the 409 for a
// capture whose `<stem>-img_<nnnn>` would be longer than a pair id holds.
const NAME_TOO_LONG_DETAIL =
	"This capture's file name would be longer than the 36 characters a pair id holds. Nothing was captured.";

// CAPTURE_NUMBERS_TAKEN_DETAIL in app/core/capture_naming.py: the 409 for a
// volume whose next capture numbers files on disk already carry.
const NUMBERS_TAKEN_DETAIL =
	'The next capture numbers of this volume are already taken by files on disk. Nothing was captured.';

// CAPTURE_LIMIT_DETAIL in app/core/capture_naming.py: the 409 for a volume
// whose next capture would pass its 9999th.
const CAPTURE_LIMIT_DETAIL =
	'This volume has reached the limit of 9999 captures. A new volume is needed. Nothing was captured.';

// RESOLUTION_IN_FILENAME_DETAIL in app/core/capture_naming.py: the 422 for a
// capture that asks for its resolution in the file name. The capture screen
// never asks for it; the mapping is there so the text is never shown.
const RESOLUTION_IN_FILENAME_DETAIL =
	"A capture's file name cannot carry its resolution: the exchange contract fixes the name.";

// RETAKE_STATUS_DETAIL in app/core/volume_stem.py: the 409 for a retake of a
// record that is in review or approved.
const RETAKE_STATUS_DETAIL = 'Only a captured or rejected record can be retaken.';

// The 404 details in app/api/cameras.py: "Volume {id} not found" from
// _refuse_capture_without_volume_or_stem, "Record {id} not found" from the
// retake lookup.
const VOLUME_NOT_FOUND = /^Volume \d+ not found$/;
const RECORD_NOT_FOUND = /^Record \d+ not found$/;

// The 422 for a retake in the other capture mode: "Record {id} was captured
// in '{mode}' mode; use the ...-capture endpoint to recapture it."
const RETAKE_MODE = /^Record \d+ was captured in '(single|dual)' mode;/;

// The `error` of a 200 with success false when a camera is not connected.
const CAMERA_NOT_CONNECTED = /^Camera (\d+) is not connected$/;

/**
 * A capture the backend answered with `success: false`; `backendError` is its
 * `error`, never shown, and `code` and `cameraIndex` its `code` and
 * `camera_index` when it sends them.
 */
export class CaptureFailed extends Error {
	backendError?: string;
	code: string | null;
	cameraIndex: number | null;
	constructor(
		backendError?: string | null,
		coded: { code?: string | null; camera_index?: number | null } = {}
	) {
		super(backendError || 'Capture failed');
		this.name = 'CaptureFailed';
		this.backendError = backendError ?? undefined;
		this.code = coded.code ?? null;
		this.cameraIndex = coded.camera_index ?? null;
	}
}

/**
 * A capture whose request ended in a timeout, and whose id the backend
 * neither runs nor holds (capture-check.ts).
 */
export class CaptureNotSaved extends Error {
	constructor() {
		super('No capture was saved');
		this.name = 'CaptureNotSaved';
	}
}

/**
 * A capture whose request ended in a timeout, and whose outcome the check
 * could not learn: the backend could not be asked, has no route to ask, or
 * still ran the capture when the check gave up (capture-check.ts).
 */
export class CaptureOutcomeUnknown extends Error {
	// What the attempt was, and whether in single-camera mode: the message
	// names what to check.
	attempt: 'new' | 'retake' | 'another';
	single: boolean;
	// Each place that shows this message registers how to remove it
	// (whenFound); the background asks run them once the capture is found
	// stored (markFound). Each removes the message only while that place still
	// shows this attempt's message.
	private clears: (() => void)[] = [];
	private found = false;
	constructor(attempt: 'new' | 'retake' | 'another', single: boolean) {
		super('Whether the capture was saved is unknown');
		this.name = 'CaptureOutcomeUnknown';
		this.attempt = attempt;
		this.single = single;
	}
	whenFound(clear: () => void): void {
		if (this.found) clear();
		else this.clears.push(clear);
	}
	markFound(): void {
		if (this.found) return;
		this.found = true;
		const clears = this.clears;
		this.clears = [];
		for (const clear of clears) clear();
	}
}

/** The CaptureOutcomeUnknown an error is, or was made from (its `cause`), or null. */
export function unknownOutcomeOf(error: unknown): CaptureOutcomeUnknown | null {
	if (error instanceof CaptureOutcomeUnknown) return error;
	const cause = (error as { cause?: unknown } | null)?.cause;
	return cause instanceof CaptureOutcomeUnknown ? cause : null;
}

function statusOf(error: unknown): unknown {
	return typeof error === 'object' && error !== null
		? (error as { status?: unknown }).status
		: undefined;
}

/**
 * Whether a capture was refused with the backend's 507 `storage_reserve`
 * (app/core/storage_override.py): free space is below what Captua keeps for
 * its own work. Matched on the status and the code, never on the text.
 */
function isStorageReserve(error: unknown): boolean {
	if (statusOf(error) !== 507) return false;
	const detail = (error as { detail?: unknown }).detail;
	return (
		typeof detail === 'object' &&
		detail !== null &&
		(detail as { code?: unknown }).code === 'storage_reserve'
	);
}

/**
 * Whether a retake was refused with the backend's 409 `record_changed`: the
 * images it named as the ones it replaces are no longer the record's current
 * images (NEH-388). Matched on the status and the code.
 */
export function isRecordChanged(error: unknown): boolean {
	if (statusOf(error) !== 409) return false;
	const detail = (error as { detail?: unknown }).detail;
	return (
		typeof detail === 'object' &&
		detail !== null &&
		(detail as { code?: unknown }).code === 'record_changed'
	);
}

/**
 * Whether a capture was refused with the backend's 409 `capture_abandoned`:
 * a lookup of its id had answered not found and closed it (capture-check.ts).
 */
function isCaptureAbandoned(error: unknown): boolean {
	if (statusOf(error) !== 409) return false;
	const detail = (error as { detail?: unknown }).detail;
	return (
		typeof detail === 'object' &&
		detail !== null &&
		(detail as { code?: unknown }).code === 'capture_abandoned'
	);
}

// The code of a 409's detail, when the detail is an object that carries one.
function conflictCode(error: unknown): { code: unknown; detail: Record<string, unknown> } | null {
	if (statusOf(error) !== 409) return null;
	const detail = (error as { detail?: unknown }).detail;
	if (typeof detail !== 'object' || detail === null) return null;
	return { code: (detail as { code?: unknown }).code, detail: detail as Record<string, unknown> };
}

// The 409 camera_setup_needed whose one reason is camera_list_unreadable: the
// backend could not list the cameras to check them.
function isCameraListUnreadable(detail: Record<string, unknown>): boolean {
	const reasons = detail.reasons;
	return Array.isArray(reasons) && reasons.length === 1 && reasons[0] === 'camera_list_unreadable';
}

/**
 * What the capture screen reads again after a capture refused because the
 * unit was not ready for it, matched on the 409 and its code: 'camera_setup'
 * for `camera_setup_needed` (so the camera step opens), 'colour_card' for
 * `colour_card_pending` (so the colour card step opens), 'focal_length' for
 * `focal_length_notice_open` (so the notice opens again), and null for a camera
 * list the backend could not read and for anything else.
 */
export function refusalReread(
	error: unknown
): 'camera_setup' | 'colour_card' | 'focal_length' | null {
	const refusal = conflictCode(error);
	if (refusal?.code === 'camera_setup_needed')
		return isCameraListUnreadable(refusal.detail) ? null : 'camera_setup';
	if (refusal?.code === 'colour_card_pending') return 'colour_card';
	if (refusal?.code === 'focal_length_notice_open') return 'focal_length';
	return null;
}

/** Whether a capture was refused with the backend's 409 for a volume without a stem. */
export function isStemRequired(error: unknown): boolean {
	return isConflict(error) && error instanceof Error && error.message === STEM_REQUIRED_DETAIL;
}

/**
 * A camera named inside a sentence as the capture screen names it: by the
 * page it takes ('left' is the camera on the left camera index), or plainly
 * in single-camera mode and when the backend does not know which camera it
 * is.
 */
function cameraInSentence(
	index: unknown,
	msgs: Messages,
	single: boolean,
	leftCameraIndex: number
): string {
	return single || typeof index !== 'number'
		? msgs.lv_camera_in_sentence({ single: true })
		: msgs.lv_camera_in_sentence({ role: index === leftCameraIndex ? 'left' : 'right' });
}

/**
 * A camera named inside a sentence as the capture screen's panes name it:
 * as cameraInSentence does, except by its number while the roles do not
 * name the cameras (`rolesName` false).
 */
function paneCameraInSentence(
	index: unknown,
	msgs: Messages,
	single: boolean,
	leftCameraIndex: number,
	rolesName: boolean
): string {
	if (single || typeof index !== 'number' || rolesName)
		return cameraInSentence(index, msgs, single, leftCameraIndex);
	return msgs.lv_camera_in_sentence({ number: index + 1 });
}

// The messages of a capture refused because Captua could not set a camera to
// its stored format (NEH-475), by the code the backend answers.
const FORMAT_NOT_SET_KEYS: Record<string, 'lv_err_format_not_set' | 'lv_err_format_body_unknown'> =
	{
		capture_format_not_set: 'lv_err_format_not_set',
		capture_format_body_unknown: 'lv_err_format_body_unknown'
	};

/**
 * The message for a capture answered `success: false` with a code: a lens
 * Captua could not set (NEH-500), or a stored format it could not set
 * (NEH-475), which names the camera as paneCameraInSentence does. Null for
 * any other code.
 */
function codedFailureText(
	error: CaptureFailed,
	msgs: Messages,
	single: boolean,
	leftCameraIndex: number,
	rolesName: boolean
): string | null {
	if (error.code === 'focus_lens_not_set')
		return msgs.lv_err_focus_lens_not_set(
			cameraInSentence(error.cameraIndex, msgs, single, leftCameraIndex)
		);
	const key = error.code === null ? undefined : FORMAT_NOT_SET_KEYS[error.code];
	if (key === undefined) return null;
	return msgs[key](
		paneCameraInSentence(error.cameraIndex, msgs, single, leftCameraIndex, rolesName)
	);
}

/**
 * The message for what became of the attempt itself: not saved (the check
 * after a timeout found nothing, or a lookup had closed the id), unknown,
 * or failed with `success: false`, where a camera that is not connected, a
 * camera whose lens Captua could not set (NEH-500) and a camera it could not
 * set to its stored format (NEH-475) have messages of their own. Null for
 * every other error.
 */
function attemptText(
	error: unknown,
	msgs: Messages,
	single: boolean,
	leftCameraIndex: number,
	rolesName: boolean
): string | null {
	if (error instanceof CaptureNotSaved) return msgs.lv_capture_not_saved;
	if (error instanceof CaptureOutcomeUnknown)
		return msgs.lv_capture_unknown(error.attempt, error.single);
	// A request whose id a lookup had already closed (NEH-401): nothing was saved.
	if (isCaptureAbandoned(error)) return msgs.lv_capture_not_saved;
	if (!(error instanceof CaptureFailed)) return null;
	const coded = codedFailureText(error, msgs, single, leftCameraIndex, rolesName);
	if (coded !== null) return coded;
	const camera = error.backendError?.match(CAMERA_NOT_CONNECTED);
	return camera ? msgs.lv_err_camera_not_connected(Number(camera[1])) : msgs.lv_capture_error;
}

/**
 * Below the storage reserve (NEH-380): whoever can free space is sent to
 * Settings > Storage; everyone else is told whom to ask. Null for any
 * other error.
 */
function storageReserveText(error: unknown, msgs: Messages, role?: string | null): string | null {
	if (!isStorageReserve(error)) return null;
	return canFreeVolumes(role) ? msgs.lv_err_storage_reserve_free : msgs.lv_err_storage_reserve;
}

/**
 * The unit not ready for a page capture, matched on the 409's code: the
 * cameras' set-up (NEH-427), the colour card shots (NEH-425) and the notice
 * of a changed focal length (NEH-302). Null for any other error.
 */
function unitNotReadyText(error: unknown, msgs: Messages, single: boolean): string | null {
	const refusal = conflictCode(error);
	if (refusal?.code === 'camera_setup_needed') {
		return isCameraListUnreadable(refusal.detail)
			? msgs.lv_capture_camera_list_unreadable(single)
			: msgs.camwhich_needed;
	}
	if (refusal?.code === 'colour_card_pending') return msgs.cc_needed;
	if (refusal?.code === 'focal_length_notice_open') return msgs.fl_needed;
	return null;
}

/**
 * The 503 `camera_not_answering` (NEH-466): a camera whose start has not
 * returned, or whose USB resets are used up (NEH-499), named as
 * lv_camera_in_sentence names it, by the page it takes ('left' is the
 * camera on the left camera index), by its number while the roles do not
 * name the cameras (`rolesName` false), or plainly in
 * single-camera mode and when the backend does not know which camera it
 * is. Null for any other error.
 */
function notAnsweringText(
	error: unknown,
	msgs: Messages,
	single: boolean,
	leftCameraIndex: number,
	rolesName: boolean
): string | null {
	if (statusOf(error) !== 503) return null;
	const detail = (error as { detail?: unknown }).detail;
	if (typeof detail !== 'object' || detail === null) return null;
	const { code, camera_index: index } = detail as { code?: unknown; camera_index?: unknown };
	if (code !== 'camera_not_answering') return null;
	return msgs.lv_camera_not_answering(
		paneCameraInSentence(index, msgs, single, leftCameraIndex, rolesName)
	);
}

/**
 * A camera that stops the capture, named by its page: a camera that is not
 * answering (NEH-466), a lens on AF (NEH-335) or a camera to adjust
 * (NEH-462), matched on the code; and an alignment override from anyone
 * but an administrator. Null for any other error.
 */
function cameraRefusalText(
	error: unknown,
	msgs: Messages,
	single: boolean,
	leftCameraIndex: number,
	rolesName: boolean
): string | null {
	const notAnswering = notAnsweringText(error, msgs, single, leftCameraIndex, rolesName);
	if (notAnswering) return notAnswering;
	const onAf = lensAfCameras(error);
	if (onAf) return msgs.lv_err_lens_af(lensAfSide(onAf, leftCameraIndex, single));
	const toAdjust = alignmentRefusal(error);
	if (toAdjust) return msgs.lv_err_alignment(lensAfSide(toAdjust.cameras, leftCameraIndex, single));
	if (isAlignmentOverrideRefused(error)) return msgs.lv_err_alignment_admin_only;
	return null;
}

/**
 * The refusals about the volume and the record, matched on their code (the
 * recapture turn's 409, from 0.2.0) or by volume-stem.ts. Null for any
 * other error.
 */
function volumeRefusalText(error: Error, msgs: Messages): string | null {
	if (isRecaptureTurnRefusal(error)) return msgs.err_recapture_turn;
	if (isVolumeRequired(error)) return msgs.lv_err_no_volume;
	if (isStemRequired(error)) return msgs.lv_needs_stem;
	if (isWrongRetakeVolume(error)) return msgs.lv_err_retake_volume;
	return null;
}

/** The 409s matched on the backend's exact text. */
function conflictText(message: string, msgs: Messages): string | null {
	if (message === RETAKE_STATUS_DETAIL) return msgs.lv_err_retake_status;
	if (message === NAME_TOO_LONG_DETAIL) return msgs.lv_err_name_too_long;
	if (message === NUMBERS_TAKEN_DETAIL) return msgs.lv_err_numbers_taken;
	if (message === CAPTURE_LIMIT_DETAIL) return msgs.lv_err_capture_limit;
	return null;
}

/** The 404s matched on the backend's text. */
function notFoundText(message: string, msgs: Messages): string | null {
	if (VOLUME_NOT_FOUND.test(message)) return msgs.lv_err_volume_not_found;
	if (RECORD_NOT_FOUND.test(message)) return msgs.lv_err_record_not_found;
	return null;
}

/** The 422s matched on the backend's text. */
function unprocessableText(message: string, msgs: Messages): string | null {
	if (message === RESOLUTION_IN_FILENAME_DETAIL) return msgs.lv_err_resolution_in_name;
	const mode = message.match(RETAKE_MODE);
	return mode ? msgs.lv_err_retake_mode(mode[1] as 'single' | 'dual') : null;
}

/** The refusals matched on their status and the backend's text; null for any other. */
function detailText(error: Error, msgs: Messages): string | null {
	switch (statusOf(error)) {
		case 409:
			return conflictText(error.message, msgs);
		case 404:
			return notFoundText(error.message, msgs);
		case 422:
			return unprocessableText(error.message, msgs);
		default:
			return null;
	}
}

/**
 * The message for a refused request, in the order the cases are tried: the
 * cameras held by another person's quick scan (NEH-354), refused before any
 * other check; the testing account's refusals (NEH-391), which carry a code (not enough space
 * kept for real work, a volume outside the testing space; other roles get
 * the messages after them), the storage reserve, a volume whose captures a
 * move took into another volume (NEH-419), the unit not ready, a camera
 * that stops the capture, the volume and record refusals, and the texts matched by status. Null for any other.
 */
function refusalText(
	error: Error,
	msgs: Messages,
	role: string | null | undefined,
	single: boolean,
	leftCameraIndex: number,
	rolesName: boolean
): string | null {
	return (
		cameraHoldText(error, msgs) ??
		(testingRefusalText(error, msgs, role) || null) ??
		storageReserveText(error, msgs, role) ??
		(isAdoptedAway(error) ? adoptedAwayText(error, msgs) : null) ??
		unitNotReadyText(error, msgs, single) ??
		cameraRefusalText(error, msgs, single, leftCameraIndex, rolesName) ??
		volumeRefusalText(error, msgs) ??
		detailText(error, msgs)
	);
}

/**
 * The catalogue message for a failed capture or retake, for the signed-in
 * `role`; `single` says whether the capture was in single-camera mode, and
 * `leftCameraIndex` which camera takes the left page (for `lens_on_af`).
 * `rolesName` false says the confirmed roles do not name the cameras yet:
 * a camera that is not answering, or that Captua could not set to its
 * stored format, is then named by its number, as the capture screen's
 * panes name it. Anything without a message of its own
 * gets lv_capture_error.
 */
export function captureErrorText(
	error: unknown,
	msgs: Messages,
	role?: string | null,
	single = false,
	leftCameraIndex = 0,
	rolesName = true
): string {
	const attempt = attemptText(error, msgs, single, leftCameraIndex, rolesName);
	if (attempt !== null) return attempt;
	if (!(error instanceof Error)) return msgs.lv_capture_error;
	return (
		refusalText(error, msgs, role, single, leftCameraIndex, rolesName) ?? msgs.lv_capture_error
	);
}
