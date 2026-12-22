// Exchanging the odd and even pages of a volume (NEH-408): the text of the
// counts, of the result's manifest note, and of each refusal of GET and POST
// /volumes/{id}/exchange-pages (backend app/core/page_exchange.py). The
// backend's English text is never shown.
//
// No import of api.ts, so the tests run in plain node: errors are matched by
// shape (`status`, `detail`), as kept-volumes.ts does.
//
// Version: 0.5.0

import type { Messages } from './i18n';

export interface ExchangeCounts {
	records: number;
	images: number;
	colour_card_shots: number;
}

/** The backend's reason when a volume has no file name stem, and so no manifest of its own. */
export const NO_STEM_REASON = 'no file name stem';

const REFUSALS: { [code: string]: (msgs: Messages) => string } = {
	// A volume with a published delivery (backend app/core/published_records.py).
	volume_published: (msgs) => msgs.pgx_err_published,
	volume_in_review: (msgs) => msgs.pgx_err_in_review,
	capture_running: (msgs) => msgs.pgx_err_capture_running,
	offsite_job_running: (msgs) => msgs.pgx_err_offsite,
	adoption_running: (msgs) => msgs.pgx_err_adoption,
	adoption_unfinished: (msgs) => msgs.pgx_err_adoption,
	volume_held: (msgs) => msgs.pgx_err_held,
	volume_changed: (msgs) => msgs.pgx_err_changed
};

/** Whether an exchange would change anything: records with a page, or color card shots. */
export function hasPagesToExchange(counts: ExchangeCounts): boolean {
	return counts.images > 0 || counts.records > 0 || counts.colour_card_shots > 0;
}

/** The confirmation's sentence, or the result's with `done`. */
export function countsText(counts: ExchangeCounts, msgs: Messages, done = false): string {
	const shots = counts.colour_card_shots > 0 ? msgs.pgx_shots(counts.colour_card_shots) : null;
	const make = done ? msgs.pgx_done_body : msgs.pgx_confirm_body;
	return make(msgs.pgx_records(counts.records), msgs.pgx_images(counts.images), shots);
}

/** The result's note about the manifest, or null when the note was written. */
export function manifestNote(
	result: { manifest_annotated: boolean; manifest_error: string | null },
	msgs: Messages
): string | null {
	if (result.manifest_annotated) return null;
	if (result.manifest_error === NO_STEM_REASON) return msgs.pgx_manifest_none;
	return msgs.pgx_manifest_failed(result.manifest_error ?? '');
}

/** The message for a refusal by its code, from a plan's `refusal` or a 409's detail. */
export function refusalText(code: string | null | undefined, msgs: Messages): string {
	const text = code ? REFUSALS[code] : undefined;
	return text ? text(msgs) : msgs.pgx_err_other;
}

/** The message for an error of either route: a 409 with a known code, or the generic one. */
export function exchangeErrorText(error: unknown, msgs: Messages): string {
	if (typeof error === 'object' && error !== null) {
		const e = error as { status?: unknown; detail?: unknown };
		const code =
			typeof e.detail === 'object' && e.detail !== null
				? (e.detail as { code?: unknown }).code
				: undefined;
		if (e.status === 409 && typeof code === 'string') return refusalText(code, msgs);
	}
	return msgs.pgx_err_other;
}
