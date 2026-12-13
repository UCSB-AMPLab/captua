// NEH-462: the alignment card dialog. As the camera check's "Check alignment
// with the card" it photographs the card with the camera of the page pressed
// (POST /cameras/alignment-check/{n}) and records nothing; it shows the
// picture with the card's outline, the band, the advice in plain words and
// the numbers under "Details"; it links each camera's card for printing. As
// the alignment step (an administrator's) it records each reading (POST
// /cameras/alignment/{n}) and shows what is recorded for each camera. An administrator opening the check is offered
// the step. A unit that cannot read the card says so.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { tick } from 'svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { camerasApi, type AlignmentReading, type AlignmentStatus } from '$lib/api';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { CARD_PDF } from '$lib/alignment';
import '../../app.css';
import AlignmentCardDialog from './AlignmentCardDialog.svelte';

const realSetTimeout = globalThis.setTimeout.bind(globalThis);
async function settle() {
	for (let i = 0; i < 5; i++) {
		await tick();
		await new Promise((r) => realSetTimeout(r, 20));
	}
}

const dialog = () => document.querySelector('[data-alignment-card]') as HTMLElement | null;
const pane = (role: 'left' | 'right') =>
	dialog()?.querySelector(`[data-alignment-pane="${role}"]`) as HTMLElement;
const text = (el: Element | null | undefined) => el?.textContent?.replace(/\s+/g, ' ') ?? '';
const buttonIn = (el: Element, label: string) =>
	[...el.querySelectorAll('button')].find((b) => b.textContent?.trim() === label) as
		| HTMLButtonElement
		| undefined;

// A 1x1 JPEG, base64.
const PIXEL =
	'/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=';

function reading(cameraIndex: number, recorded = false): AlignmentReading {
	const result = {
		read: true,
		card: 'left_camera' as const,
		markers_found: [0, 1, 2, 4],
		markers_expected_in_view: [0, 1, 2, 4],
		card_too_small: false,
		yaw_deg: 1.8,
		yaw_band: 'adjust' as const,
		position_mm: 0.4,
		position_band: 'good' as const,
		band: 'adjust' as const,
		rotation_deg: 0.2,
		tilt_deg: 0.3,
		tilt_about_gutter_deg: 0.3,
		gutter: {
			picture_edge: 'left' as const,
			inside: true,
			distance_mm: 4,
			signed_mm: 4,
			front_end_signed_mm: 4,
			back_end_signed_mm: 4,
			outside_beyond_tolerance: false
		},
		dpi_along_gutter: 330,
		dpi_across_gutter: 330,
		card_fill_fraction: 0.4,
		focal_assumed: false
	};
	return {
		camera_index: cameraIndex,
		rotation_deg: 90,
		result,
		overlay_jpeg: PIXEL,
		recorded: recorded
			? {
					recorded_at: '2026-12-04T10:00:00+00:00',
					recorded_by: 'admin',
					role: 'right',
					pair: { left: 'a', right: 'b' },
					readings: result
				}
			: null
	};
}

const STATUS: AlignmentStatus = {
	step_due: true,
	available: true,
	cameras: [
		{ role: 'left', hardware_id: 'a', state: 'missing', band: null, alignment: null },
		{ role: 'right', hardware_id: 'b', state: 'stale', band: null, alignment: null }
	]
};

beforeEach(() => locale.set('en'));
afterEach(() => {
	vi.restoreAllMocks();
	locale.set('en');
	document.querySelectorAll('[data-alignment-card]').forEach((n) => n.remove());
});

describe('AlignmentCardDialog', () => {
	it('checks with the camera of the page pressed and records nothing', async () => {
		const check = vi.spyOn(camerasApi, 'checkAlignment').mockResolvedValue(reading(0));
		const record = vi.spyOn(camerasApi, 'recordAlignment');
		render(AlignmentCardDialog, { mode: 'check', leftIndex: 1, onClose: () => {} });

		expect(text(dialog())).toContain(en.align_check_note);
		// The odd/recto page (role right) is the left camera's: index 0 when the left page's is 1.
		buttonIn(pane('right'), en.align_take)!.click();
		await settle();

		expect(check).toHaveBeenCalledWith(0);
		expect(record).not.toHaveBeenCalled();
		const right = pane('right');
		expect(right.querySelector('img.al-overlay')?.getAttribute('alt')).toContain(
			"with the card's outline in green, the gutter side in red and the front end in blue"
		);
		expect(right.querySelector('[data-alignment-band="adjust"]')?.textContent?.trim()).toBe(
			en.align_band('adjust')
		);
		expect(text(right)).toContain(
			'Turn the camera on its screw so that it points more toward the front.'
		);
		expect(text(right)).toContain(en.align_position_ok);
		expect(text(right.querySelector('details'))).toContain('1.80°');
		expect(buttonIn(right, en.align_take_again)).toBeDefined();
	});

	it("links each camera's card for both papers, and says where each card goes", () => {
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		const links = [...dialog()!.querySelectorAll('a')].map((a) => a.getAttribute('href'));
		expect(links).toEqual([
			CARD_PDF.left.letter,
			CARD_PDF.left.a4,
			CARD_PDF.right.letter,
			CARD_PDF.right.a4
		]);
		const print = text(dialog()!.querySelector('.al-print'));
		expect(print).toContain(en.align_print_left);
		expect(print).toContain(en.align_print_right);
		expect(text(dialog())).toContain(
			"Lay each camera's card flat on the page that camera photographs, with the gutter side against the gutter and the front end against the front end of the glass. Then photograph each card with its camera."
		);
	});

	it('names the card, not the pair, when the card is of an earlier version', async () => {
		vi.spyOn(camerasApi, 'getAlignment').mockResolvedValue({
			...STATUS,
			cameras: [
				STATUS.cameras[0],
				{ ...STATUS.cameras[1], state: 'stale', stale_reason: 'card' }
			]
		});
		render(AlignmentCardDialog, { mode: 'step', leftIndex: 0, onClose: () => {} });
		await settle();

		expect(text(pane('right'))).toContain(en.align_stale_card);
		expect(text(pane('right'))).not.toContain(en.align_stale);
	});

	it('records in the step and shows what is recorded for each camera', async () => {
		const status = vi.spyOn(camerasApi, 'getAlignment').mockResolvedValue(STATUS);
		const record = vi.spyOn(camerasApi, 'recordAlignment').mockResolvedValue(reading(1, true));
		render(AlignmentCardDialog, { mode: 'step', leftIndex: 0, onClose: () => {} });
		await settle();

		expect(text(pane('left'))).toContain(en.align_not_recorded);
		expect(text(pane('right'))).toContain(en.align_stale);

		status.mockResolvedValue({
			...STATUS,
			cameras: [
				STATUS.cameras[0],
				{
					role: 'right',
					hardware_id: 'b',
					state: 'recorded',
					band: 'adjust',
					alignment: reading(1, true).recorded
				}
			]
		});
		buttonIn(pane('right'), en.align_take)!.click();
		await settle();

		expect(record).toHaveBeenCalledWith(1);
		expect(text(pane('right'))).toContain('by admin.');
	});

	it('offers an administrator the step from the check', async () => {
		vi.spyOn(camerasApi, 'getAlignment').mockResolvedValue(STATUS);
		render(AlignmentCardDialog, { mode: 'check', canRecord: true, onClose: () => {} });
		buttonIn(dialog()!, en.align_step_open)!.click();
		await settle();

		expect(text(dialog())).toContain(en.align_step_note);
		expect(buttonIn(dialog()!, en.align_step_open)).toBeUndefined();
	});

	it('says so when the unit cannot read the card', async () => {
		vi.spyOn(console, 'error').mockImplementation(() => {});
		vi.spyOn(camerasApi, 'checkAlignment').mockRejectedValue(
			Object.assign(new Error('x'), { status: 503, detail: { code: 'alignment_unavailable' } })
		);
		render(AlignmentCardDialog, { mode: 'check', onClose: () => {} });
		buttonIn(pane('left'), en.align_take)!.click();
		await settle();

		expect(text(pane('left'))).toContain(en.align_unavailable);
	});

	it('closes through "Done"', async () => {
		const onClose = vi.fn();
		render(AlignmentCardDialog, { mode: 'check', onClose });
		buttonIn(dialog()!, en.align_done)!.click();
		expect(onClose).toHaveBeenCalledTimes(1);
	});
});
