// The users list shows each account's last successful sign-in in its own
// column (NEH-226), as a date and time in the interface language, from the
// backend's `last_login_at`; an account that has never signed in shows that
// it never has. The Status column keeps meaning enabled or disabled.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page } from 'vitest/browser';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { authStore } from '$lib/stores/auth';
import { locale, type Locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { es } from '$lib/i18n/es';
import { formatApiDate } from '$lib/format-date';
import '../../../../app.css';
import UsersPage from './+page.svelte';

const SIGNED_IN = '2026-11-30T14:05:00';

const users = [
	{
		id: 3,
		username: 'jefa',
		email: null,
		role: 'admin',
		is_active: true,
		created_at: '2026-01-01T00:00:00Z',
		last_login_at: SIGNED_IN
	},
	{
		id: 4,
		username: 'ana',
		email: null,
		role: 'operator',
		is_active: true,
		created_at: '2026-01-01T00:00:00Z',
		last_login_at: null
	}
];

beforeEach(() => {
	authStore.setSession({ id: 3, username: 'jefa', email: null, role: 'admin', is_active: true });
	vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
		const url = new URL(
			typeof input === 'string' ? input : (input as Request).url,
			'http://localhost:8000'
		);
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

const LOCALES: [Locale, typeof en][] = [
	['en', en],
	['es', es]
];

function cellOf(name: string): string {
	const row = [...document.querySelectorAll('tr.table-row')].find(
		(r) => r.querySelector('.user-fullname')?.textContent?.trim() === name
	) as HTMLElement;
	return (row.querySelector('.last-sign-in') as HTMLElement).textContent?.trim() ?? '';
}

describe('the last sign-in column', () => {
	for (const [lang, msgs] of LOCALES) {
		it(`shows when each account last signed in, or that it never has (${lang})`, async () => {
			locale.set(lang);
			render(UsersPage);
			await expect.element(page.getByText('ana', { exact: true })).toBeVisible();

			const headers = [...document.querySelectorAll('th')].map((th) => th.textContent?.trim());
			expect(headers).toContain(msgs.users_col_last_sign_in);
			expect(cellOf('jefa')).toBe(
				formatApiDate(SIGNED_IN, lang, {
					day: '2-digit',
					month: 'short',
					year: 'numeric',
					hour: '2-digit',
					minute: '2-digit'
				})
			);
			expect(cellOf('ana')).toBe(msgs.users_never_signed_in);
		});
	}
});
