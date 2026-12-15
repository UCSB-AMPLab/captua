// Settings > Storage, the administrator's card of every person's uncollected
// quick-scan pictures (NEH-354): the list with each owner, the figures, the
// date until which Captua keeps them in the unit's time zone, a deleted
// account's username, the totals; Open reads the session once and shows its
// thumbnails, each a link to its picture; Delete removes the session after a
// confirmation and the list is read again; a refusal is said in the dialog.
// Fixtures are shaped as app/core/quick_scan.py sessions_list and
// session_summary answer them.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page } from 'vitest/browser';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { es } from '$lib/i18n/es';
import { unitDate } from '$lib/quick-scan';
import '../../../../app.css';
import QuickScanSessionsCard from './QuickScanSessionsCard.svelte';

const A = 'a'.repeat(32);
const B = 'b'.repeat(32);
const ZONE = 'America/Bogota';

function row(id: string, ownerId: number | null, owner: string, count: number, extra = {}) {
	return {
		id,
		owner_id: ownerId,
		owner_username: owner,
		started_at: '2026-12-01T10:00:00',
		last_capture_at: '2026-12-01T10:05:00',
		downloaded_at: null,
		state: 'open',
		count,
		bytes: count * 1_000_000,
		expires_at: '2026-12-08T10:05:00',
		expires_after: 'capture',
		time_zone: ZONE,
		...extra
	};
}

function json(body: unknown, status = 200) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

let lists: unknown[];
let deleteAnswer: () => Response;
let openAnswer: (() => Response) | null;
let calls: string[];

beforeEach(() => {
	locale.set('en');
	calls = [];
	lists = [
		{
			sessions: [
				row(A, 4, 'ana', 2),
				row(B, null, 'otto', 1, {
					downloaded_at: '2026-12-04T09:00:00',
					expires_at: '2026-12-05T09:00:00',
					expires_after: 'download'
				})
			],
			count: 3,
			bytes: 3_000_000,
			time_zone: ZONE
		}
	];
	deleteAnswer = () => json({ removed: 2 });
	openAnswer = null;
	vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
		const url = new URL(String(input instanceof Request ? input.url : input), 'http://localhost');
		const method = (init?.method ?? 'GET').toUpperCase();
		const path = url.pathname.replace(/^\/api/, '');
		calls.push(`${method} ${path}`);
		if (method === 'GET' && path === '/quick-scan/sessions')
			return json(lists.length > 1 ? lists.shift() : lists[0]);
		if (method === 'GET' && path === `/quick-scan/sessions/${A}/admin` && openAnswer)
			return openAnswer();
		if (method === 'GET' && path === `/quick-scan/sessions/${A}/admin`)
			return json({
				id: A,
				owner_id: 4,
				owner_username: 'ana',
				count: 2,
				bytes: 2_000_000,
				images: [
					{ seq: 1, capture_no: 1, side: 'right', size: 1, has_thumbnail: true, created_at: '' },
					{ seq: 3, capture_no: 2, side: 'left', size: 1, has_thumbnail: false, created_at: '' }
				]
			});
		if (method === 'DELETE' && path === `/quick-scan/sessions/${A}/admin`) return deleteAnswer();
		return json({ detail: 'not in this test' }, 500);
	});
});
afterEach(() => {
	vi.restoreAllMocks();
});

const card = () => document.querySelector('[data-qs-admin]') as HTMLElement;

describe('the list', () => {
	for (const [lang, msgs] of [
		['en', en],
		['es', es]
	] as const) {
		it(`shows each owner, the figures and the date in the unit's time zone (${lang})`, async () => {
			locale.set(lang);
			render(QuickScanSessionsCard, { onRemoved: () => {} });
			await expect.element(page.getByText('ana', { exact: true })).toBeVisible();
			const text = card().textContent ?? '';
			expect(text).toContain(msgs.qs_admin_title);
			expect(text).toContain(msgs.qs_admin_owner_deleted('otto'));
			expect(text).toContain(`${msgs.qs_count(3)} · ${msgs.qs_size(3_000_000)}`);
			expect(text).toContain(msgs.qs_admin_kept_until(unitDate('2026-12-08T10:05:00', ZONE, lang)));
			expect(text).toContain(msgs.qs_admin_downloaded);
		});
	}

	it('shows the date in the unit time zone, not the browser one', () => {
		// 10:05 UTC is 05:05 in Bogotá (UTC-5) and 19:05 in Tokyo (UTC+9).
		expect(unitDate('2026-12-08T10:05:00', 'America/Bogota', 'en')).toContain('5:05');
		expect(unitDate('2026-12-08T10:05:00', 'Asia/Tokyo', 'en')).toContain('7:05');
		expect(unitDate('2026-12-08T10:05:00', 'Not/AZone', 'en')).toBeTruthy();
	});

	it('says when nobody has pictures waiting, and when the list cannot be read', async () => {
		lists = [{ sessions: [], count: 0, bytes: 0, time_zone: ZONE }];
		const first = render(QuickScanSessionsCard, { onRemoved: () => {} });
		await expect.element(page.getByText(en.qs_admin_empty)).toBeVisible();
		first.unmount();
		vi.mocked(globalThis.fetch).mockImplementation(async () => json({ detail: 'x' }, 500));
		render(QuickScanSessionsCard, { onRemoved: () => {} });
		await expect.element(page.getByText(en.qs_admin_error)).toBeVisible();
	});
});

describe('Open', () => {
	for (const [lang, msgs] of [
		['en', en],
		['es', es]
	] as const) {
		it(`says that nothing was shown when the reading could not be logged (${lang})`, async () => {
			locale.set(lang);
			openAnswer = () =>
				json(
					{ detail: { code: 'quick_scan_log_failed', message: 'backend text, never shown' } },
					500
				);
			render(QuickScanSessionsCard, { onRemoved: () => {} });
			await expect.element(page.getByText('ana', { exact: true })).toBeVisible();
			await page.getByRole('button', { name: msgs.qs_admin_open }).first().click();
			await expect.element(page.getByText(msgs.qs_admin_log_failed)).toBeVisible();
			expect(document.body.textContent).not.toContain('backend text, never shown');
			expect(document.querySelector('[role="dialog"]')).toBeNull();
		});
	}

	it('reads the session once and links each thumbnail to its picture', async () => {
		render(QuickScanSessionsCard, { onRemoved: () => {} });
		await expect.element(page.getByText('ana', { exact: true })).toBeVisible();
		await page.getByRole('button', { name: en.qs_admin_open }).first().click();
		await expect.element(page.getByRole('dialog')).toBeVisible();
		const links = [
			...document.querySelectorAll('[role="dialog"] a.qs-thumb-open')
		] as HTMLAnchorElement[];
		expect(links.map((a) => new URL(a.href).pathname.replace(/^\/api/, ''))).toEqual([
			`/quick-scan/sessions/${A}/admin/images/1/file`,
			`/quick-scan/sessions/${A}/admin/images/3/file`
		]);
		expect(links[0].target).toBe('_blank');
		const img = document.querySelector('[role="dialog"] img') as HTMLImageElement;
		expect(new URL(img.src).pathname.replace(/^\/api/, '')).toBe(
			`/quick-scan/sessions/${A}/admin/images/1/thumbnail`
		);
		expect(calls.filter((c) => c === `GET /quick-scan/sessions/${A}/admin`)).toHaveLength(1);
		const zip = document.querySelector('[data-qs-admin-download]') as HTMLAnchorElement;
		expect(zip.textContent?.trim()).toBe(en.qs_download);
		expect(new URL(zip.href).pathname.replace(/^\/api/, '')).toBe(
			`/quick-scan/sessions/${A}/admin/download`
		);
		expect(zip.hasAttribute('download')).toBe(true);
	});
});

describe('Delete', () => {
	it('removes the session after a confirmation and reads the list and the usage again', async () => {
		const onRemoved = vi.fn();
		lists.push({ sessions: [], count: 0, bytes: 0, time_zone: ZONE });
		render(QuickScanSessionsCard, { onRemoved });
		await expect.element(page.getByText('ana', { exact: true })).toBeVisible();
		await page.getByRole('button', { name: en.common_delete }).first().click();
		await expect.element(page.getByText(en.qs_admin_delete_question('ana', 2))).toBeVisible();
		await page.getByRole('dialog').getByRole('button', { name: en.common_delete }).click();
		await expect.element(page.getByText(en.qs_admin_empty)).toBeVisible();
		expect(calls).toContain(`DELETE /quick-scan/sessions/${A}/admin`);
		expect(onRemoved).toHaveBeenCalledOnce();
	});

	it('says why it was refused while a capture is in flight, and keeps the dialog open', async () => {
		deleteAnswer = () =>
			json({ detail: { code: 'quick_scan_capture_running', message: 'x' } }, 409);
		render(QuickScanSessionsCard, { onRemoved: () => {} });
		await expect.element(page.getByText('ana', { exact: true })).toBeVisible();
		await page.getByRole('button', { name: en.common_delete }).first().click();
		await page.getByRole('dialog').getByRole('button', { name: en.common_delete }).click();
		await expect.element(page.getByText(en.qs_err_capture_running)).toBeVisible();
		await expect.element(page.getByRole('dialog')).toBeVisible();
	});
});
