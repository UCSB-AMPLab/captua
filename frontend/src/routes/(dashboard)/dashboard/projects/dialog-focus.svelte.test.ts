// NEH-433: the project dialogs take the keyboard focus when they open from
// the keyboard and give it back on close. New project starts in its Name
// field and returns to New project. Edit and Delete are chosen in a row's
// menu, which closes when they open, so they return the focus to that
// row's actions button.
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
import { resetUnit } from '$lib/unit-mode';
import { recordRequests } from '$lib/test-support/testing-routes';
import ProjectsPage from './+page.svelte';

const alpha = { id: 1, name: 'Alpha', created_at: '2026-11-01T00:00:00' };

beforeEach(() => {
	locale.set('en');
	resetUnit();
	authStore.setSession({ id: 1, username: 'admin1', email: null, role: 'admin', is_active: true });
	recordRequests({ 'GET /projects/': [alpha] });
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

describe('projects page: the dialogs and the keyboard focus', () => {
	it('New project starts in the Name field and gives the focus back to New project', async () => {
		render(ProjectsPage);
		const open = page.getByRole('button', { name: en.proj_new });
		await press(open);
		const dialog = page.getByRole('dialog');
		await expect.element(dialog.getByPlaceholder(en.proj_ph_name)).toHaveFocus();
		await press(dialog.getByRole('button', { name: en.common_cancel }));
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(open).toHaveFocus();
	});

	it("Edit starts in the Name field and gives the focus back to the row's actions button", async () => {
		render(ProjectsPage);
		await expect.element(page.getByText('Alpha')).toBeVisible();
		const actions = page.getByTitle(en.common_actions);
		await press(actions);
		await press(page.getByRole('button', { name: en.common_edit }));
		const dialog = page.getByRole('dialog');
		await expect.element(dialog.getByPlaceholder(en.proj_ph_name)).toHaveFocus();
		await press(dialog.getByRole('button', { name: en.common_cancel }));
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(actions).toHaveFocus();
	});

	it("Delete opens with the focus inside and gives it back to the row's actions button on Escape", async () => {
		render(ProjectsPage);
		await expect.element(page.getByText('Alpha')).toBeVisible();
		const actions = page.getByTitle(en.common_actions);
		await press(actions);
		await press(page.getByRole('button', { name: en.common_delete }));
		const dialog = page.getByRole('dialog');
		await expect.element(dialog).toBeVisible();
		await expect.poll(() => dialog.element().contains(document.activeElement)).toBe(true);
		await userEvent.keyboard('{Escape}');
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(actions).toHaveFocus();
	});
});
