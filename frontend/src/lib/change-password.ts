// What the change-password dialog (ChangePasswordDialog.svelte, NEH-395)
// says of a form it will not send and of a refusal from POST
// /auth/password-reset, and which of its fields it marks invalid.
//
// Before a request: the current password must be given, and the new one must
// not be blank, must have at least PASSWORD_MIN_LENGTH characters and must be
// typed the same twice, checked in that order; the first that fails is the
// one shown. After a refusal: a wrong current password (the backend's 401
// "Old password incorrect") marks the current password; any other 401 means
// the session is dead, which the dialog ends itself; a 429 is the login
// throttle's lock, in the login page's words; the backend's
// `password_too_short` marks the new password; the testing account's refusal,
// a 422 and anything else each have their own message.
//
// Version: 0.5.0

import { ApiError, AuthError } from './api';
import type { Messages } from './i18n';
import { describeLockout } from './login-error';
import { PASSWORD_MIN_LENGTH, passwordTooShort, isPasswordTooShortRefusal } from './password-rule';

export type PasswordField = 'current' | 'new' | 'repeat';

/** What the dialog shows, and the field it marks invalid (null for none). */
export interface PasswordProblem {
	field: PasswordField | null;
	text: string;
}

// The backend's text for a wrong current password (app/api/auth.py, reset_password).
const WRONG_CURRENT = 'Old password incorrect';

function codeOf(err: unknown): unknown {
	const detail = (err as { detail?: unknown } | null)?.detail;
	return typeof detail === 'object' && detail !== null
		? (detail as { code?: unknown }).code
		: undefined;
}

/** Why the form cannot be sent as it is filled in, or null when it can. */
export function passwordFormProblem(
	current: string,
	newPassword: string,
	repeat: string,
	msgs: Messages
): PasswordProblem | null {
	if (!current) return { field: 'current', text: msgs.account_password_val_current_required };
	if (!newPassword.trim()) return { field: 'new', text: msgs.users_val_password_required };
	if (passwordTooShort(newPassword))
		return { field: 'new', text: msgs.common_password_too_short(PASSWORD_MIN_LENGTH) };
	if (newPassword !== repeat) return { field: 'repeat', text: msgs.users_val_password_mismatch };
	return null;
}

/**
 * What the dialog says of a failed request, or 'session' for a 401 that is
 * not about the current password: the session is dead.
 */
export function passwordRefusal(err: unknown, msgs: Messages): PasswordProblem | 'session' {
	if (err instanceof AuthError && err.status === 401) {
		if (err.message !== WRONG_CURRENT) return 'session';
		return { field: 'current', text: msgs.account_password_err_wrong_current };
	}
	if (err instanceof ApiError && err.status === 429)
		return { field: null, text: describeLockout(err, msgs).text };
	if (isPasswordTooShortRefusal(err))
		return { field: 'new', text: msgs.common_password_too_short(PASSWORD_MIN_LENGTH) };
	if (codeOf(err) === 'testing_account')
		return { field: null, text: msgs.account_password_err_testing_account };
	if (err instanceof ApiError && err.status === 422)
		return { field: null, text: msgs.account_password_err_invalid };
	return { field: null, text: msgs.account_password_err_generic };
}
