// Quick scan (NEH-354): the catalogue message for each refusal the quick
// scan routes give, which body is the left camera and which the right, and
// the step of the collection the screen is at.
//
// The refusals carry a `{code, message}` detail (app/core/quick_scan.py and
// app/api/quick_scan.py in the backend); they are matched on the code and
// the backend's English text is never shown. `camera_setup_needed` and
// `storage_reserve` are the page capture's own refusals, given to a quick
// scan as well.
//
// A camera's confirmed role names the page it photographs: role `right`, the
// odd/recto page, is the left camera's, and role `left`, the even/verso
// page, the right camera's.
//
// No import of api.ts, so the tests run in plain node: errors are matched by
// shape (`status`, `detail`).
//
// Version: 0.5.0

import type { Messages } from './i18n';

const REFUSALS: { [code: string]: keyof Messages } = {
	camera_setup_needed: 'qs_err_setup_needed',
	quick_scan_camera_missing: 'qs_err_camera_missing',
	quick_scan_not_jpeg: 'qs_err_not_jpeg',
	quick_scan_full: 'qs_err_full',
	storage_reserve: 'qs_err_reserve',
	quick_scan_root_changed: 'qs_err_root_changed',
	quick_scan_capture_failed: 'qs_err_capture_failed',
	quick_scan_format_unavailable: 'qs_err_format_unavailable',
	quick_scan_format_not_chosen: 'qs_err_format_not_chosen'
};

/** The message for a quick scan refusal; `qs_err_other` for any other error. */
export function quickScanErrorText(error: unknown, msgs: Messages): string {
	if (typeof error === 'object' && error !== null) {
		const detail = (error as { detail?: unknown }).detail;
		if (typeof detail === 'object' && detail !== null && !Array.isArray(detail)) {
			const code = (detail as { code?: unknown }).code;
			if (typeof code === 'string' && code in REFUSALS) return msgs[REFUSALS[code]] as string;
		}
	}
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
 * Where the collection of the pictures stands: `idle` before a download is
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
