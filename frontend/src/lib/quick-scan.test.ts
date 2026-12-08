// Quick scan (NEH-354): who may use it, which body is the left camera and
// which the right, the message for each refusal, the steps of the volume,
// and the catalogue keys of the screen in both languages; the camera hold's
// two refusals, which name a person (NEH-354); who collects only, with the
// switch off (NEH-491).
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import {
	cameraHoldOf,
	cameraHoldText,
	cameraIndices,
	hasQuickScanPictures,
	nextCollectStep,
	quickScanErrorText
} from './quick-scan';
import { canQuickScan, collectsQuickScanOnly } from './unit-mode';
import { en } from './i18n/en';
import { es } from './i18n/es';

describe('canQuickScan', () => {
	it('admits an administrator or an operator with quick scan switched on, and no one else', () => {
		expect(canQuickScan({ role: 'admin', quick_scan: true })).toBe(true);
		expect(canQuickScan({ role: 'operator', quick_scan: true })).toBe(true);
		expect(canQuickScan({ role: 'operator', quick_scan: false })).toBe(false);
		expect(canQuickScan({ role: 'operator' })).toBe(false);
		expect(canQuickScan({ role: 'reviewer', quick_scan: true })).toBe(false);
		expect(canQuickScan({ role: 'testing', quick_scan: true })).toBe(false);
		expect(canQuickScan(null)).toBe(false);
	});
});

describe('collectsQuickScanOnly (NEH-491)', () => {
	it('names an administrator or an operator whose quick scan is switched off, and no one else', () => {
		expect(collectsQuickScanOnly({ role: 'operator', quick_scan: false })).toBe(true);
		expect(collectsQuickScanOnly({ role: 'admin' })).toBe(true);
		expect(collectsQuickScanOnly({ role: 'operator', quick_scan: true })).toBe(false);
		expect(collectsQuickScanOnly({ role: 'quick_scan' })).toBe(false);
		expect(collectsQuickScanOnly({ role: 'reviewer', quick_scan: false })).toBe(false);
		expect(collectsQuickScanOnly({ role: 'testing' })).toBe(false);
		expect(collectsQuickScanOnly(null)).toBe(false);
	});

	it('counts a session as holding pictures only when it has one', () => {
		expect(hasQuickScanPictures(null)).toBe(false);
		expect(hasQuickScanPictures({ count: 0 })).toBe(false);
		expect(hasQuickScanPictures({ count: 1 })).toBe(true);
	});
});

describe('cameraIndices', () => {
	it('names the body that photographs the odd/recto page (role right) the left camera', () => {
		const devices = [
			{ index: 0, role: 'left', role_confirmed: true },
			{ index: 1, role: 'right', role_confirmed: true }
		];
		expect(cameraIndices(devices)).toEqual({ left: 1, right: 0 });
	});

	it('names no camera whose role is not confirmed', () => {
		expect(cameraIndices([{ index: 0, role: 'right', role_confirmed: false }])).toEqual({
			left: null,
			right: null
		});
	});
});

describe('quickScanErrorText', () => {
	const refusal = (status: number, code: string) => ({ status, detail: { code, message: 'x' } });

	it('words each refusal from the catalogue, never from the backend', () => {
		expect(quickScanErrorText(refusal(409, 'quick_scan_not_jpeg'), en)).toBe(en.qs_err_not_jpeg);
		expect(quickScanErrorText(refusal(409, 'quick_scan_full'), es)).toBe(es.qs_err_full);
		expect(quickScanErrorText(refusal(507, 'storage_reserve'), en)).toBe(en.qs_err_reserve);
		expect(quickScanErrorText(refusal(409, 'camera_setup_needed'), es)).toBe(
			es.qs_err_setup_needed
		);
		expect(quickScanErrorText(refusal(409, 'quick_scan_root_changed'), en)).toBe(
			en.qs_err_root_changed
		);
		expect(quickScanErrorText(refusal(409, 'quick_scan_capture_running'), en)).toBe(
			'Captua is still taking a picture. Wait for it, then try again.'
		);
		expect(quickScanErrorText(refusal(409, 'quick_scan_capture_running'), es)).toBe(
			es.qs_err_capture_running
		);
		expect(quickScanErrorText(refusal(409, 'quick_scan_format_unavailable'), es)).toBe(
			es.qs_err_format_unavailable
		);
		expect(quickScanErrorText(refusal(409, 'quick_scan_format_not_chosen'), en)).toBe(
			en.qs_err_format_not_chosen
		);
		expect(es.qs_err_format_not_chosen).not.toBe(en.qs_err_format_not_chosen);
		expect(quickScanErrorText(refusal(409, 'something_else'), en)).toBe(en.qs_err_other);
		expect(quickScanErrorText(new Error('offline'), en)).toBe(en.qs_err_other);
	});
});

describe('the camera hold', () => {
	const UNTIL = '2026-12-04T15:10:00+00:00';
	const held = (detail: Record<string, unknown>) => ({
		status: 409,
		detail: { code: 'quick_scan_holds_cameras', message: 'x', ...detail }
	});

	it('reads who holds the cameras and until when', () => {
		expect(cameraHoldOf(held({ username: 'ana', until: UNTIL }))).toEqual({
			username: 'ana',
			until: new Date(UNTIL)
		});
		expect(cameraHoldOf(held({ username: 'ana', until: 'later' }))).toBeNull();
		expect(cameraHoldOf(held({ until: UNTIL }))).toBeNull();
		expect(
			cameraHoldOf({ status: 409, detail: { code: 'cameras_in_use', username: 'ana' } })
		).toBeNull();
		expect(cameraHoldOf(new Error('offline'))).toBeNull();
	});

	it('names the holder in each language, with no clock time', () => {
		expect(cameraHoldText(held({ username: 'ana', until: UNTIL }), en)).toBe(
			'ana is using the cameras for a quick scan. You can capture when they finish, or once they have gone 10 minutes without taking a picture.'
		);
		expect(quickScanErrorText(held({ username: 'ana', until: UNTIL }), es)).toBe(
			'ana está usando las cámaras para una captura rápida. Podrás capturar cuando termine o cuando lleve 10 minutos sin tomar fotos.'
		);
		expect(cameraHoldText(new Error('offline'), en)).toBeNull();
	});

	it('names whoever did camera work for a volume a few minutes ago', () => {
		const inUse = { status: 409, detail: { code: 'cameras_in_use', username: 'beto' } };
		expect(quickScanErrorText(inUse, en)).toBe(
			'beto is using the cameras. Try again in a few minutes.'
		);
		expect(quickScanErrorText(inUse, es)).toBe(
			'beto está usando las cámaras. Vuelve a intentarlo en unos minutos.'
		);
		expect(quickScanErrorText({ status: 409, detail: { code: 'cameras_in_use' } }, en)).toBe(
			en.qs_err_other
		);
	});
});

describe('nextCollectStep', () => {
	it('asks for the confirmation once the backend records the download', () => {
		expect(nextCollectStep('waiting', null)).toBe('waiting');
		expect(nextCollectStep('waiting', '2026-12-04T15:00:00')).toBe('confirm');
		expect(nextCollectStep('idle', '2026-12-04T15:00:00')).toBe('confirm');
	});

	it('goes back to the download when a picture taken since clears it, and stays removed', () => {
		expect(nextCollectStep('confirm', null)).toBe('idle');
		expect(nextCollectStep('removed', '2026-12-04T15:00:00')).toBe('removed');
	});
});

describe('the quick scan catalogue keys', () => {
	it('are the same in both catalogues', () => {
		const keys = (c: object) =>
			Object.keys(c)
				.filter((k) => k.startsWith('qs_') || k.includes('quick_scan'))
				.sort();
		expect(keys(en)).toEqual(keys(es));
		expect(keys(en)).toContain('nav_quick_scan');
		expect(keys(en)).toContain('users_col_quick_scan');
	});

	it('count pictures and their size in each language', () => {
		expect(en.qs_count(1)).toBe('1 picture');
		expect(en.qs_count(1200)).toBe('1,200 pictures');
		expect(es.qs_count(1200)).toBe('1200 fotos');
		expect(en.qs_confirm_question(1)).toBe('Can you open the ZIP file and see the picture?');
		expect(en.qs_confirm_question(3)).toBe('Can you open the ZIP file and see all 3 pictures?');
		expect(es.qs_confirm_question(1)).toBe('¿Pudiste abrir el archivo ZIP y ver la foto?');
		expect(es.qs_confirm_question(3)).toBe('¿Pudiste abrir el archivo ZIP y ver las 3 fotos?');
		expect(en.qs_confirm_yes(1)).toBe('Yes, remove it from the unit');
		expect(en.qs_confirm_yes(2)).toBe('Yes, remove them from the unit');
		expect(es.qs_confirm_yes(1)).toBe('Sí, borrarla del equipo');
		expect(es.qs_confirm_yes(2)).toBe('Sí, borrarlas del equipo');
		expect(en.qs_removed(1)).toBe('Captua removed the picture from the unit.');
		expect(es.qs_removed(2)).toBe('Captua borró las fotos del equipo.');
		expect(es.qs_err_full).toContain('9999');
		expect(en.qs_err_full).toContain('9,999');
	});
});

describe('a quick scan capture refused for a camera that is not answering (NEH-499)', () => {
	const silent = (index: unknown) => ({
		status: 503,
		detail: { code: 'camera_not_answering', camera_index: index, message: 'x' }
	});

	it('names the camera by its number, as the capture screen does before the roles are set', () => {
		for (const msgs of [en, es]) {
			expect(quickScanErrorText(silent(1), msgs)).toBe(
				msgs.lv_camera_not_answering(msgs.lv_camera_in_sentence({ number: 2 }))
			);
		}
		expect(quickScanErrorText(silent(0), en)).toBe(
			'Captua gets no answer from camera 1. Turn it off and on again. If that does not help, restart the unit.'
		);
	});

	it('names a camera the backend does not know plainly', () => {
		expect(quickScanErrorText(silent(null), es)).toBe(
			es.lv_camera_not_answering(es.lv_camera_in_sentence({ single: true }))
		);
	});
});

describe('a quick scan capture that failed on one camera (NEH-484)', () => {
	const failed = (cameras?: unknown) => ({
		status: 500,
		detail: { code: 'quick_scan_capture_failed', message: 'x', cameras }
	});

	it('names the camera that failed, as the capture screen names it', () => {
		for (const msgs of [en, es]) {
			expect(quickScanErrorText(failed(['left']), msgs)).toBe(
				msgs.qs_err_camera_failed(msgs.lv_camera_in_sentence({ role: 'right' }))
			);
			expect(quickScanErrorText(failed(['right']), msgs)).toBe(
				msgs.qs_err_camera_failed(msgs.lv_camera_in_sentence({ role: 'left' }))
			);
		}
		expect(quickScanErrorText(failed(['left']), en)).toBe(
			'Captua could not take the picture with the left camera. Check it, then try again.'
		);
	});

	it('keeps the message about the cameras when both failed or none is named', () => {
		expect(quickScanErrorText(failed(['right', 'left']), en)).toBe(en.qs_err_capture_failed);
		expect(quickScanErrorText(failed(), en)).toBe(en.qs_err_capture_failed);
		expect(quickScanErrorText(failed(['top']), es)).toBe(es.qs_err_capture_failed);
	});
});
