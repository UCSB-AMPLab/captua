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
	CARD_PDF,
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
	front_end_signed_mm: 4.2,
	back_end_signed_mm: 3.8,
	outside_beyond_tolerance: false
};

function reading(extra: Partial<AlignmentReadingFields> = {}): AlignmentReadingFields {
	return {
		read: true,
		card: 'left_camera',
		markers_found: [0, 1, 2, 4],
		markers_expected_in_view: [0, 1, 2, 4],
		card_too_small: false,
		yaw_deg: 0.2,
		yaw_band: 'good',
		position_mm: 1.2,
		position_band: 'good',
		band: 'good',
		rotation_deg: 0.1,
		tilt_about_gutter_deg: 0.2,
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
		expect(alignmentAdvice({ read: true }, en)).toEqual([en.align_yaw_ok, en.align_position_ok]);
		expect(
			alignmentAdvice(
				{
					read: true,
					card_too_small: true,
					markers_found: [0, 1],
					markers_expected_in_view: [0, 1, 2],
					yaw_band: 'acceptable',
					yaw_deg: 0.8,
					position_band: 'adjust',
					position_mm: -12.34,
					gutter: { ...GUTTER_INSIDE, distance_mm: 2 },
					focal_assumed: true
				},
				en
			)
		).toEqual([
			en.align_too_small,
			en.align_marker_unread,
			en.align_yaw('toward_front', true),
			en.align_position(12.34, 'away_from_front'),
			en.align_gutter_inside(2),
			en.align_focal_assumed
		]);
	});

	it('says nothing needs changing in the band good, and where the gutter side falls', () => {
		expect(alignmentAdvice(reading(), en)).toEqual([
			'Square on its screw: no change needed.',
			'Position along the gutter: no change needed.',
			'The gutter side is 4 mm (0.16 in) inside the picture: the picture includes 4 mm of the facing page.'
		]);
	});

	// The backend's yaw and position are positive toward the back of the glass (away from the
	// operator), so a positive value is corrected toward the front and a negative one away from it.
	it('turns the camera on its screw toward the front or away from it, a little when acceptable', () => {
		const acceptable = alignmentAdvice(reading({ yaw_deg: 0.8, yaw_band: 'acceptable' }), en);
		expect(acceptable[0]).toBe(
			'Turn the camera a little on its screw so that it points more toward the front.'
		);
		const adjust = alignmentAdvice(reading({ yaw_deg: -2, yaw_band: 'adjust' }), en);
		expect(adjust[0]).toBe(
			'Turn the camera on its screw so that it points more away from the front.'
		);
		expect(alignmentAdvice(reading({ yaw_deg: 2, yaw_band: 'adjust' }), en)[0]).toBe(
			'Turn the camera on its screw so that it points more toward the front.'
		);
	});

	it('slides the camera back toward the pane centre by the distance read', () => {
		const lines = alignmentAdvice(reading({ position_mm: 6.36, position_band: 'acceptable' }), en);
		expect(lines[1]).toBe('Slide the camera 6.4 mm (0.25 in) toward the front.');
		const other = alignmentAdvice(reading({ position_mm: -25.4, position_band: 'adjust' }), en);
		expect(other[1]).toBe('Slide the camera 25.4 mm (1 in) away from the front.');
	});

	it('never names an end by a letter, in either language', () => {
		for (const msgs of [en, es]) {
			const lines = [
				msgs.align_yaw('toward_front', false),
				msgs.align_yaw('away_from_front', true),
				msgs.align_position(3, 'toward_front'),
				msgs.align_position(3, 'away_from_front'),
				msgs.align_intro,
				msgs.align_overlay_alt('x'),
				msgs.align_d_gutter_value(1, 2, 3)
			].join(' ');
			expect(lines).not.toMatch(/\b(end|extremo) [AB]\b|marcado con/);
		}
	});

	it('gives no advice on rotation or tilt: they are details only', () => {
		const lines = alignmentAdvice(
			reading({ rotation_deg: 3, tilt_about_gutter_deg: 4, tilt_deg: 5 }),
			en
		);
		expect(lines).toEqual(alignmentAdvice(reading(), en));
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

	it("says why no reading was made, the other camera's card among the reasons", () => {
		expect(alignmentAdvice({ read: false, why: 'one_marker' }, en)).toEqual([
			en.align_not_read('one_marker')
		]);
		expect(alignmentAdvice({ read: false, why: 'wrong_card' }, en)).toEqual([
			"This is the card for the other camera. Replace it with this camera's card."
		]);
		expect(alignmentAdvice({ read: false, why: 'wrong_card' }, es)).toEqual([
			'Esta es la tarjeta de la otra cámara. Cámbiala por la tarjeta de esta cámara.'
		]);
		expect(alignmentAdvice({ read: false, why: 'inconsistent' }, es)).toEqual([
			'Captua no pudo interpretar la tarjeta en la foto. Revisa que la tarjeta esté plana y que nada tape sus cuadros, y vuelve a fotografiarla.'
		]);
		// Squares outside the picture are expected at a long focal length: no line for them.
		const lines = alignmentAdvice(
			reading({ markers_found: [0, 1, 2], markers_expected_in_view: [0, 1, 2] }),
			en
		);
		expect(lines).not.toContain(en.align_marker_unread);
	});

	it("writes the Spanish with a decimal comma and the card's words", () => {
		const g = { ...GUTTER_INSIDE, distance_mm: 4.25 };
		expect(alignmentAdvice(reading({ gutter: g }), es).at(-1)).toContain(
			'El lado del pliegue está 4,3 mm (0,17 in)'
		);
		expect(alignmentAdvice(reading(), es).slice(0, 2)).toEqual([
			'Giro sobre el tornillo: no hay que cambiar nada.',
			'Posición a lo largo del pliegue central: no hay que cambiar nada.'
		]);
		const lines = alignmentAdvice(
			reading({
				yaw_deg: 1,
				yaw_band: 'acceptable',
				position_mm: -3.25,
				position_band: 'acceptable'
			}),
			es
		);
		expect(lines.slice(0, 2)).toEqual([
			'Gira la cámara un poco sobre el tornillo para que apunte más hacia el frente.',
			'Desliza la cámara 3,3 mm (0,13 in) hacia el fondo.'
		]);
		const other = alignmentAdvice(
			reading({ yaw_deg: -2, yaw_band: 'adjust', position_mm: 12, position_band: 'adjust' }),
			es
		);
		expect(other.slice(0, 2)).toEqual([
			'Gira la cámara sobre el tornillo para que apunte más hacia el fondo.',
			'Desliza la cámara 12 mm (0,47 in) hacia el frente.'
		]);
	});
});

describe('alignmentDetails', () => {
	it('lists the numbers in the language of the catalogue', () => {
		const rows = alignmentDetails(reading({ yaw_deg: -0.456 }), es);
		expect(rows[0]).toEqual(['Giro sobre el tornillo', '-0,46°']);
		expect(rows[1]).toEqual(['Posición a lo largo del pliegue central', '1,2 mm (0,05 in)']);
		expect(rows[2]).toEqual(['Giro de la foto', '0,10°']);
		expect(rows.find(([label]) => label === es.align_d_dpi)?.[1]).toBe(
			'331 DPI a lo largo del pliegue central y 331 DPI en sentido perpendicular'
		);
		expect(rows.at(-1)).toEqual(['Cuadros leídos', '4 de 4']);
		expect(rows.find(([label]) => label === es.align_d_gutter)?.[1]).toBe(
			'4,0 mm (0,16 in); extremo delantero: 4,2 mm (0,17 in); extremo trasero: 3,8 mm (0,15 in)'
		);
		expect(
			alignmentDetails(reading(), en).find(([label]) => label === en.align_d_gutter)?.[1]
		).toBe('4.0 mm (0.16 in); front end 4.2 mm (0.17 in), back end 3.8 mm (0.15 in)');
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
		const r = reading({ markers_found: [0, 1, 2], markers_expected_in_view: [0, 1, 2, 4, 5] });
		expect(alignmentDetails(r, en)).toEqual([
			[en.align_d_yaw, en.align_d_degrees(0.2)],
			[en.align_d_position, en.align_d_position_value(1.2)],
			[en.align_d_rotation, en.align_d_degrees(0.1)],
			[en.align_d_tilt_gutter, en.align_d_degrees(0.2)],
			[
				en.align_d_gutter,
				en.align_d_gutter_value(
					r.gutter!.signed_mm,
					r.gutter!.front_end_signed_mm,
					r.gutter!.back_end_signed_mm
				)
			],
			[en.align_d_dpi, en.align_d_dpi_value(331.4, 330.6)],
			[en.align_d_fill, en.align_d_percent(38)],
			[en.align_d_markers, en.align_d_markers_value(3, 5)]
		]);
		expect(en.align_d_yaw).toBe('Turn on its screw');
		expect(en.align_d_position).toBe('Position along the gutter');
		expect(en.align_d_rotation).toBe('Rotation');
		expect(en.align_d_tilt_gutter).toBe('Tilt about the gutter side');
		expect(es.align_d_tilt_gutter).toBe('Inclinación respecto al lado del pliegue');
	});

	it('writes 0 for every number a bare reading lacks, with no gutter row', () => {
		expect(alignmentDetails({ read: true }, en)).toEqual([
			[en.align_d_yaw, en.align_d_degrees(0)],
			[en.align_d_position, en.align_d_position_value(0)],
			[en.align_d_rotation, en.align_d_degrees(0)],
			[en.align_d_tilt_gutter, en.align_d_degrees(0)],
			[en.align_d_dpi, en.align_d_dpi_value(0, 0)],
			[en.align_d_fill, en.align_d_percent(0)],
			[en.align_d_markers, en.align_d_markers_value(0, 0)]
		]);
	});
});

describe('the card files', () => {
	it('links the card of each camera on each paper', () => {
		expect(CARD_PDF).toEqual({
			left: {
				letter: '/alignment-card/captua-alignment-card-left-letter.pdf',
				a4: '/alignment-card/captua-alignment-card-left-a4.pdf'
			},
			right: {
				letter: '/alignment-card/captua-alignment-card-right-letter.pdf',
				a4: '/alignment-card/captua-alignment-card-right-a4.pdf'
			}
		});
	});
});
