// NEH-346, NEH-412, NEH-513: the unit's exposure as the screens read it. GET
// /cameras/exposure says whether an administrator has chosen, what the
// cameras offer and what each open camera is on; "Needs attention" shows
// the exposure not chosen, the cameras that did not take a chosen value,
// or, once chosen, the cameras that choose their own white balance or ISO,
// and nothing on a unit whose cameras take no choice. Settings lists the
// white balance and ISO left to cameras that read them as automatic. The
// line under the preview shows only what was read from a camera. Roles are
// pages: the left page is the right camera's.
//
// Version: 0.5.2

import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import { es } from './i18n/es';
import {
	cameraName,
	automaticLeft,
	exposureAttention,
	exposureChoiceBody,
	exposureSaveFailure,
	readDeviceExposure,
	isAutomaticValue,
	readExposureReport,
	readValue,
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

	// NEH-513: at a unit on 16 December the exposure was saved with every
	// setting left to the cameras, and both cameras stayed on white balance
	// and ISO Auto.
	const unitRead = { white_balance: 'Auto', iso: 'Auto', shutter_speed: '1/125', aperture: '5.6' };
	const allLeft = () =>
		report({
			values: { white_balance: null, iso: null, shutter_speed: null, aperture: null },
			cameras: [
				camera(0, 'right', { read: unitRead, automatic: ['white_balance', 'iso'] }),
				camera(1, 'left', { read: unitRead, automatic: ['white_balance', 'iso'] })
			]
		});

	it('names the cameras that choose their own white balance or ISO once set', () => {
		const attention = exposureAttention(readExposureReport(allLeft()));
		expect(attention?.kind).toBe('automatic');
		if (attention?.kind !== 'automatic') return;
		expect(attention.cameras.map((c) => cameraName(en, c.role, c.index))).toEqual([
			'Left camera',
			'Right camera'
		]);
		expect(settingNames(en, attention.cameras[0].warned)).toBe('white balance and ISO');
	});

	it('names every open camera for a white balance or ISO the unit chose as automatic', () => {
		// The backend leaves a setting chosen as read out of `automatic`.
		const attention = exposureAttention(
			readExposureReport(
				report({
					values: {
						white_balance: 'AWB White Priority',
						iso: 'Auto',
						shutter_speed: null,
						aperture: null
					},
					cameras: [camera(0, 'right', { read: unitRead }), camera(1, 'left', { read: unitRead })]
				})
			)
		);
		expect(attention?.kind).toBe('automatic');
		if (attention?.kind !== 'automatic') return;
		expect(attention.cameras).toHaveLength(2);
		expect(attention.cameras.map((c) => c.warned)).toEqual([
			['white_balance', 'iso'],
			['white_balance', 'iso']
		]);
	});

	it('says nothing of a camera turned to automatic when the unit chose a value', () => {
		// A body turned to AWB between captures, while the unit's choice is
		// Daylight: Captua sets Daylight back before the next picture.
		const attention = exposureAttention(
			readExposureReport(
				report({
					cameras: [
						camera(0, 'right', {
							read: { ...unitRead, iso: '100' },
							automatic: ['white_balance'],
							differs: ['white_balance']
						}),
						camera(1, 'left')
					]
				})
			)
		);
		expect(attention).toBeNull();
	});

	it('puts a camera that did not take a chosen value before one on automatic', () => {
		const raw = allLeft();
		raw.cameras[1] = camera(1, 'left', { unconfirmed: ['aperture'] });
		expect(exposureAttention(readExposureReport(raw))?.kind).toBe('unconfirmed');
	});

	it('says nothing of a shutter speed or aperture on automatic', () => {
		const attention = exposureAttention(
			readExposureReport(
				report({
					cameras: [
						camera(0, 'right', { automatic: ['shutter_speed', 'aperture'] }),
						camera(1, 'left')
					]
				})
			)
		);
		expect(attention).toBeNull();
	});

	it('keeps the not-set notice when nothing was chosen, whatever the cameras read', () => {
		expect(exposureAttention(readExposureReport(allLeft()))).not.toEqual({ kind: 'not_set' });
		const raw = { ...allLeft(), state: 'not_set', values: null };
		expect(exposureAttention(readExposureReport(raw))).toEqual({ kind: 'not_set' });
	});

	it('shows nothing once set and taken, and nothing for cameras that take no choice', () => {
		expect(exposureAttention(readExposureReport(report()))).toBeNull();
		expect(
			exposureAttention(readExposureReport(report({ state: 'unsupported', settable: [] })))
		).toBeNull();
		expect(exposureAttention(null)).toBeNull();
	});
});

describe('settings left to the cameras (NEH-513)', () => {
	it('reads a value as automatic as the backend does', () => {
		expect(isAutomaticValue('iso', 'Auto')).toBe(true);
		expect(isAutomaticValue('iso', ' AUTO ')).toBe(true);
		expect(isAutomaticValue('aperture', 'implicit auto')).toBe(true);
		expect(isAutomaticValue('white_balance', 'AWB White Priority')).toBe(true);
		expect(isAutomaticValue('white_balance', 'awb')).toBe(true);
		expect(isAutomaticValue('iso', 'AWB')).toBe(false);
		expect(isAutomaticValue('white_balance', 'Daylight')).toBe(false);
		expect(isAutomaticValue('iso', 'autofocus')).toBe(false);
		expect(isAutomaticValue('iso', '')).toBe(false);
		expect(isAutomaticValue('iso', null)).toBe(false);
	});

	it('lists a white balance or ISO chosen as automatic, whatever the cameras read', () => {
		const r = readExposureReport(report({ cameras: [camera(0, 'right')] }));
		const chosen = {
			white_balance: 'AWB White Priority',
			iso: 'Auto',
			shutter_speed: 'auto',
			aperture: ''
		};
		expect(automaticLeft(r, chosen)).toEqual(['white_balance', 'iso']);
		expect(automaticLeft(r, { ...chosen, white_balance: 'Daylight', iso: '100' })).toEqual([]);
	});

	const left = { white_balance: '', iso: '', shutter_speed: '', aperture: '' };
	const parsed = (cameras: object[]) => readExposureReport(report({ cameras }));

	it('lists white balance and ISO left to cameras that read them as automatic', () => {
		const r = parsed([
			camera(0, 'right', { automatic: ['white_balance', 'iso', 'shutter_speed'] })
		]);
		expect(automaticLeft(r, left)).toEqual(['white_balance', 'iso']);
	});

	it('leaves out a setting with a chosen value, and one no camera reads as automatic', () => {
		const r = parsed([
			camera(0, 'right', { automatic: ['white_balance'] }),
			camera(1, 'left', { automatic: ['iso'] })
		]);
		expect(automaticLeft(r, { ...left, iso: '100' })).toEqual(['white_balance']);
		expect(automaticLeft(parsed([camera(0, 'right')]), left)).toEqual([]);
	});

	it('keeps a setting left to cameras that read it as automatic after the unit chose it so', () => {
		// The unit saved Auto and the camera reads Auto back, so `automatic`
		// leaves ISO out; clearing the choice still leaves it automatic.
		const r = parsed([
			camera(0, 'right', {
				read: { white_balance: 'Daylight', iso: 'Auto', shutter_speed: '1/125', aperture: '8' }
			})
		]);
		expect(automaticLeft(r, left)).toEqual(['iso']);
	});

	it('lists nothing for a unit whose cameras take no choice, or without a report', () => {
		const r = readExposureReport(
			report({
				state: 'unsupported',
				settable: [],
				cameras: [camera(0, 'right', { automatic: ['white_balance', 'iso'] })]
			})
		);
		expect(automaticLeft(r, left)).toEqual([]);
		expect(automaticLeft(null, left)).toEqual([]);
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
		expect(settingNames(es, ['white_balance', 'iso'])).toBe('balance de blancos e ISO');
	});
});

describe('the line under the preview', () => {
	it('shows what was read from the camera and leaves out what was not', () => {
		expect(readValues(en, readDeviceExposure(camera(0, null)))).toEqual([
			'Daylight',
			'ISO 100',
			'1/125',
			'f/8'
		]);
		expect(
			readValues(en, readDeviceExposure({ read: { iso: 'Auto', aperture: 'implicit auto' } }))
		).toEqual(['Auto ISO', 'Auto aperture']);
		expect(readValues(en, readDeviceExposure({ read: {} }))).toEqual([]);
		expect(readValues(en, readDeviceExposure(undefined))).toEqual([]);
	});

	it("names a setting the camera chooses itself, in the interface's language (NEH-519)", () => {
		const both = readDeviceExposure({
			read: { white_balance: 'Auto', iso: '400', shutter_speed: 'auto', aperture: 'implicit auto' }
		});
		expect(readValues(en, both)).toEqual([
			'Auto white balance',
			'ISO 400',
			'Auto shutter and aperture'
		]);
		expect(readValues(es, both)).toEqual([
			'Balance de blancos en automático',
			'ISO 400',
			'Obturación y apertura en automático'
		]);
		const one = (read: object) => readValues(en, readDeviceExposure({ read }));
		expect(one({ shutter_speed: 'auto', aperture: '8' })).toEqual(['Auto shutter speed', 'f/8']);
		expect(one({ shutter_speed: '1/60', aperture: 'implicit auto' })).toEqual([
			'1/60',
			'Auto aperture'
		]);
	});

	it('shortens the names for the Compact rail', () => {
		const all = readDeviceExposure({
			read: { white_balance: 'Auto', iso: 'Auto', shutter_speed: 'auto', aperture: 'implicit auto' }
		});
		expect(readValues(en, all, true)).toEqual(['Auto WB', 'Auto ISO', 'Auto exp.']);
		expect(readValues(es, all, true)).toEqual(['Balance auto', 'ISO auto', 'Exp. auto']);
		const one = readDeviceExposure({ read: { shutter_speed: 'auto', aperture: '8' } });
		expect(readValues(es, one, true)).toEqual(['Obtur. auto', 'f/8']);
	});

	it('keeps a white balance variant as the camera names it', () => {
		const awb = readDeviceExposure({ read: { white_balance: 'AWB White Priority' } });
		expect(readValues(en, awb)).toEqual(['AWB White Priority']);
		expect(readValue(es, 'white_balance', 'AWB White Priority')).toBe('AWB White Priority');
	});

	it('says only that it is automatic in a row that names the setting', () => {
		expect(readValue(es, 'aperture', 'implicit auto')).toBe('En automático');
		expect(readValue(en, 'white_balance', 'Auto')).toBe('Automatic');
		expect(readValue(en, 'shutter_speed', '1/125')).toBe('1/125');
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

describe('naming the settings in a sentence', () => {
	it('joins the last name with "e" before an /i/ sound in Spanish, "y" otherwise', () => {
		expect(es.exposure_names(['white_balance', 'iso'])).toBe('balance de blancos e ISO');
		expect(es.exposure_names(['iso', 'aperture'])).toBe('ISO y apertura');
		expect(es.exposure_names(['white_balance', 'shutter_speed', 'iso'])).toBe(
			'balance de blancos, velocidad de obturación e ISO'
		);
		expect(en.exposure_names(['white_balance', 'iso'])).toBe('white balance and ISO');
	});
});
