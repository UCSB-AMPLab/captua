// NEH-346, NEH-412: what the capture screen shows of each camera's exposure.
// The line under the preview shows the values read from the camera each
// pane shows, and no value the screen chose itself (it used to show its own
// defaults and a fixed "50mm"). The camera details mark a value that is not
// the unit's choice. The colour card step names a camera on automatic
// exposure, with what is automatic.
//
// Version: 0.5.0
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page } from 'vitest/browser';

vi.mock('$env/dynamic/public', () => ({ env: {} }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));

import type { CameraDevice } from '$lib/api';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import '../../app.css';
import CameraReading from './CameraReading.svelte';
import ExposureLine from './ExposureLine.svelte';
import ExposureDetails from './ExposureDetails.svelte';
import ExposureAutomaticNote from './ExposureAutomaticNote.svelte';

const KEYS = ['white_balance', 'iso', 'shutter_speed', 'aperture'];
const device = (index: number, read: object, extra: object = {}): CameraDevice => ({
	calibrated: false,
	hardware_id: `canon_${index}`,
	model: 'Canon EOS 1500D',
	index,
	exposure: {
		settable: KEYS,
		read,
		choices: {},
		unconfirmed: [],
		differs: [],
		automatic: [],
		...extra
	}
});

beforeEach(() => {
	locale.set('en');
});

describe('the line under the preview', () => {
	it('shows each pane its camera values, in pane order', async () => {
		const devices = [
			device(0, { white_balance: 'Daylight', iso: '100', shutter_speed: '1/125', aperture: '8' }),
			device(1, { iso: '200', shutter_speed: '1/60' })
		];
		const view = render(ExposureLine, { devices, indices: [1, 0] });
		const panes = [...view.container.querySelectorAll('[data-exposure-line]')].map((p) =>
			[...p.querySelectorAll('span')].map((s) => s.textContent).join(' | ')
		);
		expect(panes).toEqual(['ISO 200 | 1/60', 'Daylight | ISO 100 | 1/125 | f/8']);
		expect(view.container.textContent).not.toContain('50mm');
	});

	it('shows nothing for a camera with nothing read', async () => {
		const view = render(ExposureLine, {
			devices: [{ hardware_id: 'pi', model: 'imx519', index: 0, calibrated: false }],
			indices: [0]
		});
		expect(view.container.querySelector('[data-exposure-line="0"]')?.textContent?.trim()).toBe('');
	});
});

describe('the camera details', () => {
	it("lists the values and marks one that is not the unit's choice", async () => {
		const host = document.createElement('dl');
		document.body.append(host);
		render(ExposureDetails, {
			target: host,
			props: {
				device: device(0, { white_balance: 'Auto', iso: '100' }, { differs: ['white_balance'] })
			}
		});
		await expect.element(page.getByText(en.exposure_white_balance)).toBeVisible();
		const wb = host.querySelector('[data-exposure="white_balance"]')!;
		expect(wb.textContent).toContain(en.camcheck_exposure_differs);
		expect(wb.classList.contains('exposure-off')).toBe(true);
		expect(host.querySelector('[data-exposure="iso"]')!.classList.contains('exposure-off')).toBe(
			false
		);
	});

	it('says that Captua does not set the exposure on this kind of camera', async () => {
		const host = document.createElement('dl');
		document.body.append(host);
		render(ExposureDetails, {
			target: host,
			props: { device: device(0, {}, { settable: [] }) }
		});
		await expect.element(page.getByText(en.camcheck_exposure_not_set)).toBeVisible();
	});
});

describe('the colour card step', () => {
	it('names a camera on automatic exposure and what is automatic', async () => {
		render(ExposureAutomaticNote, {
			camera: 'Left camera',
			settings: ['iso', 'shutter_speed', 'aperture']
		});
		await expect
			.element(
				page.getByText(
					en.cc_exposure_automatic('Left camera', 'ISO, shutter speed and aperture', 3)
				)
			)
			.toBeVisible();
	});

	it('says nothing for a camera on the unit exposure', async () => {
		const view = render(ExposureAutomaticNote, { camera: 'Left camera', settings: [] });
		expect(view.container.querySelector('[data-cc-automatic]')).toBeNull();
	});
});

describe('capture readings', () => {
	it('keeps optical steps and exposure attached to the camera while the display zoom changes', async () => {
		const devices = [
			{ ...device(0, { iso: '200' }), zoom_step: 0, zoom_steps: 64 },
			{ ...device(1, { iso: '400' }), zoom_step: 13, zoom_steps: 32 }
		];
		const screen = render(CameraReading, {
			devices,
			index: 0,
			second: false,

			wide: true,
			focals: {},
			zoom: 1
		});
		expect(screen.container.textContent).toContain('ISO 200');
		expect(screen.container.textContent).toMatch(/Zoom\s+0\s+of 63/);
		await screen.rerender({ index: 1, zoom: 1.2 });
		expect(screen.container.textContent).toContain('ISO 400');
		expect(screen.container.textContent).toMatch(/Zoom\s+13\s+of 31/);
		expect(screen.container.textContent).toContain('120%');
	});
	it('a replacement body never inherits the previous test picture’s focal length', async () => {
		const screen = render(CameraReading, {
			devices: [device(0, {})],
			index: 0,
			second: false,

			wide: true,
			focals: { canon_0: 35 },
			zoom: 1
		});
		expect(screen.container.textContent).toMatch(/35\s*mm/);
		await screen.rerender({ devices: [{ ...device(0, {}), hardware_id: 'new' }] });
		expect(screen.container.textContent).not.toMatch(/35\s*mm/);
	});
});
