// The projects page's form: the bodies it sends (trimmed, blanks left out,
// keys in order) and what it says of a refused save, for the testing account
// and for every other role.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import {
	nameOnlyCreateBody,
	projectCreateBody,
	projectFields,
	projectSaveErrorText
} from './project-form';

const typed = {
	name: '  Rionegro ',
	description: ' Notaría ',
	fondo: ' AHR ',
	serie: '  ',
	signatura: 'CO.AHR '
};

function refusedWith(status: number, message: string, detail?: unknown) {
	return Object.assign(new Error(message), { status, detail });
}

describe('the bodies', () => {
	it('the full form: trimmed, blanks left out, in order', () => {
		const body = projectFields(typed);
		expect(JSON.stringify(body)).toBe(
			JSON.stringify({
				name: 'Rionegro',
				description: 'Notaría',
				fondo: 'AHR',
				signatura: 'CO.AHR'
			})
		);
		expect(Object.keys(body)).toEqual(['name', 'description', 'fondo', 'serie', 'signatura']);
	});

	it('a new project also says who created it, last', () => {
		const body = projectCreateBody(typed, 'admin1');
		expect(Object.keys(body)).toEqual([
			'name',
			'description',
			'fondo',
			'serie',
			'signatura',
			'created_by'
		]);
		expect(body.created_by).toBe('admin1');
		expect(JSON.stringify(projectCreateBody({ ...typed, description: '' }, undefined))).toBe(
			JSON.stringify({ name: 'Rionegro', fondo: 'AHR', signatura: 'CO.AHR' })
		);
	});

	it("the testing account's: the name, and the format only when there is a choice", () => {
		expect(nameOnlyCreateBody(' P2 ', null)).toEqual({ name: 'P2' });
		expect(nameOnlyCreateBody('P2', 'RAW+JPEG')).toEqual({
			name: 'P2',
			capture_format: 'RAW+JPEG'
		});
	});
});

describe('projectSaveErrorText', () => {
	const hold = refusedWith(
		409,
		'An export of a collection in this project is running. Wait for it to finish, then try again.'
	);

	it('files being read: its own message, for every role', () => {
		expect(projectSaveErrorText(hold, en, false, 'admin')).toBe(en.vol_err_export_in_project);
		expect(projectSaveErrorText(hold, en, true, 'testing')).toBe(en.vol_err_export_in_project);
	});

	it('the testing account: its refusal text, or its generic line', () => {
		const reserve = refusedWith(507, 'x', { code: 'testing_reserve', message: 'x' });
		expect(projectSaveErrorText(reserve, en, true, 'testing')).toBe(en.testing_err_reserve);
		expect(projectSaveErrorText(new Error('boom'), en, true, 'testing')).toBe(en.testing_err_other);
	});

	it('every other role: the generic line with the error message', () => {
		expect(projectSaveErrorText(new Error('Name taken'), en, false, 'admin')).toBe(
			en.proj_err_create('Name taken')
		);
		expect(projectSaveErrorText('offline', en, false, 'admin')).toBe(en.proj_err_create('offline'));
	});
});
