// Every request the interface makes to the backend carries
// X-Captua-Interface-Version with the version of the build that sent it,
// and the backend refuses a write from another build with the code
// page_from_earlier_version and a message in both languages, which is the
// error text a page shows.
//
// Version: 0.5.0
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import {
	ApiError,
	importsApi,
	quickScanApi,
	recordsApi,
	sessionRequestInit,
	systemApi,
	usersApi,
	volumesApi,
	authApi
} from './api';
import { INTERFACE_VERSION, INTERFACE_VERSION_HEADER } from './interface-version';
import { authStore } from './stores/auth';

function json(status: number, body: unknown) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

function sentVersion(init: RequestInit | undefined): string | undefined {
	return new Headers(init?.headers).get(INTERFACE_VERSION_HEADER) ?? undefined;
}

afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
	localStorage.clear();
});

describe('every request carries the interface version', () => {
	it('sessionRequestInit adds it and keeps the caller’s headers', () => {
		const init = sessionRequestInit({ headers: { 'Content-Type': 'application/json' } });
		expect(sentVersion(init)).toBe(INTERFACE_VERSION);
		expect(new Headers(init.headers).get('Content-Type')).toBe('application/json');
	});

	it('a caller cannot send another version through sessionRequestInit', () => {
		const init = sessionRequestInit({ headers: { [INTERFACE_VERSION_HEADER]: '0.0.0' } });
		expect(sentVersion(init)).toBe(INTERFACE_VERSION);
	});

	it('a JSON write and a read through apiRequest carry it', async () => {
		const fetchSpy = vi
			.spyOn(globalThis, 'fetch')
			.mockImplementation(async () => new Response(null, { status: 204 }));

		await recordsApi.deleteImage(5);
		await usersApi.me().catch(() => undefined);

		expect(fetchSpy.mock.calls.length).toBeGreaterThanOrEqual(2);
		for (const [, init] of fetchSpy.mock.calls) expect(sentVersion(init)).toBe(INTERFACE_VERSION);
	});

	it('a multipart upload carries it', async () => {
		const fetchSpy = vi
			.spyOn(globalThis, 'fetch')
			.mockResolvedValue(json(200, { created: 0, rows: [] }));

		await importsApi.importList(new File(['a,b'], 'list.csv', { type: 'text/csv' }));

		expect(sentVersion(fetchSpy.mock.calls[0][1])).toBe(INTERFACE_VERSION);
	});

	it('a binary download through apiRequestBlob carries it', async () => {
		const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}'));

		await volumesApi.downloadCaptureManifest(3);

		expect(sentVersion(fetchSpy.mock.calls[0][1])).toBe(INTERFACE_VERSION);
	});

	it('the kiosk’s USB copy, sent to the backend’s loopback address, carries it', async () => {
		const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(200, { job_id: 'j' }));

		await quickScanApi.startUsbCopy('a'.repeat(32), 'sda1', 'http://localhost:8000');

		expect(String(fetchSpy.mock.calls[0][0])).toBe(
			`http://localhost:8000/quick-scan/sessions/${'a'.repeat(32)}/usb-copy`
		);
		expect(sentVersion(fetchSpy.mock.calls[0][1])).toBe(INTERFACE_VERSION);
	});

	it('the power request carries it', async () => {
		const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(200, { message: 'ok' }));

		await systemApi.powerControl('reboot');

		expect(sentVersion(fetchSpy.mock.calls[0][1])).toBe(INTERFACE_VERSION);
	});

	it('the sign-out request carries it', async () => {
		const fetchSpy = vi
			.spyOn(globalThis, 'fetch')
			.mockResolvedValue(new Response(null, { status: 204 }));

		await authApi.logout();

		const logout = fetchSpy.mock.calls.find(([url]) => String(url).endsWith('/auth/logout'));
		expect(logout).toBeDefined();
		expect(sentVersion(logout![1])).toBe(INTERFACE_VERSION);
	});
});

describe('the refusal of a page from another version', () => {
	it('is shown as its message, in both languages', async () => {
		const message =
			'This page is from an earlier version of Captua, and nothing was changed. ' +
			'Reload the page and try again. / ' +
			'Esta página es de una versión anterior de Captua, así que no se cambió nada. ' +
			'Recarga la página y vuelve a intentarlo.';
		vi.spyOn(globalThis, 'fetch').mockResolvedValue(
			json(400, { detail: { code: 'page_from_earlier_version', message } })
		);

		const error = await recordsApi.deleteImage(5).catch((e) => e);

		expect(error).toBeInstanceOf(ApiError);
		expect(error.message).toBe(message);
		expect((error as ApiError).detail).toMatchObject({ code: 'page_from_earlier_version' });
	});
});
