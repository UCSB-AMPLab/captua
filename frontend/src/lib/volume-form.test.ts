// This suite pins the bodies the volume form sends (volumeCreateBody,
// volumeUpdateBody): what is trimmed, what is left out when blank, when the
// stem and the reference code go, and the order of the keys, which is the
// order of the JSON sent.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import {
	archivalMetadataOf,
	volumeCreateBody,
	volumeUpdateBody,
	type VolumeFormValues
} from './volume-form';

const blank: VolumeFormValues = {
	name: '',
	description: '',
	dateStart: '',
	dateEnd: '',
	creator: '',
	signatura: '',
	stem: ''
};

const full: VolumeFormValues = {
	name: '  Libro de bautizos  ',
	description: '  Primer tomo ',
	dateStart: '1750',
	dateEnd: '1760-03',
	creator: ' Parroquia ',
	signatura: ' AHT-1 ',
	stem: ' co-aht-1 '
};

describe('archivalMetadataOf', () => {
	it('trims, in the order date_start, date_end, creator, signatura', () => {
		const meta = archivalMetadataOf(full, true)!;
		expect(meta).toEqual({
			date_start: '1750',
			date_end: '1760-03',
			creator: 'Parroquia',
			signatura: 'AHT-1'
		});
		expect(Object.keys(meta)).toEqual(['date_start', 'date_end', 'creator', 'signatura']);
	});

	it('leaves out the reference code without codes, and blank fields', () => {
		expect(archivalMetadataOf({ ...full, dateEnd: '', creator: '   ' }, false)).toEqual({
			date_start: '1750'
		});
	});

	it('is undefined when nothing is given, spaces included', () => {
		expect(archivalMetadataOf({ ...blank, creator: '  ', signatura: ' ' }, true)).toBeUndefined();
		expect(archivalMetadataOf({ ...blank, signatura: 'X' }, false)).toBeUndefined();
	});
});

describe('volumeCreateBody', () => {
	it('sends every field, in order, with the stem and the kept box', () => {
		const body = volumeCreateBody(full, {
			withCodes: true,
			projectId: 3,
			createdBy: 'admin',
			keptOnUnit: true
		});
		expect(JSON.stringify(body)).toBe(
			JSON.stringify({
				name: 'Libro de bautizos',
				description: 'Primer tomo',
				project_id: 3,
				created_by: 'admin',
				archival_metadata: {
					date_start: '1750',
					date_end: '1760-03',
					creator: 'Parroquia',
					signatura: 'AHT-1'
				},
				filename_stem: 'co-aht-1',
				kept_on_unit: true
			})
		);
	});

	it('without codes, a project or the kept box: none of them, and a blank stem is sent blank', () => {
		expect(
			volumeCreateBody(
				{ ...blank, name: 'V' },
				{ withCodes: false, projectId: undefined, createdBy: undefined, keptOnUnit: false }
			)
		).toEqual({
			name: 'V',
			description: undefined,
			created_by: undefined,
			archival_metadata: undefined
		});
		expect(
			volumeCreateBody(
				{ ...blank, name: 'V' },
				{ withCodes: true, projectId: 0, createdBy: 'op', keptOnUnit: false }
			)
		).toEqual({
			name: 'V',
			description: undefined,
			project_id: 0,
			created_by: 'op',
			archival_metadata: undefined,
			filename_stem: ''
		});
	});
});

describe('volumeUpdateBody', () => {
	const codes = { withCodes: true, stemLocked: false, savedStem: 'co-old' };

	it('sends a changed stem, last', () => {
		const body = volumeUpdateBody(full, codes);
		expect(Object.keys(body)).toEqual([
			'name',
			'description',
			'archival_metadata',
			'filename_stem'
		]);
		expect(body.filename_stem).toBe('co-aht-1');
	});

	it('no stem when it is unchanged, blank, locked, or the role sets no codes', () => {
		const sent = (v: Partial<VolumeFormValues>, o: Partial<typeof codes>) =>
			'filename_stem' in volumeUpdateBody({ ...full, ...v }, { ...codes, ...o });
		expect(sent({ stem: ' co-old ' }, {})).toBe(false);
		expect(sent({ stem: '   ' }, {})).toBe(false);
		expect(sent({}, { stemLocked: true })).toBe(false);
		expect(sent({}, { withCodes: false })).toBe(false);
	});

	it('a volume that never had a stem: any non-empty one is a change', () => {
		expect(volumeUpdateBody(full, { ...codes, savedStem: null }).filename_stem).toBe('co-aht-1');
		expect(volumeUpdateBody(full, { ...codes, savedStem: undefined }).filename_stem).toBe(
			'co-aht-1'
		);
	});

	it('a blank description is left out', () => {
		expect(volumeUpdateBody({ ...blank, name: ' V ' }, codes)).toEqual({
			name: 'V',
			description: undefined,
			archival_metadata: undefined
		});
	});
});
