// NEH-253: the join form's checks before sending (joinFormProblems) refuse
// what the backend's join_problems refuses (app/core/network_credentials.py),
// with the same code and in the same order: the SSID by its UTF-8 length and line
// breaks; a WPA2/WPA3 password by any ASCII control character and by its
// UTF-8 length; an institutional password, username and outer identity by
// line breaks only; the sign-in server name by the backend's host-name rule.
// Also what a refused or failed forget of a saved network leads to
// (forgetOutcome), and where and in which words each refusal code of a
// join is shown (refusalField, refusalText).
//
// Version: 0.5.0

import { describe, expect, it } from 'vitest';
import { en } from '$lib/i18n/en';
import {
	forgetOutcome,
	joinFormProblems,
	refusalField,
	refusalText,
	type JoinForm
} from './network-text';

function form(over: Partial<JoinForm>): JoinForm {
	return {
		ssid: 'Reading-Room-2',
		security: 'password',
		password: 'Secret-Pa55word',
		identity: '',
		serverName: '',
		anonymousIdentity: '',
		...over
	};
}

const ENTERPRISE: Partial<JoinForm> = {
	security: 'enterprise',
	identity: 'jdoe@example.edu',
	password: 'Secret-Pa55word',
	serverName: 'radius.example.edu'
};

describe('joinFormProblems: the SSID', () => {
	it.each([
		['', ['ssid_invalid']],
		['a'.repeat(32), []],
		['a'.repeat(33), ['ssid_invalid']],
		// 16 two-byte letters are 32 bytes; 17 are 34.
		['é'.repeat(16), []],
		['é'.repeat(17), ['ssid_invalid']],
		['Room\n2', ['ssid_invalid']],
		['Room\r2', ['ssid_invalid']],
		['Room\u00002', ['ssid_invalid']],
		// A tab is not a line break: the backend accepts it in an SSID.
		['Room\t2', []]
	])('%j: %j', (ssid, codes) => {
		expect(joinFormProblems(form({ ssid, security: 'open', password: '' }))).toEqual(codes);
	});

	it('comes before the password codes', () => {
		expect(joinFormProblems(form({ ssid: '', password: '' }))).toEqual([
			'ssid_invalid',
			'password_required'
		]);
	});
});

describe('joinFormProblems: a WPA2/WPA3 password', () => {
	it.each([
		['', ['password_required']],
		['abc\tdefgh', ['password_invalid']],
		['\tabcdefgh', ['password_invalid']],
		['abcdefgh\u001b', ['password_invalid']],
		['abcdefgh\u007f', ['password_invalid']],
		['abcd\nefgh', ['password_invalid']],
		['abcdefg', ['password_length']],
		['abcdefgh', []],
		['a'.repeat(63), []],
		['a'.repeat(64), ['password_length']],
		// Four two-byte letters are 8 bytes, though 4 characters.
		['éééé', []],
		// 32 two-byte letters are 64 bytes; 16 emoji are 64 bytes in 32 UTF-16 units.
		['é'.repeat(32), ['password_length']],
		['😀'.repeat(16), ['password_length']],
		['😀'.repeat(15) + 'abc', []],
		// A control character is reported, not the length.
		['\t', ['password_invalid']]
	])('%j: %j', (password, codes) => {
		expect(joinFormProblems(form({ password }))).toEqual(codes);
	});
});

describe('joinFormProblems: an institutional network', () => {
	it('accepts a tab in the password, the username and the outer identity', () => {
		expect(
			joinFormProblems(
				form({
					...ENTERPRISE,
					password: '\tpass',
					identity: 'j\tdoe',
					anonymousIdentity: 'any\tone'
				})
			)
		).toEqual([]);
	});

	it('has no length rule for the password', () => {
		expect(joinFormProblems(form({ ...ENTERPRISE, password: 'x' }))).toEqual([]);
		expect(joinFormProblems(form({ ...ENTERPRISE, password: 'x'.repeat(200) }))).toEqual([]);
	});

	it('refuses line breaks and NUL, field by field, in the backend order', () => {
		expect(
			joinFormProblems(
				form({
					...ENTERPRISE,
					password: 'a\nb',
					identity: 'j\rdoe',
					anonymousIdentity: 'any\u0000one',
					serverName: '10.0.0.1'
				})
			)
		).toEqual([
			'password_invalid',
			'identity_invalid',
			'anonymous_identity_invalid',
			'server_name_invalid'
		]);
	});

	it('missing fields', () => {
		expect(
			joinFormProblems(form({ security: 'enterprise', password: '', identity: '', serverName: '' }))
		).toEqual(['password_required', 'identity_required', 'server_name_required']);
	});

	it.each([
		['radius.example.edu', []],
		['radius', ['server_name_invalid']],
		['radius.example.123', ['server_name_invalid']],
		['-radius.example.edu', ['server_name_invalid']],
		['radius..example.edu', ['server_name_invalid']],
		['rádius.example.edu', ['server_name_invalid']],
		['radius.example.edu\n', ['server_name_invalid']]
	])('server name %j: %j', (serverName, codes) => {
		expect(joinFormProblems(form({ ...ENTERPRISE, serverName }))).toEqual(codes);
	});
});

describe('forgetOutcome', () => {
	const refused = (status: number, codes?: string[]) => ({
		status,
		detail: codes ? { message: 'x', problems: codes.map((code) => ({ code })) } : 'x'
	});

	it('no HTTP answer: the outcome is read again', () => {
		expect(forgetOutcome(new TypeError('Failed to fetch'), false)).toBe('reread');
		expect(forgetOutcome(new DOMException('Aborted', 'AbortError'), true)).toBe('reread');
		expect(forgetOutcome(null, false)).toBe('reread');
		expect(forgetOutcome({ status: '404' }, false)).toBe('reread');
	});

	it('the network in use: confirmed first, and a failure once forced', () => {
		expect(forgetOutcome(refused(409, ['connection_active']), false)).toBe('confirm');
		expect(forgetOutcome(refused(409, ['connection_active']), true)).toBe('failed');
		expect(forgetOutcome(refused(409, ['other', 'connection_active']), false)).toBe('confirm');
	});

	it('not_permitted, with or without force, before what the status says', () => {
		expect(forgetOutcome(refused(409, ['not_permitted']), false)).toBe('not_permitted');
		expect(forgetOutcome(refused(409, ['connection_active', 'not_permitted']), true)).toBe(
			'not_permitted'
		);
	});

	it('by status: 404 gone, 501 not available, 503 not answering, anything else a failure', () => {
		expect(forgetOutcome(refused(404), false)).toBe('gone');
		expect(forgetOutcome(refused(501), false)).toBe('not_available');
		expect(forgetOutcome(refused(503), true)).toBe('service_unavailable');
		expect(forgetOutcome(refused(500), false)).toBe('failed');
		expect(forgetOutcome(refused(409, ['unknown_code']), false)).toBe('failed');
		// Problem codes count only on a 409.
		expect(forgetOutcome(refused(404, ['not_permitted']), false)).toBe('gone');
	});
});

describe('joinFormProblems: an open network', () => {
	it('checks the SSID alone, whatever the other fields hold', () => {
		expect(
			joinFormProblems(
				form({
					security: 'open',
					password: '\n',
					identity: 'a\nb',
					anonymousIdentity: '\r',
					serverName: 'radius'
				})
			)
		).toEqual([]);
	});
});

describe('refusalField and refusalText', () => {
	it.each([
		['ssid_invalid', 'dialog', en.network_refusal_ssid_invalid],
		['password_required', 'password', en.network_refusal_password_required],
		['password_invalid', 'password', en.network_refusal_password_invalid],
		['password_length', 'password', en.network_refusal_password_length],
		['identity_required', 'identity', en.network_refusal_identity_required],
		['identity_invalid', 'identity', en.network_refusal_identity_invalid],
		[
			'anonymous_identity_invalid',
			'anonymousIdentity',
			en.network_refusal_anonymous_identity_invalid
		],
		['method_required', 'method', en.network_refusal_method_required],
		['inner_method_invalid', 'method', en.network_refusal_inner_method_invalid],
		['server_name_required', 'serverName', en.network_refusal_server_name_required],
		['server_name_invalid', 'serverName', en.network_refusal_server_name_invalid],
		['no_wifi_device', 'dialog', en.network_no_wifi_device],
		['not_permitted', 'dialog', en.network_refusal_not_permitted],
		['join_in_progress', 'dialog', en.network_refusal_join_in_progress],
		['something_new', 'dialog', en.network_refusal_other],
		['', 'dialog', en.network_refusal_other],
		['toString', 'dialog', en.network_refusal_other],
		['__proto__', 'dialog', en.network_refusal_other],
		['constructor', 'dialog', en.network_refusal_other]
	])('%j: shown at %s', (code, field, text) => {
		expect(refusalField(code)).toBe(field);
		expect(refusalText(code, en)).toBe(text);
	});
});
