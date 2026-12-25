// Browser storage under the `captua_` prefix. Keys under any other prefix
// are neither read nor removed.
//
// Version: 0.5.1

const PREFIX = 'captua_';

export const STORAGE_KEYS = {
	// The capture key a browser assigned before the unit held it (NEH-228);
	// read once to carry it over to the unit (NEH-336).
	captureChord: `${PREFIX}capture_chord`,
	// The last capture key read from the unit: a cache for the first paint.
	unitCaptureChord: `${PREFIX}unit_capture_chord`,
	activityView: `${PREFIX}activity_view`,
	inProgressView: `${PREFIX}dashboard_in_progress_view`,
	// The guided tours (NEH-95): the first-time dialog was answered; the tours
	// were accepted; a screen's tour was shown.
	tourSeen: (userId: number | string) => `${PREFIX}tour_visto:${userId}`,
	tourAccepted: (userId: number | string) => `${PREFIX}tour_accepted:${userId}`,
	tourScreenSeen: (userId: number | string, screen: string) =>
		`${PREFIX}tour_shown:${screen}:${userId}`,
	// NEH-339: the time (ms since the epoch) of the user's last focus check or capture.
	focusCheck: (userId: number | string) => `${PREFIX}focus_check:${userId}`,
	// NEH-225: whether the capture screen's camera panel is open ('true' or
	// 'false'), and the names of its open sections (a JSON array).
	cameraPanelOpen: `${PREFIX}camera_panel_open`,
	cameraPanelSections: `${PREFIX}camera_panel_sections`
} as const;

/**
 * Reads a `captua_` key. Throws when storage cannot be read, for a caller that
 * must tell "nothing stored" from "storage broken".
 */
export function readStoredStrict(key: string): string | null {
	return localStorage.getItem(key);
}

/** As readStoredStrict, but a storage failure yields null. */
export function readStored(key: string): string | null {
	try {
		return readStoredStrict(key);
	} catch {
		return null;
	}
}

/** Writes the `captua_` key only. Returns false when storage refused. */
export function writeStored(key: string, value: string): boolean {
	try {
		localStorage.setItem(key, value);
		return true;
	} catch {
		return false;
	}
}

/** Removes a key. */
export function removeStored(key: string): void {
	try {
		localStorage.removeItem(key);
	} catch {
		// Nothing to clear when storage is unavailable.
	}
}
