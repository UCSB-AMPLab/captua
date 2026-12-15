// What the camera panel shows for a focus calibration's answer (POST
// /cameras/calibrate in app/api/cameras.py). picamera2 answers a position
// in diopters (`lens_position`), shown as cam_focus_result; the rpicam-still
// driver answers the lens control's raw position (`focus_absolute`, NEH-500),
// shown as cam_focus_set_lens_position. A failure is answered 200 with
// `success: false`, its English `error`, and for the failures an operator
// can cause or meet a `code`: focus_no_sharp_position, focus_no_lens_control
// and focus_lens_not_set each have a message; anything else gets
// cam_af_failed. The backend's `error` is never shown.
//
// No import of api.ts, so the tests run in plain node.
//
// Version: 0.5.0

import type { Messages } from './i18n';

/** The fields of a calibration answer this file reads. */
export interface CalibrationAnswer {
	success: boolean;
	lens_position?: number | null;
	focus_absolute?: number | null;
	error?: string | null;
	code?: string | null;
}

/**
 * The line the panel shows for a calibration answer: `ok` for a stored
 * position, its `text`, and `lensPosition`, the position in diopters for
 * the manual focus slider, or null when the answer carries none.
 */
export function calibrationOutcome(
	result: CalibrationAnswer,
	msgs: Messages
): { ok: boolean; text: string; lensPosition: number | null } {
	if (result.success && result.lens_position != null) {
		return {
			ok: true,
			text: msgs.cam_focus_result(result.lens_position),
			lensPosition: result.lens_position
		};
	}
	if (result.success && result.focus_absolute != null) {
		return {
			ok: true,
			text: msgs.cam_focus_set_lens_position(result.focus_absolute),
			lensPosition: null
		};
	}
	return { ok: false, text: failureText(result.code, msgs), lensPosition: null };
}

function failureText(code: string | null | undefined, msgs: Messages): string {
	switch (code) {
		case 'focus_no_sharp_position':
			return msgs.cam_focus_no_sharp_position;
		case 'focus_no_lens_control':
			return msgs.cam_focus_no_lens_control;
		case 'focus_lens_not_set':
			// The panel shows the camera it calibrates; the message names it plainly.
			return msgs.lv_err_focus_lens_not_set(msgs.lv_camera_in_sentence({ single: true }));
		default:
			return msgs.cam_af_failed;
	}
}
