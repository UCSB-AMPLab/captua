// The interface checks which release answered each request: a successful
// answer whose X-Captua-Backend-Version is absent or not this build's own
// version is not handed to the caller, no further request is sent from the
// page, and the notice that asks for a reload is raised. An answer that is
// not successful is not judged: during an update nginx answers 503 for the
// API without the header.
//
// Version: 0.5.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	BackendChangedError,
	backendChanged,
	checkBackendAnswer,
	fetchFromBackend,
	hasBackendChanged,
	resetBackendChanged
} from './backend-version';
import { BACKEND_VERSION_HEADER, INTERFACE_VERSION } from './interface-version';

function answer(status: number, version: string | null, body: unknown = { ok: 1 }): Response {
	const response = new Response(status === 204 ? null : JSON.stringify(body), { status });
	if (version === null) response.headers.delete(BACKEND_VERSION_HEADER);
	else response.headers.set(BACKEND_VERSION_HEADER, version);
	return response;
}

// Another release than this build's, whatever this build's is.
const OTHER = `${INTERFACE_VERSION}-other`;

afterEach(() => resetBackendChanged());

describe('checkBackendAnswer', () => {
	it('lets a successful answer of this build’s own version through', () => {
		expect(() => checkBackendAnswer(answer(200, INTERFACE_VERSION), { latch: true })).not.toThrow();
		expect(hasBackendChanged()).toBe(false);
	});

	it('refuses a successful answer without the header and raises the notice', () => {
		const seen: boolean[] = [];
		const stop = backendChanged.subscribe((v) => seen.push(v));

		expect(() => checkBackendAnswer(answer(200, null), { latch: true })).toThrow(
			BackendChangedError
		);

		expect(hasBackendChanged()).toBe(true);
		expect(seen).toEqual([false, true]);
		stop();
	});

	it('refuses a successful answer of another version', () => {
		expect(() => checkBackendAnswer(answer(204, OTHER), { latch: true })).toThrow(
			BackendChangedError
		);
		expect(hasBackendChanged()).toBe(true);
	});

	it('does not judge an answer that is not successful: the update page’s 503 has no header', () => {
		expect(() => checkBackendAnswer(answer(503, null), { latch: true })).not.toThrow();
		expect(() => checkBackendAnswer(answer(502, null), { latch: true })).not.toThrow();
		expect(() => checkBackendAnswer(answer(404, OTHER), { latch: true })).not.toThrow();
		expect(hasBackendChanged()).toBe(false);
	});

	it('on the frontend’s own server refuses the answer but raises nothing', () => {
		expect(() => checkBackendAnswer(answer(200, null), { latch: false })).toThrow(
			BackendChangedError
		);
		expect(hasBackendChanged()).toBe(false);
	});
});

describe('fetchFromBackend', () => {
	it('returns an answer of this build’s own version', async () => {
		const fetchImpl = vi.fn(async () => answer(200, INTERFACE_VERSION, { id: 1 }));

		const response = await fetchFromBackend(fetchImpl, '/api/records/1', {}, { latch: true });

		expect(await response.json()).toEqual({ id: 1 });
	});

	it('sends nothing more once an answer has been refused, until the page is reloaded', async () => {
		const fetchImpl = vi.fn(async () => answer(200, null));
		await expect(fetchFromBackend(fetchImpl, '/api/records/', {}, { latch: true })).rejects.toThrow(
			BackendChangedError
		);

		const next = vi.fn(async () => answer(200, INTERFACE_VERSION));
		await expect(
			fetchFromBackend(next, '/api/records/1', { method: 'DELETE' }, { latch: true })
		).rejects.toThrow(BackendChangedError);

		expect(fetchImpl).toHaveBeenCalledTimes(1);
		expect(next).not.toHaveBeenCalled();
	});

	it('uses nothing from an answer that arrives after another answer was refused', async () => {
		let release!: (r: Response) => void;
		const slow = fetchFromBackend(
			() => new Promise<Response>((resolve) => (release = resolve)),
			'/api/records/1',
			{},
			{ latch: true }
		);
		await expect(
			fetchFromBackend(async () => answer(200, null), '/api/health', {}, { latch: true })
		).rejects.toThrow(BackendChangedError);

		release(answer(200, INTERFACE_VERSION));

		await expect(slow).rejects.toThrow(BackendChangedError);
	});

	it('passes a failed answer to the caller unjudged', async () => {
		const response = await fetchFromBackend(
			async () => answer(503, null, { status: 'unavailable' }),
			'/api/health',
			{},
			{ latch: true }
		);

		expect(response.status).toBe(503);
		expect(hasBackendChanged()).toBe(false);
	});
});
