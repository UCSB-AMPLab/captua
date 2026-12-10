// What the interface says about an alignment card reading (NEH-462): the
// advice in plain words from the backend's codes and numbers, the numbers
// under "Details", and the capture refusal while a camera needs adjusting.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import { es } from './i18n/es';
import {
	alignmentAdvice,
	alignmentDetails,
	alignmentReadErrorText,
	alignmentReadRefusal,
	alignmentRefusal,
	isAlignmentOverrideRefused,
	type AlignmentReadingFields
} from './alignment';
import { captureErrorText } from './capture-errors';

class ApiError extends Error {
	detail?: unknown;
	status?: number;
	constructor(message: string, detail?: unknown, status?: number) {
		super(message);
		this.name = 'ApiError';
		this.detail = detail;
		this.status = status;
	}
}

const GUTTER_INSIDE = {
	inside: true,
	distance_mm: 4,
	signed_mm: 4,
	end_a_signed_mm: 4.2,
	end_b_signed_mm: 3.8,
	outside_beyond_tolerance: false
};

function reading(extra: Partial<AlignmentReadingFields> = {}): AlignmentReadingFields {
	return {
		read: true,
		markers_found: [21, 22, 23, 24],
		markers_missing: [],
		card_too_small: false,
		rotation_deg: 0.1,
		rotation_band: 'good',
		tilt_deg: 0.2,
		tilt_about_gutter_deg: 0.2,
		tilt_along_gutter_deg: 0.05,
		tilt_band: 'good',
		band: 'good',
		gutter: GUTTER_INSIDE,
		dpi_along_gutter: 331.4,
		dpi_across_gutter: 330.6,
		card_fill_fraction: 0.38,
		focal_assumed: false,
		...extra
	};
}

describe('alignmentAdvice', () => {
	it('gives every line in order for a bare reading, and no_markers when no reason is given', () => {
		expect(alignmentAdvice({ read: false }, en)).toEqual([en.align_not_read('no_markers')]);
		expect(alignmentAdvice({ read: true }, en)).toEqual([en.align_rotation_ok, en.align_tilt_ok]);
		expect(
			alignmentAdvice(
				{
					read: true,
					rotation_band: 'adjust',
					tilt_band: 'adjust',
					tilt_about_gutter_deg: 0.09,
					tilt_along_gutter_deg: -0.09,
					gutter: null,
					markers_missing: []
				},
				en
			)
		).toEqual([en.align_turn(false, false)]);
		expect(
			alignmentAdvice(
				{
					read: true,
					card_too_small: true,
					markers_missing: [{ id: 1, outside_picture: false }],
					rotation_band: 'acceptable',
					rotation_deg: 0.5,
					tilt_band: 'acceptable',
					tilt_about_gutter_deg: -0.1,
					tilt_along_gutter_deg: 0.1,
					gutter: { ...GUTTER_INSIDE, distance_mm: 2 },
					focal_assumed: true
				},
				en
			)
		).toEqual([
			en.align_too_small,
			en.align_marker_unread,
			en.align_turn(true, true),
			en.align_tip_gutter(false, true),
			en.align_tip_end('A', true),
			en.align_gutter_inside(2),
			en.align_focal_assumed
		]);
	});

	it('says nothing needs changing in the band good, and where the gutter side falls', () => {
		expect(alignmentAdvice(reading(), en)).toEqual([
			'Rotation: no change needed.',
			'Tilt: no change needed.',
			'The gutter side is 4 mm (0.16 in) inside the picture: the picture includes 4 mm of the facing page.'
		]);
	});

	it('turns the camera clockwise for a positive rotation, a little when acceptable', () => {
		const acceptable = alignmentAdvice(
			reading({ rotation_deg: 0.8, rotation_band: 'acceptable' }),
			en
		);
		expect(acceptable[0]).toBe('Turn the camera a little clockwise, as seen from behind it.');
		const adjust = alignmentAdvice(reading({ rotation_deg: -2, rotation_band: 'adjust' }), en);
		expect(adjust[0]).toBe('Turn the camera counterclockwise, as seen from behind it.');
	});

	it('tips the camera toward the gutter when the lens points toward the outer edge, and toward the other end', () => {
		const lines = alignmentAdvice(
			reading({
				tilt_deg: 2,
				tilt_band: 'adjust',
				tilt_about_gutter_deg: 1.6,
				tilt_along_gutter_deg: -1.2
			}),
			en
		);
		expect(lines).toContain('Tip the camera so that it points more toward the gutter.');
		expect(lines).toContain(
			'Tip the camera so that it points more toward the end of the card marked B.'
		);

		const other = alignmentAdvice(
			reading({
				tilt_deg: 1,
				tilt_band: 'acceptable',
				tilt_about_gutter_deg: -0.9,
				tilt_along_gutter_deg: 0.05
			}),
			en
		);
		expect(other).toContain(
			'Tip the camera a little so that it points more toward the outer edge of the page.'
		);
		expect(other.some((l) => l.includes('end of the card'))).toBe(false);
	});

	it('asks for the camera to move toward the gutter only beyond the tolerance', () => {
		const out = { ...GUTTER_INSIDE, inside: false, distance_mm: 4, signed_mm: -4 };
		expect(
			alignmentAdvice(reading({ gutter: { ...out, outside_beyond_tolerance: true } }), en).at(-1)
		).toBe(
			'The gutter side is 4 mm (0.16 in) outside the picture: the picture is missing 4 mm of this page next to the gutter. Move the camera toward the gutter.'
		);
		expect(
			alignmentAdvice(
				reading({ gutter: { ...out, distance_mm: 0.5, outside_beyond_tolerance: false } }),
				en
			).at(-1)
		).toBe('The gutter side is 0.5 mm (0.02 in) outside the picture.');
	});

	it('says why no reading was made, and what a partial card means', () => {
		expect(alignmentAdvice({ read: false, why: 'one_marker' }, en)).toEqual([
			en.align_not_read('one_marker')
		]);
		expect(alignmentAdvice({ read: false, why: 'inconsistent' }, en)).toEqual([
			'Captua could not make sense of the card in the picture. Check that the card lies flat and that nothing covers its squares, then photograph it again.'
		]);
		expect(alignmentAdvice({ read: false, why: 'inconsistent' }, es)).toEqual([
			'Captua no pudo interpretar la tarjeta en la foto. Revisa que la tarjeta esté plana y que nada tape sus cuadros, y vuelve a fotografiarla.'
		]);
		const lines = alignmentAdvice(
			reading({
				card_too_small: true,
				markers_missing: [
					{ id: 23, outside_picture: false },
					{ id: 24, outside_picture: true }
				],
				focal_assumed: true
			}),
			en
		);
		expect(lines.slice(0, 3)).toEqual([
			en.align_too_small,
			en.align_marker_outside,
			en.align_marker_unread
		]);
		expect(lines.at(-1)).toBe(en.align_focal_assumed);
	});

	it("writes the Spanish with a decimal comma and the card's words for the gutter", () => {
		const g = { ...GUTTER_INSIDE, distance_mm: 4.25 };
		expect(alignmentAdvice(reading({ gutter: g }), es).at(-1)).toContain(
			'El lado del pliegue está 4,3 mm (0,17 in)'
		);
		expect(
			alignmentAdvice(reading({ tilt_deg: 2, tilt_band: 'adjust', tilt_about_gutter_deg: 2 }), es)
		).toContain('Inclina la cámara para que apunte más hacia el pliegue central.');
	});
});

describe('alignmentDetails', () => {
	it('lists the numbers in the language of the catalogue', () => {
		const rows = alignmentDetails(reading({ rotation_deg: -0.456 }), es);
		expect(rows[0]).toEqual(['Giro', '-0,46°']);
		expect(rows.find(([label]) => label === es.align_d_dpi)?.[1]).toBe(
			'331 DPI a lo largo del pliegue central y 331 DPI en sentido perpendicular'
		);
		expect(rows.at(-1)).toEqual(['Cuadros leídos', '4 de 4']);
		expect(alignmentDetails({ read: false }, en)).toEqual([]);
	});
});

const adjust = (cameras: unknown, mayOverride = false) =>
	new ApiError(
		'English',
		{ code: 'camera_alignment_adjust', message: 'English', cameras, may_override: mayOverride },
		409
	);

describe('alignmentRefusal', () => {
	it('answers the cameras of a 409 camera_alignment_adjust and whether the caller may override', () => {
		expect(alignmentRefusal(adjust([0]))).toEqual({ cameras: [0], mayOverride: false });
		expect(alignmentRefusal(adjust([0, 1], true))).toEqual({ cameras: [0, 1], mayOverride: true });
	});

	it('answers null for anything else', () => {
		expect(
			alignmentRefusal(new ApiError('x', { code: 'camera_alignment_adjust', cameras: [0] }, 403))
		).toBeNull();
		expect(
			alignmentRefusal(new ApiError('x', { code: 'lens_on_af', cameras: [0] }, 409))
		).toBeNull();
		expect(alignmentRefusal(adjust([]))).toBeNull();
		expect(alignmentRefusal(null)).toBeNull();
	});

	it('tells the refusals of a read apart', () => {
		expect(alignmentReadRefusal(new ApiError('x', { code: 'alignment_unavailable' }, 503))).toBe(
			'alignment_unavailable'
		);
		expect(alignmentReadRefusal(new ApiError('x', { code: 'alignment_role_unknown' }, 409))).toBe(
			'alignment_role_unknown'
		);
		expect(alignmentReadRefusal(new ApiError('x', 'Camera 0 is not connected', 404))).toBeNull();
	});

	it('words a failed read: unavailable, a role not known, or failed', () => {
		expect(
			alignmentReadErrorText(new ApiError('x', { code: 'alignment_unavailable' }, 503), es)
		).toBe(es.align_unavailable);
		expect(
			alignmentReadErrorText(new ApiError('x', { code: 'alignment_role_unknown' }, 409), en)
		).toBe(en.align_role_unknown);
		expect(alignmentReadErrorText(new ApiError('x', 'Camera 0 is not connected', 404), en)).toBe(
			en.align_failed
		);
		expect(alignmentReadErrorText(new TypeError('Failed to fetch'), en)).toBe(en.align_failed);
	});

	it('names whoever holds the cameras for a quick scan (NEH-354)', () => {
		const held = new ApiError(
			'x',
			{ code: 'quick_scan_holds_cameras', username: 'vera', until: '2026-12-05T10:10:00+00:00' },
			409
		);
		expect(alignmentReadErrorText(held, es)).toBe(es.qs_err_holds_cameras('vera'));
	});
});

describe('captureErrorText: the alignment refusals', () => {
	it("names the camera to adjust by its page, never the backend's text", () => {
		for (const msgs of [en, es]) {
			expect(captureErrorText(adjust([1]), msgs, 'operator', false, 0)).toBe(
				msgs.lv_err_alignment('right')
			);
			expect(captureErrorText(adjust([0, 1]), msgs, 'operator', false, 0)).toBe(
				msgs.lv_err_alignment('both')
			);
			const override = new ApiError('x', { code: 'alignment_override_admin_only' }, 403);
			expect(isAlignmentOverrideRefused(override)).toBe(true);
			expect(captureErrorText(override, msgs, 'operator')).toBe(msgs.lv_err_alignment_admin_only);
		}
	});
});

describe('alignmentDetails, row by row', () => {
	it('lists every row in order, with the gutter row when there is a gutter', () => {
		const r = reading();
		expect(alignmentDetails(r, es)).toEqual([
			[es.align_d_rotation, es.align_d_degrees(0.1)],
			[es.align_d_tilt, es.align_d_degrees(0.2)],
			[es.align_d_tilt_gutter, es.align_d_degrees(0.2)],
			[es.align_d_tilt_along, es.align_d_degrees(0.05)],
			[
				es.align_d_gutter,
				es.align_d_gutter_value(
					r.gutter!.signed_mm,
					r.gutter!.end_a_signed_mm,
					r.gutter!.end_b_signed_mm
				)
			],
			[es.align_d_dpi, es.align_d_dpi_value(331.4, 330.6)],
			[es.align_d_fill, es.align_d_percent(38)],
			[es.align_d_markers, es.align_d_markers_value(4)]
		]);
	});

	it('writes 0 for every number a bare reading lacks, with no gutter row', () => {
		expect(alignmentDetails({ read: true }, en)).toEqual([
			[en.align_d_rotation, en.align_d_degrees(0)],
			[en.align_d_tilt, en.align_d_degrees(0)],
			[en.align_d_tilt_gutter, en.align_d_degrees(0)],
			[en.align_d_tilt_along, en.align_d_degrees(0)],
			[en.align_d_dpi, en.align_d_dpi_value(0, 0)],
			[en.align_d_fill, en.align_d_percent(0)],
			[en.align_d_markers, en.align_d_markers_value(0)]
		]);
	});
});
