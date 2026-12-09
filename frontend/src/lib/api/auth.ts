// The authentication requests (authApi: setup status, registration, login,
// session renewal, logout) and the user and login shapes they use.
//
// Version: 0.5.0

import { authStore } from '../stores/auth';
import { writeSignedOutMark } from '../stores/signed-out';
import { sessionRenewals } from '../session-keepalive';
import {
	SESSION_REFRESH_TIMEOUT_MS,
	apiRequest,
	pendingSignOut,
	sendLogoutRequest,
	signOut
} from './client';

// ============================================================================
// AUTHENTICATION API
// ============================================================================

export interface RegisterData {
	username: string;
	email: string | null;
	password: string;
	/** The first account only: the unit's language, which the account takes as its own too. */
	default_language?: 'es' | 'en';
}

export interface LoginData {
	username: string;
	password: string;
}

export interface User {
	id: number;
	username: string;
	email: string | null;
	role: 'admin' | 'operator' | 'reviewer' | 'testing' | 'quick_scan';
	is_active: boolean;
	created_at?: string;
	/** The person's own language; null until they choose one (NEH-336). */
	language?: 'es' | 'en' | null;
	/** The account's last successful sign-in (NEH-226); null if it has never signed in. */
	last_login_at?: string | null;
	/** Whether the account may take quick-scan pictures (NEH-354); off by default. */
	quick_scan?: boolean;
}

/**
 * GET /auth/setup/status. `local` is true only for a request from the unit
 * itself to the backend's own address, never through nginx (src/lib/first-run.ts).
 */
export interface SetupStatus {
	needs_setup: boolean;
	local?: boolean;
	/** The unit's language: the sign-in page's, and the language before anyone chooses one. */
	default_language?: 'es' | 'en';
}

// Alias used by usersApi — same shape as what /auth/users returns
export type UserRead = User;

// What /auth/login and /auth/refresh answer. A request with X-Requested-With
// (every request from this app) gets {access_token: null, token_type:
// 'cookie'}: the session is the cookie set in the same response. A client
// without the header gets a bearer token in the body; this app keeps nothing
// from the body either way.
export interface AuthResponse {
	access_token: string | null;
	token_type: string;
}

export const authApi = {
	/**
	 * Check whether initial setup is needed (no users exist yet).
	 * Safe to call without authentication.
	 */
	async setupStatus(signal?: AbortSignal): Promise<SetupStatus> {
		return apiRequest<SetupStatus>('/auth/setup/status', signal ? { signal } : {});
	},

	/**
	 * Register a new user.
	 * First-user bootstrap requires the device bootstrap token outside development.
	 */
	async register(data: RegisterData, bootstrapToken?: string): Promise<User> {
		return apiRequest<User>('/auth/register', {
			method: 'POST',
			body: JSON.stringify(data),
			...(bootstrapToken ? { headers: { 'X-Bootstrap-Token': bootstrapToken } } : {})
		});
	},

	/**
	 * Login with username and password. The backend answers with the session
	 * cookie; nothing from the response body is kept.
	 */
	async login(data: LoginData): Promise<void> {
		// After any sign-out of this tab has sent its logout (see signOut).
		await pendingSignOut;
		await apiRequest<AuthResponse>('/auth/login', {
			method: 'POST',
			body: JSON.stringify(data)
		});
		writeSignedOutMark(false);
		sessionRenewals.resume();
	},

	/**
	 * Renew the session cookie. The backend answers a cookie session with a
	 * new cookie and no token in the body.
	 */
	async refreshSession(): Promise<void> {
		await apiRequest<AuthResponse>('/auth/refresh', {
			method: 'POST',
			timeoutMs: SESSION_REFRESH_TIMEOUT_MS
		});
	},

	/**
	 * Log out. The cookie is httpOnly, so only the backend can remove it:
	 * POST /auth/logout clears it (204), sent once the session renewal in
	 * flight, if any, has settled (see signOut). The local user is cleared
	 * afterwards whatever the answer, and also when the backend cannot be
	 * reached or does not answer within LOGOUT_TIMEOUT_MS; the cookie then
	 * stays until it expires. At most SESSION_REFRESH_TIMEOUT_MS plus
	 * LOGOUT_TIMEOUT_MS in all. The sign-out mark (stores/signed-out.ts) is
	 * set first, so a cookie the backend did not delete restores no session;
	 * a successful login() clears it.
	 */
	async logout(): Promise<void> {
		writeSignedOutMark(true);
		return signOut(
			(async () => {
				await sessionRenewals.stop();
				await sendLogoutRequest();
				authStore.clearSession();
			})()
		);
	},

	/**
	 * Change the signed-in user's own password, with the current one. On
	 * success the backend has ended every session of the user, this one
	 * included; the caller ends this tab's (endDeadSession). A wrong current
	 * password is a 401 with the detail "Old password incorrect", which this
	 * endpoint never treats as a dead session (SESSION_EXEMPT_ENDPOINTS).
	 */
	async resetPassword(oldPassword: string, newPassword: string): Promise<void> {
		await apiRequest('/auth/password-reset', {
			method: 'POST',
			body: JSON.stringify({
				old_password: oldPassword,
				new_password: newPassword
			})
		});
	}
};
