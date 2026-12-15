// The administrator's Testing card in Settings: the message for each refusal
// code of /system/testing, at any status, and the generic line for anything
// else (testingCardRefusalText); and the line for a Clear now that failed,
// with its own for a purge already under way (testingClearErrorText).
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import { es } from './i18n/es';
import { testingCardRefusalText, testingClearErrorText } from './testing-space';

const refused = (status: number, detail: unknown) => ({ status, detail });

describe('testingCardRefusalText', () => {
	const cases: [string, keyof typeof en][] = [
		['account_required', 'testing_err_account_required'],
		['space_off', 'testing_err_space_off'],
		['username_taken', 'testing_err_username_taken'],
		['account_exists', 'testing_err_account_exists'],
		['no_testing_account', 'testing_err_no_account'],
		['password_empty', 'testing_err_password_empty'],
		['password_invalid', 'testing_err_password_invalid']
	];
	for (const [code, key] of cases) {
		it(`${code}: its own message, whatever the status`, () => {
			expect(testingCardRefusalText(refused(409, { code, message: 'English' }), es)).toBe(es[key]);
			expect(testingCardRefusalText(refused(422, { code }), en)).toBe(en[key]);
		});
	}

	it('anything else: the generic line', () => {
		for (const error of [
			refused(409, { code: 'unknown_code' }),
			refused(409, { code: 'toString' }),
			refused(409, { code: 7 }),
			refused(422, [{ code: 'account_required' }]),
			refused(500, 'account_required'),
			new TypeError('Failed to fetch'),
			null,
			'account_required'
		])
			expect(testingCardRefusalText(error, en)).toBe(en.testing_err_generic);
	});
});

describe('testingClearErrorText', () => {
	it('a 409 testing_purge_running: a purge is already under way', () => {
		expect(testingClearErrorText(refused(409, { code: 'testing_purge_running' }), es)).toBe(
			es.testing_err_purge_running
		);
	});

	it('the same code at another status, another code, or no answer: the clear failed', () => {
		for (const error of [
			refused(500, { code: 'testing_purge_running' }),
			refused(409, { code: 'other' }),
			refused(409, 'testing_purge_running'),
			new TypeError('Failed to fetch'),
			null
		])
			expect(testingClearErrorText(error, en)).toBe(en.testing_err_clear);
	});
});
