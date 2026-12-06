// This suite pins the server hook's answer to an address 0.4.x gave a
// volume's pages: a temporary redirect (307) to the /volumes/ address, with
// Cache-Control: no-store so that no browser keeps it past a rollback to
// 0.4.x, before the page's language is read and before any route is
// resolved, with the query string carried over. The browser sends no fragment to the server, so
// Location carries none, and the browser keeps the fragment of the address it
// asked for. Every other address is resolved as before.
//
// Version: 0.5.0
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { RequestEvent } from '@sveltejs/kit';

const pickLocale = vi.hoisted(() => vi.fn(async () => 'es'));
vi.mock('$env/dynamic/public', () => ({ env: {} }));
vi.mock('$lib/server/unit-language', () => ({
	createUnitLanguage: () => async () => 'es',
	pickLocale
}));

import { handle } from './hooks.server';

function eventAt(path: string): RequestEvent {
	return {
		url: new URL(path, 'http://captua.local'),
		cookies: { get: () => undefined },
		locals: {}
	} as unknown as RequestEvent;
}

const resolve = vi.fn(async () => new Response('page'));

beforeEach(() => {
	resolve.mockClear();
	pickLocale.mockClear();
});

describe('handle, an old volume address', () => {
	it('redirects the volume page to its /volumes/ address', async () => {
		const response = await handle({
			event: eventAt('/dashboard/projects/2/collections/17'),
			resolve
		});
		expect(response.status).toBe(307);
		expect(response.headers.get('cache-control')).toBe('no-store');
		expect(response.headers.get('location')).toBe('/dashboard/projects/2/volumes/17');
		expect(resolve).not.toHaveBeenCalled();
		expect(pickLocale).not.toHaveBeenCalled();
	});

	it('keeps the rest of the path and the query string', async () => {
		const response = await handle({
			event: eventAt('/dashboard/projects/2/collections/17/records/5?view=grid&record=9'),
			resolve
		});
		expect(response.status).toBe(307);
		expect(response.headers.get('cache-control')).toBe('no-store');
		expect(response.headers.get('location')).toBe(
			'/dashboard/projects/2/volumes/17/records/5?view=grid&record=9'
		);
	});
});

describe('handle, any other address', () => {
	it.each(['/dashboard/projects/2/volumes/17', '/dashboard/projects/2/collectionsx/17'])(
		'resolves %s',
		async (path) => {
			const response = await handle({ event: eventAt(path), resolve });
			expect(await response.text()).toBe('page');
			expect(resolve).toHaveBeenCalledTimes(1);
		}
	);
});
