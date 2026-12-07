// Collecting quick-scan pictures (NEH-354, slice 4): which ways the screen
// offers, decided by whether the backend, asked directly, counts this
// browser as the unit's own screen; the copy to a USB drive on the unit,
// with the pictures removed only when the backend says it removed them; a
// copy that removed nothing or failed; and the steps and addresses for
// collecting on another device. A quick-scan-only account on the unit's
// screen sends no request it is not admitted to. A person whose quick scan
// is switched off, whose session cannot be read, is told so and offered a
// new try, and is not sent away (NEH-491).
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { goto } from '$app/navigation';
import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { recordRequests } from '$lib/test-support/testing-routes';
import '../../app.css';
import QuickScanPage from './+page.svelte';

const SID = 'a'.repeat(32);
const JOB = 'j'.repeat(32);
const FOLDER = 'quick-scan_20261204-100000';

function json(body: unknown, status = 200) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

function session(count: number, downloaded_at: string | null = null) {
	return {
		id: SID,
		started_at: '2026-12-04T15:00:00',
		last_activity_at: '2026-12-04T15:00:00',
		downloaded_at,
		finished_at: '2026-12-04T15:06:00' as string | null,
		folder: FOLDER,
		count,
		bytes: count * 1000,
		images: Array.from({ length: count }, (_, i) => ({
			seq: i + 1,
			capture_no: 1,
			side: i % 2 ? 'left' : 'right',
			size: 1000,
			has_thumbnail: false,
			created_at: '2026-12-04T15:00:00'
		}))
	};
}

const STICK = { name: 'sda1', label: 'STICK', size: 16e9, fstype: 'vfat', free_bytes: null };

function copyStatus(over: Record<string, unknown> = {}) {
	return {
		job_id: JOB,
		state: 'done',
		done: 2,
		total: 2,
		bytes_done: 2000,
		bytes_total: 2000,
		error: null,
		folder: FOLDER,
		drive: 'STICK',
		unmounted: true,
		verified: true,
		removed: 2,
		kept: null,
		...over
	};
}

const NETWORK = {
	hostname: 'captua-02',
	wifiDevice: null,
	permissions: { scan: false, control: false, modify: false },
	interfaces: [
		{ device: 'eth0', type: 'ethernet', state: 'connected', ipv4: ['192.168.10.42/24'] },
		{ device: 'wlan0', type: 'wifi', state: 'disconnected', ipv4: ['10.0.0.9/24'] }
	],
	problems: []
};

interface Backend {
	user: Record<string, unknown>;
	session: ReturnType<typeof session> | null;
	local: boolean;
	status?: Record<string, unknown>;
	refuseStart?: boolean;
	// How many reads of GET /quick-scan/session fail (the network drops) before one is answered.
	sessionFailures?: number;
	calls: { method: string; path: string; raw: string; body: Record<string, unknown> | null }[];
}

function serve(backend: Backend) {
	authStore.setSession(backend.user as never);
	return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
		const raw = typeof input === 'string' ? input : (input as Request).url;
		const url = new URL(raw, 'http://localhost:8000');
		const method = (init?.method ?? 'GET').toUpperCase();
		const body = init?.body ? JSON.parse(String(init.body)) : null;
		backend.calls.push({ method, path: url.pathname, raw, body });
		const path = url.pathname;
		if (path === '/auth/setup/status')
			return backend.local ? json({ local: true, needs_setup: false }) : json({}, 404);
		if (path === '/users/me') return json(backend.user);
		if (path === '/cameras/setup')
			return json({ needs_setup: false, reasons: [], confirmed_pair: null });
		if (path === '/cameras/devices') return json([]);
		if (path === '/cameras/capabilities') return json({ continuous_preview: false });
		if (path === '/network/status') return json(NETWORK);
		if (path === '/quick-scan/session' && (backend.sessionFailures ?? 0) > 0) {
			backend.sessionFailures = (backend.sessionFailures ?? 0) - 1;
			throw new TypeError('Failed to fetch');
		}
		if (path === '/quick-scan/session') return json({ session: backend.session });
		if (path === '/quick-scan/usb-drives')
			return json({ drives: [STICK], active: null, busy: false });
		if (path === `/quick-scan/sessions/${SID}/usb-copy` && backend.refuseStart)
			return json({ detail: { code: 'quick_scan_usb_unit_only', message: 'x' } }, 403);
		if (path === `/quick-scan/sessions/${SID}/usb-copy`) return json({ job_id: JOB }, 202);
		if (path === `/quick-scan/sessions/${SID}/usb-copy/status/${JOB}`) {
			const st = backend.status ?? copyStatus();
			if (st.removed !== null) backend.session = null;
			return json(st);
		}
		return json({ detail: 'not found' }, 404);
	});
}

const OPERATOR = {
	id: 4,
	username: 'ana',
	email: null,
	role: 'operator',
	is_active: true,
	quick_scan: true
};

beforeEach(() => {
	localStorage.clear();
	locale.set('en');
});
afterEach(() => {
	vi.mocked(goto).mockClear();
	vi.useRealTimers();
	vi.restoreAllMocks();
	authStore.clearSession();
});

describe('where the person is', () => {
	it('offers the download only on another device', async () => {
		serve({ user: OPERATOR, session: session(2), local: false, calls: [] });
		const screen = render(QuickScanPage);
		await expect.element(screen.getByRole('link', { name: en.qs_download })).toBeVisible();
		expect(screen.container.querySelector('.qs-copy-usb')).toBeNull();
		expect(screen.container.querySelector('.qs-collect-elsewhere')).toBeNull();
	});

	it('offers the USB copy and collecting elsewhere on the unit, and no download', async () => {
		const backend: Backend = { user: OPERATOR, session: session(2), local: true, calls: [] };
		serve(backend);
		const screen = render(QuickScanPage);
		await expect.element(screen.getByRole('button', { name: en.qs_copy_usb })).toBeVisible();
		await expect
			.element(screen.getByRole('button', { name: en.qs_collect_elsewhere }))
			.toBeVisible();
		expect(screen.container.querySelector(`a[href*="/download"]`)).toBeNull();
		const status = backend.calls.find((c) => c.path === '/auth/setup/status');
		expect(status?.method).toBe('GET');
	});

	it('offers a person whose quick scan is switched off the USB copy and collecting elsewhere on the unit (NEH-491)', async () => {
		const backend: Backend = {
			user: { ...OPERATOR, quick_scan: false },
			session: session(2),
			local: true,
			calls: []
		};
		serve(backend);
		const screen = render(QuickScanPage);
		await expect.element(screen.getByRole('button', { name: en.qs_copy_usb })).toBeVisible();
		await expect
			.element(screen.getByRole('button', { name: en.qs_collect_elsewhere }))
			.toBeVisible();
		expect(screen.container.querySelector('.qs-capture')).toBeNull();
		await screen.getByRole('button', { name: en.qs_copy_usb }).click();
		await screen.getByRole('button', { name: en.testing_usb_start, exact: true }).click();
		await expect.element(screen.getByText(en.qs_usb_removed(2))).toBeVisible();
		expect(backend.calls.some((c) => c.path.startsWith('/cameras'))).toBe(false);
	});

	it('still asks for the confirmation of a download made elsewhere, without Download again', async () => {
		serve({
			user: OPERATOR,
			session: session(2, '2026-12-04T15:05:00'),
			local: true,
			calls: []
		});
		const screen = render(QuickScanPage);
		await expect.element(screen.getByRole('button', { name: en.qs_confirm_yes(2) })).toBeVisible();
		await expect.element(screen.getByRole('button', { name: en.qs_copy_usb })).toBeVisible();
		expect(screen.container.querySelector(`a[href*="/download"]`)).toBeNull();
		expect(screen.container.textContent).not.toContain(en.qs_download_again);
	});
});

describe('the copy to a USB drive', () => {
	it('copies, says the pictures were checked and removed, and ends the session', async () => {
		const backend: Backend = { user: OPERATOR, session: session(2), local: true, calls: [] };
		serve(backend);
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.qs_copy_usb }).click();
		await screen.getByRole('button', { name: en.testing_usb_start, exact: true }).click();
		await expect.element(screen.getByText(en.qs_usb_done(2, FOLDER))).toBeVisible();
		await expect.element(screen.getByText(en.qs_usb_removed(2))).toBeVisible();
		await expect.element(screen.getByText(en.testing_usb_safe)).toBeVisible();
		const start = backend.calls.find((c) => c.path === `/quick-scan/sessions/${SID}/usb-copy`);
		expect(start?.method).toBe('POST');
		expect(start?.body).toEqual({ device: 'sda1' });
		// The drive list and the start go to the backend's loopback address (directBackendBase).
		const origin = `http://${window.location.hostname}:8000`;
		expect(start?.raw).toBe(`${origin}/quick-scan/sessions/${SID}/usb-copy`);
		const list = backend.calls.find((c) => c.path === '/quick-scan/usb-drives');
		expect(list?.raw).toBe(`${origin}/quick-scan/usb-drives`);
		await screen.getByRole('button', { name: en.common_close }).click();
		await expect.element(screen.getByText(en.qs_removed(2))).toBeVisible();
		expect(screen.container.querySelector('.qs-copy-usb')).toBeNull();
	});

	it('says nothing was removed when pictures changed during the copy, and reads the session again', async () => {
		const backend: Backend = {
			user: OPERATOR,
			session: session(2),
			local: true,
			status: copyStatus({ removed: null, kept: 'quick_scan_changed_during_copy' }),
			calls: []
		};
		serve(backend);
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.qs_copy_usb }).click();
		await screen.getByRole('button', { name: en.testing_usb_start, exact: true }).click();
		await expect.element(screen.getByText(en.qs_usb_kept_changed)).toBeVisible();
		expect(screen.container.textContent).not.toContain(en.qs_usb_removed(2));
		await expect
			.poll(() => backend.calls.filter((c) => c.path === '/quick-scan/session').length)
			.toBe(2);
		await screen.getByRole('button', { name: en.common_close }).click();
		await expect.element(screen.getByRole('button', { name: en.qs_copy_usb })).toBeVisible();
	});

	it('says the copy is made at the unit when the backend refuses a request that is not local', async () => {
		serve({ user: OPERATOR, session: session(2), local: true, refuseStart: true, calls: [] });
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.qs_copy_usb }).click();
		await screen.getByRole('button', { name: en.testing_usb_start, exact: true }).click();
		await expect.element(screen.getByText(en.qs_usb_err_unit_only)).toBeVisible();
	});

	it.each([
		['usb_unmount', en.qs_usb_err_unmount],
		['usb_verify', en.qs_usb_err_verify],
		['usb_read', en.qs_usb_err_read],
		['usb_full', en.qs_usb_err_full],
		['usb_exists', en.qs_usb_err_exists],
		['usb_unverifiable', en.qs_usb_err_unverifiable]
	])('shows the message for a copy that failed with %s', async (code, text) => {
		serve({
			user: OPERATOR,
			session: session(2),
			local: true,
			status: copyStatus({ state: 'failed', error: code, removed: null, verified: false }),
			calls: []
		});
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.qs_copy_usb }).click();
		await screen.getByRole('button', { name: en.testing_usb_start, exact: true }).click();
		await expect.element(screen.getByText(text)).toBeVisible();
		await screen.getByRole('button', { name: en.common_close }).click();
		await expect.element(screen.getByRole('button', { name: en.qs_enlarge(2) })).toBeVisible();
	});
});

describe('a failed read of the session of a person whose quick scan is switched off (NEH-491)', () => {
	const SWITCHED_OFF = { ...OPERATOR, quick_scan: false };

	it('says the session could not be read, stays, and shows the pictures after a new try', async () => {
		const backend: Backend = {
			user: SWITCHED_OFF,
			session: session(2),
			local: true,
			sessionFailures: 1,
			calls: []
		};
		serve(backend);
		const screen = render(QuickScanPage);
		await expect.element(screen.getByRole('alert')).toHaveTextContent(en.qs_err_other);
		expect(goto).not.toHaveBeenCalled();
		expect(screen.container.querySelector('.qs-capture')).toBeNull();
		expect(backend.calls.some((c) => c.path.startsWith('/cameras'))).toBe(false);

		await screen.getByRole('button', { name: en.common_retry }).click();
		await expect.element(screen.getByRole('button', { name: en.qs_copy_usb })).toBeVisible();
		await expect.element(screen.getByText(en.qs_switched_off)).toBeVisible();
		expect(screen.container.textContent).not.toContain(en.qs_err_other);
		expect(goto).not.toHaveBeenCalled();
	});

	it('sends the person to the overview when the new try finds no pictures', async () => {
		serve({ user: SWITCHED_OFF, session: null, local: true, sessionFailures: 1, calls: [] });
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.common_retry }).click();
		await expect.poll(() => vi.mocked(goto).mock.calls).toEqual([['/dashboard']]);
	});

	it('keeps the error and the new try while the read keeps failing', async () => {
		serve({ user: SWITCHED_OFF, session: session(2), local: true, sessionFailures: 2, calls: [] });
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.common_retry }).click();
		await expect.element(screen.getByRole('alert')).toHaveTextContent(en.qs_err_other);
		await expect.element(screen.getByRole('button', { name: en.common_retry })).toBeVisible();
		expect(goto).not.toHaveBeenCalled();
	});
});

describe('collecting on another device', () => {
	it("shows the steps and the unit's addresses", async () => {
		serve({ user: OPERATOR, session: session(2), local: true, calls: [] });
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.qs_collect_elsewhere }).click();
		await expect.element(screen.getByText(en.qs_elsewhere_step_sign_in)).toBeVisible();
		await expect.element(screen.getByText('http://captua-02.local')).toBeVisible();
		await expect.element(screen.getByText('http://192.168.10.42')).toBeVisible();
		expect(screen.container.textContent).not.toContain('10.0.0.9');
	});
});

describe('a quick-scan-only account on the unit', () => {
	it('copies to a USB drive and reads the addresses with admitted requests only', async () => {
		authStore.setSession({
			id: 9,
			username: 'vera',
			email: null,
			role: 'quick_scan',
			is_active: true,
			quick_scan: false
		} as never);
		let current: ReturnType<typeof session> | null = session(2);
		const rec = recordRequests(
			{
				'GET /auth/setup/status': { local: true, needs_setup: false },
				'GET /users/me': {
					id: 9,
					username: 'vera',
					email: null,
					role: 'quick_scan',
					is_active: true,
					quick_scan: false
				},
				'GET /system/unit': {
					mode: 'offline',
					projectsEnabled: false,
					projectsShown: false,
					captureKey: null
				},
				'GET /cameras/setup': { needs_setup: false, reasons: [], confirmed_pair: null },
				'GET /cameras/devices': [],
				'GET /cameras/capabilities': { continuous_preview: false },
				'GET /network/status': NETWORK,
				'GET /quick-scan/session': () => ({ session: current }),
				'GET /quick-scan/usb-drives': { drives: [STICK], active: null, busy: false },
				'POST /quick-scan/sessions/{session_id}/usb-copy': { job_id: JOB },
				'GET /quick-scan/sessions/{session_id}/usb-copy/status/{job_id}': () => {
					current = null;
					return copyStatus();
				}
			} as never,
			'quick_scan'
		);
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.qs_collect_elsewhere }).click();
		await expect.element(screen.getByText('http://captua-02.local')).toBeVisible();
		await screen.getByRole('button', { name: en.common_close }).click();
		await screen.getByRole('button', { name: en.qs_copy_usb }).click();
		await screen.getByRole('button', { name: en.testing_usb_start, exact: true }).click();
		await expect.element(screen.getByText(en.qs_usb_removed(2))).toBeVisible();
		expect(rec.refused).toEqual([]);
	});
});
