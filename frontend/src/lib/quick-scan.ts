// Quick scan (NEH-354): the catalogue message for each refusal the quick
// scan routes give, which body is the left camera and which the right, and
// the step of the volume the screen is at.
//
// The refusals carry a `{code, message}` detail (app/core/quick_scan.py and
// app/api/quick_scan.py in the backend); they are matched on the code and
// the backend's English text is never shown. `camera_setup_needed` and
// `storage_reserve` are the page capture's own refusals, given to a quick
// scan as well. The camera hold's two refusals (app/core/camera_hold.py)
// name a person: `quick_scan_holds_cameras`, while another person's quick
// scan holds the cameras (the payload's `until`, UTC, is read but not shown:
// it moves with each of that person's pictures); and `cameras_in_use`, while another person did
// camera work for a volume in the last few minutes. The capture screen shows
// the first one too (cameraHoldOf). A capture that failed on one camera names
// it (`cameras` of the 500 `quick_scan_capture_failed`, NEH-484). The 503
// `camera_not_answering`, the page capture's refusal while a camera that
// is not answering stands in the way of the camera set-up (NEH-499), names
// that camera by its number, as lv_camera_in_sentence does before the roles
// name the cameras.
//
// A camera's confirmed role names the page it photographs: role `right`, the
// odd/recto page, is the left camera's, and role `left`, the even/verso
// page, the right camera's.
//
// The date until which Captua keeps a session's pictures (`expires_at`,
// UTC) is shown in the unit's time zone (`time_zone`, from the same
// answer), with no zone name after it: the person reads it as the time on
// the unit's clock, wherever their own device's clock is set (unitDate).
//
// The copy to a USB drive on the unit (slice 4): the message for each way a
// copy ends (usbCopyFailureText, usbCopyDoneLines), and the addresses at
// which another device on the unit's network opens Captua
// (collectAddresses). The USB copy's codes the testing volume's copy shares
// keep its messages (testing-space.ts); the ones whose meaning differs for
// quick-scan pictures, which are removed from the unit after the copy, have
// messages of their own.
//
// A person whose quick scan is switched off (NEH-491) keeps the screen
// while their session holds pictures (hasQuickScanPictures).
//
// No import of api.ts, so the tests run in plain node: errors are matched by
// shape (`status`, `detail`).
//
// Version: 0.5.0

import type { Messages } from './i18n';
import { formatApiDate } from './format-date';
import { usbFailureText } from './testing-space';

const REFUSALS: { [code: string]: keyof Messages } = {
	camera_setup_needed: 'qs_err_setup_needed',
	quick_scan_camera_missing: 'qs_err_camera_missing',
	quick_scan_not_jpeg: 'qs_err_not_jpeg',
	quick_scan_full: 'qs_err_full',
	storage_reserve: 'qs_err_reserve',
	quick_scan_root_changed: 'qs_err_root_changed',
	quick_scan_capture_failed: 'qs_err_capture_failed',
	quick_scan_capture_running: 'qs_err_capture_running',
	quick_scan_format_unavailable: 'qs_err_format_unavailable',
	quick_scan_format_not_chosen: 'qs_err_format_not_chosen',
	// An administrator's reading of another person's pictures whose system log line could not be written.
	quick_scan_log_failed: 'qs_admin_log_failed'
};

function detailOf(error: unknown): Record<string, unknown> | null {
	if (typeof error !== 'object' || error === null) return null;
	const detail = (error as { detail?: unknown }).detail;
	return typeof detail === 'object' && detail !== null && !Array.isArray(detail)
		? (detail as Record<string, unknown>)
		: null;
}

/** Who holds the cameras for a quick scan, and until when. */
export interface CameraHold {
	username: string;
	until: Date;
}

/** The hold a 409 `quick_scan_holds_cameras` names; null for any other error. */
export function cameraHoldOf(error: unknown): CameraHold | null {
	if ((error as { status?: unknown } | null)?.status !== 409) return null;
	const detail = detailOf(error);
	if (detail?.code !== 'quick_scan_holds_cameras') return null;
	const until = new Date(String(detail.until));
	if (typeof detail.username !== 'string' || Number.isNaN(until.getTime())) return null;
	return { username: detail.username, until };
}

/** The message for a 409 `quick_scan_holds_cameras`; null for any other error. */
export function cameraHoldText(error: unknown, msgs: Messages): string | null {
	const hold = cameraHoldOf(error);
	return hold ? msgs.qs_err_holds_cameras(hold.username) : null;
}

/**
 * The message for a 500 `quick_scan_capture_failed` whose `cameras` names
 * one camera ("left" or "right"), named as lv_camera_in_sentence names it
 * (by the page its role gives it); null otherwise.
 */
function failedCameraText(detail: Record<string, unknown> | null, msgs: Messages): string | null {
	if (detail?.code !== 'quick_scan_capture_failed' || !Array.isArray(detail.cameras)) return null;
	if (detail.cameras.length !== 1) return null;
	const camera = detail.cameras[0];
	if (camera !== 'left' && camera !== 'right') return null;
	const role = camera === 'left' ? 'right' : 'left';
	return msgs.qs_err_camera_failed(msgs.lv_camera_in_sentence({ role }));
}

/**
 * The message for a 503 `camera_not_answering`: the camera by its number, or
 * plainly when the backend does not know it; null otherwise.
 */
function notAnsweringText(error: unknown, msgs: Messages): string | null {
	if ((error as { status?: unknown } | null)?.status !== 503) return null;
	const detail = detailOf(error);
	if (detail?.code !== 'camera_not_answering') return null;
	const index = detail.camera_index;
	return msgs.lv_camera_not_answering(
		typeof index === 'number'
			? msgs.lv_camera_in_sentence({ number: index + 1 })
			: msgs.lv_camera_in_sentence({ single: true })
	);
}

/** The message for a quick scan refusal; `qs_err_other` for any other error. */
export function quickScanErrorText(error: unknown, msgs: Messages): string {
	const held = cameraHoldText(error, msgs);
	if (held !== null) return held;
	const silent = notAnsweringText(error, msgs);
	if (silent !== null) return silent;
	const detail = detailOf(error);
	if (detail?.code === 'cameras_in_use' && typeof detail.username === 'string')
		return msgs.qs_err_cameras_in_use(detail.username);
	const failed = failedCameraText(detail, msgs);
	if (failed !== null) return failed;
	const code = detail?.code;
	if (typeof code === 'string' && code in REFUSALS) return msgs[REFUSALS[code]] as string;
	return msgs.qs_err_other;
}

/** The camera rows the screen reads: GET /cameras/devices. */
export interface QuickScanDevice {
	index: number;
	role?: string | null;
	role_confirmed?: boolean;
}

/** The index of the left and of the right camera, from the confirmed roles; null for a camera not found. */
export function cameraIndices(devices: readonly QuickScanDevice[]): {
	left: number | null;
	right: number | null;
} {
	const holding = (role: 'left' | 'right') =>
		devices.find((d) => d.role_confirmed === true && d.role === role)?.index ?? null;
	return { left: holding('right'), right: holding('left') };
}

/**
 * Where the volume of the pictures stands: `idle` before a download is
 * started, `waiting` from the click until the backend records a complete
 * download, `confirm` once it has (the screen asks whether the ZIP opened),
 * and `removed` once the pictures were removed from the unit.
 */
export type CollectStep = 'idle' | 'waiting' | 'confirm' | 'removed';

/** The step after the session was read again: a recorded download moves `waiting` (or `idle`) to `confirm`. */
export function nextCollectStep(
	step: CollectStep,
	downloadedAt: string | null | undefined
): CollectStep {
	if (step === 'removed') return step;
	if (downloadedAt) return 'confirm';
	return step === 'confirm' ? 'idle' : step;
}

/**
 * A date of the API (`iso`, naive UTC) as weekday, day, month and time in
 * the unit's time zone `zone`, with no zone name; in the browser's zone when
 * `zone` is not one the browser knows.
 */
export function unitDate(
	iso: string,
	zone: string | null | undefined,
	locale: 'es' | 'en'
): string {
	const options: Intl.DateTimeFormatOptions = {
		weekday: 'long',
		day: 'numeric',
		month: 'long',
		hour: 'numeric',
		minute: '2-digit'
	};
	if (zone) {
		try {
			return formatApiDate(iso, locale, { ...options, timeZone: zone });
		} catch {
			// An unknown zone name: the browser's own zone below.
		}
	}
	return formatApiDate(iso, locale, options);
}

// ---------------------------------------------------------------------------
// The copy to a USB drive (slice 4)
// ---------------------------------------------------------------------------

const USB_FAILURES: { [code: string]: keyof Messages } = {
	usb_read: 'qs_usb_err_read',
	usb_verify: 'qs_usb_err_verify',
	usb_unmount: 'qs_usb_err_unmount',
	usb_empty: 'qs_usb_err_empty',
	backend_restarting: 'qs_usb_err_restarting',
	quick_scan_removing: 'qs_usb_err_being_removed',
	not_found: 'qs_usb_err_removing',
	usb_exists: 'qs_usb_err_exists',
	usb_full: 'qs_usb_err_full',
	usb_unverifiable: 'qs_usb_err_unverifiable',
	quick_scan_usb_unit_only: 'qs_usb_err_unit_only'
};

/** The message for a quick scan copy's failure or refused start; null for a code nobody names. */
export function usbCopyFailureText(code: string | null | undefined, msgs: Messages): string | null {
	if (typeof code === 'string' && code in USB_FAILURES) return msgs[USB_FAILURES[code]] as string;
	return usbFailureText(code, msgs);
}

/** What the screen reads of a finished copy's status (GET .../usb-copy/status/{job_id}). */
export interface UsbCopyOutcome {
	total: number;
	folder: string;
	error: string | null;
	unmounted: boolean;
	removed: number | null;
	kept: string | null;
}

/** The lines that describe a copy that ended `done`: what was copied, whether it was removed, and the drive. */
export function usbCopyDoneLines(status: UsbCopyOutcome, msgs: Messages): string[] {
	const lines = [msgs.qs_usb_done(status.total, status.folder)];
	if (status.removed !== null) lines.push(msgs.qs_usb_removed(status.removed));
	else if (
		status.kept === 'quick_scan_changed_during_copy' ||
		status.kept === 'quick_scan_capture_running'
	)
		lines.push(msgs.qs_usb_kept_changed);
	else if (status.kept === 'not_found') lines.push(msgs.qs_usb_err_removing);
	else if (status.kept === 'quick_scan_removing') lines.push(msgs.qs_usb_err_being_removed);
	else lines.push(msgs.qs_usb_kept_other);
	if (status.error === null && status.unmounted) lines.push(msgs.testing_usb_safe);
	return lines;
}

/** GET /network/status as collectAddresses reads it. */
export interface UnitAddresses {
	hostname?: string | null;
	interfaces?: readonly { state?: string; ipv4?: readonly string[] }[];
}

/**
 * The addresses at which another device on the unit's network opens Captua:
 * `http://<name>.local`, then `http://<address>` for each IPv4 address of a
 * connected interface (its prefix dropped; loopback and link-local left out).
 */
export function collectAddresses(status: UnitAddresses | null | undefined): string[] {
	if (!status) return [];
	const out: string[] = [];
	const name = (status.hostname ?? '').trim();
	if (name) out.push(nameUrl(name));
	for (const iface of status.interfaces ?? []) {
		if (iface.state !== 'connected') continue;
		for (const url of interfaceUrls(iface.ipv4 ?? [])) {
			if (!out.includes(url)) out.push(url);
		}
	}
	return out;
}

/** `http://<name>.local`, the suffix added only when the name lacks it. */
function nameUrl(name: string): string {
	return `http://${name.endsWith('.local') ? name : `${name}.local`}`;
}

/** `http://<address>` for each IPv4 address, its prefix dropped; loopback and link-local left out. */
function interfaceUrls(ipv4: readonly string[]): string[] {
	const urls: string[] = [];
	for (const cidr of ipv4) {
		const address = cidr.split('/')[0];
		if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(address)) continue;
		if (address.startsWith('127.') || address.startsWith('169.254.')) continue;
		urls.push(`http://${address}`);
	}
	return urls;
}

/** Whether a session, as GET /quick-scan/session gives it, holds pictures on the unit (NEH-491). */
export function hasQuickScanPictures(session: { count: number } | null | undefined): boolean {
	return (session?.count ?? 0) > 0;
}
