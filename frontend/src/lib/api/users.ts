// The user administration requests (usersApi, administrators only) and the
// shape of a new user.
//
// Version: 0.5.0

import type { User, UserRead } from './auth';
import { apiRequest } from './client';

// ============================================================================
// USERS API  (admin only)
// ============================================================================

export interface CreateUserData {
	username: string;
	email: string | null;
	password: string;
	role: 'admin' | 'operator' | 'reviewer' | 'quick_scan';
}

export const usersApi = {
	/**
	 * Get the authenticated user's own profile (including role).
	 * Used to validate the session cookie — on session start/reload and
	 * after login — since /users/me requires a valid, active-user session
	 * and 401s otherwise. `signal` cancels the request; a cancelled request
	 * ends no session, whatever it is answered (isDeadSession).
	 */
	async me(signal?: AbortSignal): Promise<User> {
		return apiRequest<User>('/users/me', signal ? { signal } : {});
	},

	/** Store the signed-in person's own language (any role); returns the user. */
	async setMyLanguage(language: 'es' | 'en'): Promise<User> {
		return apiRequest<User>('/users/me/language', {
			method: 'PUT',
			body: JSON.stringify({ language })
		});
	},

	/** List all users. Requires an admin session. */
	async list(): Promise<UserRead[]> {
		return apiRequest<UserRead[]>('/auth/users');
	},

	/** Get a single user by ID. Requires an admin session. */
	async getById(id: number): Promise<UserRead> {
		return apiRequest<UserRead>(`/auth/users/${id}`);
	},

	/**
	 * Create a new user.
	 * /auth/register always creates as 'reviewer'; we immediately patch the
	 * role if the requested role is different.
	 */
	async create(data: CreateUserData): Promise<UserRead> {
		const user = await apiRequest<UserRead>('/auth/register', {
			method: 'POST',
			body: JSON.stringify(data)
		});
		if (data.role !== 'reviewer') {
			return usersApi.updateRole(user.id, data.role);
		}
		return user;
	},

	/** Change a user's role. Requires an admin session. */
	async updateRole(
		id: number,
		role: 'admin' | 'operator' | 'reviewer' | 'quick_scan'
	): Promise<UserRead> {
		return apiRequest<UserRead>(`/auth/users/${id}/role`, {
			method: 'PATCH',
			body: JSON.stringify({ role })
		});
	},

	/** Activate or deactivate a user account. Requires an admin session. */
	async setActive(id: number, isActive: boolean): Promise<UserRead> {
		return apiRequest<UserRead>(`/auth/users/${id}/active?is_active=${isActive}`, {
			method: 'PATCH'
		});
	},

	/**
	 * Give another user a new password. Requires an admin session. The backend
	 * ends every session of that user; it refuses the testing account and the
	 * administrator's own account with a {code, message} detail.
	 */
	async setPassword(id: number, newPassword: string): Promise<UserRead> {
		return apiRequest<UserRead>(`/auth/users/${id}/password`, {
			method: 'PUT',
			body: JSON.stringify({ new_password: newPassword })
		});
	},

	/** Delete a user permanently. Requires an admin session. */
	async delete(id: number): Promise<void> {
		await apiRequest(`/auth/users/${id}`, { method: 'DELETE' });
	},

	/**
	 * Switch quick scan on or off for an administrator or an operator
	 * (NEH-354). Requires an admin session. The backend refuses any other role
	 * (422 quick_scan_not_for_role) and the testing account.
	 */
	async setQuickScan(id: number, enabled: boolean): Promise<UserRead> {
		return apiRequest<UserRead>(`/auth/users/${id}/quick-scan`, {
			method: 'PATCH',
			body: JSON.stringify({ enabled })
		});
	}
};
