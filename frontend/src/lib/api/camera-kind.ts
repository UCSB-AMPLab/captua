// The unit's kind of camera (NEH-252, NEH-348): cameraKindApi and its shapes.
//
// Version: 0.5.0

import { apiRequest } from './client';

// =============================================================================
// Camera kind API (NEH-252, NEH-348)
// =============================================================================

/** The kinds of camera the unit can drive, by their driver names. */
export type CameraKindName = 'picamera2' | 'gphoto2' | 'chdk';

/**
 * GET /system/camera-kind (every signed-in role, the testing account
 * included), answered even when no camera driver can be built. GET
 * /cameras/capabilities carries the same keys after its flags. A null count
 * is one that could not be measured. `configured` is the kind in effect,
 * which a CAMERA_BACKEND set in the environment can name outside the three
 * (`subprocess` counts as Pi cameras).
 */
export interface CameraKindWire {
	configured: string;
	source: string;
	stored: CameraKindName | null;
	pending_restart: boolean;
	detected: CameraKindName | null;
	connected: { [K in CameraKindName]: number | null };
	available: { [K in CameraKindName]: boolean };
	mixed: boolean;
	mismatch: boolean;
	// The CAMERA_BACKEND the backend set aside at its start because it names
	// no driver (NEH-405); absent from a backend before 0.4.0.
	ignored_environment?: string | null;
}

/** The answer to PUT and DELETE /system/camera-kind; `kind` is null after a DELETE. */
export interface CameraKindChange {
	kind: CameraKindName | null;
	configured: string;
	restart: 'restarting' | 'restart_needed' | 'not_needed';
}

export const cameraKindApi = {
	async get(): Promise<CameraKindWire> {
		return apiRequest<CameraKindWire>('/system/camera-kind');
	},

	/**
	 * Store the kind (admin). A refusal is a 409 whose detail is {code,
	 * message}: busy_capturing, offsite_job_running, backend_restarting or
	 * driver_unavailable.
	 */
	async set(kind: CameraKindName): Promise<CameraKindChange> {
		return apiRequest<CameraKindChange>('/system/camera-kind', {
			method: 'PUT',
			body: JSON.stringify({ kind })
		});
	},

	/** Clear the stored kind, so the unit follows the cameras connected (admin); same refusals. */
	async clear(): Promise<CameraKindChange> {
		return apiRequest<CameraKindChange>('/system/camera-kind', { method: 'DELETE' });
	}
};
