// The live alignment view's arithmetic (NEH-462): the limits, the aim
// meter's zones and marker, the aim and turn advice, the aim card's arrows
// (NEH-512), the cameras in tab order, the status line, and a preview frame
// that failed.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import { es } from './i18n/es';
import {
	aimMarker,
	alignmentArrows,
	aimView,
	aimZones,
	cameraOfRole,
	DEFAULT_LIVE_LIMITS,
	isLiveFrameFailed,
	LIVE_ROLES,
	liveLimits,
	liveStatus,
	otherRole,
	turnAdvice
} from './alignment-live';

describe('liveLimits', () => {
	it('takes the backend limits when given', () => {
		expect(liveLimits({ aim_mm: [4, 12], yaw_deg: [2] })).toEqual({
			aim_mm: [4, 12],
			yaw_deg: [2]
		});
	});

	it('falls back to aim 5/15 mm and yaw 3 degrees when absent or malformed', () => {
		expect(DEFAULT_LIVE_LIMITS).toEqual({ aim_mm: [5, 15], yaw_deg: [3] });
		expect(liveLimits(undefined)).toEqual(DEFAULT_LIVE_LIMITS);
		expect(liveLimits(null)).toEqual(DEFAULT_LIVE_LIMITS);
		expect(liveLimits({ aim_mm: [15, 5] as [number, number], yaw_deg: [3] }).aim_mm).toEqual([
			5, 15
		]);
		expect(liveLimits({ aim_mm: [4, 12] })).toEqual({ aim_mm: [4, 12], yaw_deg: [3] });
		expect(liveLimits({ aim_mm: [5, 15], yaw_deg: [-1] as [number] }).yaw_deg).toEqual([3]);
	});
});

describe('the aim meter', () => {
	const limits = DEFAULT_LIVE_LIMITS;

	it('runs from 20 mm toward the front at the left end to 20 mm toward the back at the right end', () => {
		expect(aimMarker(0, limits)).toBe(50);
		expect(aimMarker(5, limits)).toBeCloseTo(62.5, 5);
		expect(aimMarker(-5, limits)).toBeCloseTo(37.5, 5);
		expect(aimMarker(20, limits)).toBe(100);
		expect(aimMarker(-20, limits)).toBe(0);
	});

	it('stops the marker at the ends', () => {
		expect(aimMarker(45, limits)).toBe(100);
		expect(aimMarker(-45, limits)).toBe(0);
	});

	it('draws the good zone across ±5 mm and the acceptable zones out to ±15 mm', () => {
		expect(aimZones(limits)).toEqual([
			{ band: 'adjust', width: 12.5 },
			{ band: 'acceptable', width: 25 },
			{ band: 'good', width: 25 },
			{ band: 'acceptable', width: 25 },
			{ band: 'adjust', width: 12.5 }
		]);
		const zones = aimZones({ aim_mm: [4, 12], yaw_deg: [3] });
		expect(zones.reduce((sum, z) => sum + z.width, 0)).toBeCloseTo(100, 5);
		expect(zones[2].width).toBeCloseTo(50 * (8 / 16), 5);
	});
});

describe('aimView', () => {
	it('asks for the camera to point toward the front when it points toward the back', () => {
		const view = aimView({ read: true, aim_mm: 8.4, aim_band: 'acceptable' }, DEFAULT_LIVE_LIMITS);
		expect(view).toMatchObject({
			read: true,
			band: 'acceptable',
			magnitude: 8.4,
			direction: 'toward_front'
		});
		expect(view.marker).toBeGreaterThan(50);
	});

	it('asks for the camera to point toward the back when it points toward the front', () => {
		const view = aimView({ read: true, aim_mm: -18, aim_band: 'adjust' }, DEFAULT_LIVE_LIMITS);
		expect(view).toMatchObject({ band: 'adjust', magnitude: 18, direction: 'toward_back' });
		expect(view.marker).toBeLessThan(50);
	});

	it('takes the band from the limits when the reading has none', () => {
		expect(aimView({ read: true, aim_mm: 4 }, DEFAULT_LIVE_LIMITS).band).toBe('good');
		expect(aimView({ read: true, aim_mm: -10 }, DEFAULT_LIVE_LIMITS).band).toBe('acceptable');
		expect(aimView({ read: true, aim_mm: 16 }, DEFAULT_LIVE_LIMITS).band).toBe('adjust');
	});

	it('has no band or marker when the card was not read', () => {
		expect(aimView({ read: false, why: 'no_markers' }, DEFAULT_LIVE_LIMITS)).toMatchObject({
			read: false,
			band: null,
			marker: null
		});
	});
});

describe('turnAdvice', () => {
	it('asks for a turn only when the photograph puts the turn in the band adjust', () => {
		expect(turnAdvice({ read: true, yaw_deg: 4, yaw_band: 'adjust' })).toBe('toward_front');
		expect(turnAdvice({ read: true, yaw_deg: -4, yaw_band: 'adjust' })).toBe('toward_back');
		expect(turnAdvice({ read: true, yaw_deg: 1, yaw_band: 'good' })).toBeNull();
	});

	it('asks for no turn on a live frame, however large the turn', () => {
		expect(turnAdvice({ read: true, yaw_deg: 12, yaw_band: null })).toBeNull();
		expect(turnAdvice({ read: true, yaw_deg: 12 })).toBeNull();
		expect(turnAdvice({ read: false, yaw_band: 'adjust' })).toBeNull();
	});
});

describe('alignmentArrows', () => {
	const limits = DEFAULT_LIVE_LIMITS;
	const view = (aim_mm: number, aim_band?: 'good' | 'acceptable' | 'adjust') =>
		aimView({ read: true, aim_mm, aim_band }, limits);

	it('draws the turn on the drawing when a photograph asks for one, and the aim on the meter', () => {
		expect(alignmentArrows(view(-9, 'acceptable'), 'toward_front')).toEqual({
			drawing: 'toward_front',
			meter: 'toward_back'
		});
		expect(alignmentArrows(view(1, 'good'), 'toward_back')).toEqual({
			drawing: 'toward_back',
			meter: null
		});
	});

	it('draws the aim on the drawing and the meter when there is no turn and the aim is not good', () => {
		expect(alignmentArrows(view(8.4, 'acceptable'), null)).toEqual({
			drawing: 'toward_front',
			meter: 'toward_front'
		});
		expect(alignmentArrows(view(-18, 'adjust'), null)).toEqual({
			drawing: 'toward_back',
			meter: 'toward_back'
		});
	});

	it('draws no arrow when the aim is good and there is no turn, or the card was not read', () => {
		expect(alignmentArrows(view(2, 'good'), null)).toEqual({ drawing: null, meter: null });
		expect(alignmentArrows(view(-4), null)).toEqual({ drawing: null, meter: null });
		expect(alignmentArrows(aimView({ read: false, why: 'no_markers' }, limits), null)).toEqual({
			drawing: null,
			meter: null
		});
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
	it('gives the aim in mm and inches, toward you or away from you, in each language', () => {
		expect(en.align_aim(8.36, 'toward_front')).toBe(
			'Point the camera 8.4 mm (0.33 in) toward you: slide it, or turn it on its screw.'
		);
		expect(en.align_aim(25.4, 'toward_back')).toBe(
			'Point the camera 25.4 mm (1 in) away from you: slide it, or turn it on its screw.'
		);
		expect(es.align_aim(8.36, 'toward_front')).toBe(
			'Apunta la cámara 8,4 mm (0,33 in) más hacia ti: deslízala o gírala sobre el tornillo.'
		);
		expect(es.align_aim(12, 'toward_back')).toBe(
			'Apunta la cámara 12 mm (0,47 in) más lejos de ti: deslízala o gírala sobre el tornillo.'
		);
		expect(en.align_aim_ok).toBe('The camera points at the middle of the page');
	});

	it('gives the figure from where the operator stands: positive away from you, negative toward you', () => {
		expect(en.align_aim_figure(18)).toBe('18 mm farther away from you');
		expect(en.align_aim_figure(-8.36)).toBe('8.4 mm toward you');
		expect(en.align_aim_figure(0.01)).toBe('0 mm');
		expect(es.align_aim_figure(18)).toBe('18 mm más lejos de ti');
		expect(es.align_aim_figure(-8.36)).toBe('8,4 mm hacia ti');
		expect(es.align_aim_figure(-0.01)).toBe('0 mm');
	});

	it('words the turn toward you or away from you', () => {
		expect(en.align_live_turn('toward_front')).toBe(
			'Turn the camera on its screw so that it points more toward you.'
		);
		expect(en.align_live_turn('toward_back')).toBe(
			'Turn the camera on its screw so that it points farther away from you.'
		);
		expect(es.align_live_turn('toward_front')).toBe(
			'Gira la cámara sobre el tornillo para que apunte más hacia ti.'
		);
		expect(es.align_live_turn('toward_back')).toBe(
			'Gira la cámara sobre el tornillo para que apunte más lejos de ti.'
		);
	});

	it('words the advice from where the operator stands, never by the clock', () => {
		for (const msgs of [en, es]) {
			const lines = [
				msgs.align_aim(3, 'toward_front'),
				msgs.align_aim(3, 'toward_back'),
				msgs.align_live_turn('toward_front'),
				msgs.align_live_turn('toward_back'),
				msgs.align_aim_figure(9),
				msgs.align_aim_figure(-9)
			].join(' ');
			expect(lines).not.toMatch(/front|back|frente|fondo|clockwise|reloj/i);
		}
	});

	it('never names an end by a letter, nor says ahead or behind', () => {
		for (const msgs of [en, es]) {
			const lines = [
				msgs.align_aim(3, 'toward_front'),
				msgs.align_aim(3, 'toward_back'),
				msgs.align_live_turn('toward_front'),
				msgs.align_live_turn('toward_back'),
				msgs.align_intro,
				msgs.align_overlay_alt('x'),
				msgs.align_d_gutter_value(1, 2, 3)
			].join(' ');
			expect(lines).not.toMatch(/\b(end|extremo) [AB]\b|marcado con|adelante|atrás|sin giro/);
		}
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
