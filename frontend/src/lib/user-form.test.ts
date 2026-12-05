// The Users page's create dialog: the order of its checks, the line each
// failure shows, and the registration it sends.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import { es } from './i18n/es';
import { newUserBody, newUserFormError, type NewUserValues } from './user-form';

const valid: NewUserValues = {
	username: 'nueva',
	email: '',
	password: 'fake-pw-12',
	confirm: 'fake-pw-12',
	role: 'reviewer'
};

describe('newUserFormError', () => {
	it('passes a valid form', () => {
		expect(newUserFormError(valid, en)).toBeNull();
		expect(newUserFormError({ ...valid, email: ' a@b.co ' }, en)).toBeNull();
	});

	it('checks the username first', () => {
		const v = { ...valid, username: '  ', email: 'x@', password: '', confirm: 'y' };
		expect(newUserFormError(v, en)).toBe(en.users_val_username_required);
	});

	it('checks the email second', () => {
		const v = { ...valid, email: 'x@', password: '', confirm: 'y' };
		expect(newUserFormError(v, en)).toBe(en.users_val_email_format);
	});

	it('then a blank password', () => {
		expect(newUserFormError({ ...valid, password: '   ', confirm: 'y' }, en)).toBe(
			en.users_val_password_required
		);
	});

	it('then a short password', () => {
		expect(newUserFormError({ ...valid, password: 'fake-pw', confirm: 'y' }, en)).toBe(
			en.common_password_too_short(8)
		);
	});

	it('then a repetition that differs', () => {
		expect(newUserFormError({ ...valid, confirm: 'fake-pw-13' }, en)).toBe(
			en.users_val_password_mismatch
		);
	});

	it("says it in the catalogue's language", () => {
		expect(newUserFormError({ ...valid, username: '' }, es)).toBe(es.users_val_username_required);
	});
});

describe('newUserBody', () => {
	it('trims the username and the email, keeps the password as typed', () => {
		expect(
			newUserBody({
				...valid,
				username: ' nueva ',
				email: ' n@x.org ',
				password: ' pw ',
				role: 'operator'
			})
		).toEqual({ username: 'nueva', email: 'n@x.org', password: ' pw ', role: 'operator' });
	});

	it('sends an empty email as null', () => {
		expect(newUserBody({ ...valid, email: '   ' }).email).toBeNull();
	});
});
