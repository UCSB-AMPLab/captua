// What the interface says about an alignment card reading (NEH-462): the
// numbers under "Details", the errors of a read, and the capture refusal
// while a camera needs adjusting.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import { es } from './i18n/es';
import {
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
		aim_mm: 2.5,
		aim_band: 'good',
		yaw_deg: 0.2,
		yaw_band: 'good',
		position_mm: 1.2,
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

describe('alignmentDetails', () => {
	it('lists the numbers in the language of the catalogue', () => {
		const rows = alignmentDetails(reading({ yaw_deg: -0.456 }), es);
		expect(rows[0]).toEqual([
			'Hacia dónde apunta la cámara (positivo: hacia el fondo)',
			'2,5 mm (0,10 in)'
		]);
		expect(rows[1]).toEqual(['Giro sobre el tornillo', '-0,46°']);
		expect(rows[2]).toEqual(['Posición a lo largo del pliegue central', '1,2 mm (0,05 in)']);
		expect(rows[3]).toEqual(['Giro de la foto', '0,10°']);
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
			[en.align_d_aim, en.align_d_mm(2.5)],
			[en.align_d_yaw, en.align_d_degrees(0.2)],
			[en.align_d_position, en.align_d_mm(1.2)],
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
		expect(en.align_d_aim).toBe('Where the camera points (positive: toward the back)');
		expect(en.align_d_yaw).toBe('Turn on its screw');
		expect(en.align_d_position).toBe('Position along the gutter');
		expect(en.align_d_rotation).toBe('Rotation');
		expect(en.align_d_tilt_gutter).toBe('Tilt about the gutter side');
		expect(es.align_d_tilt_gutter).toBe('Inclinación respecto al lado del pliegue');
	});

	it('writes 0 for every number a bare reading lacks, with no gutter row', () => {
		expect(alignmentDetails({ read: true }, en)).toEqual([
			[en.align_d_aim, en.align_d_mm(0)],
			[en.align_d_yaw, en.align_d_degrees(0)],
			[en.align_d_position, en.align_d_mm(0)],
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
