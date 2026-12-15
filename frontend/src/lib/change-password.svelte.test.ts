// This suite pins what the change-password dialog says of a form it will not
// send (passwordFormProblem, in the order the checks run) and of each refusal
// of POST /auth/password-reset (passwordRefusal), with the field each marks.
// A browser suite because it builds the errors api.ts throws.
//
// Version: 0.5.0
import { describe, expect, it, vi } from 'vitest';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { ApiError, AuthError } from './api';
import { en } from './i18n/en';
import { es } from './i18n/es';
import { passwordFormProblem, passwordRefusal } from './change-password';

const NEW = 'fake-new-pw-2';

describe('passwordFormProblem', () => {
	it('lets a complete form through', () => {
		expect(passwordFormProblem('fake-current', NEW, NEW, en)).toBeNull();
	});

	it('asks for the current password first, whatever else is wrong', () => {
		expect(passwordFormProblem('', '', 'x', en)).toEqual({
			field: 'current',
			text: en.account_password_val_current_required
		});
	});

	it('then refuses a blank new password, spaces included', () => {
		expect(passwordFormProblem('c', '   ', 'x', en)).toEqual({
			field: 'new',
			text: en.users_val_password_required
		});
		expect(passwordFormProblem('c', '', '', es)).toEqual({
			field: 'new',
			text: es.users_val_password_required
		});
	});

	it('then a short one, counted by code point, before the repeat', () => {
		expect(passwordFormProblem('c', 'fake-pw', 'other', en)).toEqual({
			field: 'new',
			text: en.common_password_too_short(8)
		});
		expect(passwordFormProblem('c', '😀😀😀😀😀😀😀😀', '😀😀😀😀😀😀😀😀', en)).toBeNull();
	});

	it('then a repeat that differs', () => {
		expect(passwordFormProblem('c', NEW, NEW + ' ', en)).toEqual({
			field: 'repeat',
			text: en.users_val_password_mismatch
		});
	});
});

describe('passwordRefusal', () => {
	it('a wrong current password marks the current password', () => {
		expect(passwordRefusal(new AuthError(401, 'Old password incorrect'), es)).toEqual({
			field: 'current',
			text: es.account_password_err_wrong_current
		});
	});

	it('any other 401 is a dead session', () => {
		expect(passwordRefusal(new AuthError(401, 'Invalid or expired token'), en)).toBe('session');
	});

	it('a 403 AuthError that is not the testing account is the generic message', () => {
		expect(passwordRefusal(new AuthError(403, 'Forbidden'), en)).toEqual({
			field: null,
			text: en.account_password_err_generic
		});
	});

	it('the testing account, also when it comes as an AuthError', () => {
		const expected = { field: null, text: en.account_password_err_testing_account };
		expect(
			passwordRefusal(new AuthError(403, 'x', { code: 'testing_account', message: 'x' }), en)
		).toEqual(expected);
		expect(
			passwordRefusal(new ApiError('x', { code: 'testing_account', message: 'x' }, 403), en)
		).toEqual(expected);
	});

	it('a 429 is the lock, in the login page words', () => {
		expect(
			passwordRefusal(new ApiError('x', { code: 'account_locked', message: 'x' }, 429, '300'), en)
		).toEqual({ field: null, text: en.login_error_account_locked(5) });
		expect(passwordRefusal(new ApiError('x', 'Too many', 429), en)).toEqual({
			field: null,
			text: en.login_error_locked_out_unknown
		});
	});

	it('password_too_short marks the new password, over the 422 it comes with', () => {
		expect(
			passwordRefusal(
				new ApiError('x', { code: 'password_too_short', message: 'x', min_length: 8 }, 422),
				en
			)
		).toEqual({ field: 'new', text: en.common_password_too_short(8) });
	});

	it('another 422, and anything else', () => {
		expect(passwordRefusal(new ApiError('x', [{ type: 'string_type' }], 422), en)).toEqual({
			field: null,
			text: en.account_password_err_invalid
		});
		expect(passwordRefusal(new ApiError('boom', 'boom', 500), en)).toEqual({
			field: null,
			text: en.account_password_err_generic
		});
		expect(passwordRefusal(new TypeError('Failed to fetch'), en)).toEqual({
			field: null,
			text: en.account_password_err_generic
		});
		expect(passwordRefusal(null, en)).toEqual({
			field: null,
			text: en.account_password_err_generic
		});
	});
});
