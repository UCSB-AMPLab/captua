// The delete dialog of the Users page says how many quick-scan pictures
// nobody collected the person has on the unit, and in how many quick scans
// (NEH-354), read from the administrator's list when the dialog opens; with
// none, or when the list cannot be read, it says nothing about them.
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
import '../../../../app.css';
import UsersPage from './+page.svelte';

const users = [
	{
		id: 3,
		username: 'jefa',
		email: null,
		role: 'admin',
		is_active: true,
		created_at: '2026-01-01T00:00:00Z'
	},
	{
		id: 4,
		username: 'ana',
		email: null,
		role: 'operator',
		is_active: true,
		created_at: '2026-01-01T00:00:00Z'
	},
	{
		id: 5,
		username: 'otto',
		email: null,
		role: 'operator',
		is_active: true,
		created_at: '2026-01-01T00:00:00Z'
	}
];

function row(id: string, ownerId: number | null, owner: string, count: number) {
	return {
		id,
		owner_id: ownerId,
		owner_username: owner,
		started_at: '2026-12-01T10:00:00',
		last_capture_at: '2026-12-01T10:05:00',
		downloaded_at: null,
		state: 'open',
		count,
		bytes: count * 1000,
		expires_at: '2026-12-08T10:05:00',
		expires_after: 'capture',
		time_zone: 'America/Bogota'
	};
}

function json(body: unknown, status = 200) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

let sessions: () => Response;

beforeEach(() => {
	locale.set('en');
	sessions = () =>
		json({
			sessions: [row('a'.repeat(32), 4, 'ana', 7), row('b'.repeat(32), null, 'old', 2)],
			count: 9,
			bytes: 9000,
			time_zone: 'America/Bogota'
		});
	authStore.setSession({ id: 3, username: 'jefa', email: null, role: 'admin', is_active: true });
	vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
		const url = new URL(
			typeof input === 'string' ? input : (input as Request).url,
			'http://localhost:8000'
		);
		if (url.pathname === '/auth/users') return json(users);
		if (url.pathname === '/quick-scan/sessions') return sessions();
		return json(null);
	});
});
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
});

function rowOf(name: string) {
	return [...document.querySelectorAll('tr.table-row')].find(
		(r) => r.querySelector('.user-fullname')?.textContent?.trim() === name
	) as HTMLElement;
}

async function openDelete(name: string, msgs: typeof en) {
	render(UsersPage);
	await expect.element(page.getByText(name, { exact: true })).toBeVisible();
	(rowOf(name).querySelector('.btn-actions') as HTMLElement).click();
	const item = page.getByRole('button', { name: msgs.common_delete });
	await expect.element(item).toBeInTheDocument();
	(item.element() as HTMLButtonElement).click();
	await expect.element(page.getByRole('dialog')).toBeVisible();
}

const LOCALES: [Locale, typeof en][] = [
	['en', en],
	['es', es]
];

describe('the delete dialog', () => {
	for (const [lang, msgs] of LOCALES) {
		it(`counts the person's uncollected quick-scan pictures (${lang})`, async () => {
			locale.set(lang);
			await openDelete('ana', msgs);
			await expect.element(page.getByText(msgs.users_delete_quick_scan(7, 1))).toBeVisible();
		});
	}

	it('says nothing about quick scans for a person with none', async () => {
		await openDelete('otto', en);
		await expect.element(page.getByRole('button', { name: en.users_delete_btn })).toBeVisible();
		expect(document.querySelector('[data-delete-quick-scan]')).toBeNull();
	});

	it('says nothing about quick scans when the list cannot be read', async () => {
		sessions = () => json({ detail: 'error' }, 500);
		await openDelete('ana', en);
		await expect.element(page.getByRole('button', { name: en.users_delete_btn })).toBeVisible();
		expect(document.querySelector('[data-delete-quick-scan]')).toBeNull();
	});
});
