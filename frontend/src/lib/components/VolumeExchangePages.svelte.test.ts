// NEH-408: the administrator's exchange of a volume's odd and even pages, a
// dialog in two steps: what it does and when to use it, then the counts and
// the confirmation; then the result, with the note about the cameras. GET
// and POST /collections/{id}/exchange-pages are mocked.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent } from 'vitest/browser';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { ApiError, collectionsApi, type ExchangePagesPlan } from '$lib/api';
import { locale } from '$lib/i18n';
import { es } from '$lib/i18n/es';
import VolumeExchangePages from './VolumeExchangePages.svelte';

function plan(over: Partial<ExchangePagesPlan> = {}): ExchangePagesPlan {
	return {
		collection_id: 7,
		records: 320,
		images: 640,
		colour_card_shots: 2,
		refusal: null,
		...over
	};
}

// The toolbar's button, which the page wires to open(); focused before the dialog opens, as a click leaves it.
function opener(): HTMLButtonElement {
	const b = document.createElement('button');
	b.textContent = es.pgx_action;
	document.body.append(b);
	return b;
}

function show(props: { collectionId: number; onExchanged: (id: number) => void }) {
	const trigger = opener();
	const screen = render(VolumeExchangePages, props);
	trigger.focus();
	(screen.component as unknown as { open: () => void }).open();
	return trigger;
}

beforeEach(() => locale.set('es'));
afterEach(() => {
	vi.restoreAllMocks();
	document.querySelectorAll('body > button').forEach((b) => b.remove());
});

describe('VolumeExchangePages', () => {
	it('explains, counts, exchanges, and reports the result with the cameras note', async () => {
		vi.spyOn(collectionsApi, 'exchangePagesPlan').mockResolvedValue(plan());
		const exchange = vi.spyOn(collectionsApi, 'exchangePages').mockResolvedValue({
			collection_id: 7,
			records: 320,
			images: 640,
			colour_card_shots: 2,
			manifest_annotated: true,
			manifest_error: null
		});
		const onExchanged = vi.fn();
		show({ collectionId: 7, onExchanged });

		const dialog = page.getByRole('dialog');
		await expect.element(dialog.getByText(es.pgx_when)).toBeInTheDocument();
		await expect.element(dialog.getByText(es.pgx_what)).toBeInTheDocument();
		expect(exchange).not.toHaveBeenCalled();

		await userEvent.click(dialog.getByRole('button', { name: es.pgx_continue }));
		await expect
			.element(
				dialog.getByText(
					es.pgx_confirm_body(es.pgx_records(320), es.pgx_images(640), es.pgx_shots(2))
				)
			)
			.toBeInTheDocument();
		await userEvent.click(dialog.getByRole('button', { name: es.pgx_confirm }));

		await vi.waitFor(() => expect(exchange).toHaveBeenCalledWith(7));
		await vi.waitFor(() => expect(onExchanged).toHaveBeenCalledWith(7));
		await expect.element(dialog.getByText(es.pgx_done_title)).toBeInTheDocument();
		await expect
			.element(
				dialog.getByText(es.pgx_done_body(es.pgx_records(320), es.pgx_images(640), es.pgx_shots(2)))
			)
			.toBeInTheDocument();
		await expect.element(dialog.getByText(es.pgx_cameras_note)).toBeInTheDocument();
		await expect
			.element(dialog.getByRole('link', { name: es.camcheck_open }))
			.toHaveAttribute('href', '/live-preview?check=1');
	});

	it('shows the refusal of a volume in review and offers no exchange', async () => {
		vi.spyOn(collectionsApi, 'exchangePagesPlan').mockResolvedValue(
			plan({ refusal: { code: 'volume_in_review', message: 'backend text' } })
		);
		const exchange = vi.spyOn(collectionsApi, 'exchangePages');
		show({ collectionId: 7, onExchanged: vi.fn() });

		const dialog = page.getByRole('dialog');
		await userEvent.click(dialog.getByRole('button', { name: es.pgx_continue }));
		await expect.element(dialog.getByText(es.pgx_err_in_review)).toBeInTheDocument();
		await expect
			.element(dialog.getByRole('button', { name: es.pgx_confirm }))
			.not.toBeInTheDocument();
		expect(exchange).not.toHaveBeenCalled();
	});

	it('shows the refusal the exchange meets, in the interface language', async () => {
		vi.spyOn(collectionsApi, 'exchangePagesPlan').mockResolvedValue(plan());
		vi.spyOn(collectionsApi, 'exchangePages').mockRejectedValue(
			new ApiError('x', { code: 'capture_running', message: 'backend text' }, 409)
		);
		const onExchanged = vi.fn();
		show({ collectionId: 7, onExchanged });

		const dialog = page.getByRole('dialog');
		await userEvent.click(dialog.getByRole('button', { name: es.pgx_continue }));
		await userEvent.click(dialog.getByRole('button', { name: es.pgx_confirm }));
		await expect.element(dialog.getByText(es.pgx_err_capture_running)).toBeInTheDocument();
		expect(onExchanged).not.toHaveBeenCalled();
	});

	it('says when the manifest file could not be annotated', async () => {
		vi.spyOn(collectionsApi, 'exchangePagesPlan').mockResolvedValue(plan({ colour_card_shots: 0 }));
		vi.spyOn(collectionsApi, 'exchangePages').mockResolvedValue({
			collection_id: 7,
			records: 320,
			images: 640,
			colour_card_shots: 0,
			manifest_annotated: false,
			manifest_error: 'Read-only file system'
		});
		show({ collectionId: 7, onExchanged: vi.fn() });

		const dialog = page.getByRole('dialog');
		await userEvent.click(dialog.getByRole('button', { name: es.pgx_continue }));
		await expect
			.element(dialog.getByText(es.pgx_confirm_body(es.pgx_records(320), es.pgx_images(640), null)))
			.toBeInTheDocument();
		await userEvent.click(dialog.getByRole('button', { name: es.pgx_confirm }));
		await expect
			.element(dialog.getByText(es.pgx_manifest_failed('Read-only file system')))
			.toBeInTheDocument();
	});

	it('returns the focus to the button that opened it when the dialog closes', async () => {
		vi.spyOn(collectionsApi, 'exchangePagesPlan').mockResolvedValue(plan());
		const trigger = show({ collectionId: 7, onExchanged: vi.fn() });

		await userEvent.click(page.getByRole('dialog').getByRole('button', { name: es.common_cancel }));
		await expect.element(page.getByRole('dialog')).not.toBeInTheDocument();
		expect(document.activeElement).toBe(trigger);
	});
});
