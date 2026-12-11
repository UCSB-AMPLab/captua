// The quick scan screen (NEH-354): who may open it, the camera set-up it
// needs, a capture sent again with its own id after no answer, and the
// volume by download, which removes the pictures only once the person
// confirms that the ZIP opened with all of them; Finish, which gives the
// cameras up, and a start refused while another person holds them or
// because a session is open already; a capture refused with a code is sent
// again under a new id. With quick scan switched off, a person who still
// has pictures collects them and is offered no way to take one (NEH-491).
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
import '../../app.css';
import QuickScanPage from './+page.svelte';

const SID = 'a'.repeat(32);

function json(body: unknown, status = 200) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

function image(seq: number) {
	return {
		seq,
		capture_no: 1,
		side: seq % 2 ? 'left' : 'right',
		size: 1000,
		has_thumbnail: false,
		created_at: '2026-12-04T15:00:00'
	};
}

function session(count: number, downloaded_at: string | null = null) {
	return {
		id: SID,
		started_at: '2026-12-04T15:00:00',
		last_activity_at: '2026-12-04T15:00:00',
		downloaded_at,
		finished_at: null as string | null,
		folder: 'quick-scan_20261204-100000',
		count,
		bytes: count * 1000,
		images: Array.from({ length: count }, (_, i) => image(i + 1))
	};
}

interface Backend {
	user: Record<string, unknown>;
	session: ReturnType<typeof session> | null;
	needsSetup?: boolean;
	capture?: (body: Record<string, unknown>) => Response | Promise<Response>;
	start?: () => Response;
	calls: { method: string; path: string; body: Record<string, unknown> | null }[];
}

function serve(backend: Backend) {
	authStore.setSession(backend.user as never);
	return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
		const url = new URL(
			typeof input === 'string' ? input : (input as Request).url,
			'http://localhost:8000'
		);
		const method = (init?.method ?? 'GET').toUpperCase();
		const body = init?.body ? JSON.parse(String(init.body)) : null;
		backend.calls.push({ method, path: url.pathname, body });
		const path = url.pathname;
		if (path === '/users/me') return json(backend.user);
		if (path === '/cameras/setup')
			return json({ needs_setup: backend.needsSetup === true, reasons: [], confirmed_pair: null });
		if (path === '/cameras/devices')
			return json([
				{ index: 0, role: 'left', role_confirmed: true, hardware_id: 'a' },
				{ index: 1, role: 'right', role_confirmed: true, hardware_id: 'b' }
			]);
		if (path === '/cameras/capabilities') return json({ continuous_preview: false });
		if (path === '/quick-scan/session' && method === 'GET')
			return json({ session: backend.session });
		if (path === '/quick-scan/session' && method === 'POST' && backend.start)
			return backend.start();
		if (path === '/quick-scan/session/finish' && backend.session) {
			backend.session = {
				...backend.session,
				finished_at: '2026-12-04T15:06:00'
			};
			return json(backend.session);
		}
		if (path === '/quick-scan/session' && method === 'POST') {
			backend.session = session(0);
			return json(backend.session, 201);
		}
		if (path === `/quick-scan/sessions/${SID}/capture`) return backend.capture!(body ?? {});
		if (path === `/quick-scan/sessions/${SID}/collected`) {
			backend.session = null;
			return json({ removed: 2 });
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

// The download link is followed by no navigation in the test: its own click handler still runs.
function blockLinks(event: MouseEvent) {
	if ((event.target as HTMLElement).closest('a')) event.preventDefault();
}

beforeEach(() => {
	localStorage.clear();
	locale.set('en');
	vi.mocked(goto).mockClear();
	document.addEventListener('click', blockLinks, true);
});
afterEach(() => {
	document.removeEventListener('click', blockLinks, true);
	vi.restoreAllMocks();
	authStore.clearSession();
});

describe('the quick scan screen', () => {
	it('sends an operator without quick scan and with no pictures on the unit to the overview', async () => {
		for (const held of [null, session(0)]) {
			vi.mocked(goto).mockClear();
			const backend: Backend = {
				user: { ...OPERATOR, quick_scan: false },
				session: held,
				calls: []
			};
			const spy = serve(backend);
			const screen = render(QuickScanPage);
			await expect.poll(() => vi.mocked(goto).mock.calls).toEqual([['/dashboard']]);
			// Only their own session is read: no camera, no start, no capture.
			expect(backend.calls.filter((c) => c.path !== '/users/me')).toEqual([
				{ method: 'GET', path: '/quick-scan/session', body: null }
			]);
			screen.unmount();
			spy.mockRestore();
		}
	});

	it('sends a reviewer to the overview whatever the switch says', async () => {
		const backend: Backend = {
			user: { ...OPERATOR, role: 'reviewer', quick_scan: true },
			session: null,
			calls: []
		};
		serve(backend);
		render(QuickScanPage);
		await expect.poll(() => vi.mocked(goto).mock.calls).toEqual([['/dashboard']]);
	});

	it('says the cameras need setting up and offers no capture while they do', async () => {
		serve({ user: OPERATOR, session: null, needsSetup: true, calls: [] });
		const screen = render(QuickScanPage);
		await expect.element(screen.getByText(en.qs_err_setup_needed)).toBeVisible();
		expect(screen.container.querySelector('.qs-capture')).toBeNull();
	});

	it('starts a session with the first picture and sends a capture with no answer again under its id', async () => {
		let attempt = 0;
		const backend: Backend = {
			user: OPERATOR,
			session: null,
			calls: [],
			capture: () => {
				attempt += 1;
				if (attempt === 1) throw new TypeError('Failed to fetch');
				backend.session = session(2);
				return json({ images: backend.session.images, session: backend.session });
			}
		};
		serve(backend);
		const screen = render(QuickScanPage);
		const take = screen.getByRole('button', { name: en.qs_capture });
		await take.click();
		await expect.element(screen.getByText(en.qs_err_other)).toBeVisible();
		await take.click();
		await expect.element(screen.getByRole('button', { name: en.qs_enlarge(2) })).toBeVisible();
		const captures = backend.calls.filter((c) => c.path.endsWith('/capture'));
		expect(captures).toHaveLength(2);
		expect(captures[0].body?.client_capture_id).toBeTruthy();
		expect(captures[1].body?.client_capture_id).toBe(captures[0].body?.client_capture_id);
		expect(captures[0].body?.cameras).toBe('both');
		expect(
			backend.calls.filter((c) => c.method === 'POST' && c.path === '/quick-scan/session')
		).toHaveLength(1);
	});

	it('asks whether the ZIP opened once the download is recorded, and removes the pictures on Yes', async () => {
		const backend: Backend = { user: OPERATOR, session: session(2), calls: [] };
		serve(backend);
		const screen = render(QuickScanPage);
		const download = screen.getByRole('link', { name: en.qs_download });
		await expect
			.element(download)
			.toHaveAttribute('href', expect.stringContaining(`/${SID}/download`));
		// Nothing is asked before the backend records the whole download.
		await download.click();
		expect(screen.container.textContent).not.toContain(en.qs_confirm_question(2));
		backend.session = session(2, '2026-12-04T15:05:00');
		const yes = screen.getByRole('button', { name: en.qs_confirm_yes(2) });
		await expect.element(yes, { timeout: 6000 }).toBeVisible();
		await expect.element(screen.getByText(en.qs_confirm_question(2))).toBeVisible();
		await expect.element(screen.getByRole('link', { name: en.qs_download_again })).toBeVisible();
		expect(backend.calls.some((c) => c.path.endsWith('/collected'))).toBe(false);
		await yes.click();
		await expect.element(screen.getByText(en.qs_removed(2))).toBeVisible();
		expect(
			backend.calls.filter((c) => c.method === 'POST' && c.path.endsWith('/collected'))
		).toHaveLength(1);
	});

	it('disables the download, the confirmation and Remove without collecting while a capture is pending', async () => {
		let release: (r: Response) => void = () => {};
		const backend: Backend = {
			user: OPERATOR,
			session: session(2, '2026-12-04T15:05:00'),
			calls: [],
			capture: () => new Promise<Response>((resolve) => (release = resolve))
		};
		serve(backend);
		const screen = render(QuickScanPage);
		const yes = screen.getByRole('button', { name: en.qs_confirm_yes(2) });
		await expect.element(yes).toBeEnabled();
		await screen.getByRole('button', { name: en.qs_capture }).click();
		await expect.element(yes).toBeDisabled();
		await expect.element(screen.getByRole('button', { name: en.qs_discard })).toBeDisabled();
		await expect.element(screen.getByRole('button', { name: en.qs_download_again })).toBeDisabled();
		backend.session = session(4);
		release(json({ images: backend.session.images, session: backend.session }));
		await expect.element(screen.getByRole('link', { name: en.qs_download })).toBeVisible();
		await expect.element(screen.getByRole('button', { name: en.qs_discard })).toBeEnabled();
	});

	it('gives the cameras up with Finish and keeps the pictures', async () => {
		const backend: Backend = { user: OPERATOR, session: session(2), calls: [] };
		serve(backend);
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.qs_finish }).click();
		await expect.element(screen.getByText(en.qs_finished)).toBeVisible();
		expect(screen.container.querySelector('.qs-finish')).toBeNull();
		await expect.element(screen.getByRole('button', { name: en.qs_enlarge(2) })).toBeVisible();
		expect(
			backend.calls.filter((c) => c.method === 'POST' && c.path === '/quick-scan/session/finish')
		).toHaveLength(1);
	});

	it('says who holds the cameras when the first picture cannot start a session', async () => {
		const until = '2026-12-04T15:10:00+00:00';
		const backend: Backend = {
			user: OPERATOR,
			session: null,
			calls: [],
			start: () =>
				json(
					{
						detail: { code: 'quick_scan_holds_cameras', message: 'x', username: 'otto', until }
					},
					409
				)
		};
		serve(backend);
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.qs_capture }).click();
		await expect.element(screen.getByText(en.qs_err_holds_cameras('otto'))).toBeVisible();
		expect(backend.calls.some((c) => c.path.endsWith('/capture'))).toBe(false);
	});

	it('reads a session opened elsewhere when the start is refused for it, and captures into it', async () => {
		const backend: Backend = {
			user: OPERATOR,
			session: null,
			calls: [],
			start: () => {
				backend.session = session(0);
				return json({ detail: { code: 'quick_scan_session_open', message: 'x' } }, 409);
			},
			capture: () => {
				backend.session = session(2);
				return json({ images: backend.session.images, session: backend.session });
			}
		};
		serve(backend);
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.qs_capture }).click();
		await expect.element(screen.getByRole('button', { name: en.qs_enlarge(2) })).toBeVisible();
		const sessionCalls = backend.calls
			.filter((c) => c.path === '/quick-scan/session' || c.path.endsWith('/capture'))
			.map((c) => `${c.method} ${c.path}`);
		expect(sessionCalls).toEqual([
			'GET /quick-scan/session',
			'POST /quick-scan/session',
			'GET /quick-scan/session',
			`POST /quick-scan/sessions/${SID}/capture`
		]);
	});

	it('sends the capture after a refusal with a code under a new id', async () => {
		let attempt = 0;
		const backend: Backend = {
			user: OPERATOR,
			session: session(0),
			calls: [],
			capture: () => {
				attempt += 1;
				if (attempt === 1)
					return json({ detail: { code: 'capture_in_progress', message: 'x' } }, 409);
				backend.session = session(2);
				return json({ images: backend.session.images, session: backend.session });
			}
		};
		serve(backend);
		const screen = render(QuickScanPage);
		const take = screen.getByRole('button', { name: en.qs_capture });
		await take.click();
		await expect
			.poll(() => backend.calls.filter((c) => c.path.endsWith('/capture')))
			.toHaveLength(1);
		await expect.element(take).toBeEnabled();
		await take.click();
		await expect.element(screen.getByRole('button', { name: en.qs_enlarge(2) })).toBeVisible();
		const captures = backend.calls.filter((c) => c.path.endsWith('/capture'));
		expect(captures).toHaveLength(2);
		expect(captures[1].body?.client_capture_id).toBeTruthy();
		expect(captures[1].body?.client_capture_id).not.toBe(captures[0].body?.client_capture_id);
	});
});

// NEH-491: quick scan switched off for a person who still has pictures on the unit.
describe('the quick scan screen with the switch off', () => {
	const SWITCHED_OFF = { ...OPERATOR, quick_scan: false };

	for (const role of ['operator', 'admin']) {
		it(`lets an ${role} collect their pictures and offers no way to take one`, async () => {
			const backend: Backend = {
				user: { ...SWITCHED_OFF, role },
				session: session(2),
				calls: []
			};
			serve(backend);
			const screen = render(QuickScanPage);
			await expect.element(screen.getByText(en.qs_switched_off)).toBeVisible();
			await expect.element(screen.getByRole('button', { name: en.qs_enlarge(2) })).toBeVisible();
			await expect
				.element(screen.getByRole('button', { name: en.qs_delete_picture(1) }))
				.toBeEnabled();
			await expect.element(screen.getByRole('link', { name: en.qs_download })).toBeVisible();
			await expect.element(screen.getByRole('button', { name: en.qs_discard })).toBeEnabled();
			expect(vi.mocked(goto)).not.toHaveBeenCalled();
			expect(screen.container.querySelector('.qs-capture')).toBeNull();
			expect(screen.container.querySelector('.qs-cameras')).toBeNull();
			expect(screen.container.querySelector('.qs-panes')).toBeNull();
			expect(screen.container.querySelector('.qs-finish')).toBeNull();
			// No request on load that the backend refuses, or that holds or reads a camera.
			expect(backend.calls.some((c) => c.path.startsWith('/cameras'))).toBe(false);
			expect(backend.calls.some((c) => c.method !== 'GET')).toBe(false);
		});
	}

	it('removes the pictures after a confirmed download', async () => {
		const backend: Backend = {
			user: SWITCHED_OFF,
			session: session(2, '2026-12-04T15:05:00'),
			calls: []
		};
		serve(backend);
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: en.qs_confirm_yes(2) }).click();
		await expect.element(screen.getByText(en.qs_removed(2))).toBeVisible();
		expect(
			backend.calls.filter((c) => c.method === 'POST' && c.path.endsWith('/collected'))
		).toHaveLength(1);
		// With nothing left there is still nothing to take pictures with.
		expect(screen.container.querySelector('.qs-capture')).toBeNull();
		expect(screen.container.textContent).not.toContain(en.qs_empty);
	});

	it('does not take a picture with the capture key', async () => {
		const backend: Backend = { user: SWITCHED_OFF, session: session(2), calls: [] };
		serve(backend);
		const screen = render(QuickScanPage);
		await expect.element(screen.getByRole('button', { name: en.qs_enlarge(2) })).toBeVisible();
		window.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', code: 'Space' }));
		window.dispatchEvent(new KeyboardEvent('keyup', { key: ' ', code: 'Space' }));
		await new Promise((r) => setTimeout(r, 100));
		expect(backend.calls.some((c) => c.method === 'POST')).toBe(false);
	});

	it('leaves the screen of a person with the switch on as it was', async () => {
		const backend: Backend = { user: OPERATOR, session: session(2), calls: [] };
		serve(backend);
		const screen = render(QuickScanPage);
		await expect.element(screen.getByRole('button', { name: en.qs_capture })).toBeVisible();
		await expect.element(screen.getByRole('button', { name: en.qs_finish })).toBeVisible();
		expect(screen.container.textContent).not.toContain(en.qs_switched_off);
		expect(backend.calls.some((c) => c.path === '/cameras/setup')).toBe(true);
	});
});
