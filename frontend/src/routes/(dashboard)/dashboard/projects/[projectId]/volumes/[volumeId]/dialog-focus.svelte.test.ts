// NEH-433: the volume page's dialogs take the keyboard focus when they open
// from the keyboard and give it back on close. Each one here is opened from
// the toolbar's Export: the chooser, and through it the export, the list of
// records that block it, the image ZIP and the capture manifest. A record
// opened from the list of blockers, and the notice of a failed delete in it,
// give the focus back to Export too, since the control that opened each of
// them has gone with the dialog it was in.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent, type Locator } from 'vitest/browser';
import { readable } from 'svelte/store';
import '../../../../../../../app.css';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/stores', () => ({
	page: readable({
		params: { projectId: '1', volumeId: '7' },
		data: { volumeName: 'Tomo 55' },
		url: new URL('http://localhost/dashboard/projects/1/volumes/7')
	})
}));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { volumesApi, recordsApi, type Record as ApiRecord } from '$lib/api';
import { authStore, type AuthUser } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { volumeTopbarContext, type VolumeTopbarSlot } from '$lib/volume-topbar';
import VolumePage from './+page.svelte';

const admin: AuthUser = { id: 1, username: 'admin', email: null, role: 'admin', is_active: true };

function records(status: string): ApiRecord[] {
	return [1, 2].map(
		(id) =>
			({
				id,
				title: `Folio ${id}`,
				status,
				sequence: id,
				capture_mode: 'single',
				images: [{ id: 100 + id, is_current: true, format: 'jpg', filename: `f${id}.jpg` }]
			}) as unknown as ApiRecord
	);
}

// A row of the list view, found by its title column, which shows the names
// of the record's files (NEH-224).
const listRow = (id: number) => page.getByText(`f${id}.jpg`);

beforeEach(() => {
	locale.set('en');
	authStore.setSession(admin);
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

async function mount(status: string) {
	vi.spyOn(recordsApi, 'listAll').mockResolvedValue(records(status));
	const slot: VolumeTopbarSlot = { actions: null, reloadRecords: null };
	render(VolumePage, { context: volumeTopbarContext(slot) });
	await expect.element(listRow(2).first()).toBeInTheDocument();
	return page.getByRole('button', { name: en.vol_export });
}

async function chooseInChooser(exportButton: Locator, title: string) {
	await press(exportButton);
	const option = page
		.getByRole('dialog')
		.getByRole('button', { name: new RegExp(title.replace(/[()]/g, '\\$&')) });
	await expect.element(option).toBeVisible();
	await press(option);
}

const inDialog = (dialog: Locator) => dialog.element().contains(document.activeElement);

describe('volume page: the dialogs and the keyboard focus', () => {
	it('the chooser opens with the focus on its first option and gives it back to Export', async () => {
		const exportButton = await mount('in_review');
		await press(exportButton);
		const dialog = page.getByRole('dialog');
		await expect
			.element(
				dialog.getByRole('button', {
					name: new RegExp(en.vol_bagit_option_title.replace(/[()]/g, '\\$&'))
				})
			)
			.toHaveFocus();
		await userEvent.keyboard('{Escape}');
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(exportButton).toHaveFocus();
	});

	it('the blockers, a record opened from them, and a failed delete there all return to Export', async () => {
		const exportButton = await mount('captured');
		vi.spyOn(recordsApi, 'delete').mockRejectedValue(new Error('refused'));
		await chooseInChooser(exportButton, en.vol_bagit_option_title);
		const blockers = page.getByRole('dialog');
		await expect.element(blockers).toHaveTextContent(en.vol_export_blocked_title);
		await expect.poll(() => inDialog(blockers)).toBe(true);

		// A record from the list: the list closes and the record opens.
		await press(blockers.getByRole('button', { name: 'Folio 1' }));
		const viewer = page.getByRole('dialog', { name: 'Folio 1' });
		await expect.element(viewer).toBeVisible();
		await expect.poll(() => inDialog(viewer)).toBe(true);
		await userEvent.keyboard('{Escape}');
		await expect.element(viewer).not.toBeInTheDocument();
		await expect.element(exportButton).toHaveFocus();

		// Again, and delete it: the delete fails and its notice replaces the record.
		await chooseInChooser(exportButton, en.vol_bagit_option_title);
		await press(page.getByRole('dialog').getByRole('button', { name: 'Folio 1' }));
		await press(viewer.getByRole('button', { name: en.common_delete }));
		await press(viewer.getByRole('button', { name: en.common_delete }));
		const notice = page.getByRole('dialog');
		await expect.element(notice).toHaveTextContent(en.vol_delete_record_error_title);
		await expect.poll(() => inDialog(notice)).toBe(true);
		await userEvent.keyboard('{Escape}');
		await expect.element(notice).not.toBeInTheDocument();
		await expect.element(exportButton).toHaveFocus();
	});

	it('the export opens with the focus inside and gives it back to Export', async () => {
		const exportButton = await mount('approved');
		vi.spyOn(volumesApi, 'exportBagit').mockRejectedValue(new Error('disk full'));
		await chooseInChooser(exportButton, en.vol_bagit_option_title);
		const dialog = page.getByRole('dialog');
		await expect.element(dialog).toHaveTextContent(en.vol_err_export);
		await expect.poll(() => inDialog(dialog)).toBe(true);
		await userEvent.keyboard('{Escape}');
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(exportButton).toHaveFocus();
	});

	it('the image ZIP opens with the focus inside and gives it back to Export', async () => {
		const exportButton = await mount('captured');
		await chooseInChooser(exportButton, en.vol_images_option_title);
		const dialog = page.getByRole('dialog');
		await expect.element(dialog).toHaveTextContent(en.vol_zip_error);
		await expect.poll(() => inDialog(dialog)).toBe(true);
		await userEvent.keyboard('{Escape}');
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(exportButton).toHaveFocus();
	});

	it('the capture manifest opens with the focus inside and gives it back to Export', async () => {
		const exportButton = await mount('captured');
		vi.spyOn(volumesApi, 'downloadCaptureManifest').mockRejectedValue(new Error('down'));
		await chooseInChooser(exportButton, en.vol_manifest_option_title);
		const dialog = page.getByRole('dialog');
		await expect.element(dialog).toBeVisible();
		await expect.poll(() => inDialog(dialog)).toBe(true);
		await userEvent.keyboard('{Escape}');
		await expect.element(dialog).not.toBeInTheDocument();
		await expect.element(exportButton).toHaveFocus();
	});
});
