// The white balance calibration of the camera controls: a calibration that
// succeeds writes the calibrated gains to the camera when it gives two and
// says so; a failure says why, in the line under the button and in the
// banner; a refusal of the follow-up write by another person's quick scan
// names that person.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { ApiError, camerasApi, type CameraDevice } from '$lib/api';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { cameraStatus } from '$lib/stores/cameras';
import { get } from 'svelte/store';
import CameraControls from './CameraControls.svelte';

const leftCamera: CameraDevice = {
	index: 0,
	model: 'Left camera',
	hardware_id: 'hw-left',
	calibrated: false,
	orientation: 90
};

function props() {
	return {
		cameraMode: 'double' as const,
		shutterSpeed: '1/125s',
		iso: '100',
		aperture: '5.6',
		onCameraModeChange: vi.fn(),
		onShutterSpeedChange: vi.fn(),
		onIsoChange: vi.fn(),
		onApertureChange: vi.fn(),
		onDevicesChange: vi.fn(),
		onRotateDegChange: vi.fn(),
		rotateDeg: { 0: 90 }
	};
}

const held = () =>
	new ApiError(
		'English',
		{
			code: 'quick_scan_holds_cameras',
			message: 'English',
			username: 'vera',
			until: '2026-12-05T10:10:00+00:00'
		},
		409
	);

let setControls: ReturnType<typeof vi.fn>;

beforeEach(() => {
	locale.set('en');
	cameraStatus.reportSuccess();
	vi.spyOn(camerasApi, 'listDevices').mockResolvedValue([leftCamera]);
	vi.spyOn(camerasApi, 'getCapabilities').mockResolvedValue({
		backend: 'picamera2',
		live_preview: true,
		focus_control: false,
		live_controls: true,
		zoom: false,
		autofocus_calibration: false,
		dslr_settings: false
	});
	setControls = vi.spyOn(camerasApi, 'setCameraControls').mockResolvedValue({} as never) as never;
});

afterEach(() => {
	cameraStatus.reportSuccess();
	vi.restoreAllMocks();
});

async function calibrate() {
	const screen = render(CameraControls, props());
	await screen.getByRole('button', { name: 'Camera controls', exact: true }).click();
	await screen.getByRole('button', { name: en.cam_wb_calibrate_aria }).click();
	return screen;
}

const resultLine = (screen: { container: HTMLElement }) => {
	const el = [...screen.container.querySelectorAll<HTMLElement>('.focus-result-msg')].find((p) =>
		p.textContent?.includes('WB')
	);
	return el ? { text: el.textContent!.trim(), ok: el.classList.contains('text-success') } : null;
};

describe('CameraControls — white balance calibration', () => {
	it('writes two calibrated gains with automatic white balance off, and says it is calibrated', async () => {
		vi.spyOn(camerasApi, 'calibrateWhiteBalance').mockResolvedValue({
			success: true,
			awb_gains: [2, 1.5, 9],
			colour_temperature: 5200
		} as never);
		const screen = await calibrate();
		await expect
			.poll(() => resultLine(screen))
			.toEqual({ text: en.cam_wb_calibrated(5200), ok: true });
		expect(setControls).toHaveBeenCalledWith(0, { awb_enable: false, colour_gains: [2, 1.5] });
		expect(get(cameraStatus).errorMessage).toBeFalsy();
	});

	it('writes nothing with fewer than two gains, or none, and still says it is calibrated', async () => {
		vi.spyOn(camerasApi, 'calibrateWhiteBalance')
			.mockResolvedValueOnce({ success: true, awb_gains: [2] } as never)
			.mockResolvedValueOnce({ success: true } as never);
		const screen = await calibrate();
		await expect
			.poll(() => resultLine(screen))
			.toEqual({ text: en.cam_wb_calibrated(null), ok: true });
		await screen.getByRole('button', { name: en.cam_wb_calibrate_aria }).click();
		await expect.poll(() => vi.mocked(camerasApi.calibrateWhiteBalance).mock.calls.length).toBe(2);
		await expect
			.poll(() => resultLine(screen))
			.toEqual({ text: en.cam_wb_calibrated(null), ok: true });
		expect(setControls).not.toHaveBeenCalled();
	});

	it('a refused write of the gains other than a hold is ignored', async () => {
		vi.spyOn(camerasApi, 'calibrateWhiteBalance').mockResolvedValue({
			success: true,
			awb_gains: [2, 1.5],
			colour_temperature: 4800
		} as never);
		setControls.mockRejectedValue(new ApiError('busy', undefined, 503));
		const screen = await calibrate();
		await expect
			.poll(() => resultLine(screen))
			.toEqual({ text: en.cam_wb_calibrated(4800), ok: true });
		expect(get(cameraStatus).errorMessage).toBeFalsy();
	});

	it('a write of the gains refused by a hold says who holds the cameras, and not that it is calibrated', async () => {
		vi.spyOn(camerasApi, 'calibrateWhiteBalance').mockResolvedValue({
			success: true,
			awb_gains: [2, 1.5],
			colour_temperature: 4800
		} as never);
		setControls.mockRejectedValue(held());
		const screen = await calibrate();
		await expect.poll(() => get(cameraStatus).errorMessage).toBe(en.qs_err_holds_cameras('vera'));
		await expect
			.poll(() => screen.container.textContent)
			.toContain(en.qs_err_holds_cameras('vera'));
		expect(screen.container.textContent).not.toContain(en.cam_wb_calibrated(4800));
	});

	it('a failed calibration shows its error, or the failure text when it gives none', async () => {
		vi.spyOn(camerasApi, 'calibrateWhiteBalance')
			.mockResolvedValueOnce({ success: false, error: 'WB target not found' } as never)
			.mockResolvedValueOnce({ success: false } as never);
		const screen = await calibrate();
		await expect.poll(() => resultLine(screen)).toEqual({ text: 'WB target not found', ok: false });
		expect(get(cameraStatus).errorMessage).toBe('WB target not found');
		await screen.getByRole('button', { name: en.cam_wb_calibrate_aria }).click();
		await expect.poll(() => resultLine(screen)).toEqual({ text: en.cam_wb_failed, ok: false });
		expect(get(cameraStatus).errorMessage).toBe(en.cam_wb_failed);
		expect(setControls).not.toHaveBeenCalled();
	});

	it('a calibration request that fails says so, or names the holder', async () => {
		vi.spyOn(camerasApi, 'calibrateWhiteBalance')
			.mockRejectedValueOnce(new Error('down'))
			.mockRejectedValueOnce(held());
		const screen = await calibrate();
		await expect.poll(() => resultLine(screen)).toEqual({ text: en.cam_wb_error, ok: false });
		expect(get(cameraStatus).errorMessage).toBe(en.cam_wb_error);
		await screen.getByRole('button', { name: en.cam_wb_calibrate_aria }).click();
		await expect.poll(() => get(cameraStatus).errorMessage).toBe(en.qs_err_holds_cameras('vera'));
	});
});
