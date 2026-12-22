// NEH-408: the text of a page exchange's counts, manifest note and refusals
// (page-exchange.ts), in both catalogues.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import { en } from './i18n/en';
import { es } from './i18n/es';
import {
	NO_STEM_REASON,
	countsText,
	exchangeErrorText,
	hasPagesToExchange,
	manifestNote,
	refusalText
} from './page-exchange';

describe('page exchange text', () => {
	it('names the color card shots only when there are some', () => {
		expect(countsText({ records: 1, images: 2, colour_card_shots: 0 }, en)).toBe(
			'Captua will exchange the pages of one record: 2 images.'
		);
		expect(countsText({ records: 320, images: 640, colour_card_shots: 2 }, es, true)).toBe(
			'Captua intercambió las páginas de 320 registros: 640 imágenes y 2 fotos de la tarjeta de color.'
		);
	});

	it('has nothing to exchange in a volume without pages', () => {
		expect(hasPagesToExchange({ records: 0, images: 0, colour_card_shots: 0 })).toBe(false);
		expect(hasPagesToExchange({ records: 0, images: 0, colour_card_shots: 1 })).toBe(true);
	});

	it('words the manifest note for each outcome', () => {
		expect(manifestNote({ manifest_annotated: true, manifest_error: null }, en)).toBeNull();
		expect(manifestNote({ manifest_annotated: false, manifest_error: NO_STEM_REASON }, es)).toBe(
			es.pgx_manifest_none
		);
		expect(manifestNote({ manifest_annotated: false, manifest_error: 'EIO' }, en)).toBe(
			en.pgx_manifest_failed('EIO')
		);
	});

	it('maps every refusal code, and anything else to the generic message', () => {
		const codes: [string, string][] = [
			['volume_published', es.pgx_err_published],
			['volume_in_review', es.pgx_err_in_review],
			['capture_running', es.pgx_err_capture_running],
			['offsite_job_running', es.pgx_err_offsite],
			['adoption_running', es.pgx_err_adoption],
			['adoption_unfinished', es.pgx_err_adoption],
			['volume_held', es.pgx_err_held],
			['volume_changed', es.pgx_err_changed]
		];
		for (const [code, text] of codes) {
			expect(refusalText(code, es)).toBe(text);
			expect(exchangeErrorText({ status: 409, detail: { code, message: 'x' } }, es)).toBe(text);
		}
		expect(refusalText('unknown', es)).toBe(es.pgx_err_other);
		expect(exchangeErrorText({ status: 500, detail: 'boom' }, en)).toBe(en.pgx_err_other);
		expect(exchangeErrorText(new Error('network'), en)).toBe(en.pgx_err_other);
	});
});
