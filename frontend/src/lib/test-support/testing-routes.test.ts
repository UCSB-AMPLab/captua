// The route matching of the testing account's request recorder (NEH-391),
// and its route table compared with the backend's (app/core/space_routes.py,
// ROUTES): the same routes, each admitting the testing account and the
// quick-scan-only account where the backend's entry does.
//
// Version: 0.3.0
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { QUICK_SCAN_ACCOUNT_ROUTES, ROUTES, routeOf } from './testing-routes';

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
