// Remote access (NEH-254) without the card: an answer of GET
// /network/tailscale checked field by field (readTailscaleStatus), and what
// the card shows for each read (remoteAccessView).
//
// Version: 0.5.0
import { describe, expect, it, vi } from 'vitest';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import type { TailscaleStatus } from '$lib/api';
import { readTailscaleStatus, remoteAccessView, type RemoteAccessState } from './remote-access';

const FULL = {
	installed: true,
	state: 'Running',
	online: true,
	name: 'captua-01',
	addresses: ['100.64.0.1', 'fd7a::1'],
	health: 2,
	needs_login: false
};

describe('readTailscaleStatus', () => {
	it('keeps a full answer as it is', () => {
		expect(readTailscaleStatus(FULL)).toEqual(FULL);
	});

	it.each([null, undefined, 'text', 3, { state: 'Running' }, { installed: 'yes' }])(
		'refuses %j',
		(data) => {
			expect(readTailscaleStatus(data)).toBeNull();
		}
	);

	it('reads every other field as missing when it has the wrong type', () => {
		expect(
			readTailscaleStatus({
				installed: false,
				state: 3,
				online: 'yes',
				name: 7,
				addresses: 'x',
				health: '2',
				needs_login: 'no'
			})
		).toEqual({
			installed: false,
			state: null,
			online: null,
			name: null,
			addresses: [],
			health: 0,
			needs_login: null
		});
	});

	it('drops an empty name and empty or non-text addresses', () => {
		const s = readTailscaleStatus({ ...FULL, name: '', addresses: ['', 4, '100.64.0.1', null] });
		expect(s?.name).toBeNull();
		expect(s?.addresses).toEqual(['100.64.0.1']);
	});

	it.each([
		[2.9, 2],
		[0, 0],
		[-1, 0],
		[Number.NaN, 0],
		[Number.POSITIVE_INFINITY, 0]
	])('health %j reads as %j', (health, count) => {
		expect(readTailscaleStatus({ ...FULL, health })?.health).toBe(count);
	});

	it('keeps false for online and needs_login', () => {
		const s = readTailscaleStatus({ ...FULL, online: false, needs_login: true });
		expect(s?.online).toBe(false);
		expect(s?.needs_login).toBe(true);
	});
});

const status = (over: Partial<TailscaleStatus>): TailscaleStatus => ({
	installed: true,
	state: 'Running',
	online: true,
	name: 'captua-01',
	addresses: ['100.64.0.1'],
	health: 0,
	needs_login: false,
	...over
});

const view = (s: RemoteAccessState) => remoteAccessView(s);

describe('remoteAccessView', () => {
	it('is null before the first answer', () => {
		expect(view({ status: null, error: null })).toBeNull();
	});

	it('a 503 is Not available with its line, whatever the last answer was', () => {
		expect(view({ status: status({ health: 3 }), error: 'service_unavailable' })).toEqual({
			badge: 'not_available',
			tone: 'off',
			line: 'unavailable',
			facts: false,
			warnings: 3
		});
		expect(view({ status: null, error: 'service_unavailable' })).toEqual({
			badge: 'not_available',
			tone: 'off',
			line: 'unavailable',
			facts: false,
			warnings: 0
		});
	});

	it('a failed read with no answer is Not available with no line', () => {
		expect(view({ status: null, error: 'failed' })).toEqual({
			badge: 'not_available',
			tone: 'off',
			line: null,
			facts: false,
			warnings: 0
		});
	});

	it('a failed read keeps showing the last answer', () => {
		expect(view({ status: status({}), error: 'failed' })?.badge).toBe('connected');
	});

	it('not installed: no warnings, whatever the health says', () => {
		expect(view({ status: status({ installed: false, health: 4 }), error: null })).toEqual({
			badge: 'not_installed',
			tone: 'off',
			line: 'not_installed',
			facts: false,
			warnings: 0
		});
	});

	it.each([
		[{ needs_login: true }, 'sign_in', 'warn', 'needs_login', false],
		[{ needs_login: null, state: 'NeedsLogin' }, 'sign_in', 'warn', 'needs_login', false],
		[{ state: 'NeedsMachineAuth' }, 'sign_in', 'warn', 'needs_login', false],
		[{}, 'connected', 'ok', null, true],
		[{ online: false }, 'not_connected', 'warn', 'not_connected', false],
		[{ online: null }, 'not_connected', 'warn', 'not_connected', false],
		[{ state: 'Starting' }, 'connecting', 'warn', null, false],
		[{ state: 'Stopped' }, 'off', 'off', 'off', false],
		[{ state: 'NoState' }, 'not_available', 'off', null, false],
		[{ state: null }, 'not_available', 'off', null, false]
	] as const)('%j: %s', (over, badge, tone, line, facts) => {
		expect(view({ status: status({ ...over, health: 1 }), error: null })).toEqual({
			badge,
			tone,
			line,
			facts,
			warnings: 1
		});
	});
});
