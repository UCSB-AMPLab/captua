// This suite pins what apiRequest() and apiRequestBlob() make of an answer:
// the error thrown for each kind of error body (no JSON, no detail, a null
// detail, a string, number or false detail, a structured detail with or
// without a message), the AuthError for
// a 401 or 403, the Retry-After header, the empty answers that resolve to
// undefined, and the query that recordsApi.list() sends. Both helpers are
// reached through the API objects that use them.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';

const gotoMock = vi.hoisted(() => vi.fn());
vi.mock('$app/navigation', () => ({ goto: gotoMock }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { ApiError, AuthError, camerasApi, recordsApi, usersApi } from './api';
import { authStore, type AuthUser } from './stores/auth';
import { m } from './i18n';

const user: AuthUser = {
	id: 1,
	username: 'reviewer1',
	email: 'reviewer1@example.com',
	role: 'reviewer',
	is_active: true
};

function json(body: unknown, status: number, headers: Record<string, string> = {}) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json', ...headers }
	});
}

function answer(response: Response) {
	return vi.spyOn(globalThis, 'fetch').mockResolvedValue(response);
}

// The two helpers, each through one caller that passes the error on as it is.
const requests = [
	['apiRequest', () => usersApi.me()],
	['apiRequestBlob', () => camerasApi.previewFrame(1)]
] as const;

beforeEach(() => gotoMock.mockClear());

afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
});

describe.each(requests)('%s, on an error answer', (_name, request) => {
	it('throws the request-failed text when the body is not JSON', async () => {
		answer(new Response('<html>Bad gateway</html>', { status: 502 }));
		const err = await request().catch((e) => e);
		expect(err).toBeInstanceOf(ApiError);
		expect(err.message).toBe(get(m).api_request_failed);
		expect(err.detail).toBeUndefined();
		expect(err.status).toBe(502);
		expect(err.retryAfter).toBeNull();
	});

	it('throws "HTTP <status>" when the body has no detail', async () => {
		answer(json({ error: 'x' }, 500));
		const err = await request().catch((e) => e);
		expect(err).toBeInstanceOf(ApiError);
		expect(err.message).toBe('HTTP 500');
		expect(err.detail).toBeUndefined();
	});

	it('throws "HTTP <status>" for a null detail', async () => {
		answer(json({ detail: null }, 409));
		const err = await request().catch((e) => e);
		expect(err.message).toBe('HTTP 409');
		expect(err.detail).toBeUndefined();
	});

	it.each([
		['an empty string', '', ''],
		['0', 0, '0'],
		['false', false, 'false']
	])('takes %s detail as its text, not "HTTP <status>"', async (_label, detail, text) => {
		answer(json({ detail }, 409));
		const err = await request().catch((e) => e);
		expect(err.message).toBe(text);
		expect(err.detail).toBeUndefined();
	});

	it('throws a string detail as the message, with no detail kept, and the Retry-After header', async () => {
		answer(json({ detail: 'Busy' }, 503, { 'Retry-After': '30' }));
		const err = await request().catch((e) => e);
		expect(err).toBeInstanceOf(ApiError);
		expect(err.message).toBe('Busy');
		expect(err.detail).toBeUndefined();
		expect(err.status).toBe(503);
		expect(err.retryAfter).toBe('30');
	});

	it('takes a number detail as its text', async () => {
		answer(json({ detail: 42 }, 400));
		const err = await request().catch((e) => e);
		expect(err.message).toBe('42');
		expect(err.detail).toBeUndefined();
	});

	it("keeps a structured detail and takes its message as the error's", async () => {
		const detail = { code: 'busy', message: 'The camera is busy' };
		answer(json({ detail }, 409));
		const err = await request().catch((e) => e);
		expect(err).toBeInstanceOf(ApiError);
		expect(err.message).toBe('The camera is busy');
		expect(err.detail).toEqual(detail);
	});

	it('writes a structured detail with no message as JSON', async () => {
		const detail = { code: 'busy', ids: [1, 2] };
		answer(json({ detail }, 409));
		const err = await request().catch((e) => e);
		expect(err.message).toBe(JSON.stringify(detail));
		expect(err.detail).toEqual(detail);
	});

	it('throws an AuthError for a 403, keeping a structured detail, and keeps the session', async () => {
		authStore.setSession(user);
		const detail = { code: 'forbidden', message: 'Not for this role' };
		answer(json({ detail }, 403));
		const err = await request().catch((e) => e);
		expect(err).toBeInstanceOf(AuthError);
		expect(err.status).toBe(403);
		expect(err.message).toBe('Not for this role');
		expect(err.detail).toEqual(detail);
		expect(authStore.getUser()).toEqual(user);
		expect(gotoMock).not.toHaveBeenCalled();
	});

	it("throws an AuthError for a 401 and ends this tab's session", async () => {
		authStore.setSession(user);
		answer(json({ detail: 'Could not validate credentials' }, 401));
		const err = await request().catch((e) => e);
		expect(err).toBeInstanceOf(AuthError);
		expect(err.status).toBe(401);
		expect(err.message).toBe('Could not validate credentials');
		expect(err.detail).toBeUndefined();
		expect(authStore.getUser()).toBeNull();
		expect(gotoMock).toHaveBeenCalledWith('/login');
	});

	it('ends no session for a 401 in a tab that has none', async () => {
		answer(json({ detail: 'Not authenticated' }, 401));
		await expect(request()).rejects.toBeInstanceOf(AuthError);
		expect(gotoMock).not.toHaveBeenCalled();
	});

	it('ends no session for a 500', async () => {
		authStore.setSession(user);
		answer(json({ detail: 'Internal Server Error' }, 500));
		await expect(request()).rejects.toBeInstanceOf(ApiError);
		expect(authStore.getUser()).toEqual(user);
	});
});

describe('apiRequest, on a successful answer', () => {
	it('returns the parsed JSON body', async () => {
		answer(json(user, 200));
		expect(await usersApi.me()).toEqual(user);
	});

	it('returns undefined for a 204', async () => {
		answer(new Response(null, { status: 204 }));
		expect(await usersApi.me()).toBeUndefined();
	});

	it('returns undefined for a body of length 0', async () => {
		answer(new Response('', { status: 200, headers: { 'content-length': '0' } }));
		expect(await usersApi.me()).toBeUndefined();
	});

	it('sends a JSON Content-Type', async () => {
		const fetchSpy = answer(json(user, 200));
		await usersApi.me();
		const headers = new Headers((fetchSpy.mock.calls[0][1] as RequestInit).headers);
		expect(headers.get('Content-Type')).toBe('application/json');
	});
});

describe('apiRequestBlob, on a successful answer', () => {
	it('returns the body as a blob', async () => {
		answer(new Response(new Blob(['abc'], { type: 'image/jpeg' }), { status: 200 }));
		const blob = await camerasApi.previewFrame(1);
		expect(blob.size).toBe(3);
		expect(await blob.text()).toBe('abc');
	});
});

describe('recordsApi.list', () => {
	const queryOf = (spy: ReturnType<typeof answer>) =>
		new URL(String(spy.mock.calls[0][0]), 'http://localhost').search;

	it('asks GET /records/ with no query when given no filters', async () => {
		const spy = answer(json([], 200));
		await recordsApi.list();
		expect(new URL(String(spy.mock.calls[0][0]), 'http://localhost').pathname).toMatch(
			/\/records\/$/
		);
		expect(queryOf(spy)).toBe('');
	});

	it('sends every filter given, in a fixed order, whatever order they are passed in', async () => {
		const spy = answer(json([], 200));
		await recordsApi.list({
			limit: 10,
			skip: 0,
			orphaned: false,
			project_id: 3,
			volume_id: 7
		});
		expect(queryOf(spy)).toBe('?volume_id=7&project_id=3&orphaned=false&skip=0&limit=10');
	});

	it('leaves out the filters that are undefined', async () => {
		const spy = answer(json([], 200));
		await recordsApi.list({ project_id: 3, skip: undefined, orphaned: true });
		expect(queryOf(spy)).toBe('?project_id=3&orphaned=true');
	});
});
