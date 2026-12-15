// A page of this build left open while the unit is rolled back gets its
// answers from an earlier backend, which reads the page's requests in its
// own terms: 0.4.0 ignores volume_id and answers every record, and its
// retakes list carries no volumeId. The backend states its release on every
// answer (X-Captua-Backend-Version); 0.4.0 states none. Every request the
// API client sends passes through the check in backend-version.ts: a
// successful answer without this build's version is not handed to the
// caller, the page sends nothing more, and the notice asking for a reload
// is raised. A failed answer is not judged.
//
// Version: 0.5.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { get } from 'svelte/store';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { ApiError, authApi, healthApi, quickScanApi, recordsApi, usersApi } from './api';
import { BackendChangedError, backendChanged } from './backend-version';
import { BACKEND_VERSION_HEADER, INTERFACE_VERSION } from './interface-version';
import { authStore } from './stores/auth';

// An answer as a 0.4.0 backend gives it: no version header.
function fromEarlierBackend(status: number, body: unknown): Response {
	const response = new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
	response.headers.delete(BACKEND_VERSION_HEADER);
	return response;
}

function fromThisBackend(status: number, body: unknown): Response {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json', [BACKEND_VERSION_HEADER]: INTERFACE_VERSION }
	});
}

afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
	localStorage.clear();
});

describe('the reviewer’s sequences after a rollback to 0.4.0', () => {
	it('the gallery’s list is not used, and the delete that would follow is not sent', async () => {
		const otherVolumesRecord = { id: 77, collection_id: 2, title: 'f1' };
		const fetchSpy = vi
			.spyOn(globalThis, 'fetch')
			.mockResolvedValueOnce(fromEarlierBackend(200, [otherVolumesRecord]));

		const listed = await recordsApi.list({ volume_id: 1 }).catch((e) => e);

		expect(listed).toBeInstanceOf(BackendChangedError);
		expect(get(backendChanged)).toBe(true);

		const deleted = await recordsApi.delete(77).catch((e) => e);

		expect(deleted).toBeInstanceOf(BackendChangedError);
		expect(fetchSpy).toHaveBeenCalledTimes(1);
	});

	it('the retakes list is not used, and the close of a missing page is not sent', async () => {
		const fetchSpy = vi
			.spyOn(globalThis, 'fetch')
			.mockResolvedValueOnce(
				fromEarlierBackend(200, [{ id: 5, collectionId: 2, title: 'f1', missing_side: 'left' }])
			);

		const listed = await recordsApi.toRetake().catch((e) => e);

		expect(listed).toBeInstanceOf(BackendChangedError);
		expect(get(backendChanged)).toBe(true);

		const closed = await recordsApi
			.closeMissing(5, { reason: 'other', note: 'x' } as never)
			.catch((e) => e);

		expect(closed).toBeInstanceOf(BackendChangedError);
		expect(fetchSpy).toHaveBeenCalledTimes(1);
	});
});

describe('answers of this build’s own backend', () => {
	it('are handed to the caller', async () => {
		vi.spyOn(globalThis, 'fetch').mockResolvedValue(fromThisBackend(200, [{ id: 1 }]));

		expect(await recordsApi.list({ volume_id: 1 })).toEqual([{ id: 1 }]);
		expect(get(backendChanged)).toBe(false);
	});

	it('a refusal of another version’s answer is still an error the caller sees', async () => {
		vi.spyOn(globalThis, 'fetch').mockResolvedValue(
			fromThisBackend(404, { detail: 'Record not found' })
		);

		const error = await recordsApi.delete(1).catch((e) => e);

		expect(error).toBeInstanceOf(ApiError);
		expect(get(backendChanged)).toBe(false);
	});
});

describe('during an update', () => {
	it('the update page’s 503, which has no header, is the update and not a change of release', async () => {
		vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
			fromEarlierBackend(503, {
				status: 'unavailable',
				detail: 'Captua is stopped for an update.'
			})
		);

		expect(await healthApi.probe(new AbortController().signal)).toBe('update');
		const error = await recordsApi.list().catch((e) => e);

		expect(error).toBeInstanceOf(ApiError);
		expect((error as ApiError).status).toBe(503);
		expect(get(backendChanged)).toBe(false);
	});

	it('a healthy answer of another release after the update raises the notice', async () => {
		vi.spyOn(globalThis, 'fetch').mockResolvedValue(
			new Response(JSON.stringify({ status: 'ok' }), {
				status: 200,
				headers: { [BACKEND_VERSION_HEADER]: `${INTERFACE_VERSION}-next` }
			})
		);

		await healthApi.probe(new AbortController().signal);

		expect(get(backendChanged)).toBe(true);
	});
});

describe('the kiosk’s requests to the backend’s loopback address', () => {
	it('a drive list without the header is not used, and no copy is started', async () => {
		const fetchSpy = vi
			.spyOn(globalThis, 'fetch')
			.mockResolvedValueOnce(fromEarlierBackend(200, { drives: [], copy: null, running: false }));

		const drives = await quickScanApi.usbDrives('http://localhost:8000').catch((e) => e);
		const copy = await quickScanApi
			.startUsbCopy('a'.repeat(32), 'sda1', 'http://localhost:8000')
			.catch((e) => e);

		expect(drives).toBeInstanceOf(BackendChangedError);
		expect(copy).toBeInstanceOf(BackendChangedError);
		expect(fetchSpy).toHaveBeenCalledTimes(1);
		expect(get(backendChanged)).toBe(true);
	});
});

describe('sign-in, which the backend answers whatever the interface’s version', () => {
	it('a 0.4.0 sign-in answer raises the notice before anything else is sent', async () => {
		const fetchSpy = vi
			.spyOn(globalThis, 'fetch')
			.mockResolvedValueOnce(fromEarlierBackend(200, { message: 'ok' }));

		const signedIn = await authApi.login({ username: 'ana', password: 'secret' }).catch((e) => e);

		expect(signedIn).toBeInstanceOf(BackendChangedError);
		expect(get(backendChanged)).toBe(true);

		const me = await usersApi.me().catch((e) => e);

		expect(me).toBeInstanceOf(BackendChangedError);
		expect(fetchSpy).toHaveBeenCalledTimes(1);
	});
});
