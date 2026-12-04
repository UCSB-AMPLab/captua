// NEH-408: on the volume page an administrator has, in the toolbar beside
// the export, the button that opens the exchange of the volume's odd and
// even pages; an operator and a reviewer do not. After an exchange the page
// reads the volume's records again. The backend is stubbed through fetch.
//
// Version: 0.5.0
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent } from 'vitest/browser';

const nav = vi.hoisted(() => ({ data: {} as { [k: string]: unknown } }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/stores', async () => {
	const { readable } = await import('svelte/store');
	return {
		page: readable({
			params: { projectId: '1', collectionId: '7' },
			url: new URL('http://localhost/dashboard/projects/1/collections/7'),
			get data() {
				return nav.data;
			}
		})
	};
});
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { es } from '$lib/i18n/es';
import { resetUnit } from '$lib/unit-mode';
import '../../../../../../../app.css';
import VolumePageHost from '$lib/test-support/VolumePageHost.svelte';

const records = [1, 2].map((id) => ({
	id,
	title: `Folio ${id}`,
	status: 'captured',
	capture_mode: 'dual',
	sequence: id,
	collection_id: 7,
	images: []
}));

let recordReads = 0;
let posted = 0;

function stubFetch() {
	vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
		const url = new URL(String(input instanceof Request ? input.url : input), 'http://localhost');
		const json = (body: unknown) =>
			new Response(JSON.stringify(body), {
				status: 200,
				headers: { 'Content-Type': 'application/json' }
			});
		const p = url.pathname;
		const method = (
			init?.method ?? (input instanceof Request ? input.method : 'GET')
		).toUpperCase();
		if (p.endsWith('/collections/7/exchange-pages') && method === 'POST') {
			posted += 1;
			return json({
				collection_id: 7,
				records: 2,
				images: 4,
				colour_card_shots: 0,
				manifest_annotated: true,
				manifest_error: null
			});
		}
		if (p.endsWith('/collections/7/exchange-pages'))
			return json({ collection_id: 7, records: 2, images: 4, colour_card_shots: 0, refusal: null });
		if (p.endsWith('/records/')) {
			recordReads += 1;
			return json(records);
		}
		if (p.endsWith('/system/unit')) return json({ mode: 'fisqua' });
		if (p.endsWith('/system/adoption')) return json({ unfinished: null, running: null });
		return json({});
	});
}

function signIn(role: 'admin' | 'operator' | 'reviewer') {
	authStore.setSession({ id: 1, username: role, email: null, role, is_active: true });
}

beforeEach(() => {
	resetUnit();
	locale.set('es');
	recordReads = 0;
	posted = 0;
	nav.data = { projectName: 'Proyecto', collectionName: 'Volumen de prueba' };
	vi.spyOn(console, 'error').mockImplementation(() => {});
	stubFetch();
});
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
	resetUnit();
});

it('an administrator opens the exchange from the toolbar, and the page reads its records again', async () => {
	signIn('admin');
	render(VolumePageHost);
	const button = page.getByRole('button', { name: es.pgx_action, exact: true });
	await expect.element(button).toBeInTheDocument();
	await expect.poll(() => recordReads).toBeGreaterThan(0);
	const before = recordReads;

	await userEvent.click(button);
	const dialog = page.getByRole('dialog');
	await userEvent.click(dialog.getByRole('button', { name: es.pgx_continue }));
	await userEvent.click(dialog.getByRole('button', { name: es.pgx_confirm }));

	await expect.element(dialog.getByText(es.pgx_done_title)).toBeInTheDocument();
	expect(posted).toBe(1);
	await expect.poll(() => recordReads).toBeGreaterThan(before);
});

for (const role of ['operator', 'reviewer'] as const) {
	it(`an ${role} has no exchange of pages`, async () => {
		signIn(role);
		render(VolumePageHost);
		await expect.poll(() => recordReads).toBeGreaterThan(0);
		await expect
			.element(page.getByRole('button', { name: es.pgx_action, exact: true }))
			.not.toBeInTheDocument();
	});
}
