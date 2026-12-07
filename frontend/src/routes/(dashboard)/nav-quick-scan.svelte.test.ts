// The Quick scan item of the sidebar (NEH-354): shown to an administrator or
// an operator whose account has quick scan switched on, and to one whose
// quick scan is switched off while their session holds pictures, read once
// (NEH-491); to no one else. It opens /quick-scan.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { createRawSnippet } from 'svelte';
import type { Writable } from 'svelte/store';

const nav = vi.hoisted(() => ({ page: null as unknown as Writable<{ url: URL }> }));

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/stores', async () => {
	const { writable } = await import('svelte/store');
	nav.page = writable({ url: new URL('http://localhost/dashboard') });
	return { page: nav.page };
});
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import '../../app.css';
import Layout from './+layout.svelte';

const children = createRawSnippet(() => ({ render: () => '<p>protected content</p>' }));

let calls: string[] = [];

function signIn(role: string, quickScan: boolean, pictures: number | null = null) {
	const user = {
		id: 9,
		username: 'ana',
		email: null,
		role,
		is_active: true,
		quick_scan: quickScan
	};
	authStore.setSession(user as never);
	vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
		const url = String(input);
		calls.push(new URL(url, 'http://localhost').pathname);
		const held = pictures === null ? null : { id: 's', count: pictures, images: [] };
		const body = url.endsWith('/users/me')
			? user
			: url.endsWith('/count')
				? 0
				: url.endsWith('/quick-scan/session')
					? { session: held }
					: null;
		return new Response(JSON.stringify(body), {
			status: 200,
			headers: { 'Content-Type': 'application/json' }
		});
	});
}

async function labels(role: string, quickScan: boolean, pictures: number | null = null) {
	signIn(role, quickScan, pictures);
	const screen = render(Layout, { children });
	await expect.element(screen.getByText('protected content')).toBeVisible();
	return screen;
}

beforeEach(() => {
	calls = [];
	localStorage.clear();
	locale.set('en');
	nav.page.set({ url: new URL('http://localhost/dashboard') });
});
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
});

describe('the Quick scan item', () => {
	for (const role of ['admin', 'operator']) {
		it(`opens /quick-scan for an ${role} with quick scan`, async () => {
			const screen = await labels(role, true);
			await expect
				.element(screen.getByRole('link', { name: en.nav_quick_scan }))
				.toHaveAttribute('href', '/quick-scan');
		});
	}

	for (const [role, quickScan] of [
		['operator', false],
		['admin', false],
		['reviewer', true]
	] as const) {
		it(`is not offered to a ${role}${quickScan ? ' even with the switch on' : ' without quick scan'}`, async () => {
			const screen = await labels(role, quickScan);
			const names = [...screen.container.querySelectorAll('.s-nav .s-label')].map((l) =>
				l.textContent?.trim()
			);
			expect(names).toContain(en.nav_overview);
			expect(names).not.toContain(en.nav_quick_scan);
		});
	}
});

// NEH-491: with the switch off, the item stays while the person has pictures on the unit.
describe('the Quick scan item with the switch off', () => {
	function names(container: HTMLElement) {
		return [...container.querySelectorAll('.s-nav .s-label')].map((l) => l.textContent?.trim());
	}

	for (const role of ['admin', 'operator']) {
		it(`is offered to an ${role} who still has pictures on the unit`, async () => {
			const screen = await labels(role, false, 2);
			await expect
				.element(screen.getByRole('link', { name: en.nav_quick_scan }))
				.toHaveAttribute('href', '/quick-scan');
			expect(calls.filter((p) => p === '/quick-scan/session')).toHaveLength(1);
		});
	}

	it('is not offered to an operator whose session holds no pictures', async () => {
		const screen = await labels('operator', false, 0);
		await expect.poll(() => calls.filter((p) => p === '/quick-scan/session')).toHaveLength(1);
		expect(names(screen.container)).not.toContain(en.nav_quick_scan);
	});

	it('is not offered to an operator with no session', async () => {
		const screen = await labels('operator', false, null);
		await expect.poll(() => calls.filter((p) => p === '/quick-scan/session')).toHaveLength(1);
		expect(names(screen.container)).not.toContain(en.nav_quick_scan);
	});

	it('reads no session for a person with the switch on, or for a reviewer', async () => {
		for (const [role, quickScan] of [
			['operator', true],
			['reviewer', false]
		] as const) {
			calls = [];
			const screen = await labels(role, quickScan, 2);
			await new Promise((r) => setTimeout(r, 100));
			expect(calls).not.toContain('/quick-scan/session');
			screen.unmount();
			vi.restoreAllMocks();
		}
	});

	it('reads the session once, not on every page', async () => {
		const screen = await labels('operator', false, 2);
		await expect.element(screen.getByRole('link', { name: en.nav_quick_scan })).toBeVisible();
		nav.page.set({ url: new URL('http://localhost/dashboard/projects') });
		nav.page.set({ url: new URL('http://localhost/dashboard/queue') });
		await new Promise((r) => setTimeout(r, 100));
		expect(calls.filter((p) => p === '/quick-scan/session')).toHaveLength(1);
	});
});
