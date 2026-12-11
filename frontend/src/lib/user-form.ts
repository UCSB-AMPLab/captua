// What the Users page's create dialog checks before it sends a new account,
// and what it sends.
//
// The checks run in this order, and the first that fails is the one line the
// dialog shows: the username is required; the email is optional, but a value
// given has to look like an address; the password is required and has at
// least PASSWORD_MIN_LENGTH characters; the repetition matches it. A blank
// username or password is one of only spaces.
//
// The registration sends the username and the email trimmed, an empty email
// as null, the password as typed, and the chosen role.
//
// Version: 0.5.0

import type { CreateUserData } from './api';
import { emailFormatError, normalizeEmail } from './email-field';
import type { Messages } from './i18n';
import { PASSWORD_MIN_LENGTH, passwordTooShort } from './password-rule';

/** The create dialog's fields as typed. */
export interface NewUserValues {
	username: string;
	email: string;
	password: string;
	confirm: string;
	role: CreateUserData['role'];
}

/** The line the create dialog shows for a form it will not send, or null to send it. */
export function newUserFormError(v: NewUserValues, msgs: Messages): string | null {
	if (!v.username.trim()) return msgs.users_val_username_required;
	if (emailFormatError(v.email)) return msgs.users_val_email_format;
	if (!v.password.trim()) return msgs.users_val_password_required;
	if (passwordTooShort(v.password)) return msgs.common_password_too_short(PASSWORD_MIN_LENGTH);
	if (v.password !== v.confirm) return msgs.users_val_password_mismatch;
	return null;
}

/** The registration the create dialog sends. */
export function newUserBody(v: NewUserValues): CreateUserData {
	return {
		username: v.username.trim(),
		email: normalizeEmail(v.email),
		password: v.password,
		role: v.role
	};
}
