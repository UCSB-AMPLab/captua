// Colour card shots (NEH-340): a photograph of a colour reference card, one
// per camera, taken under the light and settings of the volume's pages so
// that its colours can be corrected later. The interface says "colour card";
// "calibration" names the camera calibration elsewhere.
//
// What the screens read from the backend (app/api/colour_card.py,
// app/core/colour_card.py):
// - GET /volumes/{id}/colour-card: {enabled, needed, reason, status,
//   sets}. `needed` is true with a reason (start, begun_without,
//   settings_changed), false, or null when a camera's settings could not be
//   read; null never opens the step.
// - the `colour_card` summary on a volume in its list and detail answers:
//   {enabled: false} with the unit's setting off or in a testing volume,
//   else {enabled: true, status, sets}.
// - the refusals of the routes, {code, message}, told apart here by code;
//   a 404 with no code is the volume deleted meanwhile.
//
// No static import of api.ts, so this file is tested in plain node; an
// error is read by its `status` and `detail`, as capture-errors.ts does.
//
// Version: 0.5.0

import type { Messages } from './i18n';

export type ColourCardReason = 'start' | 'begun_without' | 'settings_changed';
export type ColourCardStatus = 'present' | 'skipped' | 'none';

export interface ColourCardShot {
	id: number;
	camera_index: number;
	capture_id: string;
	filename: string;
	// Whether a browser can be shown the shot: a JPEG master, or a RAW
	// master with its preview.
	preview: boolean;
	captured_at: string | null;
	captured_by: string | null;
	// The preview route, relative to the API base.
	url: string;
}

export interface ColourCardSet {
	id: number;
	number: number;
	outcome: 'taken' | 'skipped' | null;
	capture_mode: 'single' | 'dual';
	// The cameras of the set's mode, by index.
	cameras: number[];
	// For each camera index, the settings it read as automatic when the set
	// opened, except those the unit chose so (NEH-412): the step says so.
	// Absent for a camera with none, and from a backend that predates it.
	automatic?: Record<number, string[]>;
	opened_at: string | null;
	opened_by: string | null;
	completed_at: string | null;
	completed_by: string | null;
	shots: ColourCardShot[];
	delivery: 'sent' | 'waiting' | 'undeliverable' | null;
	delivery_reason: string | null;
}

export interface ColourCardState {
	enabled: boolean;
	needed: boolean | null;
	reason: ColourCardReason | null;
	status: ColourCardStatus;
	sets: ColourCardSet[];
}

export type ColourCardSummary =
	| { enabled: false }
	| { enabled: true; status: ColourCardStatus; sets: number };

type Obj = { [k: string]: unknown };
const isObj = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === 'string' ? v : null);

function readShot(raw: unknown): ColourCardShot | null {
	if (!isObj(raw) || typeof raw.id !== 'number' || typeof raw.camera_index !== 'number')
		return null;
	return {
		id: raw.id,
		camera_index: raw.camera_index,
		capture_id: str(raw.capture_id) ?? '',
		filename: str(raw.filename) ?? '',
		preview: raw.preview === true,
		captured_at: str(raw.captured_at),
		captured_by: str(raw.captured_by),
		url: str(raw.url) ?? ''
	};
}

/** The camera indexes a set lists. */
function cameraIndexes(cameras: unknown): number[] {
	if (!Array.isArray(cameras)) return [];
	return cameras.flatMap((c) =>
		isObj(c) && typeof c.camera_index === 'number' ? [c.camera_index] : []
	);
}

/** The settings each camera of a set read as automatic, for the cameras that list some. */
function automaticOf(cameras: unknown): Record<number, string[]> {
	const automatic: Record<number, string[]> = {};
	if (!Array.isArray(cameras)) return automatic;
	for (const c of cameras) {
		if (!isObj(c) || typeof c.camera_index !== 'number' || !Array.isArray(c.automatic)) continue;
		const listed = c.automatic.filter((k): k is string => typeof k === 'string');
		if (listed.length) automatic[c.camera_index] = listed;
	}
	return automatic;
}

function shotsOf(shots: unknown): ColourCardShot[] {
	if (!Array.isArray(shots)) return [];
	return shots.flatMap((s) => {
		const shot = readShot(s);
		return shot ? [shot] : [];
	});
}

function outcomeOf(outcome: unknown): ColourCardSet['outcome'] {
	return outcome === 'taken' || outcome === 'skipped' ? outcome : null;
}

function deliveryOf(delivery: unknown): ColourCardSet['delivery'] {
	return delivery === 'sent' || delivery === 'waiting' || delivery === 'undeliverable'
		? delivery
		: null;
}

/** A set as POST .../sets, .../complete and .../skip answer it, or null for another shape. */
export function readColourCardSet(raw: unknown): ColourCardSet | null {
	if (!isObj(raw) || typeof raw.id !== 'number') return null;
	const automatic = automaticOf(raw.cameras);
	return {
		id: raw.id,
		number: typeof raw.number === 'number' ? raw.number : 0,
		outcome: outcomeOf(raw.outcome),
		capture_mode: raw.capture_mode === 'single' ? 'single' : 'dual',
		cameras: cameraIndexes(raw.cameras),
		...(Object.keys(automatic).length ? { automatic } : {}),
		opened_at: str(raw.opened_at),
		opened_by: str(raw.opened_by),
		completed_at: str(raw.completed_at),
		completed_by: str(raw.completed_by),
		shots: shotsOf(raw.shots),
		delivery: deliveryOf(raw.delivery),
		delivery_reason: str(raw.delivery_reason)
	};
}

function reasonOf(raw: unknown): ColourCardReason | null {
	return raw === 'start' || raw === 'begun_without' || raw === 'settings_changed' ? raw : null;
}

function setsOf(raw: unknown): ColourCardSet[] {
	if (!Array.isArray(raw)) return [];
	return raw.flatMap((s) => {
		const set = readColourCardSet(s);
		return set ? [set] : [];
	});
}

/** The GET /volumes/{id}/colour-card body, or null for another shape. */
export function readColourCardState(raw: unknown): ColourCardState | null {
	if (!isObj(raw) || typeof raw.enabled !== 'boolean') return null;
	if (!(raw.needed === null || typeof raw.needed === 'boolean')) return null;
	const reason = reasonOf(raw.reason);
	const status =
		raw.status === 'present' || raw.status === 'skipped' ? raw.status : ('none' as const);
	const sets = setsOf(raw.sets);
	return { enabled: raw.enabled, needed: raw.needed, reason, status, sets };
}

/** Whether the capture screen opens the step: asked for, and needed for certain. */
export function stepOpens(state: ColourCardState | null): boolean {
	return !!state && state.enabled && state.needed === true;
}

/** Whether every camera of the set has its shot ("Continue" is enabled only then). */
export function setComplete(set: ColourCardSet): boolean {
	return (
		set.cameras.length > 0 && set.cameras.every((c) => set.shots.some((s) => s.camera_index === c))
	);
}

/** The set's cameras in the order the capture screen shows them: the left pane's camera first. */
export function cameraOrder(set: ColourCardSet, leftIndex: number): number[] {
	return [...set.cameras].sort((a, b) => (a === leftIndex ? -1 : b === leftIndex ? 1 : a - b));
}

/**
 * The shot's image, inline. A shot taken again keeps its id and gets a new
 * capture id, so the capture id is in the address and the browser does not
 * show the earlier image from its cache.
 */
export function shotImageUrl(base: string, shot: ColourCardShot): string {
	return `${base}${shot.url}?v=${encodeURIComponent(shot.capture_id)}`;
}

/** The flag a volume carries in its lists and on its page: none, skipped, or nothing. */
export function colourCardFlag(
	summary: ColourCardSummary | { enabled?: unknown } | null | undefined
): 'none' | 'skipped' | null {
	if (!isObj(summary) || summary.enabled !== true) return null;
	const status = (summary as Obj).status;
	return status === 'none' || status === 'skipped' ? status : null;
}

export type ColourCardRefusal =
	| 'camera_busy'
	| 'not_connected'
	| 'capture_failed'
	| 'set_gone'
	| 'first_set'
	| 'shots_missing'
	| 'not_enabled'
	| 'stem'
	| 'storage'
	| 'restarting'
	| 'volume_gone'
	| 'adopted_away'
	| 'format_not_set'
	| 'format_body_unknown'
	| 'timeout'
	| 'failed';

// The refusal each code of the routes' answers is.
const CODE_REFUSALS = new Map<string, ColourCardRefusal>([
	['camera_busy', 'camera_busy'],
	['camera_not_connected', 'not_connected'],
	['colour_card_capture_failed', 'capture_failed'],
	['colour_card_set_closed', 'set_gone'],
	['colour_card_set_not_found', 'set_gone'],
	['colour_card_camera_not_in_set', 'set_gone'],
	// The first set of a volume, which the unit does not discard (NEH-515).
	['colour_card_first_set', 'first_set'],
	['colour_card_shots_missing', 'shots_missing'],
	['colour_card_not_enabled', 'not_enabled'],
	['stem_required', 'stem'],
	['storage_reserve', 'storage'],
	['backend_restarting', 'restarting'],
	// A volume whose captures a move took into another volume (NEH-419).
	['captures_adopted_away', 'adopted_away'],
	// A camera Captua could not set to its stored format (NEH-475).
	['capture_format_not_set', 'format_not_set'],
	['capture_format_body_unknown', 'format_body_unknown']
]);

/** Which refusal of the colour card routes an error is (module header). */
export function colourCardRefusal(error: unknown): ColourCardRefusal {
	if (error instanceof DOMException && error.name === 'TimeoutError') return 'timeout';
	if (!error || typeof error !== 'object') return 'failed';
	const e = error as { status?: unknown; detail?: unknown };
	const status = typeof e.status === 'number' ? e.status : null;
	const code = isObj(e.detail) && typeof e.detail.code === 'string' ? e.detail.code : null;
	if (status === 504) return 'timeout';
	return refusalOfCode(status, code);
}

// A known code is its refusal, any other code a failure; with no code, a 404
// is the volume deleted meanwhile.
function refusalOfCode(status: number | null, code: string | null): ColourCardRefusal {
	if (code !== null) return CODE_REFUSALS.get(code) ?? 'failed';
	return status === 404 ? 'volume_gone' : 'failed';
}

// The refusals whose text names no camera and needs nothing else.
const REFUSAL_KEYS: Partial<Record<ColourCardRefusal, keyof Messages>> = {
	volume_gone: 'cc_err_volume_gone',
	adopted_away: 'adopt_closed_refusal',
	set_gone: 'cc_err_set_gone',
	first_set: 'cc_err_first_set',
	shots_missing: 'cc_err_shots_missing',
	timeout: 'cc_err_timeout',
	camera_busy: 'cc_err_camera_busy',
	stem: 'lv_needs_stem',
	restarting: 'camera_kind_refused_backend_restarting'
};

// The refusals whose text names the camera, by `cameraName`. A camera Captua
// could not set to its stored format has the capture screen's lines.
const CAMERA_REFUSALS: Partial<
	Record<ColourCardRefusal, (msgs: Messages, camera: string) => string>
> = {
	not_connected: (msgs, camera) => msgs.cc_err_not_connected(camera),
	capture_failed: (msgs, camera) => msgs.cc_err_capture_failed(camera),
	format_not_set: (msgs, camera) => msgs.lv_err_format_not_set(camera),
	format_body_unknown: (msgs, camera) => msgs.lv_err_format_body_unknown(camera)
};

/**
 * What the colour card step says of a refusal or a failure: the camera's
 * name, `cameraName`, for a camera not connected, a shot that failed and a
 * camera Captua could not set to its stored format (NEH-475); the
 * reserve kept for real work, with the hint to free space when `canFree`;
 * the generic line for anything else. A colour card that is not enabled
 * shows no text: the step closes.
 */
export function colourCardRefusalText(
	kind: ColourCardRefusal,
	msgs: Messages,
	cameraName: string,
	canFree: boolean
): string {
	const named = CAMERA_REFUSALS[kind];
	if (named) return named(msgs, cameraName);
	if (kind === 'storage')
		return canFree ? msgs.lv_err_storage_reserve_free : msgs.lv_err_storage_reserve;
	const key = REFUSAL_KEYS[kind];
	return key ? (msgs[key] as string) : msgs.cc_err_failed;
}

/** Whether the step reads the volume again after this refusal. */
export function colourCardRereads(kind: ColourCardRefusal): boolean {
	return kind === 'set_gone' || kind === 'shots_missing' || kind === 'timeout';
}

function reasonText(reason: string | null, msgs: Messages): string | null {
	switch (reason) {
		case 'staging_failed':
			return msgs.cc_reason_staging_failed;
		case 'file_unstable':
			return msgs.cc_reason_file_unstable;
		case 'listed_without_sha1':
			return msgs.cc_reason_listed_without_sha1;
		case 'unverified':
			return msgs.cc_reason_unverified;
		case 'file_missing':
			return msgs.cc_reason_file_missing;
		case 'upload_refused':
			return msgs.cc_reason_upload_refused;
		default:
			return null;
	}
}

/** Where a taken set's shots are on their way offsite; null for an open or skipped set. */
export function deliveryText(set: ColourCardSet, msgs: Messages): string | null {
	if (set.delivery === 'sent') return msgs.cc_delivery_sent;
	const reason = reasonText(set.delivery_reason, msgs);
	if (set.delivery === 'waiting')
		return reason ? msgs.cc_delivery_waiting_because(reason) : msgs.cc_delivery_waiting;
	if (set.delivery === 'undeliverable')
		return msgs.cc_delivery_undeliverable(reason ?? msgs.cc_reason_file_missing);
	return null;
}
