// This suite pins checkSession: what it asks of /users/me and when, what it
// writes to authStore, and what it returns, for a saved user, a sign-out
// mark, a check that waits and one that asks once, a caller's abort, and
// each answer (a user, an unknown role, no user, a 401, no answer). The API
// client, authStore and the sign-out mark are stand-ins.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
	me: vi.fn(),
	logout: vi.fn(async () => {}),
	endRejectedSession: vi.fn()
}));
const store = vi.hoisted(() => ({
	getUser: vi.fn(),
	setSession: vi.fn(),
	clearSession: vi.fn(),
	isAuthenticated: vi.fn()
}));
const mark = vi.hoisted(() => ({ signedOutHere: vi.fn() }));

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$lib/api', () => ({
	usersApi: { me: api.me },
	authApi: { logout: api.logout },
	endRejectedSession: api.endRejectedSession
}));
vi.mock('./auth', () => ({ authStore: store }));
vi.mock('./signed-out', () => ({ signedOutHere: mark.signedOutHere }));

import { checkSession } from './session';

const saved = { id: 1, username: 'operator1', role: 'operator', is_active: true };
const fresh = { id: 2, username: 'reviewer1', role: 'reviewer', is_active: true };

class AuthError extends Error {
	status: number;
	constructor(status: number) {
		super('x');
		this.name = 'AuthError';
		this.status = status;
	}
}

const noSleep = async () => {};

beforeEach(() => {
	mark.signedOutHere.mockReturnValue(false);
	store.getUser.mockReturnValue(null);
	store.setSession.mockReturnValue(true);
	store.isAuthenticated.mockReturnValue(false);
	vi.spyOn(console, 'error').mockImplementation(() => {});
});

afterEach(() => {
	vi.restoreAllMocks();
	vi.clearAllMocks();
});

describe('checkSession, before anything is asked', () => {
	it('clears a saved user and answers invalid after a sign-out here, asking nothing', async () => {
		mark.signedOutHere.mockReturnValue(true);
		store.getUser.mockReturnValue(saved);
		expect(await checkSession({ revalidate: true })).toEqual({ kind: 'invalid' });
		expect(store.clearSession).toHaveBeenCalledTimes(1);
		expect(api.me).not.toHaveBeenCalled();
	});

	it('takes a saved user as it is unless asked to revalidate', async () => {
		store.getUser.mockReturnValue(saved);
		expect(await checkSession()).toEqual({ kind: 'valid', user: saved });
		expect(api.me).not.toHaveBeenCalled();
		expect(store.setSession).not.toHaveBeenCalled();
	});
});

describe('checkSession, asking /users/me', () => {
	it('revalidates a saved user, and sets the user it is answered with', async () => {
		store.getUser.mockReturnValue(saved);
		api.me.mockResolvedValue(fresh);
		expect(await checkSession({ revalidate: true })).toEqual({ kind: 'valid', user: fresh });
		expect(store.setSession).toHaveBeenCalledWith(fresh);
	});

	it("passes the caller's signal to the request when it waits", async () => {
		const { signal } = new AbortController();
		api.me.mockResolvedValue(fresh);
		await checkSession({ signal });
		expect(api.me).toHaveBeenCalledWith(signal);
	});

	it('keeps asking while the backend does not answer, reporting the wait', async () => {
		const onWaiting = vi.fn();
		api.me.mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValueOnce(fresh);
		const outcome = await checkSession({ onWaiting, sleep: noSleep, delay: () => 1 });
		expect(outcome).toEqual({ kind: 'valid', user: fresh });
		expect(api.me).toHaveBeenCalledTimes(2);
		expect(onWaiting.mock.calls).toEqual([[true], [false]]);
	});

	it('answers invalid for a user answered after a sign-out here, and opens nothing', async () => {
		api.me.mockImplementation(async () => {
			mark.signedOutHere.mockReturnValue(true);
			return fresh;
		});
		expect(await checkSession()).toEqual({ kind: 'invalid' });
		expect(store.clearSession).toHaveBeenCalledTimes(1);
		expect(store.setSession).not.toHaveBeenCalled();
	});

	it('closes the session of a role the frontend does not know', async () => {
		const odd = { ...fresh, role: 'curator' };
		api.me.mockResolvedValue(odd);
		store.setSession.mockReturnValue(false);
		expect(await checkSession()).toEqual({ kind: 'invalid' });
		expect(console.error).toHaveBeenCalledWith('[Session] Unrecognized role:', 'curator');
		expect(api.logout).toHaveBeenCalledTimes(1);
	});

	it('closes the session for an answer with no user', async () => {
		api.me.mockResolvedValue(null);
		store.setSession.mockReturnValue(false);
		expect(await checkSession()).toEqual({ kind: 'invalid' });
		expect(console.error).toHaveBeenCalledWith('[Session] /users/me answered with no user');
		expect(api.logout).toHaveBeenCalledTimes(1);
	});

	it('ends a session still set when the backend rejects it', async () => {
		store.isAuthenticated.mockReturnValue(true);
		api.me.mockRejectedValue(new AuthError(401));
		expect(await checkSession()).toEqual({ kind: 'invalid' });
		expect(api.endRejectedSession).toHaveBeenCalledTimes(1);
	});

	it('ends nothing when the rejected session is no longer set', async () => {
		api.me.mockRejectedValue(new AuthError(403));
		expect(await checkSession()).toEqual({ kind: 'invalid' });
		expect(api.endRejectedSession).not.toHaveBeenCalled();
	});

	it('is cancelled, with no write, when the caller aborts during the check', async () => {
		const controller = new AbortController();
		store.isAuthenticated.mockReturnValue(true);
		api.me.mockImplementation(async () => {
			controller.abort();
			return fresh;
		});
		expect(await checkSession({ signal: controller.signal })).toEqual({ kind: 'cancelled' });
		expect(store.setSession).not.toHaveBeenCalled();
		expect(api.endRejectedSession).not.toHaveBeenCalled();
	});
});

describe('checkSession, asking once (wait: false)', () => {
	it('asks once and ends cancelled when the backend does not answer', async () => {
		const onWaiting = vi.fn();
		const sleep = vi.fn(noSleep);
		api.me.mockRejectedValue(new TypeError('Failed to fetch'));
		expect(await checkSession({ wait: false, onWaiting, sleep })).toEqual({ kind: 'cancelled' });
		expect(api.me).toHaveBeenCalledTimes(1);
		expect(onWaiting.mock.calls).toEqual([[true]]);
		// The request had a signal of its own, aborted at the first failure.
		const sent = api.me.mock.calls[0][0] as AbortSignal;
		expect(sent).toBeInstanceOf(AbortSignal);
		expect(sent.aborted).toBe(true);
		expect(api.endRejectedSession).not.toHaveBeenCalled();
	});

	it('returns the user it is answered with', async () => {
		api.me.mockResolvedValue(fresh);
		const outcome = await checkSession({ wait: false });
		expect(outcome).toEqual({ kind: 'valid', user: fresh });
		expect((api.me.mock.calls[0][0] as AbortSignal).aborted).toBe(false);
	});

	it("asks nothing on a caller's signal that is already aborted", async () => {
		const controller = new AbortController();
		controller.abort();
		expect(await checkSession({ wait: false, signal: controller.signal })).toEqual({
			kind: 'cancelled'
		});
		expect(api.me).not.toHaveBeenCalled();
	});

	it("aborts its own signal when the caller's aborts, and removes its listener at the end", async () => {
		const controller = new AbortController();
		const removed = vi.spyOn(controller.signal, 'removeEventListener');
		let sent: AbortSignal | undefined;
		api.me.mockImplementation(async (s: AbortSignal) => {
			sent = s;
			controller.abort();
			return fresh;
		});
		expect(await checkSession({ wait: false, signal: controller.signal })).toEqual({
			kind: 'cancelled'
		});
		expect(sent?.aborted).toBe(true);
		expect(removed).toHaveBeenCalledWith('abort', expect.any(Function));
	});
});
