// Quick-scan-only accounts (NEH-354): the role `quick_scan` opens the quick
// scan screen and the sign-in pages only. Whatever address it opens, the
// root layout renders nothing of another page and sends it to /quick-scan,
// and the dashboard layout shows no navigation; the quick scan screen has
// no link back to the overview, but the language and the account menu,
// with no Shut down or Restart; every request the screen sends is to a route
// the backend admits the account to. The Users page offers the role, and
// says that an operator made one leaves Fisqua's operators, on a unit
// paired with Fisqua only.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { createRawSnippet } from 'svelte';
import type { Writable } from 'svelte/store';

const nav = vi.hoisted(() => ({ page: null as unknown as Writable<{ url: URL }> }));

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/stores', async () => {
	const { writable } = await import('svelte/store');
	nav.page = writable({ url: new URL('http://localhost/quick-scan') });
	return { page: nav.page };
});
vi.mock('$env/dynamic/public', () => ({ env: {} }));
// A language chosen reloads the page; the test frame is not reloaded.
vi.mock('$lib/language-switch', () => ({ switchLanguage: vi.fn() }));

import { goto } from '$app/navigation';
import { switchLanguage } from '$lib/language-switch';
import { authStore, isUserRole, readInitialUser } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { recordRequests, json } from '$lib/test-support/testing-routes';
import {
	canCapture,
	canQuickScan,
	canSaveCameraSetup,
	hasPowerControl,
	homeFor,
	opensPage,
	pairedWithFisqua,
	resetUnit,
	setsVolumeCodes,
	takesPartInWorkflow,
	unitState
} from '$lib/unit-mode';
import { get } from 'svelte/store';
import '../../app.css';
import RootLayout from '../+layout.svelte';
import DashboardLayout from '../(dashboard)/+layout.svelte';
import QuickScanPage from './+page.svelte';
import UsersPage from '../(dashboard)/dashboard/users/+page.svelte';
import { load as volumeLoad } from '../(dashboard)/dashboard/projects/[projectId]/collections/[collectionId]/+layout';

const VISITOR = {
	id: 7,
	username: 'vera',
	email: null,
	role: 'quick_scan' as const,
	is_active: true,
	quick_scan: false
};

const children = createRawSnippet(() => ({ render: () => '<p>the page</p>' }));

function at(path: string) {
	nav.page.set({ url: new URL(`http://localhost${path}`) });
}

beforeEach(() => {
	localStorage.clear();
	locale.set('en');
	vi.mocked(goto).mockClear();
	at('/quick-scan');
});
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
});

describe('the role', () => {
	it('is a role the frontend knows, so a restored session keeps it', () => {
		expect(isUserRole('quick_scan')).toBe(true);
		localStorage.setItem('auth_user', JSON.stringify(VISITOR));
		expect(readInitialUser()?.role).toBe('quick_scan');
	});

	it('quick scans without a switch, and is offered nothing else', () => {
		expect(canQuickScan(VISITOR)).toBe(true);
		expect(homeFor(VISITOR)).toBe('/quick-scan');
		expect(homeFor({ role: 'operator' })).toBe('/dashboard');
		for (const gate of [canCapture, canSaveCameraSetup, takesPartInWorkflow, setsVolumeCodes]) {
			expect(gate('quick_scan')).toBe(false);
		}
		expect(hasPowerControl('quick_scan')).toBe(false);
		expect(hasPowerControl('operator')).toBe(true);
		expect(hasPowerControl('testing')).toBe(true);
	});

	it('opens the quick scan screen and the sign-in pages only', () => {
		for (const path of ['/quick-scan', '/login', '/setup', '/welcome', '/credits']) {
			expect(opensPage('quick_scan', path)).toBe(true);
		}
		for (const path of [
			'/',
			'/dashboard',
			'/dashboard/projects',
			'/dashboard/volumes',
			'/dashboard/config',
			'/dashboard/users',
			'/dashboard/projects/1/collections/2',
			'/live-preview',
			'/quick-scanner'
		]) {
			expect(opensPage('quick_scan', path)).toBe(false);
			expect(opensPage('operator', path)).toBe(true);
		}
	});
});

describe('the root layout', () => {
	for (const path of [
		'/dashboard',
		'/dashboard/projects/1',
		'/dashboard/volumes',
		'/dashboard/config',
		'/dashboard/users',
		'/dashboard/projects/1/collections/2',
		'/live-preview'
	]) {
		it(`renders nothing of ${path} for the account and sends it to /quick-scan`, async () => {
			vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(null));
			authStore.setSession(VISITOR);
			at(path);
			const screen = render(RootLayout, { props: { children, data: { locale: 'en' } } });
			await expect
				.poll(() => vi.mocked(goto).mock.calls)
				.toEqual([['/quick-scan', { replaceState: true }]]);
			expect(screen.container.textContent).not.toContain('the page');
		});
	}

	it('renders the quick scan screen for the account', async () => {
		vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(null));
		authStore.setSession(VISITOR);
		const screen = render(RootLayout, { props: { children, data: { locale: 'en' } } });
		await expect.element(screen.getByText('the page')).toBeVisible();
		expect(goto).not.toHaveBeenCalled();
	});

	it('renders every page for an operator', async () => {
		vi.spyOn(globalThis, 'fetch').mockResolvedValue(json(null));
		authStore.setSession({ ...VISITOR, role: 'operator' });
		at('/dashboard/projects');
		const screen = render(RootLayout, { props: { children, data: { locale: 'en' } } });
		await expect.element(screen.getByText('the page')).toBeVisible();
	});
});

describe('the dashboard layout', () => {
	it('shows the account no navigation and sends it to /quick-scan', async () => {
		vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) =>
			json(String(input).endsWith('/users/me') ? VISITOR : null)
		);
		authStore.setSession(VISITOR);
		at('/dashboard');
		const screen = render(DashboardLayout, { children });
		await expect.poll(() => vi.mocked(goto).mock.calls).toContainEqual(['/quick-scan']);
		expect(screen.container.querySelector('.s-nav')).toBeNull();
		expect(screen.container.textContent).not.toContain('the page');
	});
});

describe('the quick scan screen for the account', () => {
	function serveVisitor() {
		authStore.setSession(VISITOR);
		return recordRequests(
			{
				'GET /users/me': VISITOR,
				'GET /quick-scan/session': { session: null },
				'GET /cameras/setup': { needs_setup: false },
				'GET /cameras/capabilities': { continuous_preview: false },
				// The account's whole answer (app.api.system.get_unit).
				'GET /system/unit': {
					mode: 'offline',
					projectsEnabled: false,
					projectsShown: false,
					captureKey: { key: 'b', ctrl: false, alt: false, meta: false, shift: false }
				},
				'GET /cameras/devices': [
					{ index: 0, role: 'left', role_confirmed: true, not_answering: false },
					{ index: 1, role: 'right', role_confirmed: true, not_answering: false }
				]
			},
			'quick_scan'
		);
	}

	it('has no link back, but the language and the account menu, with no power control', async () => {
		const recorded = serveVisitor();
		const screen = render(QuickScanPage);
		await expect.element(screen.getByRole('group', { name: en.qs_language })).toBeVisible();
		expect(screen.container.querySelector('a[href="/dashboard"]')).toBeNull();
		expect(goto).not.toHaveBeenCalled();
		await screen.getByRole('button', { name: en.qs_account }).click();
		await expect.element(screen.getByRole('menuitem', { name: en.nav_logout })).toBeVisible();
		await expect
			.element(screen.getByRole('menuitem', { name: en.account_password_action }))
			.toBeVisible();
		expect(screen.getByRole('menuitem', { name: en.config_shutdown_label }).query()).toBeNull();
		expect(screen.getByRole('menuitem', { name: en.config_reboot_label }).query()).toBeNull();
		expect(screen.getByRole('menuitem', { name: en.nav_help }).query()).toBeNull();
		await expect.poll(() => recorded.to('GET /system/unit').length).toBe(1);
		expect(recorded.refused).toEqual([]);
	});

	it("takes the unit's capture key from the account's answer", async () => {
		resetUnit();
		const recorded = serveVisitor();
		render(QuickScanPage);
		await expect
			.poll(() => get(unitState)?.captureKey)
			.toEqual({ key: 'b', ctrl: false, alt: false, meta: false, shift: false });
		expect(recorded.refused).toEqual([]);
	});

	it('stores a language chosen in the header with the account', async () => {
		const recorded = serveVisitor();
		const screen = render(QuickScanPage);
		await screen.getByRole('button', { name: 'Español' }).click();
		await expect
			.poll(() => recorded.to('PUT /users/me/language').map((r) => r.body))
			.toEqual([{ language: 'es' }]);
		await expect.poll(() => vi.mocked(switchLanguage).mock.calls).toEqual([['es']]);
		expect(recorded.refused).toEqual([]);
	});

	it('keeps the link back for an operator with quick scan', async () => {
		const operator = { ...VISITOR, role: 'operator' as const, quick_scan: true };
		authStore.setSession(operator);
		// The quick-scan-only account's routes are the ones this screen reads.
		recordRequests(
			{ 'GET /users/me': operator, 'GET /quick-scan/session': { session: null } },
			'quick_scan'
		);
		const screen = render(QuickScanPage);
		await expect.element(screen.getByRole('link', { name: en.qs_back })).toBeVisible();
		expect(screen.getByRole('group', { name: en.qs_language }).query()).toBeNull();
	});
});

describe('the Users page', () => {
	const ADMIN = { id: 3, username: 'jefa', email: null, role: 'admin' as const, is_active: true };
	const people = [
		{ id: 1, username: 'ana', email: null, role: 'operator', is_active: true, quick_scan: true },
		{ id: 4, username: 'luis', email: null, role: 'reviewer', is_active: true, quick_scan: false },
		{
			id: 7,
			username: 'vera',
			email: null,
			role: 'quick_scan',
			is_active: true,
			quick_scan: false
		},
		{ ...ADMIN, quick_scan: false }
	].map((u) => ({ ...u, created_at: '2026-01-01T00:00:00Z' }));

	// The unit's state: paired with Fisqua unless `paired` is false.
	function unitBody(paired: boolean) {
		return {
			mode: paired ? 'fisqua' : 'offline',
			projectsEnabled: true,
			projectsShown: true,
			defaultProjectId: null,
			prerequisites: { backup: [], fisqua: paired ? [] : ['fisqua_not_configured'] },
			keptVolumes: []
		};
	}

	function unitState(paired: boolean) {
		return { ...unitBody(paired), keptVolumes: [] } as unknown as Parameters<
			typeof pairedWithFisqua
		>[0];
	}

	function serveUsers(paired = true) {
		resetUnit();
		authStore.setSession(ADMIN);
		const sent: { method: string; path: string; body: unknown }[] = [];
		vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
			const url = new URL(String(input), 'http://localhost:8000');
			const method = (init?.method ?? 'GET').toUpperCase();
			sent.push({
				method,
				path: url.pathname,
				body: init?.body ? JSON.parse(String(init.body)) : null
			});
			if (url.pathname === '/auth/users') return json(people);
			if (url.pathname === '/system/unit') return json(unitBody(paired));
			if (url.pathname.endsWith('/role')) return json({ ...people[0], role: 'quick_scan' });
			return json(null);
		});
		return sent;
	}

	function rowOf(name: string): HTMLElement {
		return [...document.querySelectorAll('tr.table-row')].find(
			(r) => r.querySelector('.user-fullname')?.textContent?.trim() === name
		) as HTMLElement;
	}

	async function editRow(screen: ReturnType<typeof render>, name: string) {
		await expect.element(screen.getByText(name, { exact: true })).toBeVisible();
		(rowOf(name).querySelector('.btn-actions') as HTMLButtonElement).click();
		const item = screen.getByRole('button', { name: en.common_edit, exact: true });
		await expect.element(item).toBeInTheDocument();
		(item.element() as HTMLButtonElement).click();
		await expect.element(screen.getByRole('dialog')).toBeVisible();
	}

	it('shows the role on the account row and offers no switch for it', async () => {
		serveUsers();
		const screen = render(UsersPage);
		await expect.element(screen.getByText('vera', { exact: true })).toBeVisible();
		const row = rowOf('vera');
		expect(row.querySelector('.role-badge')?.textContent?.trim()).toBe(en.role_quick_scan);
		expect(row.querySelector('[role="switch"]')).toBeNull();
		expect(rowOf('ana').querySelector('[role="switch"]')).not.toBeNull();
	});

	it('offers the role, and says an operator made one leaves Fisqua, then sends the role', async () => {
		const sent = serveUsers();
		const screen = render(UsersPage);
		await editRow(screen, 'ana');
		await screen.getByRole('button', { name: new RegExp(en.role_quick_scan) }).click();
		await expect.element(screen.getByText(en.users_quick_scan_only_not_operator)).toBeVisible();
		await screen.getByRole('button', { name: en.common_save_changes }).click();
		await expect
			.poll(() => sent.filter((s) => s.method === 'PATCH').map((s) => [s.path, s.body]))
			.toEqual([['/auth/users/1/role', { role: 'quick_scan' }]]);
	});

	it('reads the unit as paired with Fisqua when its configuration has Fisqua', () => {
		expect(pairedWithFisqua(null)).toBe(false);
		expect(pairedWithFisqua(unitState(true))).toBe(true);
		expect(pairedWithFisqua(unitState(false))).toBe(false);
	});

	it('says nothing about Fisqua on a unit not paired with it', async () => {
		serveUsers(false);
		const screen = render(UsersPage);
		await editRow(screen, 'ana');
		await screen.getByRole('button', { name: new RegExp(en.role_quick_scan) }).click();
		await expect
			.element(screen.getByRole('button', { name: en.common_save_changes }))
			.toBeVisible();
		expect(screen.getByText(en.users_quick_scan_only_not_operator).query()).toBeNull();
	});

	it('says nothing about Fisqua for a reviewer made one', async () => {
		serveUsers();
		const screen = render(UsersPage);
		await editRow(screen, 'luis');
		await screen.getByRole('button', { name: new RegExp(en.role_quick_scan) }).click();
		expect(screen.getByText(en.users_quick_scan_only_not_operator).query()).toBeNull();
	});
});

describe("the volume page's load", () => {
	const VOLUME_URL = 'http://localhost/dashboard/projects/1/collections/2';

	function loadVolume() {
		return volumeLoad({
			params: { projectId: '1', collectionId: '2' },
			url: new URL(VOLUME_URL)
		} as never) as Promise<{ projectName: string; collectionName: string }>;
	}

	it('sends no request for the account, which may not open the page', async () => {
		authStore.setSession(VISITOR);
		const recorded = recordRequests({}, 'quick_scan');
		const data = await loadVolume();
		expect(recorded.requests).toEqual([]);
		expect(data.projectName).toBe('—');
		expect(data.collectionName).toBe('—');
	});

	it('reads the project and the volume for an operator', async () => {
		authStore.setSession({ ...VISITOR, role: 'operator' });
		const recorded = recordRequests({
			'GET /projects/{project_id}': { id: 1, name: 'Rionegro' },
			'GET /collections/{collection_id}': { id: 2, name: 'Tomo 1' }
		});
		const data = await loadVolume();
		expect(recorded.requests.map((r) => r.path).sort()).toEqual(
			['/collections/2', '/projects/1'].sort()
		);
		expect(data.projectName).toBe('Rionegro');
	});
});
