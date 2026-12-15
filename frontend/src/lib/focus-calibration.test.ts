// NEH-500: what the camera panel shows for a focus calibration's answer
// (POST /cameras/calibrate). A position in dioptres (picamera2) and a raw
// lens position (the rpicam-still driver) each have their own line; a
// failure with a code has its own message, and anything else the generic
// one. The backend's `error` text is never shown.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import { es } from './i18n/es';
import { en } from './i18n/en';
import { calibrationOutcome } from './focus-calibration';

describe('calibrationOutcome', () => {
	it('a position in dioptres keeps the diopters line', () => {
		expect(calibrationOutcome({ success: true, lens_position: 2.5 }, en)).toEqual({
			ok: true,
			text: en.cam_focus_result(2.5),
			lensPosition: 2.5
		});
	});

	it('a raw lens position has its own line', () => {
		for (const msgs of [en, es]) {
			expect(
				calibrationOutcome({ success: true, lens_position: null, focus_absolute: 1728 }, msgs)
			).toEqual({ ok: true, text: msgs.cam_focus_set_lens_position(1728), lensPosition: null });
		}
		expect(en.cam_focus_set_lens_position(1728)).toBe('Focus set. Lens position: 1728.');
	});

	it('success without either position is a failure', () => {
		expect(calibrationOutcome({ success: true }, en)).toEqual({
			ok: false,
			text: en.cam_af_failed,
			lensPosition: null
		});
	});

	it('each code has its own message, and the backend text is never shown', () => {
		const failed = (code: string) =>
			calibrationOutcome({ success: false, error: 'English from the backend', code }, en).text;
		expect(failed('focus_no_sharp_position')).toBe(en.cam_focus_no_sharp_position);
		expect(failed('focus_no_lens_control')).toBe(en.cam_focus_no_lens_control);
		expect(failed('focus_lens_not_set')).toBe(
			en.lv_err_focus_lens_not_set(en.lv_camera_in_sentence({ single: true }))
		);
		expect(failed('something_else')).toBe(en.cam_af_failed);
		expect(calibrationOutcome({ success: false, error: 'boom' }, en).text).toBe(en.cam_af_failed);
	});

	it('the English texts', () => {
		expect(en.cam_focus_no_sharp_position).toBe(
			'Captua found no lens position that gives a sharper picture. Check that a page is in view and lit, then calibrate the focus again.'
		);
		expect(en.cam_focus_no_lens_control).toBe('This camera has no focus that Captua can set.');
		expect(en.lv_err_focus_lens_not_set('the left camera')).toBe(
			"Captua could not set the focus of the left camera. Restart the unit. If that does not help, check the camera's cable."
		);
	});
});
