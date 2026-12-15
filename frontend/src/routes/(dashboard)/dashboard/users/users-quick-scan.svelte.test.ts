// The Users list's Quick scan column (NEH-354): a switch on each
// administrator's and operator's row, none on a reviewer's or the testing
// account's. A change is sent at once; a refused change is undone and said.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import '../../../../app.css';
import UsersPage from './+page.svelte';

const base = {
	email: null,
	is_active: true,
	created_at: '2026-01-01T00:00:00Z',
	last_login_at: null
};
const users = [
	{ ...base, id: 3, username: 'jefa', role: 'admin', quick_scan: false },
	{ ...base, id: 4, username: 'ana', role: 'operator', quick_scan: true },
	{ ...base, id: 5, username: 'rita', role: 'reviewer', quick_scan: false },
	{ ...base, id: 6, username: 'pruebas', role: 'testing', quick_scan: false }
];

let patches: { path: string; body: unknown }[] = [];
let refuse = false;

beforeEach(() => {
	locale.set('en');
	patches = [];
	refuse = false;
	authStore.setSession({ id: 3, username: 'jefa', email: null, role: 'admin', is_active: true });
	vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
		const url = new URL(
			typeof input === 'string' ? input : (input as Request).url,
			'http://localhost:8000'
		);
		if (init?.method === 'PATCH') {
			const body = JSON.parse(String(init.body));
			patches.push({ path: url.pathname, body });
			if (refuse) {
				return new Response(
					JSON.stringify({ detail: { code: 'quick_scan_not_for_role', message: 'x' } }),
					{ status: 422, headers: { 'Content-Type': 'application/json' } }
				);
			}
			const id = Number(url.pathname.split('/')[3]);
			const user = { ...users.find((u) => u.id === id), quick_scan: body.enabled };
			return new Response(JSON.stringify(user), {
				status: 200,
				headers: { 'Content-Type': 'application/json' }
			});
		}
		const body = url.pathname === '/auth/users' ? users : null;
		return new Response(JSON.stringify(body), {
			status: 200,
			headers: { 'Content-Type': 'application/json' }
		});
	});
});
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
});

describe('the Quick scan column', () => {
	it('has a switch for administrators and operators only, showing each one as stored', async () => {
		const screen = render(UsersPage);
		await expect
			.element(screen.getByRole('switch', { name: en.users_quick_scan_for('ana') }))
			.toBeChecked();
		await expect
			.element(screen.getByRole('switch', { name: en.users_quick_scan_for('jefa') }))
			.not.toBeChecked();
		expect(screen.container.querySelectorAll('[role="switch"]')).toHaveLength(2);
		const headers = [...screen.container.querySelectorAll('thead th')].map((th) =>
			th.textContent?.trim()
		);
		expect(headers).toContain(en.users_col_quick_scan);
	});

	it("sends a change at once, and shows the administrator's own switch in the session", async () => {
		const screen = render(UsersPage);
		const own = screen.getByRole('switch', { name: en.users_quick_scan_for('jefa') });
		await expect.element(own).toBeInTheDocument();
		// The switch is drawn by its label; the input itself takes no space.
		(own.element().closest('label') as HTMLElement).click();
		await expect.poll(() => authStore.getUser()?.quick_scan).toBe(true);
		await expect.element(own).toBeChecked();
		expect(patches).toEqual([{ path: '/auth/users/3/quick-scan', body: { enabled: true } }]);
	});

	it('undoes a refused change and says so', async () => {
		refuse = true;
		const screen = render(UsersPage);
		const ana = screen.getByRole('switch', { name: en.users_quick_scan_for('ana') });
		await expect.element(ana).toBeInTheDocument();
		(ana.element().closest('label') as HTMLElement).click();
		await expect.element(screen.getByText(en.users_err_quick_scan)).toBeVisible();
		await expect.element(ana).toBeChecked();
		expect(patches).toEqual([{ path: '/auth/users/4/quick-scan', body: { enabled: false } }]);
	});
});
