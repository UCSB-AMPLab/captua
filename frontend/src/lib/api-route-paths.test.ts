// Every request path in the API client (api.ts and its modules under api/)
// that reaches a route the backend declares as "/" ends with a slash. The
// expected paths are written out by hand, each with the backend declaration
// it comes from; a literal that names the same prefix without the slash
// fails the bare-prefix test.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';

// The source of the API client: api.ts and every module under api/.
const sources = import.meta.glob(['./api.ts', './api/*.ts'], {
	query: '?raw',
	import: 'default',
	eager: true
}) as Record<string, string>;
const source = Object.values(sources).join('\n');

// [method, full path, backend declaration]. Cameras' "/" routes (POST and GET
// /cameras/, app/api/cameras.py) are not called from the frontend.
const SLASH_ROUTES: [string, string, string][] = [
	['GET', '/records/', 'app/api/records.py: @router.get("/") under prefix /records (app/main.py)'],
	[
		'POST',
		'/records/',
		'app/api/records.py: @router.post("/") under prefix /records (app/main.py)'
	],
	['GET', '/volumes/', 'app/api/volumes.py: @router.get("/") under prefix /volumes (app/main.py)'],
	[
		'POST',
		'/volumes/',
		'app/api/volumes.py: @router.post("/") under prefix /volumes (app/main.py)'
	],
	[
		'GET',
		'/projects/',
		'app/api/projects.py: @router.get("/") under prefix /projects (app/main.py)'
	],
	[
		'POST',
		'/projects/',
		'app/api/projects.py: @router.post("/") under prefix /projects (app/main.py)'
	]
];

// A request path literal: a quoted or template string that begins with the
// path, followed by the end of the string, a query string or a template
// substitution.
const literal = (path: string) =>
	new RegExp("['`]" + path.replace(/\//g, '\\/') + "(?:['`?]|\\$\\{)", 'g');

describe('API client request paths', () => {
	it('reads api.ts and its modules', () => {
		expect(Object.keys(sources)).toContain('./api.ts');
		expect(Object.keys(sources)).toContain('./api/client.ts');
	});

	it.each(SLASH_ROUTES)('%s %s is requested with its slash (%s)', (_method, path) => {
		expect(source.match(literal(path))?.length ?? 0).toBeGreaterThan(0);
	});

	it.each(['/records', '/volumes', '/projects', '/cameras'])(
		'no request path ends at the bare prefix %s',
		(prefix) => {
			const bare = new RegExp("['`]" + prefix.replace(/\//g, '\\/') + "(?:['`?]|\\$\\{)", 'g');
			expect(source.match(bare) ?? []).toEqual([]);
		}
	);
});
