// NEH-433: the Users page dialogs take the keyboard focus when they open
// from the keyboard and give it back on close. Create user starts in the
// Username field and returns to New User. Edit and Delete are chosen in a
// row's menu, which closes when they open, so they return the focus to that
// row's actions button. Edit starts on the account status for another
// user's account, and on Cancel for one's own, whose role and status are
// disabled.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent, type Locator } from 'vitest/browser';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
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
	}
];

beforeEach(() => {
	locale.set('en');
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

async function press(locator: Locator, key = '{Enter}') {
	await expect.element(locator).toBeVisible();
	(locator.element() as HTMLElement).focus();
	await userEvent.keyboard(key);
}

function actionsOf(name: string): HTMLElement {
	const row = [...document.querySelectorAll('tr.table-row')].find(
		(r) => r.querySelector('.user-fullname')?.textContent?.trim() === name
	) as HTMLElement;
	return row.querySelector('.btn-actions') as HTMLElement;
}

async function openRowMenu(name: string): Promise<HTMLElement> {
	render(UsersPage);
	await expect.element(page.getByText(name, { exact: true })).toBeVisible();
	const actions = actionsOf(name);
	actions.focus();
	await userEvent.keyboard('{Enter}');
	await expect.element(page.getByRole('button', { name: en.common_edit })).toBeVisible();
	return actions;
}

describe('users page: the dialogs and the keyboard focus', () => {
	it('Create user starts in the Username field and gives the focus back to New User', async () => {
		render(UsersPage);
		const open = page.getByRole('button', { name: en.users_new });
		await press(open);
		const dialog = page.getByRole('dialog');
		await expect.element(dialog.getByPlaceholder(en.users_ph_username)).toHaveFocus();
		await press(dialog.getByRole('button', { name: en.common_cancel }));
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(open).toHaveFocus();
	});

	it("Edit starts on the account status and gives the focus back to the row's actions button", async () => {
		const actions = await openRowMenu('ana');
		await press(page.getByRole('button', { name: en.common_edit }));
		const dialog = page.getByRole('dialog');
		await expect
			.element(dialog.getByRole('button', { name: en.users_status_active }))
			.toHaveFocus();
		await press(dialog.getByRole('button', { name: en.common_cancel }));
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.poll(() => document.activeElement).toBe(actions);
	});

	it('Edit of one’s own account starts on Cancel, since role and status are disabled', async () => {
		const actions = await openRowMenu('jefa');
		await press(page.getByRole('button', { name: en.common_edit }));
		const dialog = page.getByRole('dialog');
		await expect.element(dialog.getByRole('button', { name: en.common_cancel })).toHaveFocus();
		await press(dialog.getByRole('button', { name: en.common_cancel }));
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.poll(() => document.activeElement).toBe(actions);
	});

	it("Delete opens with the focus inside and gives it back to the row's actions button on Escape", async () => {
		const actions = await openRowMenu('ana');
		await press(page.getByRole('button', { name: en.common_delete }));
		const dialog = page.getByRole('dialog');
		await expect.element(dialog).toBeVisible();
		await expect.poll(() => dialog.element().contains(document.activeElement)).toBe(true);
		await userEvent.keyboard('{Escape}');
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.poll(() => document.activeElement).toBe(actions);
	});
});
