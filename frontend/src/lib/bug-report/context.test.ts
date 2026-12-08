// The context a bug report carries (captureContext): the page, the build,
// the browser and the language, read when the report is made; with no
// window (the server) the browser fields are empty.
//
// Version: 0.5.0
import { afterEach, describe, expect, it, vi } from 'vitest';

const publicEnv = vi.hoisted(() => ({ env: {} as Record<string, string | undefined> }));
vi.mock('$env/dynamic/public', () => publicEnv);

import { locale } from '$lib/i18n';
import { captureContext } from './context';

afterEach(() => {
	vi.unstubAllGlobals();
	publicEnv.env = {};
	locale.set('en');
});

describe('captureContext', () => {
	it('reads the page, the browser and the window size when there is a window', () => {
		vi.stubGlobal('window', {
			location: { href: 'http://unit.local/live-preview?v=3', pathname: '/live-preview' },
			navigator: { userAgent: 'TestAgent/1.0', language: 'es-CO' },
			innerWidth: 1280,
			innerHeight: 800
		});
		publicEnv.env = { PUBLIC_BUILD_SHA: 'abc1234' };
		locale.set('es');
		const c = captureContext();
		expect(Object.keys(c)).toEqual([
			'url',
			'route',
			'buildSha',
			'environment',
			'userAgent',
			'viewport',
			'locale',
			'language',
			'timestamp'
		]);
		expect(c).toEqual({
			url: 'http://unit.local/live-preview?v=3',
			route: '/live-preview',
			buildSha: 'abc1234',
			environment: import.meta.env.MODE,
			userAgent: 'TestAgent/1.0',
			viewport: '1280×800',
			locale: 'es',
			language: 'es-CO',
			timestamp: expect.stringMatching(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/)
		});
	});

	it('leaves the browser fields empty with no window, and names the build dev without a sha', () => {
		vi.stubGlobal('window', undefined);
		const c = captureContext();
		expect(c.url).toBe('');
		expect(c.route).toBe('');
		expect(c.userAgent).toBe('');
		expect(c.viewport).toBe('');
		expect(c.language).toBe('');
		expect(c.buildSha).toBe('dev');
		expect(c.locale).toBe('en');
	});

	it('names the build dev when the sha is empty', () => {
		publicEnv.env = { PUBLIC_BUILD_SHA: '' };
		expect(captureContext().buildSha).toBe('dev');
	});
});
