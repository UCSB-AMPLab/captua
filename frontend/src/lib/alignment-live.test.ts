// The live alignment view's arithmetic (NEH-462): the limits, the meter's
// marker, the drawings' turn and shift, the correction's arrow, the cameras
// in tab order, the status line, and a preview frame that failed.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import { es } from './i18n/es';
import {
	cameraOfRole,
	DEFAULT_LIVE_LIMITS,
	isLiveFrameFailed,
	LIVE_ROLES,
	liveLimits,
	liveStatus,
	meterPosition,
	otherRole,
	slideArrow,
	slideShift,
	slideView,
	turnAngle,
	turnArrow,
	turnView
} from './alignment-live';

describe('liveLimits', () => {
	it('takes the backend limits when given', () => {
		expect(liveLimits({ yaw_deg: [1, 2], position_mm: [4, 8] })).toEqual({
			yaw_deg: [1, 2],
			position_mm: [4, 8]
		});
	});

	it('falls back to yaw 0.5/1.5 and position 3/10 when absent or malformed', () => {
		expect(DEFAULT_LIVE_LIMITS).toEqual({ yaw_deg: [0.5, 1.5], position_mm: [3, 10] });
		expect(liveLimits(undefined)).toEqual(DEFAULT_LIVE_LIMITS);
		expect(liveLimits(null)).toEqual(DEFAULT_LIVE_LIMITS);
		expect(
			liveLimits({ yaw_deg: [2, 1] as [number, number], position_mm: [5, 9] }).yaw_deg
		).toEqual([0.5, 1.5]);
		expect(liveLimits({ position_mm: [5, 9] })).toEqual({
			yaw_deg: [0.5, 1.5],
			position_mm: [5, 9]
		});
	});
});

describe('meterPosition', () => {
	const limits: [number, number] = [0.5, 1.5];

	it('puts zero at the centre', () => {
		expect(meterPosition(0, limits)).toBe(50);
	});

	it('maps 0..good to 0..8.3% from the centre', () => {
		expect(meterPosition(0.25, limits)).toBeCloseTo(54.15, 5);
		expect(meterPosition(0.5, limits)).toBeCloseTo(58.3, 5);
	});

	it('maps good..acceptable to 8.3..25% from the centre', () => {
		expect(meterPosition(1, limits)).toBeCloseTo(50 + (8.3 + 25) / 2, 5);
		expect(meterPosition(1.5, limits)).toBeCloseTo(75, 5);
	});

	it('maps acceptable..3x acceptable to 25..50% and clamps beyond', () => {
		expect(meterPosition(3, limits)).toBeCloseTo(87.5, 5);
		expect(meterPosition(4.5, limits)).toBeCloseTo(100, 5);
		expect(meterPosition(40, limits)).toBe(100);
	});

	it('puts a positive value (toward the back) right of centre and a negative one left', () => {
		expect(meterPosition(1, limits)).toBeGreaterThan(50);
		expect(meterPosition(-1, limits)).toBeLessThan(50);
		expect(meterPosition(-1, limits)).toBeCloseTo(100 - meterPosition(1, limits), 5);
		expect(meterPosition(-40, limits)).toBe(0);
	});
});

describe('the drawings', () => {
	it('turns the camera clockwise for a positive yaw, 8 degrees per degree, within 20', () => {
		expect(turnAngle(1)).toBe(8);
		expect(turnAngle(-1)).toBe(-8);
		expect(turnAngle(5)).toBe(20);
		expect(turnAngle(-5)).toBe(-20);
	});

	it('shifts the camera right for a positive position, 3 px per mm, within 40', () => {
		expect(slideShift(4)).toBe(12);
		expect(slideShift(-4)).toBe(-12);
		expect(slideShift(30)).toBe(40);
		expect(slideShift(-30)).toBe(-40);
	});

	it('draws the turn correction counter-clockwise for a positive yaw, none in band good', () => {
		expect(turnArrow(1.2, 'adjust')).toBe('counterclockwise');
		expect(turnArrow(-1.2, 'acceptable')).toBe('clockwise');
		expect(turnArrow(0.2, 'good')).toBeNull();
	});

	it('draws the slide correction to the left (the front) for a positive position, none in band good', () => {
		expect(slideArrow(6, 'acceptable')).toBe('left');
		expect(slideArrow(-6, 'adjust')).toBe('right');
		expect(slideArrow(1, 'good')).toBeNull();
	});
});

describe('turnView and slideView', () => {
	it('words a positive yaw as a turn toward the front, a little in band acceptable', () => {
		const view = turnView(
			{ read: true, yaw_deg: 1.2, yaw_band: 'acceptable' },
			DEFAULT_LIVE_LIMITS
		);
		expect(view).toMatchObject({
			read: true,
			band: 'acceptable',
			magnitude: 1.2,
			correction: 'toward_front',
			little: true,
			angle: 9.6,
			arrow: 'counterclockwise'
		});
		expect(view.marker).toBeGreaterThan(50);
	});

	it('words a negative position as a slide away from the front', () => {
		const view = slideView(
			{ read: true, position_mm: -12, position_band: 'adjust' },
			DEFAULT_LIVE_LIMITS
		);
		expect(view).toMatchObject({
			band: 'adjust',
			magnitude: 12,
			correction: 'away_from_front',
			little: false,
			shift: -36,
			arrow: 'right'
		});
		expect(view.marker).toBeLessThan(50);
	});

	it('takes the band from the limits when the reading has none', () => {
		expect(turnView({ read: true, yaw_deg: 0.3 }, DEFAULT_LIVE_LIMITS).band).toBe('good');
		expect(turnView({ read: true, yaw_deg: -1 }, DEFAULT_LIVE_LIMITS).band).toBe('acceptable');
		expect(slideView({ read: true, position_mm: 11 }, DEFAULT_LIVE_LIMITS).band).toBe('adjust');
	});

	it('has no band, marker, turn or arrow when the card was not read', () => {
		const view = turnView({ read: false, why: 'no_markers' }, DEFAULT_LIVE_LIMITS);
		expect(view).toMatchObject({ read: false, band: null, marker: null, angle: 0, arrow: null });
		const slide = slideView({ read: false }, DEFAULT_LIVE_LIMITS);
		expect(slide).toMatchObject({ read: false, band: null, marker: null, shift: 0, arrow: null });
	});
});

describe('the cameras', () => {
	it('lists the left camera first: role right is the left camera', () => {
		expect(LIVE_ROLES).toEqual(['right', 'left']);
		expect(cameraOfRole('right')).toBe('left');
		expect(cameraOfRole('left')).toBe('right');
		expect(otherRole('left')).toBe('right');
		expect(otherRole('right')).toBe('left');
	});
});

describe('liveStatus', () => {
	it('gives the reason first when the card was not read', () => {
		expect(liveStatus({ read: false, why: 'one_marker' }, false)).toEqual({
			kind: 'not_read',
			why: 'one_marker'
		});
		expect(liveStatus({ read: false }, true)).toEqual({ kind: 'not_read', why: 'no_markers' });
	});

	it('gives the card conditions of a read reading before the rest', () => {
		expect(liveStatus({ read: true, card_too_small: true, band: 'good' }, true)).toEqual({
			kind: 'too_small'
		});
		expect(
			liveStatus(
				{ read: true, markers_found: [0, 1], markers_expected_in_view: [0, 1, 2], band: 'good' },
				true
			)
		).toEqual({ kind: 'marker_unread' });
	});

	it('says the figures are approximate until the camera has photographed the card', () => {
		expect(liveStatus({ read: true, band: 'good' }, false)).toEqual({ kind: 'uncalibrated' });
	});

	it('asks to tighten the screw in band good, and says it is live otherwise', () => {
		expect(liveStatus({ read: true, band: 'good' }, true)).toEqual({ kind: 'good' });
		expect(liveStatus({ read: true, band: 'adjust' }, true)).toEqual({ kind: 'live' });
	});
});

describe('isLiveFrameFailed', () => {
	it('recognises the 503 preview_frame_failed by shape', () => {
		expect(isLiveFrameFailed({ status: 503, detail: { code: 'preview_frame_failed' } })).toBe(true);
		expect(isLiveFrameFailed({ status: 503, detail: { code: 'alignment_unavailable' } })).toBe(
			false
		);
		expect(isLiveFrameFailed({ status: 404, detail: { code: 'preview_frame_failed' } })).toBe(
			false
		);
		expect(isLiveFrameFailed(new Error('x'))).toBe(false);
		expect(isLiveFrameFailed(null)).toBe(false);
	});
});

describe('the live messages', () => {
	it('gives a slide no decimals from 10 mm and one below, in each language', () => {
		expect(en.align_live_slide(6.04, 'toward_front')).toBe('Slide it 6 mm toward the front');
		expect(en.align_live_slide(6.36, 'away_from_front')).toBe(
			'Slide it 6.4 mm away from the front'
		);
		expect(en.align_live_slide(12.4, 'toward_front')).toBe('Slide it 12 mm toward the front');
		expect(es.align_live_slide(6.36, 'toward_front')).toBe(
			'Desliza la cámara 6,4 mm hacia el frente'
		);
		expect(es.align_live_slide(12.4, 'away_from_front')).toBe(
			'Desliza la cámara 12 mm hacia el fondo'
		);
	});

	it('words the turn, a little in band acceptable', () => {
		expect(en.align_live_turn('toward_front', false)).toBe('Turn it toward the front');
		expect(en.align_live_turn('away_from_front', true)).toBe(
			'Turn it a little away from the front'
		);
		expect(es.align_live_turn('toward_front', true)).toBe('Gira la cámara un poco hacia el frente');
		expect(es.align_live_turn('away_from_front', false)).toBe('Gira la cámara hacia el fondo');
	});

	it('gives the gutter and what the scanner fixes in mm, inches and degrees', () => {
		expect(en.align_live_gutter_inside(3)).toBe(
			'3.0 mm (0.12 in) of the facing page in the picture'
		);
		expect(en.align_live_gutter_outside(3)).toBe(
			'3.0 mm (0.12 in) of this page outside the picture'
		);
		expect(es.align_live_gutter_inside(3)).toBe(
			'La foto incluye 3,0 mm (0,12 in) de la página de enfrente'
		);
		expect(es.align_live_gutter_outside(3)).toBe(
			'A la foto le faltan 3,0 mm (0,12 in) de esta página'
		);
		expect(en.align_live_fixed(2.3, 0.1)).toBe('Tilt 2.3° · rotation 0.1°');
		expect(es.align_live_fixed(2.3, 0.1)).toBe('Inclinación 2,3° · giro de la foto 0,1°');
	});

	it('names the next camera, not its role', () => {
		expect(en.align_live_next('right')).toBe('Next: the right camera');
		expect(es.align_live_next('left')).toBe('Siguiente: la cámara izquierda');
		expect(en.align_live_photo_done(true)).toBe('Photographed and recorded.');
		expect(es.align_live_photo_done(false)).toBe('Tarjeta fotografiada.');
	});
});
