// The route matching of the testing account's request recorder (NEH-391),
// and its route table compared with the backend's (app/core/space_routes.py,
// ROUTES): the same routes, each admitting the testing account and the
// quick-scan-only account where the backend's entry does. Also what the
// recorder answers and records for each kind of request and handler.
//
// Version: 0.3.0
import { afterEach, describe, expect, it, vi } from 'vitest';
import { readFileSync } from 'node:fs';
import {
	QUICK_SCAN_ACCOUNT_ROUTES,
	ROUTES,
	recordRequests,
	routeOf,
	type RecordedRequest
} from './testing-routes';

/**
 * The backend's ROUTES table as `"METHOD /path"` keys, each with whether its
 * entry admits the testing account (`testing=True`, or PUBLIC) and the
 * quick-scan-only account (`quick_scan=True`, or QUICK_SCAN). An entry's value
 * runs from its key to the next key or the end of the table.
 */
function backendRoutes(): Map<string, { testing: boolean; quickScan: boolean }> {
	const source = readFileSync(
		new URL('../../../../backend/app/core/space_routes.py', import.meta.url),
		'utf8'
	);
	const start = source.indexOf('ROUTES: Dict[');
	const table = source.slice(start, source.indexOf('\n}\n', start));
	const keys = [...table.matchAll(/\("(GET|POST|PUT|PATCH|DELETE)", "([^"]+)"\):/g)];
	const routes = new Map<string, { testing: boolean; quickScan: boolean }>();
	keys.forEach((key, i) => {
		const value = table
			.slice(key.index + key[0].length, keys[i + 1]?.index ?? table.length)
			.replace(/#.*$/gm, '');
		routes.set(`${key[1]} ${key[2]}`, {
			testing: /^\s*PUBLIC\b/.test(value) || /\btesting=True\b/.test(value),
			quickScan: /^\s*QUICK_SCAN\b/.test(value) || /\bquick_scan=True\b/.test(value)
		});
	});
	return routes;
}

describe('routeOf', () => {
	it('prefers a literal path to a parameter', () => {
		expect(routeOf('GET', '/records/to-retake/summary')?.admitted).toBe(false);
		expect(routeOf('GET', '/records/to-retake')?.admitted).toBe(false);
		expect(routeOf('GET', '/records/12')?.template).toBe('/records/{rec_id}');
		expect(routeOf('GET', '/volumes/count')?.template).toBe('/volumes/count');
	});

	it('matches the path exactly as sent, trailing slash included', () => {
		expect(routeOf('GET', '/projects/')?.template).toBe('/projects/');
		expect(routeOf('GET', '/projects')).toBeNull();
		expect(routeOf('POST', '/volumes/')?.admitted).toBe(true);
		expect(routeOf('POST', '/volumes')).toBeNull();
		expect(routeOf('GET', '/projects/3')?.template).toBe('/projects/{project_id}');
		expect(routeOf('GET', '/projects/3/')).toBeNull();
		expect(routeOf('GET', '/health/')).toBeNull();
	});

	it('refuses what the table refuses and what it does not list', () => {
		expect(routeOf('GET', '/projects/3/members')?.admitted).toBe(false);
		expect(routeOf('GET', '/volumes/3/offsite')?.admitted).toBe(false);
		expect(routeOf('PUT', '/cameras/0/orientation')?.admitted).toBe(false);
		expect(routeOf('GET', '/nowhere')).toBeNull();
	});

	it('admits the capture and the camera reads', () => {
		expect(routeOf('POST', '/cameras/capture')?.admitted).toBe(true);
		expect(routeOf('GET', '/cameras/preview/1')?.admitted).toBe(true);
		expect(routeOf('GET', '/records/images/5/file')?.admitted).toBe(true);
	});
});

describe('the route table', () => {
	const backend = backendRoutes();
	const frontend = new Map(
		ROUTES.map(([method, path, admitted]) => [`${method} ${path}`, admitted])
	);

	it('reads the backend table', () => {
		expect(backend.size).toBeGreaterThan(100);
	});

	it("lists every route of the backend's table and no other", () => {
		expect([...backend.keys()].filter((key) => !frontend.has(key))).toEqual([]);
		expect([...frontend.keys()].filter((key) => !backend.has(key))).toEqual([]);
	});

	it('admits the testing account where the backend does', () => {
		const differ = [...backend]
			.filter(([key, entry]) => frontend.has(key) && frontend.get(key) !== entry.testing)
			.map(([key, entry]) => `${key}: backend ${entry.testing}`);
		expect(differ).toEqual([]);
	});

	it('admits the quick-scan-only account where the backend does', () => {
		const admitted = [...backend].filter(([, entry]) => entry.quickScan).map(([key]) => key);
		expect([...QUICK_SCAN_ACCOUNT_ROUTES].sort()).toEqual(admitted.sort());
	});
});

describe('recordRequests', () => {
	afterEach(() => {
		vi.restoreAllMocks();
	});

	const bodyOf = async (r: Response) => [r.status, await r.json()];

	it('reads the method and the path from a string, a URL and a Request', async () => {
		const rec = recordRequests();
		await fetch('/records/5');
		await fetch(new URL('http://localhost:8000/records/6'), { method: 'patch' });
		await fetch(new Request('http://localhost:8000/records/7', { method: 'DELETE' }));
		await fetch(new Request('http://localhost:8000/records/8', { method: 'DELETE' }), {
			method: 'get'
		});
		expect(rec.requests.map((r) => [r.method, r.path, r.template])).toEqual([
			['GET', '/records/5', '/records/{rec_id}'],
			['PATCH', '/records/6', '/records/{rec_id}'],
			['DELETE', '/records/7', '/records/{rec_id}'],
			['GET', '/records/8', '/records/{rec_id}']
		]);
		expect(rec.refused).toEqual([]);
	});

	it('keeps the query and reads the body as JSON, as text when it is not JSON, and as given otherwise', async () => {
		const rec = recordRequests();
		await fetch('/records/?volume_id=3', { method: 'POST', body: '{"a":1}' });
		await fetch('/records/', { method: 'POST', body: 'not json' });
		await fetch('/records/', { method: 'POST' });
		const form = new URLSearchParams('x=1');
		await fetch('/records/', { method: 'POST', body: form });
		expect(rec.requests[0].query.get('volume_id')).toBe('3');
		expect(rec.requests.map((r) => r.body)).toEqual([{ a: 1 }, 'not json', undefined, form]);
		expect(rec.requests[3].body).toBe(form);
	});

	it('refuses a route the account may not reach, and one the table does not list, with a 403', async () => {
		const rec = recordRequests({ 'GET /records/to-retake': { never: true } });
		expect(await bodyOf(await fetch('/records/to-retake'))).toEqual([
			403,
			{ detail: 'Operation not permitted' }
		]);
		expect(await bodyOf(await fetch('/no/such/route'))).toEqual([
			403,
			{ detail: 'Operation not permitted' }
		]);
		expect(rec.refused.map((r) => r.template)).toEqual(['/records/to-retake', null]);
		expect(rec.refusedList()).toEqual(['GET /records/to-retake', 'GET /no/such/route']);
		expect(rec.requests).toHaveLength(2);
	});

	it('answers a quick-scan-only account on its own routes', async () => {
		const rec = recordRequests({}, 'quick_scan');
		await fetch('/records/5');
		await fetch('/health');
		expect(rec.refusedList()).toEqual(['GET /records/5']);
	});

	it('answers each kind of handler', async () => {
		const seen: RecordedRequest[] = [];
		const canned = new Response('{"canned":true}', { status: 201 });
		const rec = recordRequests({
			'GET /records/{rec_id}': canned,
			'PATCH /records/{rec_id}': (req) => {
				seen.push(req);
				return { patched: req.body };
			},
			'DELETE /records/{rec_id}': async () => new Response(null, { status: 204 }),
			'POST /records/': [1, 2]
		});
		expect(await bodyOf(await fetch('/records/1'))).toEqual([201, { canned: true }]);
		// The Response is cloned, so it answers again.
		expect(await bodyOf(await fetch('/records/1'))).toEqual([201, { canned: true }]);
		expect(
			await bodyOf(await fetch('/records/2', { method: 'PATCH', body: '{"title":"t"}' }))
		).toEqual([200, { patched: { title: 't' } }]);
		expect(seen[0].path).toBe('/records/2');
		expect((await fetch('/records/3', { method: 'DELETE' })).status).toBe(204);
		expect(await bodyOf(await fetch('/records/', { method: 'POST' }))).toEqual([200, [1, 2]]);
		expect(await bodyOf(await fetch('/records/4/images', { method: 'POST' }))).toEqual([200, null]);
		expect(rec.to('GET /records/{rec_id}')).toHaveLength(2);
		const json = await fetch('/records/4/images', { method: 'POST' });
		expect(json.headers.get('Content-Type')).toBe('application/json');
	});
});
