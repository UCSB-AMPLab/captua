// The interface sends its own version with every request, and the backend
// refuses a write from any other (app.core.interface_version). The version
// is the frontend's package.json version, written into the bundle when it
// is built, so a page loaded before an update keeps sending the version it
// was built from. The backend compares with the superproject's VERSION; the
// release commit sets both, and this test keeps them equal.
//
// Version: 0.5.0
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { INTERFACE_VERSION, INTERFACE_VERSION_HEADER } from './interface-version';

const read = (path: string) => readFileSync(new URL(path, import.meta.url), 'utf8');

describe('the interface version', () => {
	it("is the frontend's package.json version", () => {
		expect(INTERFACE_VERSION).toBe(JSON.parse(read('../../package.json')).version);
	});

	it("is the version the backend reads, the superproject's VERSION", () => {
		expect(INTERFACE_VERSION).toBe(read('../../../VERSION').split('\n')[0].trim());
	});

	it('goes in the header the backend reads', () => {
		expect(INTERFACE_VERSION_HEADER).toBe('X-Captua-Interface-Version');
	});
});
