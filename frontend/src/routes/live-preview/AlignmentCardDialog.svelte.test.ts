// NEH-462: the alignment card as a live view. One camera at a time, the
// left camera first; Captua reads the card from the camera's preview (POST
// /cameras/alignment-live/{n}) every 400 ms after each answer, never two
// requests at once, and moves to the other camera with its tab. A
// photograph stops the live reading and uses the mode's route (the check's
// POST /cameras/alignment-check/{n}, the step's POST /cameras/alignment/{n});
// after it, "Next" moves to the camera not yet photographed. A card that
// was not read dims the cards and the status line gives the reason; a
// camera that has not photographed the card yet gets the note that the
// figures are approximate. Five frames in a row that the camera did not
// send, any other error, and ten minutes of live reading pause it, with
// "Resume". The capture screen's gate is held while the reading runs and
// released when it pauses, and when the view is closed. The step shows the
// recorded bands on the tabs and reads them again after a recorded
// photograph. "Print the cards" and "Details" open panels that Escape
// closes before the view. One meter shows where the camera points along the
// gutter, front at the left end; the advice follows the sign of the aim, and
// a photograph whose turn is in the band adjust adds the turn advice. An
// arrow around the screw and one on the meter show which way to turn.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { tick } from 'svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import {
	camerasApi,
	type AlignmentLive,
	type AlignmentReading,
	type AlignmentResult,
	type AlignmentStatus
} from '$lib/api';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { CARD_PDF } from '$lib/alignment';
import { LIVE_LIMIT_MS } from '$lib/alignment-live';
import { createCaptureGate } from '$lib/capture-check';
import '../../app.css';
import AlignmentCardDialog from './AlignmentCardDialog.svelte';

const realSetTimeout = globalThis.setTimeout.bind(globalThis);
async function settle() {
	for (let i = 0; i < 5; i++) {
		await tick();
		await new Promise((r) => realSetTimeout(r, 10));
	}
}
/** Lets the fake clock run `ms`, then lets the answers settle. */
async function wait(ms: number) {
	await vi.advanceTimersByTimeAsync(ms);
	await settle();
}

const dialog = () => document.querySelector('[data-alignment-card]') as HTMLElement | null;
const q = (sel: string) => dialog()?.querySelector(sel) as HTMLElement | null;
const text = (el: Element | null | undefined) => el?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
const status = () => text(q('[data-alignment-status]'));
const tab = (role: 'left' | 'right') => q(`[data-alignment-tab="${role}"]`) as HTMLButtonElement;
const buttonIn = (el: Element | null, label: string) =>
	[...(el?.querySelectorAll('button') ?? [])].find((b) => b.textContent?.trim() === label) as
		| HTMLButtonElement
		| undefined;
const escape = () =>
	window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));

// A 1x1 JPEG, base64.
const PIXEL =
	'/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=';

const LIMITS = {
	aim_mm: [5, 15] as [number, number],
	yaw_deg: [3] as [number]
};

function result(over: Partial<AlignmentResult> = {}): AlignmentResult {
	return {
		read: true,
		card: 'left_camera',
		markers_found: [0, 1, 2, 4],
		markers_expected_in_view: [0, 1, 2, 4],
		card_too_small: false,
		aim_mm: 18,
		aim_band: 'adjust',
		yaw_deg: 1.8,
		yaw_band: null,
		position_mm: 6,
		band: 'adjust',
		rotation_deg: 0.1,
		tilt_deg: 2.3,
		tilt_about_gutter_deg: 2.3,
		gutter: {
			picture_edge: 'left',
			inside: true,
			distance_mm: 3,
			signed_mm: 3,
			front_end_signed_mm: 3,
			back_end_signed_mm: 3,
			outside_beyond_tolerance: false
		},
		dpi_along_gutter: 330,
		dpi_across_gutter: 330,
		card_fill_fraction: 0.4,
		focal_assumed: false,
		...over
	};
}

function liveAnswer(
	cameraIndex: number,
	over: Partial<AlignmentResult> = {},
	calibrated = true
): AlignmentLive {
	return {
		camera_index: cameraIndex,
		rotation_deg: 90,
		result: result(over),
		frame_jpeg: PIXEL,
		calibrated,
		limits: LIMITS
	};
}

function reading(cameraIndex: number, recorded = false, over: Partial<AlignmentResult> = {}) {
	const r = result({
		aim_mm: 1,
		aim_band: 'good',
		yaw_deg: 0.2,
		yaw_band: 'good',
		position_mm: 1,
		band: 'good',
		...over
	});
	return {
		camera_index: cameraIndex,
		rotation_deg: 90,
		result: r,
		overlay_jpeg: PIXEL,
		recorded: recorded
			? {
					recorded_at: '2026-12-04T10:00:00+00:00',
					recorded_by: 'admin',
					role: cameraIndex === 1 ? 'right' : 'left',
					pair: { left: 'a', right: 'b' },
					readings: r
				}
			: null
	} as AlignmentReading;
}

const STATUS: AlignmentStatus = {
	step_due: true,
	available: true,
	cameras: [
		{ role: 'left', hardware_id: 'a', state: 'missing', band: null, alignment: null },
		{ role: 'right', hardware_id: 'b', state: 'stale', band: null, alignment: null }
	]
};

beforeEach(() => {
	locale.set('en');
	vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] });
});
afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
	locale.set('en');
	document.querySelectorAll('[data-alignment-card]').forEach((n) => n.remove());
});

describe('AlignmentCardDialog, the live view', () => {
	it('names the cameras on the tabs, the left camera first, and reads the left camera', async () => {
		const live = vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		render(AlignmentCardDialog, { mode: 'check', leftIndex: 0, onClose: () => {} });
		await settle();

		const tabs = [...dialog()!.querySelectorAll('[data-alignment-tab]')];
		expect(tabs.map((t) => t.getAttribute('data-alignment-camera'))).toEqual(['left', 'right']);
		// Role right (the odd/recto page) is the left camera.
		expect(tabs.map((t) => t.getAttribute('data-alignment-tab'))).toEqual(['right', 'left']);
		expect(text(tabs[0].querySelector('.al-live-tab-name'))).toBe('Left camera');
		expect(text(tabs[1].querySelector('.al-live-tab-name'))).toBe('Right camera');
		expect(text(tabs[1])).toContain(en.align_live_unchecked);
		expect(tabs[0].getAttribute('aria-selected')).toBe('true');
		expect(text(dialog())).not.toMatch(/left page|right page/i);
		// With leftIndex 0, the left camera (role right) is camera 1.
		expect(live).toHaveBeenCalledWith(1);
	});

	it('polls one camera every 400 ms after each answer and never sends two requests at once', async () => {
		const pending: Array<(a: AlignmentLive) => void> = [];
		let open = 0;
		let most = 0;
		const live = vi.spyOn(camerasApi, 'liveAlignment').mockImplementation(
			(n) =>
				new Promise((resolve) => {
					open += 1;
					most = Math.max(most, open);
					pending.push((a) => {
						open -= 1;
						resolve(a);
					});
					void n;
				})
		);
		render(AlignmentCardDialog, { mode: 'check', leftIndex: 0, onClose: () => {} });
		await settle();
		expect(live).toHaveBeenCalledTimes(1);

		await wait(2000);
		expect(live).toHaveBeenCalledTimes(1);

		pending.shift()!(liveAnswer(1));
		await settle();
		await wait(399);
		expect(live).toHaveBeenCalledTimes(1);
		await wait(1);
		expect(live).toHaveBeenCalledTimes(2);
		pending.shift()!(liveAnswer(1));
		await wait(400);
		expect(live).toHaveBeenCalledTimes(3);
		expect(live.mock.calls.every(([n]) => n === 1)).toBe(true);
		expect(most).toBe(1);
		expect(q('img.al-live-frame')?.getAttribute('alt')).toContain('the left camera');
	});

	it('moves the live reading to the camera of the tab pressed, after the request in flight', async () => {
		const pending: Array<(a: AlignmentLive) => void> = [];
		let open = 0;
		let most = 0;
		const live = vi.spyOn(camerasApi, 'liveAlignment').mockImplementation(
			(n) =>
				new Promise((resolve) => {
					open += 1;
					most = Math.max(most, open);
					pending.push(() => {
						open -= 1;
						resolve(liveAnswer(n));
					});
				})
		);
		render(AlignmentCardDialog, { mode: 'check', leftIndex: 0, onClose: () => {} });
		await settle();
		tab('left').click();
		await settle();
		// The left camera's request is still in flight: nothing is sent yet.
		expect(live).toHaveBeenCalledTimes(1);
		pending.shift()!(liveAnswer(1));
		await settle();
		expect(live).toHaveBeenCalledTimes(2);
		expect(live).toHaveBeenLastCalledWith(0);
		pending.shift()!(liveAnswer(0));
		await wait(400);
		expect(live).toHaveBeenLastCalledWith(0);
		expect(most).toBe(1);
		expect(tab('left').getAttribute('aria-selected')).toBe('true');
	});

	it('stops the live reading for a photograph, uses the check route, then offers the next camera', async () => {
		const live = vi
			.spyOn(camerasApi, 'liveAlignment')
			.mockImplementation(async (n) => liveAnswer(n));
		const check = vi.spyOn(camerasApi, 'checkAlignment').mockResolvedValue(reading(1));
		const record = vi.spyOn(camerasApi, 'recordAlignment');
		render(AlignmentCardDialog, { mode: 'check', leftIndex: 0, onClose: () => {} });
		await settle();

		q('[data-alignment-photograph]')!.click();
		await settle();
		expect(check).toHaveBeenCalledWith(1);
		expect(record).not.toHaveBeenCalled();
		const calls = live.mock.calls.length;
		await wait(2000);
		expect(live.mock.calls.length).toBe(calls);

		expect(q('[data-alignment-picture]')?.getAttribute('data-alignment-picture')).toBe('photo');
		expect(text(q('.al-live-badge'))).toBe(en.align_live_photo_badge);
		expect(status()).toBe(en.align_live_photo_done(false));
		expect(text(tab('right'))).toContain(en.align_band('good'));
		expect(q('[data-alignment-aim]')?.getAttribute('data-alignment-aim')).toBe('good');

		const next = q('[data-alignment-next]') as HTMLButtonElement;
		expect(text(next)).toBe('Next: the right camera');
		next.click();
		await settle();
		expect(tab('left').getAttribute('aria-selected')).toBe('true');
		expect(live).toHaveBeenLastCalledWith(0);

		// Both cameras photographed: "Done" in place of "Next".
		check.mockResolvedValue(reading(0));
		q('[data-alignment-photograph]')!.click();
		await settle();
		expect(q('[data-alignment-next]')).toBeNull();
		expect(q('[data-alignment-done]')).not.toBeNull();

		// Back to the live reading.
		q('[data-alignment-back-to-live]')!.click();
		await settle();
		expect(q('[data-alignment-picture]')?.getAttribute('data-alignment-picture')).toBe('live');
		expect(q('[data-alignment-photograph]')).not.toBeNull();
	});

	it('dims the cards and gives the reason when the card was not read', async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue({
			...liveAnswer(1),
			result: { read: false, why: 'one_marker' }
		});
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();

		expect(q('[data-alignment-aim]')!.classList.contains('al-live-card-dim')).toBe(true);
		expect(q('[data-alignment-marker]')).toBeNull();
		expect(text(q('[data-alignment-aim] .al-live-headline'))).toBe('—');
		expect(status()).toBe(en.align_not_read('one_marker'));
		expect((q('[data-alignment-details]') as HTMLButtonElement).disabled).toBe(true);
	});

	it('says the figures are approximate until the camera has photographed the card', async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1, {}, false));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		expect(status()).toBe(en.align_live_uncalibrated);
	});

	it('words the live reading, the good band and the card condition', async () => {
		const live = vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		expect(status()).toBe(en.align_live_status);
		expect(text(q('[data-alignment-aim] .al-live-headline'))).toBe(
			'Point the camera 18 mm (0.71 in) toward you: slide it, or turn it on its screw.'
		);
		expect(text(q('[data-alignment-aim] .al-live-figure'))).toBe('18 mm farther away from you');
		expect(text(q('[data-alignment-gutter]'))).toContain(
			'3.0 mm (0.12 in) of the facing page in the picture'
		);
		expect(text(q('[data-alignment-fixed]'))).toContain('Tilt 2.3° · rotation 0.1°');

		live.mockResolvedValue(liveAnswer(1, { aim_mm: 2, aim_band: 'good', band: 'good' }));
		await wait(400);
		expect(status()).toBe(en.align_live_status_good);
		expect(text(q('[data-alignment-aim] .al-live-headline'))).toBe(en.align_aim_ok);
		expect(text(q('[data-alignment-aim]'))).not.toContain('Point the camera');

		live.mockResolvedValue(liveAnswer(1, { card_too_small: true }));
		await wait(400);
		expect(status()).toBe(en.align_too_small);
	});

	it('pauses after five frames in a row that the camera did not send, and resumes', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {});
		const gate = createCaptureGate();
		const failed = Object.assign(new Error('x'), {
			status: 503,
			detail: { code: 'preview_frame_failed' }
		});
		const live = vi.spyOn(camerasApi, 'liveAlignment').mockRejectedValue(failed);
		render(AlignmentCardDialog, { mode: 'check', captureGate: gate, onClose: () => {} });
		await settle();
		expect(gate.isBusy()).toBe(true);
		for (let i = 0; i < 4; i++) await wait(400);
		expect(live).toHaveBeenCalledTimes(5);
		expect(status()).toBe(en.align_failed);
		expect(q('[data-alignment-resume]')).not.toBeNull();
		expect(gate.isBusy()).toBe(false);
		await wait(2000);
		expect(live).toHaveBeenCalledTimes(5);

		live.mockResolvedValue(liveAnswer(1));
		q('[data-alignment-resume]')!.click();
		await settle();
		expect(live).toHaveBeenCalledTimes(6);
		expect(gate.isBusy()).toBe(true);
		expect(q('[data-alignment-resume]')).toBeNull();
	});

	it('stops on any other error and says so', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {});
		const live = vi
			.spyOn(camerasApi, 'liveAlignment')
			.mockRejectedValue(
				Object.assign(new Error('x'), { status: 503, detail: { code: 'alignment_unavailable' } })
			);
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		await wait(2000);
		expect(live).toHaveBeenCalledTimes(1);
		expect(status()).toBe(en.align_unavailable);
		expect(q('[data-alignment-resume]')).not.toBeNull();
	});

	it('pauses after ten minutes of live reading', async () => {
		const gate = createCaptureGate();
		const live = vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		render(AlignmentCardDialog, { mode: 'check', captureGate: gate, onClose: () => {} });
		await settle();
		vi.setSystemTime(Date.now() + LIVE_LIMIT_MS);
		await wait(400);
		const calls = live.mock.calls.length;
		await wait(2000);
		expect(live.mock.calls.length).toBe(calls);
		expect(status()).toBe(en.align_live_paused);
		expect(q('[data-alignment-resume]')).not.toBeNull();
		expect(gate.isBusy()).toBe(false);
	});

	it('holds the gate while live, and releases it when the view is closed', async () => {
		const gate = createCaptureGate();
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		const view = render(AlignmentCardDialog, {
			mode: 'check',
			captureGate: gate,
			onClose: () => {}
		});
		await settle();
		expect(gate.isBusy()).toBe(true);
		view.unmount();
		expect(gate.isBusy()).toBe(false);
	});

	it('waits with "Resume" while the gate is held by a capture', async () => {
		const gate = createCaptureGate();
		const capture = gate.acquire('capture')!;
		const live = vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		render(AlignmentCardDialog, { mode: 'check', captureGate: gate, onClose: () => {} });
		await settle();
		expect(live).not.toHaveBeenCalled();
		expect(status()).toBe(en.align_live_paused);
		capture();
		q('[data-alignment-resume]')!.click();
		await settle();
		expect(live).toHaveBeenCalledTimes(1);
		expect(gate.isBusy()).toBe(true);
	});

	it('releases the gate after a photograph and holds it again when the reading restarts', async () => {
		const gate = createCaptureGate();
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		vi.spyOn(camerasApi, 'checkAlignment').mockResolvedValue(reading(1));
		render(AlignmentCardDialog, { mode: 'check', captureGate: gate, onClose: () => {} });
		await settle();
		q('[data-alignment-photograph]')!.click();
		await settle();
		expect(gate.isBusy()).toBe(false);
		q('[data-alignment-back-to-live]')!.click();
		await settle();
		expect(gate.isBusy()).toBe(true);
	});

	it('returns to the paused state with the error when a photograph fails', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {});
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		vi.spyOn(camerasApi, 'checkAlignment').mockRejectedValue(new Error('x'));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		q('[data-alignment-photograph]')!.click();
		await settle();
		expect(status()).toBe(en.align_failed);
		expect(q('[data-alignment-resume]')).not.toBeNull();
	});

	it('puts the marker at the aim, front at the left end, back at the right, stopped at the ends', async () => {
		const live = vi
			.spyOn(camerasApi, 'liveAlignment')
			.mockResolvedValue(liveAnswer(1, { aim_mm: -20, aim_band: 'adjust' }));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		const marker = () =>
			Number(q('[data-alignment-aim] [data-alignment-marker]')!.dataset.alignmentMarker);
		const seen: number[] = [];
		await settle();
		seen.push(marker());
		for (const aim of [-5, 0, 5, 20, 30]) {
			live.mockResolvedValue(liveAnswer(1, { aim_mm: aim, aim_band: 'adjust' }));
			await wait(400);
			seen.push(marker());
		}
		expect(seen).toEqual([0, 37.5, 50, 62.5, 100, 100]);
		const labels = [...q('[data-alignment-aim] .al-live-meter-labels')!.children].map(text);
		expect(labels).toEqual([en.align_live_front, en.align_live_centered, en.align_live_back]);
	});

	it('advises pointing toward you for a positive aim and away from you for a negative one', async () => {
		const live = vi
			.spyOn(camerasApi, 'liveAlignment')
			.mockResolvedValue(liveAnswer(1, { aim_mm: 8.36, aim_band: 'acceptable' }));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		const headline = () => text(q('[data-alignment-aim] .al-live-headline'));
		expect(headline()).toBe(en.align_aim(8.36, 'toward_front'));
		expect(headline()).toContain('toward you');
		live.mockResolvedValue(liveAnswer(1, { aim_mm: -16, aim_band: 'adjust' }));
		await wait(400);
		expect(headline()).toBe(en.align_aim(16, 'toward_back'));
		expect(headline()).toContain('16 mm (0.63 in) away from you');
	});

	it('draws the camera still, with the front and the back marked', async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(
			liveAnswer(1, { aim_mm: 2, aim_band: 'good', band: 'good' })
		);
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		const drawing = q('[data-alignment-aim] svg')!;
		expect(drawing.querySelector('.al-live-camera')!.getAttribute('transform')).toBeNull();
		expect(text(drawing)).toContain(en.align_live_front);
		expect(text(drawing)).toContain(en.align_live_back);
		expect(q('[data-alignment-turn]')).toBeNull();
		expect(q('[data-alignment-slide]')).toBeNull();
		expect(q('[data-alignment-arrow]')).toBeNull();
	});

	it('draws an arrow on the drawing and on the meter toward the target while the aim is not good', async () => {
		const live = vi
			.spyOn(camerasApi, 'liveAlignment')
			.mockResolvedValue(liveAnswer(1, { aim_mm: 8.36, aim_band: 'acceptable' }));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		const drawingArrow = () => q('svg.al-live-drawing [data-alignment-arrow]');
		const meterArrow = () => q('.al-live-meter [data-alignment-meter-arrow]');
		expect(drawingArrow()!.dataset.alignmentArrow).toBe('toward_front');
		expect(meterArrow()!.dataset.alignmentMeterArrow).toBe('toward_front');
		// From the marker (right of centre) to the centre.
		const marker = Number(q('[data-alignment-marker]')!.dataset.alignmentMarker);
		expect(marker).toBeGreaterThan(50);
		expect(parseFloat(meterArrow()!.style.left)).toBeCloseTo(50, 5);
		expect(parseFloat(meterArrow()!.style.width)).toBeCloseTo(marker - 50, 5);
		// The words carry the direction; the arrows stay out of the accessibility tree.
		expect(drawingArrow()!.closest('[aria-hidden="true"]')).not.toBeNull();
		expect(meterArrow()!.closest('[aria-hidden="true"]')).not.toBeNull();

		live.mockResolvedValue(liveAnswer(1, { aim_mm: -16, aim_band: 'adjust' }));
		await wait(400);
		expect(drawingArrow()!.dataset.alignmentArrow).toBe('toward_back');
		expect(meterArrow()!.dataset.alignmentMeterArrow).toBe('toward_back');
		const left = Number(q('[data-alignment-marker]')!.dataset.alignmentMarker);
		expect(parseFloat(meterArrow()!.style.left)).toBeCloseTo(left, 5);
		expect(parseFloat(meterArrow()!.style.width)).toBeCloseTo(50 - left, 5);

		live.mockResolvedValue(liveAnswer(1, { aim_mm: 2, aim_band: 'good', band: 'good' }));
		await wait(400);
		expect(q('[data-alignment-arrow]')).toBeNull();
		expect(q('[data-alignment-meter-arrow]')).toBeNull();

		live.mockResolvedValue({ ...liveAnswer(1), result: { read: false, why: 'no_markers' } });
		await wait(400);
		expect(q('[data-alignment-arrow]')).toBeNull();
		expect(q('[data-alignment-meter-arrow]')).toBeNull();
	});

	it('draws each camera as seen from above: lens up for the right camera, down for the left', async () => {
		// The left camera stands on the operator's left: seen from above, its lens points down the
		// screen. Its mount is reflected about y = 81 (the screw moves to y = 51 and the lens below
		// it, clear of the labels). Each arrow is drawn toward the front and mirrored for the back.
		const FLIP = 'translate(0 162) scale(1 -1)';
		const MIRROR = 'translate(240 0) scale(-1 1)';
		const live = vi
			.spyOn(camerasApi, 'liveAlignment')
			.mockResolvedValue(liveAnswer(1, { aim_mm: 8.36, aim_band: 'acceptable' }));
		render(AlignmentCardDialog, { mode: 'check', leftIndex: 0, onClose: () => {} });
		await settle();
		const drawing = () => q('svg.al-live-drawing')!;
		const mount = () => drawing().querySelector('.al-live-mount')!;
		const arrow = () => drawing().querySelector('[data-alignment-arrow]')!;
		const cases = [
			['right', 'left'],
			['left', 'right']
		] as const;
		// Where the operator sees each part, relative to the screw: the lens and the arrow's head
		// above the screw for the right camera and below it for the left; the head on the front
		// side (left) toward the front and on the back side (right) toward the back.
		const centre = (el: Element) => {
			const r = el.getBoundingClientRect();
			return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
		};
		const seen = () => {
			const screw = centre(drawing().querySelector('.al-live-screw')!);
			const lens = centre(drawing().querySelectorAll('.al-live-camera rect')[1]);
			const head = centre(arrow().querySelector('polygon')!);
			return {
				lens: lens.y < screw.y ? 'up' : 'down',
				head: head.y < screw.y ? 'up' : 'down',
				side: head.x < screw.x ? 'front' : 'back'
			};
		};
		for (const [role, camera] of cases) {
			live.mockResolvedValue(liveAnswer(1, { aim_mm: 8.36, aim_band: 'acceptable' }));
			tab(role).click();
			await wait(400);
			expect(drawing().dataset.alignmentCamera).toBe(camera);
			expect(mount().getAttribute('transform')).toBe(camera === 'left' ? FLIP : null);
			expect(mount().contains(drawing().querySelector('.al-live-camera'))).toBe(true);
			expect(mount().contains(drawing().querySelector('.al-live-screw'))).toBe(true);
			expect(mount().contains(arrow())).toBe(true);
			expect(arrow().getAttribute('data-alignment-arrow')).toBe('toward_front');
			expect(arrow().getAttribute('transform')).toBeNull();
			const up = camera === 'right' ? 'up' : 'down';
			expect(seen()).toEqual({ lens: up, head: up, side: 'front' });

			live.mockResolvedValue(liveAnswer(1, { aim_mm: -16, aim_band: 'adjust' }));
			await wait(400);
			expect(arrow().getAttribute('data-alignment-arrow')).toBe('toward_back');
			expect(arrow().getAttribute('transform')).toBe(MIRROR);
			expect(seen()).toEqual({ lens: up, head: up, side: 'back' });
			expect(mount().getAttribute('transform')).toBe(camera === 'left' ? FLIP : null);
			// The labels stay outside the mount, readable.
			for (const label of drawing().querySelectorAll('.al-live-end'))
				expect(mount().contains(label)).toBe(false);
		}
	});

	it('puts the head of the meter arrow on the centre: left of the shaft toward you, right away from you', async () => {
		const live = vi
			.spyOn(camerasApi, 'liveAlignment')
			.mockResolvedValue(liveAnswer(1, { aim_mm: 8.36, aim_band: 'acceptable' }));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		const head = () =>
			getComputedStyle(q('[data-alignment-meter-arrow]')!, '::after') as CSSStyleDeclaration;
		expect(head().borderRightWidth).toBe('10px');
		expect(head().borderLeftWidth).toBe('0px');
		expect(head().left).toBe('0px');

		live.mockResolvedValue(liveAnswer(1, { aim_mm: -16, aim_band: 'adjust' }));
		await wait(400);
		expect(head().borderLeftWidth).toBe('10px');
		expect(head().borderRightWidth).toBe('0px');
		expect(head().right).toBe('0px');
	});

	it('gives no turn advice on a live frame, however large the turn', async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(
			liveAnswer(1, { yaw_deg: 9, yaw_band: null })
		);
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		expect(q('[data-alignment-turn-advice]')).toBeNull();
		expect(text(dialog())).not.toContain('Turn the camera');
	});
});

describe('AlignmentCardDialog, the photograph', () => {
	it('adds the turn advice when the turn is in the band adjust, in the right direction', async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		const check = vi
			.spyOn(camerasApi, 'checkAlignment')
			.mockResolvedValue(reading(1, false, { yaw_deg: 4.2, yaw_band: 'adjust', band: 'adjust' }));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		q('[data-alignment-photograph]')!.click();
		await settle();
		expect(q('[data-alignment-aim]')!.classList.contains('al-live-card-adjust')).toBe(true);
		// The aim is good, so the turn is the headline and the aim is the line below it.
		const turn = q('[data-alignment-turn-advice]')!;
		expect(turn.classList.contains('al-live-headline')).toBe(true);
		expect(text(q('[data-alignment-aim] .al-live-advice'))).toBe(en.align_aim_ok);
		expect(turn.dataset.alignmentTurnAdvice).toBe('toward_front');
		expect(text(turn)).toBe('Turn the camera on its screw so that it points more toward you.');
		expect(text(q('.al-live-foot'))).toContain(en.align_band('adjust'));

		check.mockResolvedValue(
			reading(1, false, {
				aim_mm: -9,
				aim_band: 'acceptable',
				yaw_deg: -3.5,
				yaw_band: 'adjust',
				band: 'adjust'
			})
		);
		q('[data-alignment-back-to-live]')!.click();
		await settle();
		q('[data-alignment-photograph]')!.click();
		await settle();
		expect(text(q('[data-alignment-aim] .al-live-headline'))).toBe(en.align_aim(9, 'toward_back'));
		expect(text(q('[data-alignment-turn-advice]'))).toBe(
			'Turn the camera on its screw so that it points farther away from you.'
		);
	});

	it('draws the turn on the drawing for a photograph whose turn is in the band adjust', async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		const check = vi
			.spyOn(camerasApi, 'checkAlignment')
			.mockResolvedValue(reading(1, false, { yaw_deg: 4.2, yaw_band: 'adjust', band: 'adjust' }));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		q('[data-alignment-photograph]')!.click();
		await settle();
		// The aim is good: the turn on the drawing, no arrow on the meter.
		expect(q('svg.al-live-drawing [data-alignment-arrow]')!.dataset.alignmentArrow).toBe(
			'toward_front'
		);
		expect(q('[data-alignment-meter-arrow]')).toBeNull();

		check.mockResolvedValue(
			reading(1, false, {
				aim_mm: -9,
				aim_band: 'acceptable',
				yaw_deg: 3.5,
				yaw_band: 'adjust',
				band: 'adjust'
			})
		);
		q('[data-alignment-back-to-live]')!.click();
		await settle();
		q('[data-alignment-photograph]')!.click();
		await settle();
		// The turn wins on the drawing; the meter shows the aim.
		expect(q('[data-alignment-arrow]')!.dataset.alignmentArrow).toBe('toward_front');
		expect(q('[data-alignment-meter-arrow]')!.dataset.alignmentMeterArrow).toBe('toward_back');
	});

	it('says that the figures may be off when the photograph has no focal length', async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		vi.spyOn(camerasApi, 'checkAlignment').mockResolvedValue(
			reading(1, false, { focal_assumed: true })
		);
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		q('[data-alignment-photograph]')!.click();
		await settle();
		expect(text(q('.al-live-foot'))).toContain(en.align_focal_assumed);
	});

	it('gives no turn advice when the turn is in the band good', async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		vi.spyOn(camerasApi, 'checkAlignment').mockResolvedValue(reading(1));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		q('[data-alignment-photograph]')!.click();
		await settle();
		expect(q('[data-alignment-turn-advice]')).toBeNull();
		expect(q('[data-alignment-arrow]')).toBeNull();
		expect(q('[data-alignment-meter-arrow]')).toBeNull();
	});

	it('lists the aim, the turn and the position under Details', async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		vi.spyOn(camerasApi, 'checkAlignment').mockResolvedValue(
			reading(1, false, { aim_mm: -2.5, yaw_deg: 0.25, position_mm: 3.5 })
		);
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		q('[data-alignment-photograph]')!.click();
		await settle();
		q('[data-alignment-details]')!.click();
		await settle();
		const panel = text(q('[data-alignment-panel="details"]'));
		expect(panel).toContain(`${en.align_d_aim} ${en.align_d_mm(-2.5)}`);
		expect(panel).toContain(`${en.align_d_yaw} ${en.align_d_degrees(0.25)}`);
		expect(panel).toContain(`${en.align_d_position} ${en.align_d_mm(3.5)}`);
		expect(panel).toContain(en.align_d_gutter);
	});
});

describe('AlignmentCardDialog, the step', () => {
	it('shows the recorded bands on the tabs, records, and reads them again', async () => {
		const status = vi.spyOn(camerasApi, 'getAlignment').mockResolvedValue({
			...STATUS,
			cameras: [
				{
					role: 'left',
					hardware_id: 'a',
					state: 'recorded',
					band: 'acceptable',
					alignment: reading(0, true).recorded
				},
				STATUS.cameras[1]
			]
		});
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		const record = vi.spyOn(camerasApi, 'recordAlignment').mockResolvedValue(reading(1, true));
		render(AlignmentCardDialog, { mode: 'step', leftIndex: 0, onClose: () => {} });
		await settle();

		// Role left (the right camera) is recorded acceptable; role right is stale.
		expect(text(tab('left'))).toContain(en.align_band('acceptable'));
		expect(text(tab('right'))).toContain(en.align_live_unchecked);
		expect(status).toHaveBeenCalledTimes(1);

		q('[data-alignment-photograph]')!.click();
		await settle();
		expect(record).toHaveBeenCalledWith(1);
		expect(status).toHaveBeenCalledTimes(2);
		expect(text(q('[data-alignment-status]'))).toBe(en.align_live_photo_done(true));
		expect(text(tab('right'))).toContain(en.align_band('good'));
	});

	it("gives each camera's recorded line under Details, the stale card named", async () => {
		vi.spyOn(camerasApi, 'getAlignment').mockResolvedValue({
			...STATUS,
			cameras: [STATUS.cameras[0], { ...STATUS.cameras[1], stale_reason: 'card' }]
		});
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		render(AlignmentCardDialog, { mode: 'step', leftIndex: 0, onClose: () => {} });
		await settle();
		q('[data-alignment-details]')!.click();
		await settle();
		const panel = q('[data-alignment-panel="details"]');
		expect(text(panel)).toContain(en.align_d_yaw);
		expect(text(panel)).toContain('1.80°');
		const recorded = text(panel!.querySelector('[data-alignment-recorded]'));
		expect(recorded.indexOf('Left camera')).toBeLessThan(recorded.indexOf(en.align_stale_card));
		expect(recorded.indexOf(en.align_stale_card)).toBeLessThan(recorded.indexOf('Right camera'));
		expect(recorded.indexOf('Right camera')).toBeLessThan(recorded.indexOf(en.align_not_recorded));
	});
});

describe('AlignmentCardDialog, the panels', () => {
	it("links each camera's card for both papers under Print the cards; Escape closes the panel first", async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		const onClose = vi.fn();
		render(AlignmentCardDialog, { mode: 'check', onClose });
		await settle();
		expect(q('[data-alignment-panel]')).toBeNull();
		q('[data-alignment-print-open]')!.click();
		await settle();
		const panel = q('[data-alignment-panel="print"]')!;
		expect([...panel.querySelectorAll('a')].map((a) => a.getAttribute('href'))).toEqual([
			CARD_PDF.left.letter,
			CARD_PDF.left.a4,
			CARD_PDF.right.letter,
			CARD_PDF.right.a4
		]);
		expect(text(panel)).toContain(en.align_intro);
		expect(text(panel)).toContain(en.align_check_note);
		expect(text(panel)).toContain(en.align_print_hint);

		escape();
		await settle();
		expect(q('[data-alignment-panel]')).toBeNull();
		expect(onClose).not.toHaveBeenCalled();
		escape();
		expect(onClose).toHaveBeenCalledTimes(1);
	});

	it('keeps the live reading running under a panel, and closes it with Close', async () => {
		const live = vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		await settle();
		q('[data-alignment-details]')!.click();
		await settle();
		const calls = live.mock.calls.length;
		await wait(400);
		expect(live.mock.calls.length).toBe(calls + 1);
		buttonIn(q('[data-alignment-panel="details"]'), en.align_live_close)!.click();
		await settle();
		expect(q('[data-alignment-panel]')).toBeNull();
	});

	it('offers an administrator the step from the check, and clears the photographs', async () => {
		vi.spyOn(camerasApi, 'getAlignment').mockResolvedValue(STATUS);
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		vi.spyOn(camerasApi, 'checkAlignment').mockResolvedValue(reading(1));
		render(AlignmentCardDialog, { mode: 'check', canRecord: true, onClose: () => {} });
		await settle();
		q('[data-alignment-photograph]')!.click();
		await settle();
		expect(text(tab('right'))).toContain(en.align_band('good'));

		q('[data-alignment-print-open]')!.click();
		await settle();
		buttonIn(q('[data-alignment-panel="print"]'), en.align_step_open)!.click();
		await settle();
		expect(dialog()!.getAttribute('data-alignment-card')).toBe('step');
		expect(text(tab('right'))).toContain(en.align_live_unchecked);
		q('[data-alignment-print-open]')!.click();
		await settle();
		expect(text(q('[data-alignment-panel="print"]'))).toContain(en.align_step_note);
		expect(buttonIn(q('[data-alignment-panel="print"]'), en.align_step_open)).toBeUndefined();
	});

	it('closes through "Done"', async () => {
		vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(liveAnswer(1));
		const onClose = vi.fn();
		render(AlignmentCardDialog, { mode: 'check', onClose });
		await settle();
		buttonIn(dialog(), en.align_done)!.click();
		expect(onClose).toHaveBeenCalledTimes(1);
	});
});
