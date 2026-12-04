// Settings > Storage: the offsite copy of the image files, its status, and
// "Copy now" (POST /system/offsite/upload-run), which starts a run of the
// upload schedule at once. The status is `images` of GET
// /system/catalogue-backup, shaped as unit_upload_summary in
// app/core/image_upload.py; the refusals are the route's 409 codes.
//
// Version: 0.4.1
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { ApiError, systemApi, type CatalogueBackupStatus } from '$lib/api';
import { locale } from '$lib/i18n';
import { es } from '$lib/i18n/es';
import OffsiteUploadNow from './OffsiteUploadNow.svelte';

function status(images: Record<string, unknown> = {}): CatalogueBackupStatus {
	return {
		enabled: true,
		mode_allows: true,
		last_verified_at: null,
		object: null,
		detail: null,
		held: false,
		hold_file: '/data/offsite-hold',
		images: {
			enabled: true,
			mode_allows: true,
			tenant: 'ahr',
			misconfigured: null,
			volumes: 2,
			volumes_received: 1,
			total: 10,
			verified: 6,
			pending: 4,
			refused: 0,
			last_verified_at: null,
			last_run: null,
			running: false,
			held: false,
			hold_file: '/data/offsite-hold',
			...images
		}
	} as unknown as CatalogueBackupStatus;
}

function refusal(code: string) {
	return new ApiError('refused', { code, message: code }, 409);
}

describe('Settings > Storage: copy the image files offsite now', () => {
	let backupSpy: ReturnType<typeof vi.spyOn>;

	beforeEach(() => {
		locale.set('es');
	});
	afterEach(() => {
		vi.restoreAllMocks();
	});

	function renderWith(images: Record<string, unknown> = {}) {
		backupSpy = vi.spyOn(systemApi, 'getCatalogueBackup').mockResolvedValue(status(images));
		return render(OffsiteUploadNow);
	}

	it('shows the status of the copy and starts a run when pressed', async () => {
		const start = vi.spyOn(systemApi, 'startOffsiteUpload').mockResolvedValue({ status: 'started' });
		const screen = renderWith();
		await expect.element(screen.getByText(es.config_upload_now_title)).toBeVisible();
		await expect.element(screen.getByText(es.offsite_unit_files(6, 10, 4))).toBeVisible();
		const button = screen.getByRole('button', { name: es.config_upload_now_button });
		await expect.element(button).toBeEnabled();
		await button.click();
		expect(start).toHaveBeenCalledTimes(1);
		await expect.element(screen.getByText(es.config_upload_now_started)).toBeVisible();
	});

	it('says a run is going and offers no second one', async () => {
		const start = vi.spyOn(systemApi, 'startOffsiteUpload');
		const screen = renderWith({ running: true });
		await expect.element(screen.getByText(es.config_upload_now_running)).toBeVisible();
		await expect
			.element(screen.getByRole('button', { name: es.config_upload_now_button }))
			.toBeDisabled();
		expect(start).not.toHaveBeenCalled();
	});

	it('offers nothing when the mode keeps the files on the unit', async () => {
		const screen = renderWith({ mode_allows: false });
		await expect.element(screen.getByText(es.offsite_unit_mode_off)).toBeVisible();
		await expect
			.element(screen.getByRole('button', { name: es.config_upload_now_button }))
			.toBeDisabled();
	});

	it('offers nothing while the hold is in place', async () => {
		const screen = renderWith({ held: true });
		await expect.element(screen.getByText(es.config_upload_now_held)).toBeVisible();
		await expect
			.element(screen.getByRole('button', { name: es.config_upload_now_button }))
			.toBeDisabled();
	});

	for (const [code, key] of [
		['upload_running', 'config_upload_now_running'],
		['off_in_this_mode', 'offsite_unit_mode_off'],
		['offsite_held', 'config_upload_now_held'],
		['offsite_not_configured', 'offsite_unit_off'],
		['upload_not_scheduled', 'config_upload_now_not_scheduled']
	] as const) {
		it(`says why when the backend refuses with ${code}`, async () => {
			vi.spyOn(systemApi, 'startOffsiteUpload').mockRejectedValue(refusal(code));
			const screen = renderWith();
			await screen.getByRole('button', { name: es.config_upload_now_button }).click();
			await expect.element(screen.getByRole('alert')).toHaveTextContent(es[key]);
		});
	}

	it('says the copy could not be started when the request fails otherwise', async () => {
		vi.spyOn(systemApi, 'startOffsiteUpload').mockRejectedValue(new Error('network'));
		const screen = renderWith();
		await screen.getByRole('button', { name: es.config_upload_now_button }).click();
		await expect.element(screen.getByRole('alert')).toHaveTextContent(es.config_upload_now_error);
	});
});
