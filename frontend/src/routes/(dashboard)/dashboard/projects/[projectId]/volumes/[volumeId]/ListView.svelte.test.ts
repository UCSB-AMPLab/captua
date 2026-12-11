// The list keeps a local copy of its records for drag and drop and must
// follow the records prop when the page loads new ones. Each row's title
// column is the names of the files of the record's current images (the
// record's title for a record with no image); the row also says who
// captured them, and when, as a date and a time (NEH-224).
//
// Version: 0.5.0
import { describe, it, expect, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import type { Record as ApiRecord } from '$lib/api';
import { locale } from '$lib/i18n';
import { es } from '$lib/i18n/es';
import { formatApiDate } from '$lib/format-date';
import ListView from './ListView.svelte';

function makeRecord(id: number, title: string): ApiRecord {
	return {
		id,
		title,
		status: 'in_review',
		capture_mode: 'single',
		images: [
			{
				id: id * 10,
				record_id: id,
				filename: `img-${id}.jpg`,
				file_path: `/img-${id}.jpg`,
				format: 'jpg',
				is_current: true
			}
		]
	} as ApiRecord;
}

describe('ListView follows its records prop', () => {
	it('shows the records of a new prop value in place of the old ones', async () => {
		const screen = render(ListView, {
			records: [makeRecord(1, 'First record')],
			volumeId: 1,
			onRecordClick: vi.fn()
		});
		await expect.element(screen.getByText('img-1.jpg')).toBeVisible();

		await screen.rerender({ records: [makeRecord(2, 'Second record')] });

		await expect.element(screen.getByText('img-2.jpg')).toBeVisible();
		await expect.element(screen.getByText('img-1.jpg')).not.toBeInTheDocument();
	});
});

function pairRecord(): ApiRecord {
	const image = (id: number, role: string, filename: string, at: string) => ({
		id,
		record_id: 5,
		filename,
		file_path: `/${filename}`,
		format: 'CR2',
		role,
		uploaded_by: 'marta.g',
		created_at: at,
		is_current: true
	});
	return {
		id: 5,
		title: 'Folio 3',
		status: 'captured',
		capture_mode: 'dual',
		created_by: 'admin',
		created_at: '2026-11-01T09:00:00',
		images: [
			image(52, 'right', 'co-ahrb-aht-003-img_0007_c0.CR2', '2026-11-30T14:05:00'),
			image(51, 'left', 'co-ahrb-aht-003-img_0007_c1.CR2', '2026-11-30T14:05:00')
		]
	} as ApiRecord;
}

describe('ListView: the files, who captured them and when (NEH-224)', () => {
	it('gives the files of the current images as the title, the user who captured them, and the date and time', async () => {
		locale.set('es');
		const screen = render(ListView, {
			records: [pairRecord()],
			volumeId: 1,
			onRecordClick: vi.fn()
		});
		await vi.waitFor(() => expect(document.querySelector('.list-row')).not.toBeNull());
		const header = document.querySelector('.list-header')!.textContent ?? '';
		expect(header).toContain(es.vol_col_captured_at);
		const row = document.querySelector('.list-row')!;
		// The even/verso page (role left) first, as the thumbnails show them,
		// and nothing else in the title column: not the record's title.
		expect(row.querySelector('.row-title-cell')!.textContent?.trim()).toBe(
			'co-ahrb-aht-003-img_0007_c1.CR2 | co-ahrb-aht-003-img_0007_c0.CR2'
		);
		expect(screen.getByText('Folio 3').elements()).toHaveLength(0);
		expect(row.querySelector('.row-user')!.textContent?.trim()).toBe('marta.g');
		expect(row.querySelector('.row-date')!.textContent?.trim()).toBe(
			formatApiDate('2026-11-30T14:05:00', 'es', {
				day: '2-digit',
				month: '2-digit',
				year: 'numeric',
				hour: '2-digit',
				minute: '2-digit'
			})
		);
	});

	it('falls back to the record for a record with no image', async () => {
		locale.set('es');
		const record = { ...pairRecord(), images: [] } as ApiRecord;
		render(ListView, { records: [record], volumeId: 1, onRecordClick: vi.fn() });
		await vi.waitFor(() => expect(document.querySelector('.list-row')).not.toBeNull());
		const row = document.querySelector('.list-row')!;
		expect(row.querySelector('.row-title-cell')!.textContent?.trim()).toBe('Folio 3');
		expect(row.querySelector('.row-user')!.textContent?.trim()).toBe('admin');
		expect(row.querySelector('.row-date')!.textContent?.trim()).toBe(
			formatApiDate('2026-11-01T09:00:00', 'es', {
				day: '2-digit',
				month: '2-digit',
				year: 'numeric',
				hour: '2-digit',
				minute: '2-digit'
			})
		);
	});
});
