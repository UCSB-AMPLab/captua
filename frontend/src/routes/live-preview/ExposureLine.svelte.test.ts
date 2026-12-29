// NEH-346, NEH-412: what the capture screen shows of each camera's exposure.
// The line under the preview shows the values read from the camera each
// pane shows, and no value the screen chose itself (it used to show its own
// defaults and a fixed "50mm"). The camera details mark a value that is not
// the unit's choice. The colour card step names a camera on automatic
// exposure, with what is automatic.
//
// Version: 0.5.2
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page } from 'vitest/browser';

vi.mock('$env/dynamic/public', () => ({ env: {} }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));

import type { CameraDevice } from '$lib/api';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import '../../app.css';
import CameraReading from './CameraReading.svelte';
import { FocalReadings } from './capture-screen-state.svelte';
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
		expect(screen.container.textContent).toMatch(/Lens zoom\s+0\s+of 63/);
		await screen.rerender({ index: 1, zoom: 1.2 });
		expect(screen.container.textContent).toContain('ISO 400');
		expect(screen.container.textContent).toMatch(/Lens zoom\s+13\s+of 31/);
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

	it('a test reading goes to the body the test started on, even when another body takes its place', () => {
		let devices = [device(0, {}), device(1, {})];
		const focals = new FocalReadings(() => devices);
		const record = focals.start(0);
		devices = [{ ...device(0, {}), hardware_id: 'canon_new' }, device(1, {})];
		record(35);
		expect(focals.values).toEqual({});
		devices = [device(0, {}), device(1, {})];
		focals.start(1)(50);
		expect(focals.values).toEqual({ canon_1: 50 });
	});
	it('keeps no reading for a body known only by its position', () => {
		const devices = [{ ...device(0, {}), hardware_id: 'canoneos1500d_idx0' }];
		const focals = new FocalReadings(() => devices);
		focals.start(0)(35);
		expect(focals.values).toEqual({});
	});
	it('a test clears the earlier reading, and a body that leaves takes its reading with it', () => {
		let devices = [device(0, {}), device(1, {})];
		const focals = new FocalReadings(() => devices);
		focals.start(0)(35);
		focals.start(1)(50);
		focals.start(0);
		expect(focals.values).toEqual({ canon_1: 50 });
		devices = [device(0, {})];
		focals.prune(devices);
		expect(focals.values).toEqual({});
	});
});

// The lens zoom reading on the capture layout (NEH-514): the label and its
// value fit the rail, Compact and Wide, in both languages, with no word cut.
describe('the camera reading fits its rail', () => {
	const chosen = { white_balance: 'Daylight', iso: '100', shutter_speed: '1/125', aperture: '8' };
	// Every setting left to the camera: the longest line (NEH-519).
	const automatic = {
		white_balance: 'Auto',
		iso: 'Auto',
		shutter_speed: 'auto',
		aperture: 'implicit auto'
	};
	for (const [width, height, wide] of [
		[800, 480, false],
		[1920, 1080, true]
	] as const) {
		for (const [lang, read] of [
			['en', chosen],
			['es', chosen],
			['en', automatic],
			['es', automatic]
		] as const) {
			it(`at ${width} × ${height} in ${lang}, ${read === chosen ? 'chosen' : 'automatic'}`, async () => {
				const original = [window.innerWidth, window.innerHeight] as const;
				onTestFinished(() => page.viewport(...original));
				await page.viewport(width, height);
				locale.set(lang);
				const devices = [device(0, read, {})].map((d) => ({ ...d, zoom_step: 3, zoom_steps: 10 }));
				const view = render(CameraReading, {
					devices,
					index: 0,
					second: false,
					wide,
					focals: {},
					zoom: 1
				});
				const wrapper = document.createElement('div');
				wrapper.className = `live-preview-wrapper capturing-volume${wide ? ' wide' : ''} s-routes-live-preview-page`;
				wrapper.style.setProperty('--capture-scale', '1');
				document.body.append(wrapper);
				onTestFinished(() => wrapper.remove());
				const reading = view.container.querySelector<HTMLElement>('.camera-reading')!;
				wrapper.append(reading);
				const zoom = reading.querySelector<HTMLElement>('.camera-reading-zoom')!;
				const label = lang === 'en' ? 'Lens zoom' : 'Zoom del lente';
				expect(zoom.textContent).toContain(label);
				// Captua's own font, not the substitute shown until it is read.
				await document.fonts.load('400 15px Mulish');
				await document.fonts.load('700 18px Mulish');
				expect(reading.scrollWidth).toBeLessThanOrEqual(reading.clientWidth + 1);
				expect(reading.scrollHeight).toBeLessThanOrEqual(reading.clientHeight + 1);
				// A system that spaces the letters a little wider breaks the lines
				// elsewhere: the reading still fits.
				for (const spacing of ['0.1px', '0.2px']) {
					reading.style.letterSpacing = spacing;
					expect(reading.scrollHeight, spacing).toBeLessThanOrEqual(reading.clientHeight + 1);
				}
				reading.style.letterSpacing = '';
				// Each word of the label stays on one line.
				const text = zoom.firstChild as Text;
				let at = 0;
				for (const word of label.split(' ')) {
					const start = text.data.indexOf(word, at);
					const range = document.createRange();
					range.setStart(text, start);
					range.setEnd(text, start + word.length);
					expect(range.getClientRects().length, word).toBe(1);
					at = start + word.length;
				}
			});
		}
	}

	for (const lang of ['en', 'es'] as const) {
		it(`Compact in ${lang}, a Canon EOS on automatic with its focal length`, async () => {
			const original = [window.innerWidth, window.innerHeight] as const;
			onTestFinished(() => page.viewport(...original));
			await page.viewport(800, 480);
			locale.set(lang);
			const view = render(CameraReading, {
				devices: [device(0, automatic)],
				index: 0,
				second: false,
				wide: false,
				focals: { canon_0: 35 },
				zoom: 1
			});
			const wrapper = document.createElement('div');
			wrapper.className = 'live-preview-wrapper capturing-volume s-routes-live-preview-page';
			wrapper.style.setProperty('--capture-scale', '1');
			document.body.append(wrapper);
			onTestFinished(() => wrapper.remove());
			const reading = view.container.querySelector<HTMLElement>('.camera-reading')!;
			wrapper.append(reading);
			expect(reading.scrollHeight).toBeLessThanOrEqual(reading.clientHeight + 1);
			expect(reading.querySelector('[data-exposure-line]')!.getAttribute('title')).toContain(
				lang === 'en' ? 'Auto shutter and aperture' : 'Obturación y apertura en automático'
			);
		});
	}
});
