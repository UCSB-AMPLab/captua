// NEH-253: an answer of GET /network/status checked field by field
// (readNetworkStatus), each interface on its own: one that is not an
// interface is left out, and each field of the wrong type reads as missing.
//
// Version: 0.5.0
import { describe, expect, it, vi } from 'vitest';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { readNetworkStatus } from './network';

const WIFI = {
	device: 'wlan0',
	type: 'wifi',
	state: 'connected',
	connection: 'Reading-Room-2',
	mac: 'D8:3A:DD:4F:21:9D',
	ipv4: ['192.168.10.43/24'],
	ipv6: ['fe80::1/64'],
	gateway: '192.168.10.1',
	dns: ['192.168.10.1', 'fe80::1'],
	ssid: 'Reading-Room-2',
	signal: 64,
	connectionUuid: '0a6c3f2e-7f53-4b1e-9d4c-2f0e8a1b5c11'
};

const interfacesOf = (interfaces: unknown[]) =>
	readNetworkStatus({ interfaces, problems: [] })!.interfaces;

describe('readNetworkStatus: an interface', () => {
	it('keeps a full interface, field for field and in order', () => {
		const [read] = interfacesOf([WIFI]);
		expect(read).toEqual(WIFI);
		expect(Object.keys(read)).toEqual(Object.keys(WIFI));
	});

	it.each([
		['not an object', 'wlan0'],
		['null', null],
		['no device', { ...WIFI, device: 3 }],
		['another type', { ...WIFI, type: 'bluetooth' }],
		['no state', { ...WIFI, state: null }]
	])('leaves out %s', (_name, entry) => {
		expect(interfacesOf([entry, { ...WIFI, device: 'eth0', type: 'ethernet' }])).toHaveLength(1);
	});

	it('reads each field of the wrong type as missing', () => {
		const [read] = interfacesOf([
			{
				device: 'eth0',
				type: 'ethernet',
				state: 'disconnected',
				connection: 1,
				mac: false,
				ipv4: ['a', 2],
				ipv6: 'fe80::1',
				gateway: [],
				dns: [null],
				ssid: 5,
				signal: '64',
				connectionUuid: 7
			}
		]);
		expect(read).toEqual({
			device: 'eth0',
			type: 'ethernet',
			state: 'disconnected',
			connection: null,
			mac: null,
			ipv4: [],
			ipv6: [],
			gateway: null,
			dns: [],
			ssid: null,
			signal: null
		});
		expect('connectionUuid' in read).toBe(false);
	});

	it('keeps a null profile uuid, and leaves out one the answer does not give', () => {
		const [withNull, without] = interfacesOf([
			{ ...WIFI, connectionUuid: null },
			{ ...WIFI, connectionUuid: undefined }
		]);
		expect(withNull.connectionUuid).toBeNull();
		expect('connectionUuid' in withNull).toBe(true);
		expect('connectionUuid' in without).toBe(false);
	});
});
