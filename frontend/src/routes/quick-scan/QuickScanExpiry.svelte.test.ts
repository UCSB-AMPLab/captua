// Until when Captua keeps the quick-scan pictures nobody collects (NEH-354):
// 7 days after the last picture, with the line about the 24 hours after a
// download; after a download that was not confirmed, 24 hours after it. The
// date is in the unit's time zone with no zone name.
//
// Version: 0.5.0
import { afterEach, describe, expect, it } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page } from 'vitest/browser';

import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { es } from '$lib/i18n/es';
import { unitDate } from '$lib/quick-scan';
import type { QuickScanSession } from '$lib/api';
import QuickScanExpiry from './QuickScanExpiry.svelte';

function session(extra: Partial<QuickScanSession> = {}): QuickScanSession {
	return {
		id: 'a'.repeat(32),
		started_at: '2026-12-01T10:00:00',
		last_activity_at: '2026-12-01T10:05:00',
		last_capture_at: '2026-12-01T10:05:00',
		downloaded_at: null,
		finished_at: null,
		folder: 'quick-scan_20261201-050000',
		count: 2,
		bytes: 2000,
		images: [],
		expires_at: '2026-12-08T10:05:00',
		expires_after: 'capture',
		time_zone: 'America/Bogota',
		...extra
	};
}

afterEach(() => locale.set('en'));

describe('QuickScanExpiry', () => {
	for (const [lang, msgs] of [
		['en', en],
		['es', es]
	] as const) {
		it(`gives the 7 days' date and the 24 hours after a download (${lang})`, async () => {
			locale.set(lang);
			render(QuickScanExpiry, { session: session() });
			const date = unitDate('2026-12-08T10:05:00', 'America/Bogota', lang);
			await expect.element(page.getByText(msgs.qs_expires(date))).toBeVisible();
			await expect.element(page.getByText(msgs.qs_expires_note)).toBeVisible();
			expect(date).not.toMatch(/GMT|COT|UTC|-05/);
		});

		it(`gives the date 24 hours after an unconfirmed download (${lang})`, async () => {
			locale.set(lang);
			render(QuickScanExpiry, {
				session: session({
					downloaded_at: '2026-12-04T09:00:00',
					expires_at: '2026-12-05T09:00:00',
					expires_after: 'download'
				})
			});
			const date = unitDate('2026-12-05T09:00:00', 'America/Bogota', lang);
			await expect.element(page.getByText(msgs.qs_expires_download(date))).toBeVisible();
			expect(document.body.textContent).not.toContain(msgs.qs_expires_note);
		});
	}
});

describe('the date inside the Spanish sentence', () => {
	it('reads with no capital on the weekday and no article of its own after "hasta el"', () => {
		const date = unitDate('2026-12-12T15:05:00', 'America/Bogota', 'es');
		expect(date).toMatch(/^[a-záéíóú]/);
		expect(date).not.toMatch(/^(el|la) /);
		const text = es.qs_expires(date);
		expect(text).toContain(`hasta el ${date}`);
		expect(text).not.toMatch(/hasta el (el|la) /);
		expect(text).toContain('sábado');
	});

	it('says in both languages that the hours while the unit is off do not count', () => {
		expect(en.qs_expires_note).toBe(
			'When you download them, Captua keeps them for at least 24 hours so you can confirm that you have them. Hours while the unit is off do not count.'
		);
		expect(es.qs_expires_note).toBe(
			'Cuando las descargas, Captua las guarda por lo menos 24 horas para que confirmes que las tienes. Las horas con el equipo apagado no se cuentan.'
		);
	});
});
