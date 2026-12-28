// NEH-302: the focal length warnings the backend draws from each capture's
// EXIF, as the capture screen and the volume's views read them. Roles are
// pages: the left page is the right camera's. A 409
// focal_length_notice_open is recognised by its code, read again by the
// capture screen, and shown with the catalogue's message. The sharpness
// warning, a picture less sharp than its camera's earlier ones, shares the
// list and the notice.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import { es } from './i18n/es';
import {
	cameraOfRole,
	camerasToCheck,
	focalLengthWarnings,
	hasFocalLengthWarning,
	isFocalLengthNoticeOpen
} from './focal-length';
import { captureErrorText, refusalReread } from './capture-errors';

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

const open = () =>
	new ApiError('English', { code: 'focal_length_notice_open', message: 'English' }, 409);

describe('focalLengthWarnings', () => {
	it('keeps the well-formed warnings and drops the rest', () => {
		expect(
			focalLengthWarnings([
				{ kind: 'pair', left: 21, right: 18 },
				{ kind: 'volume', role: 'right', start: 21, now: 23 },
				{ kind: 'volume', role: 'up', start: 21, now: 23 },
				{ kind: 'pair', left: '21', right: 18 },
				null,
				'x'
			])
		).toEqual([
			{ kind: 'pair', left: 21, right: 18 },
			{ kind: 'volume', role: 'right', start: 21, now: 23 }
		]);
		expect(focalLengthWarnings(null)).toEqual([]);
		expect(focalLengthWarnings(undefined)).toEqual([]);
	});
});

describe('cameras', () => {
	it('names the camera that takes each page', () => {
		expect(cameraOfRole('left')).toBe('right');
		expect(cameraOfRole('right')).toBe('left');
		expect(cameraOfRole('single')).toBe('single');
	});

	it('asks to check the camera that moved, or both when only the pair differs', () => {
		expect(camerasToCheck([{ kind: 'pair', left: 21, right: 18 }])).toBe('both');
		expect(
			camerasToCheck([
				{ kind: 'pair', left: 21, right: 23 },
				{ kind: 'volume', role: 'right', start: 21, now: 23 }
			])
		).toEqual(['left']);
		expect(
			camerasToCheck([
				{ kind: 'volume', role: 'left', start: 21, now: 23 },
				{ kind: 'volume', role: 'right', start: 21, now: 25 }
			])
		).toBe('both');
	});
});

describe('the 409 focal_length_notice_open', () => {
	it('is recognised by its code', () => {
		expect(isFocalLengthNoticeOpen(open())).toBe(true);
		expect(isFocalLengthNoticeOpen(new ApiError('x', { code: 'lens_on_af' }, 409))).toBe(false);
		expect(
			isFocalLengthNoticeOpen(new ApiError('x', { code: 'focal_length_notice_open' }, 500))
		).toBe(false);
	});

	it('makes the capture screen read the notice again', () => {
		expect(refusalReread(open())).toBe('focal_length');
	});

	it('is shown with the catalogue message, never the backend text', () => {
		expect(captureErrorText(open(), en)).toBe(en.fl_needed);
		expect(captureErrorText(open(), es)).toBe(es.fl_needed);
	});
});

describe('the messages', () => {
	it('say millimetres with the unit and name cameras, not pages', () => {
		expect(en.fl_pair(21, 18)).toContain('the left camera at 21 mm, the right camera at 18 mm');
		expect(en.fl_volume('right', 21, 23)).toBe(
			'The right camera is at 23 mm. At the start of the volume it was at 21 mm.'
		);
		expect(en.fl_fix('left')).toContain('the zoom ring on the lens of the left camera');
		expect(es.fl_volume('left', 21, 23.5)).toBe(
			'La cámara izquierda tiene una distancia focal de 23,5 mm. Al comienzo del volumen tenía 21 mm.'
		);
		expect(es.fl_fix('both')).toContain('anillo de zoom en el lente de cada cámara');
	});
});

describe('focalLengthWarnings, field by field', () => {
	it('keeps a volume warning for each role, with only its own fields', () => {
		expect(
			focalLengthWarnings([
				{ kind: 'volume', role: 'left', start: 1, now: 2, extra: true },
				{ kind: 'volume', role: 'single', start: 3, now: 4 },
				{ kind: 'pair', left: 5, right: 6, role: 'left' }
			])
		).toEqual([
			{ kind: 'volume', role: 'left', start: 1, now: 2 },
			{ kind: 'volume', role: 'single', start: 3, now: 4 },
			{ kind: 'pair', left: 5, right: 6 }
		]);
	});

	it('drops a warning with a number that is not finite, or missing, or of no known kind', () => {
		expect(
			focalLengthWarnings([
				{ kind: 'pair', left: Infinity, right: 6 },
				{ kind: 'pair', left: 5 },
				{ kind: 'volume', role: 'left', start: NaN, now: 2 },
				{ kind: 'volume', role: 'left', start: 1 },
				{ kind: 'other', left: 5, right: 6 },
				{ left: 5, right: 6 }
			])
		).toEqual([]);
		expect(focalLengthWarnings({ kind: 'pair', left: 5, right: 6 })).toEqual([]);
	});
});

describe('the sharpness warning (NEH-302)', () => {
	it('is kept with its role, score and baseline, without the fields of the other kinds', () => {
		expect(
			focalLengthWarnings([
				{
					kind: 'sharpness',
					role: 'right',
					score: 0.05,
					baseline: 0.6,
					left: null,
					right: null,
					start: null,
					now: null
				},
				{ kind: 'sharpness', role: 'up', score: 0.05, baseline: 0.6 },
				{ kind: 'sharpness', role: 'left', score: 0.05 }
			])
		).toEqual([{ kind: 'sharpness', role: 'right', score: 0.05, baseline: 0.6 }]);
	});

	it('names no zoom ring to check', () => {
		const sharp = { kind: 'sharpness', role: 'right', score: 0.1, baseline: 0.6 } as const;
		expect(hasFocalLengthWarning([sharp])).toBe(false);
		expect(hasFocalLengthWarning([sharp, { kind: 'pair', left: 30, right: 18 }])).toBe(true);
		expect(camerasToCheck([sharp, { kind: 'volume', role: 'left', start: 21, now: 23 }])).toEqual([
			'right'
		]);
	});

	it('names the camera, not the page, in both languages', () => {
		expect(en.fl_sharp('left')).toBe(
			'The last picture from the left camera is less sharp than its earlier pictures in this volume. Check the focus ring on its lens and that nothing has been moved. Then capture again.'
		);
		expect(en.fl_sharp('single')).toContain('from the camera is less sharp');
		expect(es.fl_sharp('right')).toContain('la cámara derecha');
		expect(es.fl_sharp('right')).toContain('nítida');
		expect(es.fl_sharp_title).toBe('Revisa el enfoque');
		expect(en.fl_sharp_title).toBe('Check the focus');
	});

	it('is named by the refusal of the next capture', () => {
		expect(captureErrorText(open(), en)).toBe(
			'Before capturing, read the notice about the cameras and close it.'
		);
		expect(captureErrorText(open(), es)).toBe(
			'Antes de capturar, lee el aviso sobre las cámaras y ciérralo.'
		);
	});
});

describe('the page edge warning (NEH-520)', () => {
	it('is kept with its role and the edges that are known, in the order the text names them', () => {
		expect(
			focalLengthWarnings([
				{ kind: 'page_edge', role: 'left', edges: ['outer', 'top', 'inner'], score: null },
				{ kind: 'page_edge', role: 'left', edges: [] },
				{ kind: 'page_edge', role: 'left' },
				{ kind: 'page_edge', role: 'up', edges: ['top'] }
			])
		).toEqual([{ kind: 'page_edge', role: 'left', edges: ['top', 'outer'] }]);
	});

	it('is not about a focal length', () => {
		expect(hasFocalLengthWarning([{ kind: 'page_edge', role: 'left', edges: ['top'] }])).toBe(
			false
		);
	});

	it('names the camera and the edges in both languages', () => {
		expect(en.fl_edge('left', ['outer'])).toContain(
			'In the last picture from the left camera, the page reaches the outer edge of the photo'
		);
		expect(en.pill_edge_tip('single', ['top', 'bottom', 'sides'])).toContain(
			'the top edge, the bottom edge and both side edges'
		);
		expect(es.fl_edge('right', ['top', 'outer'])).toContain('la cámara derecha');
		expect(es.fl_edge('right', ['top', 'outer'])).toContain(
			'el borde superior y el borde exterior'
		);
		expect(es.pill_edge_tip('single', ['sides'])).toContain('los dos bordes laterales');
	});
});
