// NEH-418: the camera check for a camera whose start has not returned. The
// device row's not_answering, or a test capture answered with 503
// camera_not_answering, marks that camera's chip and shows a notice that
// names it by the page it photographs, tells the operator to turn it off and
// on and then to restart the unit, and offers "Restart the unit".
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page } from '@vitest/browser/context';
import { tick } from 'svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { ApiError, camerasApi, type CameraCapabilities, type CameraDevice } from '$lib/api';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { clearChord } from '$lib/capture-key';
import '../../app.css';
import CameraCheck from './CameraCheck.svelte';

const realSetTimeout = globalThis.setTimeout.bind(globalThis);
async function settle() {
	for (let i = 0; i < 5; i++) {
		await tick();
		await new Promise((r) => realSetTimeout(r, 20));
	}
}

const CAPS: CameraCapabilities = {
	backend: 'gphoto2',
	live_preview: true,
	focus_control: false,
	live_controls: false,
	zoom: false,
	autofocus_calibration: false,
	dslr_settings: false,
	continuous_preview: false
};

function device(index: number, over: Partial<CameraDevice> = {}): CameraDevice {
	return {
		index,
		hardware_id: `hw${index}`,
		model: 'Canon EOS Rebel T7',
		calibrated: false,
		location: `usb:001,00${index + 4}`,
		...over
	};
}

async function jpeg(): Promise<Blob> {
	const c = document.createElement('canvas');
	c.width = 400;
	c.height = 600;
	return new Promise((resolve) => c.toBlob((b) => resolve(b!), 'image/jpeg', 0.5));
}

let devices: CameraDevice[];

function renderCheck() {
	return render(CameraCheck, {
		leftIndex: 0,
		projectName: 'Rionegro',
		collectionName: 'Tomo 6',
		rotateDeg: { 0: 0, 1: 0 },
		onClose: vi.fn(),
		onRotateDegChange: vi.fn()
	});
}

const chip = (side: 'left' | 'right') =>
	document.querySelector(`[data-chip="${side}"]`) as HTMLElement | null;
const notices = () => [...document.querySelectorAll('.ck-silent')];

beforeEach(() => {
	locale.set('en');
	clearChord();
	devices = [device(0), device(1)];
	vi.spyOn(camerasApi, 'getCapabilities').mockResolvedValue(CAPS);
	vi.spyOn(camerasApi, 'listDevices').mockImplementation(async () =>
		devices.map((d) => ({ ...d }))
	);
	vi.spyOn(camerasApi, 'testCapture').mockImplementation(async () => ({
		blob: await jpeg(),
		seconds: 1,
		bytes: 1000,
		focalLength: null
	}));
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
	document.body.innerHTML = '';
});

describe('CameraCheck: a camera that is not answering (NEH-418)', () => {
	it('from the device rows: the chip says so and the notice names the camera', async () => {
		// Camera 1 takes the right page (role right): the left camera.
		devices = [device(0), device(1, { not_answering: true })];
		renderCheck();
		await settle();
		await expect.poll(() => chip('right')?.textContent ?? '').toContain(en.camcheck_not_answering);
		expect(chip('left')?.textContent ?? '').not.toContain(en.camcheck_not_answering);
		expect(notices()).toHaveLength(1);
		expect(notices()[0].textContent).toContain(en.lv_camera_not_answering('the left camera'));
	});

	it("from a test capture's answer", async () => {
		vi.mocked(camerasApi.testCapture).mockImplementation(async (i: number) => {
			if (i === 0)
				throw new ApiError(
					'Camera 0 is not answering',
					{ code: 'camera_not_answering', camera_index: 0, message: 'x' },
					503
				);
			return { blob: await jpeg(), seconds: 1, bytes: 1000, focalLength: null };
		});
		renderCheck();
		await settle();
		(
			[...document.querySelectorAll('button')].find((b) =>
				b.textContent?.includes(en.camcheck_take)
			) as HTMLButtonElement
		).click();
		await expect.poll(() => notices().length).toBe(1);
		expect(notices()[0].textContent).toContain(en.lv_camera_not_answering('the right camera'));
	});

	it('offers "Restart the unit", which asks for the confirmation', async () => {
		devices = [device(0, { not_answering: true }), device(1)];
		renderCheck();
		await expect.poll(() => notices().length).toBe(1);
		const button = notices()[0].querySelector('button') as HTMLButtonElement;
		expect(button.textContent?.trim()).toBe(en.config_reboot_label);
		button.click();
		await expect.element(page.getByText(en.config_confirm_reboot_title)).toBeVisible();
	});
});
