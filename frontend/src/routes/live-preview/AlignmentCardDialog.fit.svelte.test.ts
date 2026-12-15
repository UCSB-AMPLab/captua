// NEH-462: the live alignment view at the unit's 800x480 screen, with
// app.css, in both languages: nothing scrolls, nothing leaves the screen,
// the head keeps the title, both tabs, "Print the cards" and "Done" on one
// row, the foot keeps the band, the status line and its buttons on one row,
// and every control is at least the touch target tall. Checked live with
// the card read, after a photograph (with "Next" and the turn advice),
// paused, and with each panel open.
//
// Version: 0.5.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page as browserPage } from 'vitest/browser';
import { tick } from 'svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { camerasApi, type AlignmentLive, type AlignmentReading } from '$lib/api';
import { locale, type Locale } from '$lib/i18n';
import '../../app.css';
import AlignmentCardDialog from './AlignmentCardDialog.svelte';

async function settle() {
	for (let i = 0; i < 5; i++) {
		await tick();
		await new Promise((r) => setTimeout(r, 20));
	}
}

async function portraitJpeg(): Promise<string> {
	const c = document.createElement('canvas');
	c.width = 600;
	c.height = 800;
	const ctx = c.getContext('2d')!;
	ctx.fillStyle = '#8d8a80';
	ctx.fillRect(0, 0, 600, 800);
	return c.toDataURL('image/jpeg', 0.5).split(',')[1];
}

const RESULT = {
	read: true,
	markers_found: [0, 1, 2, 4],
	markers_expected_in_view: [0, 1, 2, 4],
	aim_mm: -12.4,
	aim_band: 'acceptable' as const,
	yaw_deg: 1.2,
	yaw_band: null,
	position_mm: -6,
	band: 'acceptable' as const,
	rotation_deg: 0.1,
	tilt_about_gutter_deg: 2.3,
	gutter: {
		picture_edge: 'left' as const,
		inside: false,
		distance_mm: 3,
		signed_mm: -3,
		front_end_signed_mm: -3,
		back_end_signed_mm: -3,
		outside_beyond_tolerance: false
	},
	dpi_along_gutter: 330,
	dpi_across_gutter: 330,
	card_fill_fraction: 0.4
};

afterEach(() => {
	vi.restoreAllMocks();
	locale.set('en');
	document.querySelectorAll('[data-alignment-card]').forEach((n) => n.remove());
});

function checkFit(state: string) {
	const root = document.querySelector('.al-live') as HTMLElement;
	expect(document.documentElement.scrollHeight, state).toBeLessThanOrEqual(480);
	const r = root.getBoundingClientRect();
	expect(r.width, state).toBeLessThanOrEqual(800);
	expect(r.height, state).toBeLessThanOrEqual(480);
	for (const sel of ['.al-live-body', '.al-live-head', '.al-live-foot', '.al-live-panel']) {
		const el = root.querySelector(sel) as HTMLElement | null;
		if (!el) continue;
		expect(el.scrollHeight, `${state}: ${sel} scrolls`).toBeLessThanOrEqual(el.clientHeight + 1);
		expect(el.scrollWidth, `${state}: ${sel} scrolls across`).toBeLessThanOrEqual(
			el.clientWidth + 1
		);
	}
	for (const el of root.querySelectorAll<HTMLElement>(
		'button, .al-print a, .al-live-card, .al-live-tile, .al-live-tabs, .al-live-status'
	)) {
		const b = el.getBoundingClientRect();
		if (b.width === 0) continue;
		expect(b.right, `${state}: ${el.textContent?.trim()} leaves the screen`).toBeLessThanOrEqual(
			800.5
		);
		expect(b.bottom, `${state}: ${el.textContent?.trim()} leaves the screen`).toBeLessThanOrEqual(
			480.5
		);
		if (el.matches('button, .al-print a'))
			expect(b.height, `${state}: ${el.textContent?.trim()}`).toBeGreaterThanOrEqual(44);
	}
	// One row each: the head's and the foot's children share a line.
	for (const sel of ['.al-live-head', '.al-live-foot']) {
		const kids = [...root.querySelector(sel)!.children] as HTMLElement[];
		const tops = kids.map((k) => k.getBoundingClientRect());
		const mid = tops.map((t) => t.top + t.height / 2);
		expect(Math.max(...mid) - Math.min(...mid), `${state}: ${sel} on one row`).toBeLessThan(6);
	}
	const status = root.querySelector('.al-live-status') as HTMLElement;
	expect(status.getBoundingClientRect().width, `${state}: status width`).toBeGreaterThan(180);
}

describe('AlignmentCardDialog at 800x480', () => {
	for (const lang of ['en', 'es'] as Locale[]) {
		it(`fits in every state (${lang})`, async () => {
			await browserPage.viewport(800, 480);
			locale.set(lang);
			const frame = await portraitJpeg();
			const live: AlignmentLive = {
				camera_index: 1,
				rotation_deg: 90,
				result: RESULT,
				frame_jpeg: frame,
				calibrated: false,
				limits: { aim_mm: [5, 15], yaw_deg: [3] }
			};
			const photo: AlignmentReading = {
				camera_index: 1,
				rotation_deg: 90,
				result: { ...RESULT, yaw_deg: -4.2, yaw_band: 'adjust', band: 'adjust' },
				overlay_jpeg: frame,
				recorded: null
			};
			const liveSpy = vi.spyOn(camerasApi, 'liveAlignment').mockResolvedValue(live);
			vi.spyOn(camerasApi, 'checkAlignment').mockResolvedValue(photo);
			const view = render(AlignmentCardDialog, {
				mode: 'check',
				canRecord: true,
				onClose: () => {}
			});
			await settle();
			checkFit('live');

			(document.querySelector('[data-alignment-print-open]') as HTMLElement).click();
			await settle();
			checkFit('print panel');
			(document.querySelector('[data-alignment-print-open]') as HTMLElement).click();
			(document.querySelector('[data-alignment-details]') as HTMLElement).click();
			await settle();
			checkFit('details panel');
			(document.querySelector('[data-alignment-details]') as HTMLElement).click();

			(document.querySelector('[data-alignment-photograph]') as HTMLElement).click();
			await settle();
			expect(document.querySelector('[data-alignment-next]')).not.toBeNull();
			expect(document.querySelector('[data-alignment-turn-advice]')).not.toBeNull();
			checkFit('photograph');

			liveSpy.mockRejectedValue(
				Object.assign(new Error('x'), { status: 503, detail: { code: 'alignment_unavailable' } })
			);
			vi.spyOn(console, 'error').mockImplementation(() => {});
			(document.querySelector('[data-alignment-back-to-live]') as HTMLElement).click();
			await settle();
			expect(document.querySelector('[data-alignment-resume]')).not.toBeNull();
			checkFit('paused');
			view.unmount();
		});
	}
});
