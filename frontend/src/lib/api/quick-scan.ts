// The quick scan requests (NEH-354): the quick-scan account's own session,
// cameras, images and USB copy (quickScanApi), the administrators' list of
// quick-scan sessions (quickScanAdminApi), and their shapes.
//
// Version: 0.5.0

import { CAMERA_REQUEST_TIMEOUT_MS, apiRequest, getApiBase } from './client';
import type { UsbCopyProgress, UsbDrive } from './usb-copy';

// ============================================================================
// QUICK SCAN API (NEH-354)
// ============================================================================

/** One quick-scan picture: its number in the session and the camera that took it. */
export interface QuickScanImage {
	seq: number;
	capture_no: number;
	side: 'left' | 'right';
	size: number;
	has_thumbnail: boolean;
	created_at: string;
}

/** The signed-in person's open quick-scan session, as GET /quick-scan/session gives it. */
export interface QuickScanSession {
	id: string;
	started_at: string;
	last_activity_at: string;
	/** When a download of every picture was sent to the end; null until then. */
	downloaded_at: string | null;
	/** When the person finished taking pictures; null while the session can hold the cameras. */
	finished_at: string | null;
	/** The folder the ZIP holds, `quick-scan_<YYYYMMDD-HHMMSS>`. */
	folder: string;
	count: number;
	bytes: number;
	images: QuickScanImage[];
	/** When the last picture was stored; null before the first. */
	last_capture_at: string | null;
	/** When the pictures are removed if nobody collects them (UTC). */
	expires_at: string;
	/** Which term applies: 7 days after the last capture, or 24 hours after an unconfirmed download. */
	expires_after: 'capture' | 'download';
	/** The unit's time zone (IANA name), to show the dates in. */
	time_zone: string;
}

/** Which cameras a quick-scan capture uses. */
export type QuickScanCameras = 'both' | 'left' | 'right';

/** GET /quick-scan/usb-drives: the drives, the caller's own copy while it runs, whether any copy runs. */
export interface QuickScanUsbDrives {
	drives: UsbDrive[];
	active: { session_id: string; job_id: string } | null;
	busy: boolean;
}

/**
 * The status of a quick scan's copy to a USB drive. `error` is a failure code
 * (usb_full, usb_verify, usb_unmount, ...). `verified` is true once every
 * picture was read back from the drive and matched the one on the unit.
 * `removed` is how many pictures were removed from the unit after the copy,
 * or null when none were; `kept` says why a complete copy removed nothing
 * (quick_scan_changed_during_copy, quick_scan_capture_running, ...).
 */
export interface QuickScanUsbStatus extends UsbCopyProgress {
	job_id: string;
	folder: string;
	drive: string;
	unmounted: boolean;
	verified: boolean;
	removed: number | null;
	kept: string | null;
}
/** One session in the administrator's list (GET /quick-scan/sessions): no picture is named. */
export interface QuickScanSessionRow {
	id: string;
	/** Null once the owner's account was deleted; the username stays. */
	owner_id: number | null;
	owner_username: string;
	started_at: string;
	last_capture_at: string | null;
	downloaded_at: string | null;
	state: 'open' | 'removing';
	count: number;
	bytes: number;
	expires_at: string;
	expires_after: 'capture' | 'download';
	time_zone: string;
}

/** Every person's uncollected quick-scan sessions, with the totals. */
export interface QuickScanSessionList {
	sessions: QuickScanSessionRow[];
	count: number;
	bytes: number;
	time_zone: string;
}

/** A session an administrator opened (GET /quick-scan/sessions/{id}/admin), with its owner. */
export type QuickScanAdminSession = QuickScanSession & {
	owner_id: number | null;
	owner_username: string;
};

/**
 * The administrator's routes for everyone's quick-scan pictures (NEH-354):
 * the list, one session's pictures (read only; each opening is written to
 * the system log), and deleting a session.
 */
export const quickScanAdminApi = {
	async list(): Promise<QuickScanSessionList> {
		return apiRequest<QuickScanSessionList>('/quick-scan/sessions');
	},

	/** One session and its pictures; the backend writes the opening to the system log. */
	async open(sessionId: string): Promise<QuickScanAdminSession> {
		return apiRequest<QuickScanAdminSession>(`/quick-scan/sessions/${sessionId}/admin`);
	},

	thumbnailUrl(sessionId: string, seq: number): string {
		return `${getApiBase()}/quick-scan/sessions/${sessionId}/admin/images/${seq}/thumbnail`;
	},

	fileUrl(sessionId: string, seq: number): string {
		return `${getApiBase()}/quick-scan/sessions/${sessionId}/admin/images/${seq}/file`;
	},

	/** A ZIP of the session's pictures, a copy for recovery: the backend changes nothing on the session. */
	downloadUrl(sessionId: string): string {
		return `${getApiBase()}/quick-scan/sessions/${sessionId}/admin/download`;
	},

	/** The session's pictures are removed from the unit. */
	async remove(sessionId: string): Promise<{ removed: number }> {
		return apiRequest<{ removed: number }>(`/quick-scan/sessions/${sessionId}/admin`, {
			method: 'DELETE'
		});
	}
};

export const quickScanApi = {
	/** The signed-in person's open session, or null. */
	async session(): Promise<QuickScanSession | null> {
		const body = await apiRequest<{ session: QuickScanSession | null }>('/quick-scan/session');
		return body.session;
	},

	/**
	 * Start a session; 409 quick_scan_session_open while one is open, 409
	 * quick_scan_holds_cameras or cameras_in_use while another person uses the cameras.
	 */
	async start(): Promise<QuickScanSession> {
		return apiRequest<QuickScanSession>('/quick-scan/session', { method: 'POST' });
	},

	/** The person finished taking pictures: the session no longer holds the cameras. */
	async finish(): Promise<QuickScanSession> {
		return apiRequest<QuickScanSession>('/quick-scan/session/finish', { method: 'POST' });
	},

	/** An administrator releases the cameras a quick scan holds; the pictures stay. */
	async releaseHold(): Promise<{ released: string[] }> {
		return apiRequest<{ released: string[] }>('/quick-scan/hold/release', { method: 'POST' });
	},

	/**
	 * Take one picture with each camera asked for. A repeated `clientCaptureId`
	 * is answered from the pictures it stored. As slow as a page capture, so
	 * it waits as long (CAMERA_REQUEST_TIMEOUT_MS).
	 */
	async capture(
		sessionId: string,
		cameras: QuickScanCameras,
		clientCaptureId: string
	): Promise<{ images: QuickScanImage[]; session: QuickScanSession }> {
		return apiRequest(`/quick-scan/sessions/${sessionId}/capture`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify({ cameras, client_capture_id: clientCaptureId })
		});
	},

	/** Remove one picture; returns the session as it is after. */
	async deleteImage(sessionId: string, seq: number): Promise<QuickScanSession> {
		return apiRequest<QuickScanSession>(`/quick-scan/sessions/${sessionId}/images/${seq}`, {
			method: 'DELETE'
		});
	},

	thumbnailUrl(sessionId: string, seq: number): string {
		return `${getApiBase()}/quick-scan/sessions/${sessionId}/images/${seq}/thumbnail`;
	},

	fileUrl(sessionId: string, seq: number): string {
		return `${getApiBase()}/quick-scan/sessions/${sessionId}/images/${seq}/file`;
	},

	/** The ZIP of every picture, for a download link; the session cookie goes with it. */
	downloadUrl(sessionId: string): string {
		return `${getApiBase()}/quick-scan/sessions/${sessionId}/download`;
	},

	/** After a complete download: the pictures are removed from the unit. */
	async collected(sessionId: string): Promise<{ removed: number }> {
		return apiRequest<{ removed: number }>(`/quick-scan/sessions/${sessionId}/collected`, {
			method: 'POST'
		});
	},

	/** The pictures are removed from the unit without being collected. */
	async discard(sessionId: string): Promise<{ removed: number }> {
		return apiRequest<{ removed: number }>(`/quick-scan/sessions/${sessionId}/discard`, {
			method: 'POST'
		});
	},

	/**
	 * The USB drives plugged into the unit that a copy may go to. Asked of
	 * `base`, the backend's loopback address (first-run.ts, directBackendBase):
	 * the backend answers only a request from the unit's own screen, and a
	 * request through nginx never is one.
	 */
	async usbDrives(base: string): Promise<QuickScanUsbDrives> {
		return apiRequest<QuickScanUsbDrives>(`${base}/quick-scan/usb-drives`);
	},

	/**
	 * Copy the pictures to a USB drive on the unit, in the background. Once
	 * every picture was copied and checked and the drive released, the backend
	 * removes them from the unit. Sent to `base`, the backend's loopback
	 * address, as usbDrives is.
	 */
	async startUsbCopy(sessionId: string, device: string, base: string): Promise<{ job_id: string }> {
		return apiRequest<{ job_id: string }>(`${base}/quick-scan/sessions/${sessionId}/usb-copy`, {
			method: 'POST',
			body: JSON.stringify({ device })
		});
	},

	async usbCopyStatus(sessionId: string, jobId: string): Promise<QuickScanUsbStatus> {
		return apiRequest<QuickScanUsbStatus>(
			`/quick-scan/sessions/${sessionId}/usb-copy/status/${jobId}`
		);
	}
};
