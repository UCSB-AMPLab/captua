// NEH-433: the project page's dialogs take the keyboard focus when they open
// from the keyboard and give it back on close. New volume starts in its Name
// field. Edit and Delete are chosen in a volume row's menu, which closes when
// they open, so they return the focus to that row's actions button.
//
// Version: 0.4.1
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent, type Locator } from 'vitest/browser';
import { readable } from 'svelte/store';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/stores', () => ({
	page: readable({
		params: { projectId: '1' },
		url: new URL('http://localhost/dashboard/projects/1')
	})
}));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { projectMembersApi, usersApi } from '$lib/api';
import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { resetUnit } from '$lib/unit-mode';
import { recordRequests } from '$lib/test-support/testing-routes';
import ProjectPage from './+page.svelte';

const vol = {
	id: 11,
	name: 'Tomo 1',
	project_id: 1,
	created_at: '2026-11-01T00:00:00',
	record_count: 0,
	filename_stem: 'co-x-001'
};

beforeEach(() => {
	locale.set('en');
	resetUnit();
	authStore.setSession({ id: 1, username: 'admin1', email: null, role: 'admin', is_active: true });
	recordRequests({
		'GET /system/unit': {
			mode: 'backup',
			projectsEnabled: true,
			projectsShown: true,
			defaultProjectId: 1,
			prerequisites: { backup: [], fisqua: [] },
			keptVolumes: []
		},
		'GET /projects/{project_id}': { id: 1, name: 'Rionegro', created_at: '2026-11-01T00:00:00' },
		'GET /collections/': [vol],
		'GET /records/count': { count: 0 }
	} as never);
	vi.spyOn(projectMembersApi, 'list').mockResolvedValue([]);
	vi.spyOn(usersApi, 'list').mockResolvedValue([]);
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

describe('project page: the dialogs and the keyboard focus', () => {
	it('Collaborators opens with the focus inside and gives it back on Escape', async () => {
		render(ProjectPage);
		const open = page.getByRole('button', { name: en.pd_members });
		await press(open);
		const dialog = page.getByRole('dialog');
		await expect.element(dialog).toBeVisible();
		await expect.poll(() => dialog.element().contains(document.activeElement)).toBe(true);
		await userEvent.keyboard('{Escape}');
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(open).toHaveFocus();
	});

	it('New volume starts in the Name field and gives the focus back to New volume', async () => {
		render(ProjectPage);
		await expect.element(page.getByText('Tomo 1')).toBeVisible();
		const open = page.getByRole('button', { name: en.pd_new_collection });
		await press(open);
		const dialog = page.getByRole('dialog');
		await expect.element(dialog.getByPlaceholder(en.pd_ph_title)).toHaveFocus();
		await press(dialog.getByRole('button', { name: en.common_cancel }));
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(open).toHaveFocus();
	});

	it("Edit starts in the Name field and gives the focus back to the row's actions button", async () => {
		render(ProjectPage);
		await expect.element(page.getByText('Tomo 1')).toBeVisible();
		const actions = page.getByTitle(en.common_actions);
		await press(actions);
		await press(page.getByRole('button', { name: en.common_edit }));
		const dialog = page.getByRole('dialog');
		await expect.element(dialog.getByPlaceholder(en.pd_ph_title)).toHaveFocus();
		await press(dialog.getByRole('button', { name: en.common_cancel }));
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(actions).toHaveFocus();
	});

	it("Delete opens with the focus inside and gives it back to the row's actions button on Escape", async () => {
		render(ProjectPage);
		await expect.element(page.getByText('Tomo 1')).toBeVisible();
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
