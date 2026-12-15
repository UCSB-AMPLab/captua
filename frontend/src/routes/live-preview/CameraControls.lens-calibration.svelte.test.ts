// NEH-500: on the rpicam-still driver (autofocus_calibration without
// focus_control) the focus section offers the calibration button for a
// camera with a lens control, and only for one; a raw lens position is
// shown on a line of its own, never as diopters, with no manual focus
// slider; a coded failure shows its own message, never the backend text.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { camerasApi, type CameraCapabilities, type CameraDevice } from '$lib/api';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import CameraControls from './CameraControls.svelte';

const rpicamCapabilities: CameraCapabilities = {
	backend: 'rpicam-subprocess',
	live_preview: false,
	focus_control: false,
	live_controls: false,
	zoom: false,
	autofocus_calibration: true,
	dslr_settings: false
};

function camera(index: number, hasLensControl: boolean): CameraDevice {
	return {
		index,
		model: 'imx519',
		hardware_id: `imx519_${index}`,
		calibrated: false,
		orientation: 90,
		has_lens_control: hasLensControl
	};
}

function props() {
	return {
		cameraMode: 'single' as const,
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

const button = () => document.body.querySelector<HTMLButtonElement>('.btn-autofocus');
const result = () => document.body.querySelector('.focus-result-msg')?.textContent?.trim() ?? '';

async function open(devices: CameraDevice[]) {
	vi.spyOn(camerasApi, 'listDevices').mockResolvedValue(devices);
	vi.spyOn(camerasApi, 'getCapabilities').mockResolvedValue(rpicamCapabilities);
	const screen = render(CameraControls, props());
	await screen.getByRole('button', { name: 'Camera controls', exact: true }).click();
	return screen;
}

beforeEach(() => {
	locale.set('en');
});

afterEach(() => {
	vi.restoreAllMocks();
});

describe('CameraControls — focus calibration on the rpicam-still driver (NEH-500)', () => {
	it('offers the button for a camera with a lens control, without the diopter slider', async () => {
		await open([camera(0, true)]);
		await expect.poll(() => button()).toBeTruthy();
		expect(document.body.querySelector('.zoom-slider')).toBeNull();
	});

	it('does not offer it for a camera without a lens control', async () => {
		await open([camera(0, false)]);
		await expect.poll(() => document.body.textContent).toContain('imx519 [0]');
		expect(button()).toBeNull();
	});

	it('shows a raw lens position on its own line', async () => {
		const calibrate = vi.spyOn(camerasApi, 'calibrate').mockResolvedValue({
			success: true,
			lens_position: undefined,
			focus_absolute: 1728
		});
		await open([camera(0, true)]);
		await expect.poll(() => button()).toBeTruthy();
		button()!.click();
		await expect.poll(result).toBe(en.cam_focus_set_lens_position(1728));
		expect(calibrate).toHaveBeenCalledWith({ camera_index: 0 });
		expect(document.body.textContent).not.toContain('diopters');
	});

	it('shows the message of a coded failure, never the backend text', async () => {
		vi.spyOn(camerasApi, 'calibrate').mockResolvedValue({
			success: false,
			error: 'No lens position gave a distinctly sharper picture on camera 0',
			code: 'focus_no_sharp_position'
		});
		await open([camera(0, true)]);
		await expect.poll(() => button()).toBeTruthy();
		button()!.click();
		await expect.poll(result).toBe(en.cam_focus_no_sharp_position);
		expect(document.body.textContent).not.toContain('distinctly sharper');
	});
});
