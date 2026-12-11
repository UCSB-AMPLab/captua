// The BagIt export from the volume view leaves out the records Fisqua
// excluded (contract 1.6), as the backend's exported_records() does: a volume
// of approved records plus excluded ones goes to the backend, and one with a
// record still in review shows that record as the blocker and asks nothing.
// Also what the export dialog shows once the job is done or failed, and when
// the backend refuses the start, blockers included.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page } from 'vitest/browser';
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

import { ApiError, volumesApi, recordsApi, type Record as ApiRecord } from '$lib/api';
import { authStore, type AuthUser } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { es } from '$lib/i18n/es';
import { volumeTopbarContext, type VolumeTopbarSlot } from '$lib/volume-topbar';
import VolumePage from './+page.svelte';

const admin: AuthUser = { id: 1, username: 'admin', email: null, role: 'admin', is_active: true };

function rec(id: number, status: ApiRecord['status']): ApiRecord {
	return {
		id,
		title: `Folio ${id}`,
		status,
		sequence: id,
		volume_id: 7,
		capture_mode: 'single',
		images: [
			{
				id: 100 + id,
				record_id: id,
				filename: `f${id}.jpg`,
				file_path: '/x',
				format: 'jpg',
				is_current: true
			}
		]
	} as unknown as ApiRecord;
}

// A row of the list view, found by its title column, which shows the names
// of the record's files (NEH-224).
const listRow = (id: number) => page.getByText(`f${id}.jpg`);

let exportSpy: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
	locale.set('es');
	authStore.setSession(admin);
	vi.spyOn(recordsApi, 'getImageThumbnailUrl').mockReturnValue('');
	vi.spyOn(recordsApi, 'toRetakeSummary').mockResolvedValue({
		pendingRecords: 0,
		volumes: [],
		turn: { state: 'free', unlockedBy: null }
	});
	// The job never finishes here; the request is what is checked.
	exportSpy = vi.spyOn(volumesApi, 'exportBagit').mockReturnValue(new Promise(() => {}));
});
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
});

async function startExport(records: ApiRecord[]) {
	vi.spyOn(recordsApi, 'listAll').mockResolvedValue(records);
	const slot: VolumeTopbarSlot = { actions: null, reloadRecords: null };
	render(VolumePage, { context: volumeTopbarContext(slot) });
	await expect.element(listRow(2).first()).toBeInTheDocument();
	await page.getByRole('button', { name: es.vol_export }).click();
	await page.getByText(es.vol_bagit_option_title).click();
}

describe('BagIt export with excluded records', () => {
	it('sends a volume of approved records plus excluded ones to the backend', async () => {
		await startExport([rec(1, 'approved'), rec(2, 'excluded'), rec(3, 'approved')]);
		await expect.poll(() => exportSpy.mock.calls.length).toBe(1);
		expect(exportSpy).toHaveBeenCalledWith(7);
		await expect.element(page.getByText(es.vol_export_blocked_title)).not.toBeInTheDocument();
	});

	it('still shows a record in review as the blocker, and asks the backend nothing', async () => {
		await startExport([rec(1, 'approved'), rec(2, 'excluded'), rec(3, 'in_review')]);
		const dialog = page.getByRole('dialog');
		await expect.element(dialog.getByText(es.vol_export_blocked_title)).toBeInTheDocument();
		await expect.element(dialog.getByRole('button', { name: 'Folio 3' })).toBeInTheDocument();
		await expect.element(dialog.getByRole('button', { name: 'Folio 2' })).not.toBeInTheDocument();
		expect(exportSpy).not.toHaveBeenCalled();
	});
});

describe('the export job', () => {
	const job = (over: object) => ({ state: 'running', done: 0, total: 3, ...over });

	it('done: the dialog names the ZIP, after the state is read until it is done', async () => {
		exportSpy.mockResolvedValue({ job_id: 'j1' });
		const statusSpy = vi
			.spyOn(volumesApi, 'getExportStatus')
			.mockResolvedValueOnce(job({ done: 1 }) as never)
			.mockResolvedValue(job({ state: 'done', done: 3, zip_filename: 'co-x.zip' }) as never);
		await startExport([rec(1, 'approved'), rec(2, 'approved')]);
		await expect.element(page.getByText(es.vol_export_done)).toBeInTheDocument();
		await expect.element(page.getByText('co-x.zip')).toBeInTheDocument();
		expect(statusSpy).toHaveBeenCalledTimes(2);
		expect(statusSpy).toHaveBeenCalledWith(7, 'j1');
	});

	it('failed: the dialog shows the job error', async () => {
		exportSpy.mockResolvedValue({ job_id: 'j1' });
		vi.spyOn(volumesApi, 'getExportStatus').mockResolvedValue(
			job({ state: 'failed', error: 'Disk full' }) as never
		);
		await startExport([rec(1, 'approved'), rec(2, 'approved')]);
		await expect.element(page.getByText(es.vol_err_export)).toBeInTheDocument();
		await expect.element(page.getByText('Disk full')).toBeInTheDocument();
	});

	it('failed with no error: the generic line', async () => {
		exportSpy.mockResolvedValue({ job_id: 'j1' });
		vi.spyOn(volumesApi, 'getExportStatus').mockResolvedValue(
			job({ state: 'failed', error: null }) as never
		);
		await startExport([rec(1, 'approved'), rec(2, 'approved')]);
		// The title, and the same line as the message.
		await expect
			.poll(() => page.getByText(es.vol_err_export, { exact: true }).elements())
			.toHaveLength(2);
	});

	it('a start refused with blocking records: the records are read again and the blockers shown', async () => {
		exportSpy.mockRejectedValue(
			new ApiError('blocked', { blocking_record_ids: [2] }, 422) as never
		);
		await startExport([rec(1, 'approved'), rec(2, 'approved')]);
		await expect.element(page.getByText(es.vol_export_blocked_title)).toBeInTheDocument();
		expect(vi.mocked(recordsApi.listAll).mock.calls.length).toBeGreaterThanOrEqual(2);
		await expect.element(page.getByText(es.vol_export_done)).not.toBeInTheDocument();
	});

	it('a start that fails otherwise: its message', async () => {
		exportSpy.mockRejectedValue(new ApiError('Export busy', 'Export busy', 409) as never);
		await startExport([rec(1, 'approved'), rec(2, 'approved')]);
		await expect.element(page.getByText(es.vol_err_export)).toBeInTheDocument();
		await expect.element(page.getByText('Export busy')).toBeInTheDocument();
	});
});
