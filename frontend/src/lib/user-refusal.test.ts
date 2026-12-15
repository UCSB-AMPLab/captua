// The line the Users page shows for a refused change to a user (NEH-451):
// one line per refusal code, the field a 422 validation answer names, and
// the form's own line for anything else.
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { es } from './i18n/es';
import { en } from './i18n/en';
import { PASSWORD_MIN_LENGTH } from './password-rule';
import { userRefusalText } from './user-refusal';

const refused = (status: number, detail: unknown) =>
	Object.assign(new Error('English'), { status, detail });

describe('userRefusalText', () => {
	it('gives each refusal code its own line, whatever the status', () => {
		const lines: [string, string][] = [
			['username_or_email_exists', es.users_err_exists],
			['own_role_change', es.users_err_own_role],
			['own_deactivation', es.users_err_own_deactivation],
			['own_deletion', es.users_err_own_deletion],
			['last_active_admin', es.users_err_last_admin],
			['user_not_found', es.users_password_err_user_not_found],
			['testing_account', es.users_err_testing_account],
			['password_too_short', es.common_password_too_short(PASSWORD_MIN_LENGTH)],
			['password_invalid', es.users_password_err_invalid]
		];
		for (const [code, line] of lines) {
			expect(userRefusalText(refused(409, { code, message: 'English' }), es, 'x')).toBe(line);
			expect(userRefusalText({ detail: { code } }, es, 'x')).toBe(line);
		}
	});

	it('words a 422 by the field it names: the email first, then the password', () => {
		const field = (...loc: unknown[]) => ({ loc, msg: 'English', type: 'value_error' });
		expect(userRefusalText(refused(422, [field('body', 'email')]), en, 'x')).toBe(
			en.users_val_email_format
		);
		expect(userRefusalText(refused(422, [field('body', 'password')]), en, 'x')).toBe(
			en.users_password_err_invalid
		);
		expect(
			userRefusalText(refused(422, [field('body', 'password'), field('body', 'email')]), en, 'x')
		).toBe(en.users_val_email_format);
		expect(userRefusalText(refused(422, [field('body', 'username')]), en, 'x')).toBe('x');
		expect(
			userRefusalText(refused(422, [null, { loc: 'email' }, field(0, 'email')]), en, 'x')
		).toBe(en.users_val_email_format);
		expect(userRefusalText(refused(422, 'English'), en, 'x')).toBe('x');
		expect(userRefusalText(refused(400, [field('body', 'email')]), en, 'x')).toBe('x');
	});

	it('gives anything else the fallback', () => {
		for (const error of [
			refused(409, { code: 'other' }),
			refused(409, { code: 'toString' }),
			refused(409, { code: 3 }),
			refused(500, null),
			{ status: 422 },
			new Error('x'),
			null,
			undefined,
			'own_deletion'
		])
			expect(userRefusalText(error, en, 'fallback')).toBe('fallback');
	});
});
