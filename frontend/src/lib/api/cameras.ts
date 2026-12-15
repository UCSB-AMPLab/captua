// The camera requests (camerasApi): detection, roles, capture, calibration,
// controls, settings and the alignment card; the camera shapes; and the
// checks of the camera errors the capture screens read (a failed preview
// frame, a camera that does not answer).
//
// Version: 0.5.0

import type { FocalLengthNotice } from '../focal-length';
import { ApiError, CAMERA_REQUEST_TIMEOUT_MS, apiRequest, apiRequestBlob } from './client';

// ============================================================================
// CAMERAS API
// ============================================================================

export interface CameraDevice {
	hardware_id: string;
	model: string;
	index: number;
	location?: string;
	machine_id?: string;
	label?: string;
	calibrated: boolean;
	// Calibration data
	lens_position?: number;
	awb_gains?: [number, number];
	// Capture rotation (clockwise degrees) the appliance remembers for this
	// body: 0 | 90 | 180 | 270, or null/absent if it has never been set.
	orientation?: number | null;
	// Whether `orientation` is a value saved for this body (true) or the
	// default the backend reports for a body with none saved, which follows
	// its role (false). Absent from a backend that predates it, whose
	// `orientation` is null for a body with nothing saved.
	orientation_saved?: boolean;
	// The orientation the body's role expects, whatever is saved: 270 for
	// role left, 90 for right, 90 with no role (NEH-389). Absent from a
	// backend that predates it.
	default_orientation?: number;
	// Capabilities
	has_aperture_control?: boolean;
	supports_zoom?: boolean;
	// NEH-500: a Pi camera whose lens the rpicam-still driver sets through
	// its lens control, so its focus can be calibrated. Absent from a backend
	// that predates it.
	has_lens_control?: boolean;
	// NEH-339: the stepped zoom of a CHDK camera. zoom_steps is the count of
	// steps (64 on the PowerShot A2500, so the steps run 0..zoom_steps - 1);
	// zoom_step is the step the camera last confirmed. Both are null until the
	// camera has entered shooting mode, which a preview or a test capture
	// causes, and absent from a backend that predates them.
	zoom_steps?: number | null;
	zoom_step?: number | null;
	// NEH-342: the page this body photographs, stored per body. `role` is
	// the one on record (null when none), `role_confirmed` whether an operator
	// confirmed it; `role_guess` is the backend's guess for a body without a
	// confirmed role, and `role_guess_source` what it is based on. A guess is
	// never a role: nothing is chosen or saved from it. Absent from a backend
	// that predates them.
	role?: CameraRole | null;
	role_confirmed?: boolean;
	role_guess?: CameraRole | null;
	role_guess_source?: string | null;
	// Why this body may not capture, in the backend's English (two bodies on
	// one parity, a body with no identity); null when it is ready. Absent
	// from a backend that predates it.
	error?: string | null;
	// NEH-363: the page parity on a CHDK body's card ("odd", "even", null
	// for none; null on other backends), and the body's USB serial, null
	// where the backend cannot read one.
	side?: 'odd' | 'even' | null;
	serial?: string | null;
	// NEH-418: true when the camera's start has not returned for the
	// backend's limit (a Canon body that does not answer). Absent from a
	// backend that predates it.
	not_answering?: boolean;
	// NEH-346: the unit's exposure on this camera, as $lib/exposure reads it
	// (readDeviceExposure). Absent from a backend that predates it.
	exposure?: unknown;
}

// NEH-342: the page a camera photographs.
export type CameraRole = 'left' | 'right';

// Why GET /cameras/setup says an answer is needed. `message` is the
// backend's English, for the console only; the screen maps `code`.
export type CameraSetupCode =
	| 'identity_missing'
	| 'identity_ambiguous'
	| 'role_unconfirmed'
	| 'role_conflict'
	| 'pair_changed'
	| 'port_changed';

export interface CameraSetupReason {
	code: CameraSetupCode;
	message: string;
	hardware_ids: (string | null)[];
}

export interface CameraSetup {
	needs_setup: boolean;
	reasons: CameraSetupReason[];
	// The bodies last confirmed as the left and the right page; null when
	// no pair has been confirmed on this unit.
	confirmed_pair: { left: string; right: string } | null;
}

// The answer to camerasApi.setRoles(): the device rows with their new
// roles, and the set-up as it stands after the save.
export interface CameraRolesResponse {
	devices: CameraDevice[];
	setup: CameraSetup;
}

export interface CaptureRequest {
	project_name: string;
	camera_index?: number;
	resolution?: string;
	include_resolution_in_filename?: boolean;
	rotate_deg?: number;
	record_id?: number;
	record_title?: string;
	volume_id?: number;
	// With record_id: the current images the retake replaces; the backend
	// refuses with 409 record_changed when they are not (NEH-388).
	expected_image_ids?: number[];
	// The capture's own id, a lower-case UUID, fresh for each attempt
	// (NEH-401, src/lib/capture-check.ts): the backend stores it with the
	// capture, and camerasApi.captureRequest asks for it.
	client_capture_id?: string;
	// True takes the capture while a lens reads AF, for this request only
	// ("Capture anyway"); otherwise the backend refuses 409 lens_on_af (NEH-335).
	allow_lens_af?: boolean;
	// An administrator's "Capture anyway" while a camera's recorded alignment
	// needs adjusting, for this request only; otherwise the backend refuses
	// 409 camera_alignment_adjust, and 403 alignment_override_admin_only when
	// anyone else sends it (NEH-462).
	allow_misaligned_camera?: boolean;
}

export interface DualCaptureRequest {
	project_name: string;
	resolution?: string;
	include_resolution_in_filename?: boolean;
	stagger_ms?: number;
	rotate_deg_cam0?: number;
	rotate_deg_cam1?: number;
	record_id?: number;
	record_title?: string;
	sequence?: number;
	volume_id?: number;
	left_camera_index?: number;
	// Inserts the new record right after this record of the volume, moving
	// every later record's sequence up one (NEH-316). Not with record_id.
	afterRecordId?: number;
	// As in CaptureRequest (NEH-388).
	expected_image_ids?: number[];
	// As in CaptureRequest (NEH-401).
	client_capture_id?: string;
	// As in CaptureRequest (NEH-335).
	allow_lens_af?: boolean;
	// As in CaptureRequest (NEH-462).
	allow_misaligned_camera?: boolean;
}

// The alignment card (NEH-462), read by the backend's capture.alignment_card:
// codes and numbers only; src/lib/alignment.ts words the advice.
export type AlignmentBand = 'good' | 'acceptable' | 'adjust';

export interface AlignmentGutter {
	picture_edge: 'top' | 'bottom' | 'left' | 'right';
	// True when the gutter side is inside the picture (part of the facing page shows).
	inside: boolean;
	distance_mm: number;
	signed_mm: number;
	// The same at the card's front end and at its back end.
	front_end_signed_mm: number;
	back_end_signed_mm: number;
	// The picture leaves out more of the page at the gutter than it may.
	outside_beyond_tolerance: boolean;
}

export interface AlignmentResult {
	read: boolean;
	// Why the card was not read: 'no_markers', 'one_marker', 'wrong_card' (only
	// the other camera's card is in the picture), 'inconsistent' (the markers
	// found do not agree on one flat card) or 'unreadable'.
	why?: string;
	card_version?: string;
	// The card read: the left camera's or the right camera's.
	card?: 'left_camera' | 'right_camera' | null;
	markers_found?: number[];
	// The card's markers that lie in the picture large enough to be read.
	markers_expected_in_view?: number[];
	// Markers found but dropped as disagreeing with one flat card.
	markers_dropped?: number;
	card_too_small?: boolean;
	// Where the camera points along the gutter, less the pane's centre, positive toward the back.
	aim_mm?: number;
	aim_band?: AlignmentBand;
	// The lens axis's lean along the gutter, positive toward the back (away from the front of the glass).
	yaw_deg?: number;
	// Judged on a photograph only ('adjust' beyond the yaw limit); null on a live frame.
	yaw_band?: 'good' | 'adjust' | null;
	// The camera's place along the gutter less the pane's centre, positive toward the back.
	position_mm?: number;
	// The distance from the card's front end, against the front of the glass, to the pane's centre.
	front_stop_to_centre_mm?: number;
	// The worse of aim_band and yaw_band.
	band?: AlignmentBand;
	// Reported only, with no band: rotation about the lens axis, total tilt, tilt about the gutter side.
	rotation_deg?: number;
	tilt_deg?: number;
	tilt_about_gutter_deg?: number;
	gutter?: AlignmentGutter | null;
	dpi_along_gutter?: number;
	dpi_across_gutter?: number;
	card_fill_fraction?: number;
	reprojection_error_px?: number;
	focal_mm?: number | null;
	focal_source?: string;
	focal_assumed?: boolean;
	distortion?: string;
}

export interface AlignmentRecord {
	recorded_at: string;
	recorded_by: string;
	role: 'left' | 'right';
	pair: { left: string | null; right: string | null };
	readings: AlignmentResult;
}

// The bands' limits, at or below each: the aim's [good, acceptable] and
// the yaw's [adjust beyond].
export interface AlignmentLimits {
	aim_mm: [number, number];
	yaw_deg: [number];
}

export interface AlignmentReading {
	camera_index: number;
	rotation_deg: number | null;
	result: AlignmentResult;
	// Base64 JPEG of the picture with the card's outline drawn on it.
	overlay_jpeg: string | null;
	// The set-up step's record; always null for the camera check's reading.
	recorded: AlignmentRecord | null;
	// Absent from a backend that does not send them.
	limits?: AlignmentLimits;
}

// One live reading of the card from the camera's preview
// (POST /cameras/alignment-live/{n}).
export interface AlignmentLive {
	camera_index: number;
	rotation_deg: number | null;
	result: AlignmentResult;
	// Base64 JPEG of the upright preview frame with the card's outline drawn on it.
	frame_jpeg: string | null;
	// False until this camera has photographed the card once; the figures are then approximate.
	calibrated: boolean;
	limits: AlignmentLimits;
}

export interface AlignmentCamera {
	// The page role: 'left' the even/verso page, 'right' the odd/recto page.
	role: 'left' | 'right';
	hardware_id: string | null;
	state: 'missing' | 'stale' | 'recorded';
	band: AlignmentBand | null;
	alignment: AlignmentRecord | null;
	// Why a stale alignment is stale: another pair or role, or another card version.
	stale_reason?: 'pair' | 'card' | null;
}

export interface AlignmentStatus {
	step_due: boolean;
	cameras: AlignmentCamera[];
	// False when the unit cannot read the card (no OpenCV in the backend).
	available: boolean;
}

export interface CaptureResponse {
	success: boolean;
	file_path?: string;
	file_paths?: string[];
	record_id?: number;
	image_ids?: number[];
	timing?: unknown;
	error?: string;
	// Beside `error`, for a failure the capture screen names in its own
	// words: `focus_lens_not_set` when Captua could not set a camera's lens
	// (NEH-500), `capture_format_not_set` or `capture_format_body_unknown`
	// when it could not set a camera to its stored format (NEH-475), with
	// that camera's index. Absent or null otherwise.
	code?: string | null;
	camera_index?: number | null;
	// True when the answer is the capture stored earlier under the request's
	// client_capture_id, not a new picture.
	replayed?: boolean | null;
}

// GET /cameras/capture-requests/{id} (NEH-401): the capture stored under the
// id, as a capture request is answered, or `in_progress` while a request with
// the id is still running. Neither is a 404 with detail code `not_found`.
export type CaptureRequestState =
	| (CaptureResponse & { in_progress: false })
	| { in_progress: true };

// Result of camerasApi.testCapture(): the raw image plus the two timing/size
// headers the backend attaches (NEH-166). A missing header comes back as
// null, never as an error — apiRequestBlob() only throws for a non-ok
// response.
export interface TestCaptureResult {
	blob: Blob;
	seconds: number | null;
	bytes: number | null;
	// NEH-339: the lens's focal length in millimetres (X-Focal-Length), when
	// the backend sends it.
	focalLength: number | null;
}

export interface CalibrationRequest {
	camera_index?: number;
	resolution?: string;
}

export interface CalibrationResponse {
	success: boolean;
	// In diopters (picamera2); null from the rpicam-still driver.
	lens_position?: number | null;
	// The lens control's raw position (the rpicam-still driver, NEH-500);
	// null from picamera2. Never diopters.
	focus_absolute?: number | null;
	distance_meters?: number | null;
	af_time?: number | null;
	error?: string | null;
	// Beside `error`: focus_no_sharp_position, focus_no_lens_control or
	// focus_lens_not_set (focus-calibration.ts).
	code?: string | null;
}

export interface WhiteBalanceCalibrationRequest {
	camera_index?: number;
	resolution?: string;
	stabilization_frames?: number;
}

export interface WhiteBalanceCalibrationResponse {
	success: boolean;
	awb_gains?: number[];
	colour_temperature?: number;
	converged?: boolean;
	error?: string;
}

// Keep legacy Camera alias
export type Camera = CameraDevice;

export interface CameraCapabilities {
	backend: string;
	live_preview: boolean;
	focus_control: boolean;
	live_controls: boolean;
	zoom: boolean;
	autofocus_calibration: boolean;
	dslr_settings: boolean;
	// NEH-334: false on units whose cameras should not be polled for a
	// preview (DSLR and compact bodies); the capture screen then shows the
	// last capture and fetches a live frame only on request. Absent from a
	// backend that predates it, which polls as before.
	continuous_preview?: boolean;
	// NEH-339: true only for CHDK cameras, whose zoom is set in steps
	// (camerasApi.setZoomStep). Unrelated to `zoom`, the digital crop.
	zoom_steps?: boolean;
	// The capture formats the settings route accepts ("JPEG", "RAW+JPEG"), on
	// a DSLR and on a CHDK camera alike. Empty or absent when the backend
	// offers no choice, and then the panel shows no format selector.
	image_formats?: string[];
}

// The answer to camerasApi.setZoomStep(): the step the camera confirmed.
export interface ZoomStepResponse {
	detail: string;
	zoom_step: number;
}

// Whether the capture screen polls the preview continuously. Only an
// explicit false turns it off; a missing field or no capabilities at all
// keep the continuous preview.
export function hasContinuousPreview(caps: CameraCapabilities | null | undefined): boolean {
	return caps?.continuous_preview !== false;
}

export interface DSLRSettings {
	white_balance?: string;
	iso?: string;
	shutter_speed?: string;
	aperture?: string;
	image_format?: string;
	focus_mode?: string;
	flash_mode?: string;
}

export interface DSLRSettingsUpdate {
	iso?: string;
	shutter_speed?: string;
	aperture?: string;
	image_format?: string;
}

export const camerasApi = {
	/**
	 * List available camera devices
	 */
	async listDevices(): Promise<CameraDevice[]> {
		return apiRequest<CameraDevice[]>('/cameras/devices', { timeoutMs: CAMERA_REQUEST_TIMEOUT_MS });
	},

	/**
	 * Legacy alias
	 */
	async list(): Promise<CameraDevice[]> {
		return this.listDevices();
	},

	/**
	 * Rescan USB camera ports and close stale sessions.
	 * Operators only. Returns the refreshed device list, same shape as listDevices().
	 */
	async rescan(): Promise<CameraDevice[]> {
		return apiRequest<CameraDevice[]>('/cameras/rescan', {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST'
		});
	},

	/**
	 * Single camera capture
	 */
	async capture(data: CaptureRequest): Promise<CaptureResponse> {
		return apiRequest<CaptureResponse>('/cameras/capture', {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Take a single test capture from the dashboard's camera panel and return
	 * the image itself rather than saving a record (NEH-166) — the operator
	 * uses this to see what the camera actually took, not to build a project.
	 *
	 * The path is settled: POST /cameras/test-capture/{camera_index}, chosen
	 * literal-first so it cannot collide with /cameras/{id} (cameras.py). The
	 * route also takes ?resolution= and defaults to medium; this client has no
	 * way to pass it.
	 */
	async testCapture(
		cameraIndex: number,
		options: { focusCheck?: boolean } = {}
	): Promise<TestCaptureResult> {
		// The focus check (NEH-339) asks for the bounded mode: the backend
		// answers within about 20 s, with a 504 when no picture arrived (a lens
		// on AF that cannot find focus does not fire). The dashboard does not.
		const query = options.focusCheck ? '?focus_check=true' : '';
		const { blob, headers } = await apiRequestBlob(`/cameras/test-capture/${cameraIndex}${query}`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST'
		});
		const parseNumericHeader = (value: string | null): number | null => {
			if (value === null) return null;
			const n = Number(value);
			return Number.isNaN(n) ? null : n;
		};
		const focal = parseNumericHeader(headers.get('X-Focal-Length'));
		return {
			blob,
			seconds: parseNumericHeader(headers.get('X-Capture-Seconds')),
			bytes: parseNumericHeader(headers.get('X-Capture-Bytes')),
			focalLength: focal !== null && focal > 0 ? focal : null
		};
	},

	/**
	 * The state of a capture sent with `clientCaptureId` (NEH-401): stored,
	 * or still running. A 404 whose detail code is `not_found` means neither;
	 * a 404 without it, a backend that has no such route.
	 */
	/**
	 * The volume's open focal length notice, or null (NEH-302): while one is
	 * open, the volume's page captures are refused with 409
	 * focal_length_notice_open.
	 */
	async getFocalLengthNotice(volumeId: number): Promise<FocalLengthNotice | null> {
		const answer = await apiRequest<{ notice: FocalLengthNotice | null }>(
			`/cameras/focal-length-notice?volume_id=${encodeURIComponent(String(volumeId))}`
		);
		return answer?.notice ?? null;
	},

	/** Close the volume's open focal length notices (NEH-302); the records keep their flag. */
	async dismissFocalLengthNotice(volumeId: number): Promise<{ dismissed: number }> {
		return apiRequest<{ dismissed: number }>('/cameras/focal-length-notice/dismiss', {
			method: 'POST',
			body: JSON.stringify({ volume_id: volumeId })
		});
	},

	async captureRequest(clientCaptureId: string): Promise<CaptureRequestState> {
		return apiRequest<CaptureRequestState>(
			`/cameras/capture-requests/${encodeURIComponent(clientCaptureId)}`
		);
	},

	/**
	 * Dual camera capture (left + right)
	 */
	async captureDual(data: DualCaptureRequest): Promise<CaptureResponse> {
		return apiRequest<CaptureResponse>('/cameras/capture/dual', {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Autofocus calibration
	 */
	async calibrate(data: CalibrationRequest = {}): Promise<CalibrationResponse> {
		return apiRequest<CalibrationResponse>('/cameras/calibrate', {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * White balance calibration
	 */
	async calibrateWhiteBalance(
		data: WhiteBalanceCalibrationRequest = {}
	): Promise<WhiteBalanceCalibrationResponse> {
		return apiRequest<WhiteBalanceCalibrationResponse>('/cameras/calibrate/white-balance', {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Commit manually-sampled AWB gains to the registry.
	 * Called after the user clicks a neutral area in the live preview.
	 */
	async commitWhiteBalance(
		cameraIndex: number,
		awbGains: [number, number]
	): Promise<WhiteBalanceCalibrationResponse> {
		return apiRequest<WhiteBalanceCalibrationResponse>('/cameras/calibrate/white-balance/manual', {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify({ camera_index: cameraIndex, awb_gains: awbGains })
		});
	},

	/**
	 * Get current focus (lens position in dioptres)
	 */
	async getFocus(cameraIndex: number): Promise<{ camera_index: number; lens_position: number }> {
		return apiRequest<{ camera_index: number; lens_position: number }>(
			`/cameras/focus/${cameraIndex}`,
			{ timeoutMs: CAMERA_REQUEST_TIMEOUT_MS }
		);
	},

	/**
	 * Set manual focus (lens position in dioptres; 0 = infinity, 10 ≈ 10 cm)
	 */
	async setFocus(
		cameraIndex: number,
		lensPosition: number
	): Promise<{ camera_index: number; lens_position: number }> {
		return apiRequest<{ camera_index: number; lens_position: number }>(
			`/cameras/focus/${cameraIndex}`,
			{
				timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
				method: 'POST',
				body: JSON.stringify({ lens_position: lensPosition })
			}
		);
	},

	/**
	 * Apply live camera controls (exposure, white balance, gain, etc.)
	 */
	async setCameraControls(cameraIndex: number, controls: CameraControlsRequest): Promise<void> {
		await apiRequest(`/cameras/settings/${cameraIndex}`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify(controls)
		});
	},

	/**
	 * Set the zoom of a CHDK camera to a step, 0..zoom_steps - 1 (NEH-339).
	 * Resolves with the step the camera confirmed; a move takes about a
	 * second. Refusals keep the backend's status and detail: 422 for a step
	 * out of range or not an integer (a string detail, or pydantic's list,
	 * kept in ApiError.detail), 501 for a backend without stepped zoom, 404
	 * for no camera at that index, 502 when the camera did not move the lens
	 * or did not answer.
	 */
	async setZoomStep(cameraIndex: number, step: number): Promise<ZoomStepResponse> {
		return apiRequest<ZoomStepResponse>(`/cameras/settings/${cameraIndex}`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify({ zoom_step: step })
		});
	},

	/**
	 * Delete stale preview temp files from /tmp (captua_preview_c*.jpg).
	 * Safe to call at any time — active previews recreate the file on the next poll.
	 */
	async flushPreviewTmp(): Promise<{ deleted: number; detail: string }> {
		return apiRequest<{ deleted: number; detail: string }>('/cameras/preview/tmp', {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'DELETE'
		});
	},

	/**
	 * Get current backend capabilities (live_preview, focus_control, etc.)
	 */
	async getCapabilities(): Promise<CameraCapabilities> {
		return apiRequest<CameraCapabilities>('/cameras/capabilities', {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * The unit's exposure and each open camera's state (NEH-346); read with
	 * readExposureReport from $lib/exposure. Nothing is sent to a camera.
	 */
	async getExposure(): Promise<unknown> {
		return apiRequest<unknown>('/cameras/exposure', { timeoutMs: CAMERA_REQUEST_TIMEOUT_MS });
	},

	/**
	 * Store the unit's exposure (administrators only); a null value leaves that
	 * setting to the camera. Captua then sets it on the open cameras.
	 * Refusals: 422 exposure_choice_refused, 409 exposure_choices_unknown.
	 */
	async setExposure(values: {
		white_balance: string | null;
		iso: string | null;
		shutter_speed: string | null;
		aperture: string | null;
	}): Promise<unknown> {
		return apiRequest<unknown>('/cameras/exposure', {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'PUT',
			body: JSON.stringify(values)
		});
	},

	/**
	 * Read current DSLR settings from the active PTP session.
	 * Available when the backend reports dslr_settings or image_formats; a CHDK
	 * camera answers with its stored image_format and the other fields null.
	 */
	async getDSLRSettings(cameraIndex: number): Promise<DSLRSettings> {
		return apiRequest<DSLRSettings>(`/cameras/dslr/${cameraIndex}/settings`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * Apply DSLR settings (ISO, shutter speed, aperture, image format).
	 * Only fields provided are applied; others are left at their current camera value.
	 * Available when the backend reports dslr_settings or image_formats. A CHDK
	 * camera takes image_format alone and answers 422 to any other field.
	 */
	async applyDSLRSettings(
		cameraIndex: number,
		settings: DSLRSettingsUpdate
	): Promise<DSLRSettings> {
		return apiRequest<DSLRSettings>(`/cameras/dslr/${cameraIndex}/settings`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'PUT',
			body: JSON.stringify(settings)
		});
	},

	/**
	 * Persist the capture rotation the appliance should remember for the body
	 * currently at `cameraIndex`. `hardwareId` pins the write to that specific
	 * body — the backend returns 409 if a different body now sits at
	 * that index, which callers should treat like any other save error (the
	 * next device refresh re-seeds the index from whatever is really there).
	 * Resolves once the write is acknowledged; the device row the backend
	 * returns is not needed by any caller, and apiRequest yields undefined on
	 * an empty response, so the promise is typed as void rather than as a row.
	 */
	async setOrientation(
		cameraIndex: number,
		hardwareId: string,
		orientation: number
	): Promise<void> {
		await apiRequest<CameraDevice>(`/cameras/${cameraIndex}/orientation`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'PUT',
			body: JSON.stringify({ orientation, hardware_id: hardwareId })
		});
	},

	/**
	 * Whether the unit needs to be told which camera photographs which page
	 * (NEH-342), and why. A backend that predates the route answers 404,
	 * which reads as "no set-up needed", so the capture screen behaves as it
	 * did before; any other failure throws.
	 */
	async getSetup(): Promise<CameraSetup> {
		try {
			return await apiRequest<CameraSetup>('/cameras/setup', {
				timeoutMs: CAMERA_REQUEST_TIMEOUT_MS
			});
		} catch (err) {
			if (err instanceof ApiError && err.status === 404) {
				return { needs_setup: false, reasons: [], confirmed_pair: null };
			}
			throw err;
		}
	},

	/**
	 * Write a page parity, and with it an identity, onto a CHDK body's card
	 * (POST /cameras/side/{n}, NEH-363). Administrators only. Answers the
	 * device list after the write, in which the body has usually moved
	 * index. Refusals keep the backend's status: 409 when another connected
	 * body shoots that parity, 404 when no body is at that index, 501 on
	 * another backend, 502 when the write failed, 503 when the cameras are
	 * unavailable.
	 */
	async assignSide(cameraIndex: number, side: 'odd' | 'even'): Promise<CameraDevice[]> {
		return apiRequest<CameraDevice[]>(`/cameras/side/${cameraIndex}`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify({ side })
		});
	},

	/**
	 * Save both roles in one request (PUT /cameras/roles, NEH-342): the body
	 * that photographs the left page and the one that photographs the right.
	 * Refusals keep the backend's status and detail: 422 for equal or empty
	 * ids; 409 with `{code: "camera_not_connected" | "camera_identity_unusable",
	 * message}`; 503 when the storage or the camera listing is unavailable.
	 */
	async setRoles(leftHardwareId: string, rightHardwareId: string): Promise<CameraRolesResponse> {
		return apiRequest<CameraRolesResponse>('/cameras/roles', {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'PUT',
			body: JSON.stringify({
				left: { hardware_id: leftHardwareId },
				right: { hardware_id: rightHardwareId }
			})
		});
	},

	/**
	 * The cameras' alignment as recorded in the camera set-up, and whether the
	 * step is due (GET /cameras/alignment, NEH-462). Read from the unit's
	 * registry; no camera is touched.
	 */
	async getAlignment(): Promise<AlignmentStatus> {
		return apiRequest<AlignmentStatus>('/cameras/alignment');
	},

	/**
	 * The camera check's "Check alignment with the card": a test capture with
	 * the camera and the card read in it (POST /cameras/alignment-check/{n}).
	 * Nothing is recorded. 503 with code alignment_unavailable when the unit
	 * cannot read the card; the test capture's own errors otherwise.
	 */
	async checkAlignment(cameraIndex: number): Promise<AlignmentReading> {
		return apiRequest<AlignmentReading>(`/cameras/alignment-check/${cameraIndex}`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST'
		});
	},

	/**
	 * The camera set-up's alignment step (POST /cameras/alignment/{n}):
	 * administrators only. As checkAlignment, and the reading is recorded for
	 * the camera when the card was read. 409 alignment_role_unknown when the
	 * camera holds no confirmed page.
	 */
	async recordAlignment(cameraIndex: number): Promise<AlignmentReading> {
		return apiRequest<AlignmentReading>(`/cameras/alignment/${cameraIndex}`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST'
		});
	},

	/**
	 * One live reading of the card from the camera's preview (POST
	 * /cameras/alignment-live/{n}): nothing is recorded and no picture is
	 * taken. 503 with code preview_frame_failed when the camera sent no frame
	 * this time (the next request may get one), alignment_unavailable when
	 * the unit cannot read the card; 404 when the camera is not connected.
	 */
	async liveAlignment(cameraIndex: number): Promise<AlignmentLive> {
		return apiRequest<AlignmentLive>(`/cameras/alignment-live/${cameraIndex}`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS,
			method: 'POST'
		});
	},

	/**
	 * One preview frame from a camera: GET /cameras/preview/{n}, the request
	 * the capture screen polls (LiveViewport), asked for once. Throws on any
	 * non-ok answer; a 404 means the camera is not connected or gave no frame,
	 * and the 503 that isPreviewFrameFailed recognises means it is connected
	 * but sent no frame this time.
	 */
	async previewFrame(cameraIndex: number): Promise<Blob> {
		const { blob } = await apiRequestBlob(`/cameras/preview/${cameraIndex}`, {
			timeoutMs: CAMERA_REQUEST_TIMEOUT_MS
		});
		return blob;
	}
};

// GET /cameras/preview/{n} answers 503 with detail
// {code: "preview_frame_failed", message} when the camera is connected but
// sent no frame (NEH-349); the next request may get one. It is per camera.
// A backend without it never sends this code, and its other 503 (the
// capture system not loaded) has a string detail.
export const PREVIEW_FRAME_FAILED_CODE = 'preview_frame_failed';

function isPreviewFrameFailedDetail(status: number | undefined, detail: unknown): boolean {
	return (
		status === 503 &&
		typeof detail === 'object' &&
		detail !== null &&
		(detail as { code?: unknown }).code === PREVIEW_FRAME_FAILED_CODE
	);
}

/** Whether an error thrown by camerasApi.previewFrame is that 503. */
export function isPreviewFrameFailed(error: unknown): boolean {
	return error instanceof ApiError && isPreviewFrameFailedDetail(error.status, error.detail);
}

/**
 * The same test on a raw response, for the pollers that fetch the frame
 * themselves. It reads a clone, so the response's body is left unread.
 */
export async function isPreviewFrameFailedResponse(response: Response): Promise<boolean> {
	if (response.status !== 503) return false;
	try {
		const body = await response.clone().json();
		return isPreviewFrameFailedDetail(response.status, body?.detail);
	} catch {
		return false;
	}
}

// NEH-418: the preview, test-capture and page capture routes answer 503
// with detail {code: "camera_not_answering", camera_index, message} for a
// camera whose start has not returned for the backend's limit.
export const CAMERA_NOT_ANSWERING_CODE = 'camera_not_answering';

function isCameraNotAnsweringDetail(status: number | undefined, detail: unknown): boolean {
	return (
		status === 503 &&
		typeof detail === 'object' &&
		detail !== null &&
		(detail as { code?: unknown }).code === CAMERA_NOT_ANSWERING_CODE
	);
}

/** Whether an error thrown by a camera request is that 503. */
export function isCameraNotAnswering(error: unknown): boolean {
	return error instanceof ApiError && isCameraNotAnsweringDetail(error.status, error.detail);
}

/** The same test on a raw response; it reads a clone, so the body is left unread. */
export async function isCameraNotAnsweringResponse(response: Response): Promise<boolean> {
	if (response.status !== 503) return false;
	try {
		const body = await response.clone().json();
		return isCameraNotAnsweringDetail(response.status, body?.detail);
	} catch {
		return false;
	}
}

// Camera controls request interface (all fields optional)
export interface CameraControlsRequest {
	ae_enable?: boolean; // Auto-exposure on/off
	awb_enable?: boolean; // Auto white-balance on/off
	exposure_value?: number; // EV compensation (ae_enable must be true)
	exposure_time_us?: number; // Manual shutter in microseconds
	analogue_gain?: number; // Manual gain (ISO 100 ≈ 1.0)
	colour_gains?: [number, number]; // Manual WB as [red_gain, blue_gain]
	zoom_factor?: number; // ScalerCrop digital zoom (1.0 = full sensor, no zoom)
}
