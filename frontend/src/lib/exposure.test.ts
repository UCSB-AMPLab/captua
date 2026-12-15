// NEH-346, NEH-412: the unit's exposure as the screens read it. GET
// /cameras/exposure says whether an administrator has chosen, what the
// cameras offer and what each open camera is on; "Needs attention" shows
// the exposure not chosen, or the cameras that did not take a chosen value,
// and nothing on a unit whose cameras take no choice. The line under the
// preview shows only what was read from a camera. Roles are pages: the
// left page is the right camera's.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import { es } from './i18n/es';
import {
	cameraName,
	exposureAttention,
	exposureChoiceBody,
	exposureSaveFailure,
	readDeviceExposure,
	readExposureReport,
	readValues,
	settingNames
} from './exposure';
import { readColourCardSet } from './colour-card';

const camera = (index: number, role: string | null, extra: object = {}) => ({
	index,
	role,
	settable: ['white_balance', 'iso', 'shutter_speed', 'aperture'],
	read: { white_balance: 'Daylight', iso: '100', shutter_speed: '1/125', aperture: '8' },
	choices: { iso: ['Auto', '100', '200'] },
	unconfirmed: [],
	differs: [],
	automatic: [],
	...extra
});

const report = (extra: object = {}) => ({
	state: 'set',
	settable: ['white_balance', 'iso', 'shutter_speed', 'aperture'],
	values: { white_balance: 'Daylight', iso: '100', shutter_speed: '1/125', aperture: null },
	set_at: '2026-12-04T10:00:00+00:00',
	set_by: 'admin',
	choices: { iso: ['Auto', '100', '200'], bogus: ['x'] },
	cameras: [camera(0, 'right'), camera(1, 'left')],
	...extra
});

describe('reading GET /cameras/exposure', () => {
	it('keeps the four settings and drops anything else', () => {
		const read = readExposureReport(report())!;
		expect(read.state).toBe('set');
		expect(read.values).toEqual({
			white_balance: 'Daylight',
			iso: '100',
			shutter_speed: '1/125',
			aperture: null
		});
		expect(read.choices).toEqual({ iso: ['Auto', '100', '200'] });
		expect(read.cameras.map((c) => [c.index, c.role])).toEqual([
			[0, 'right'],
			[1, 'left']
		]);
	});

	it('reads another shape as nothing', () => {
		expect(readExposureReport(null)).toBeNull();
		expect(readExposureReport({ state: 'maybe' })).toBeNull();
	});
});

describe('"Needs attention"', () => {
	it('says the exposure is not set until an administrator chooses', () => {
		expect(
			exposureAttention(readExposureReport(report({ state: 'not_set', values: null })))
		).toEqual({ kind: 'not_set' });
	});

	it('names the cameras that did not take a chosen value', () => {
		const attention = exposureAttention(
			readExposureReport(
				report({ cameras: [camera(0, 'right', { unconfirmed: ['iso'] }), camera(1, 'left')] })
			)
		);
		expect(attention?.kind).toBe('unconfirmed');
		if (attention?.kind !== 'unconfirmed') return;
		expect(attention.cameras.map((c) => cameraName(en, c.role, c.index))).toEqual(['Left camera']);
		expect(settingNames(en, attention.cameras[0].unconfirmed)).toBe('ISO');
	});

	it('shows nothing once set and taken, and nothing for cameras that take no choice', () => {
		expect(exposureAttention(readExposureReport(report()))).toBeNull();
		expect(
			exposureAttention(readExposureReport(report({ state: 'unsupported', settable: [] })))
		).toBeNull();
		expect(exposureAttention(null)).toBeNull();
	});
});

describe('names', () => {
	it('names a camera by the page it takes: the left page is the right camera', () => {
		expect(cameraName(en, 'left', 0)).toBe('Right camera');
		expect(cameraName(es, 'right', 1)).toBe('Cámara izquierda');
		expect(cameraName(en, null, 1)).toBe('Camera 2');
	});

	it('writes a list of settings in each language', () => {
		expect(settingNames(en, ['iso', 'shutter_speed', 'aperture'])).toBe(
			'ISO, shutter speed and aperture'
		);
		expect(settingNames(es, ['white_balance', 'iso'])).toBe('balance de blancos y ISO');
	});
});

describe('the line under the preview', () => {
	it('shows what was read from the camera and leaves out what was not', () => {
		expect(readValues(readDeviceExposure(camera(0, null)))).toEqual([
			'Daylight',
			'ISO 100',
			'1/125',
			'f/8'
		]);
		expect(
			readValues(readDeviceExposure({ read: { iso: 'Auto', aperture: 'implicit auto' } }))
		).toEqual(['ISO Auto', 'implicit auto']);
		expect(readValues(readDeviceExposure({ read: {} }))).toEqual([]);
		expect(readValues(readDeviceExposure(undefined))).toEqual([]);
	});
});

describe('a colour card set (NEH-412)', () => {
	it('keeps, per camera, the settings it read as automatic', () => {
		const set = readColourCardSet({
			id: 1,
			cameras: [
				{ camera_index: 0, automatic: ['iso', 'shutter_speed'] },
				{ camera_index: 1, automatic: [] }
			],
			shots: []
		})!;
		expect(set.automatic).toEqual({ 0: ['iso', 'shutter_speed'] });
		expect(readColourCardSet({ id: 1, cameras: [{ camera_index: 0 }], shots: [] })!.automatic).toBe(
			undefined
		);
	});
});

describe('a choice of exposure saved in Settings', () => {
	it('sends every setting, in order, with a blank one left to the camera', () => {
		const body = exposureChoiceBody({
			white_balance: 'Daylight',
			iso: '',
			shutter_speed: '1/125',
			aperture: ''
		});
		expect(JSON.stringify(body)).toBe(
			JSON.stringify({
				white_balance: 'Daylight',
				iso: null,
				shutter_speed: '1/125',
				aperture: null
			})
		);
	});

	it('a refused value, cameras with no choices, and anything else', () => {
		const refused = (code: unknown) => ({ status: 409, detail: { code } });
		expect(exposureSaveFailure(refused('exposure_choice_refused'))).toBe('refused');
		expect(exposureSaveFailure(refused('exposure_choices_unknown'))).toBe('no_choices');
		expect(exposureSaveFailure(refused('other'))).toBe('failed');
		expect(exposureSaveFailure({ detail: 'exposure_choice_refused' })).toBe('failed');
		expect(exposureSaveFailure(new TypeError('Failed to fetch'))).toBe('failed');
		expect(exposureSaveFailure(null)).toBe('failed');
		expect(exposureSaveFailure(undefined)).toBe('failed');
	});
});

describe('readExposureReport, field by field', () => {
	it('reads each state it knows', () => {
		for (const state of ['not_set', 'set', 'unsupported'])
			expect(readExposureReport(report({ state }))?.state).toBe(state);
		expect(readExposureReport([])).toBeNull();
	});

	it('reads no values when they are not an object, and null for each one that is not a string', () => {
		expect(readExposureReport(report({ values: 'x' }))!.values).toBeNull();
		expect(readExposureReport(report({ values: {} }))!.values).toEqual({
			white_balance: null,
			iso: null,
			shutter_speed: null,
			aperture: null
		});
		expect(
			readExposureReport(report({ values: { white_balance: 1, iso: '200', aperture: '8' } }))!
				.values
		).toEqual({ white_balance: null, iso: '200', shutter_speed: null, aperture: '8' });
	});

	it('reads when and by whom only as strings', () => {
		const read = readExposureReport(report())!;
		expect(read.setAt).toBe('2026-12-04T10:00:00+00:00');
		expect(read.setBy).toBe('admin');
		const none = readExposureReport(report({ set_at: 3, set_by: null }))!;
		expect(none.setAt).toBeNull();
		expect(none.setBy).toBeNull();
	});

	it('drops a camera row without a numeric index, and reads a role other than left or right as null', () => {
		const read = readExposureReport(
			report({ cameras: [null, { role: 'left' }, camera(2, 'single'), camera(3, 'left')] })
		)!;
		expect(read.cameras.map((c) => [c.index, c.role])).toEqual([
			[2, null],
			[3, 'left']
		]);
		expect(read.cameras[1]).toEqual({
			settable: ['white_balance', 'iso', 'shutter_speed', 'aperture'],
			read: { white_balance: 'Daylight', iso: '100', shutter_speed: '1/125', aperture: '8' },
			choices: { iso: ['Auto', '100', '200'] },
			unconfirmed: [],
			differs: [],
			automatic: [],
			index: 3,
			role: 'left'
		});
		expect(readExposureReport(report({ cameras: 'x' }))!.cameras).toEqual([]);
	});
});
