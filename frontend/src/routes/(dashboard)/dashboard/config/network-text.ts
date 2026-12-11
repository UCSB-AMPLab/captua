// Settings > Network (NEH-253): the texts and checks shared by the section
// and the join dialog. Every code the backend sends is translated here; the
// backend's English is never shown.
//
// Version: 0.5.0

import type { Messages } from '$lib/i18n';
import type { WifiNetwork, WifiSecurity } from '$lib/api';
import { formatApiDate } from '$lib/format-date';

/** Filled bars, 0 to 4, for a signal in percent. */
export function signalBars(signal: number | null | undefined): number {
	const s = signal ?? 0;
	if (s <= 0) return 0;
	if (s >= 70) return 4;
	if (s >= 50) return 3;
	if (s >= 30) return 2;
	return 1;
}

export function signalWord(signal: number, msgs: Messages): string {
	if (signal >= 70) return msgs.network_signal_strong;
	if (signal >= 50) return msgs.network_signal_good;
	if (signal >= 30) return msgs.network_signal_fair;
	return msgs.network_signal_weak;
}

export function securityLabel(security: WifiSecurity, msgs: Messages): string {
	if (security === 'open') return msgs.network_kind_open;
	if (security === 'password') return msgs.network_kind_password;
	return msgs.network_kind_enterprise;
}

/**
 * The time of a read in the interface's language (formatApiDate, as the
 * rest of the app writes dates): the time alone when it was on the day of
 * `now`, else with the day and month too, and the year when that differs.
 */
export function formatReadTime(ms: number, locale: 'es' | 'en', now: number = Date.now()): string {
	const at = new Date(ms);
	const today = new Date(now);
	const sameYear = at.getFullYear() === today.getFullYear();
	const sameDay =
		sameYear && at.getMonth() === today.getMonth() && at.getDate() === today.getDate();
	const time: Intl.DateTimeFormatOptions = {
		hour: '2-digit',
		minute: '2-digit',
		second: '2-digit'
	};
	const options: Intl.DateTimeFormatOptions = sameDay
		? time
		: { ...time, day: 'numeric', month: 'short', ...(sameYear ? {} : { year: 'numeric' }) };
	return formatApiDate(at.toISOString(), locale, options);
}

/** The networks in range, the one in use first, then by signal. */
export function orderNetworks(networks: WifiNetwork[]): WifiNetwork[] {
	return [...networks].sort(
		(a, b) =>
			Number(b.inUse) - Number(a.inUse) || b.signal - a.signal || a.ssid.localeCompare(b.ssid)
	);
}

export interface StatusWarning {
	title: string;
	body: string | null;
	tryText: string | null;
}

/** The warning of a GET /network/status problem; `wifi` picks the advice for a Wi-Fi interface. */
export function statusWarning(code: string, wifi: boolean, msgs: Messages): StatusWarning {
	switch (code) {
		case 'no_connection':
			return {
				title: msgs.network_warn_no_connection_title,
				body: msgs.network_warn_no_connection_body,
				tryText: msgs.network_warn_no_connection_try
			};
		case 'no_address':
			return {
				title: msgs.network_warn_no_address_title,
				body: msgs.network_warn_no_address_body,
				tryText: msgs.network_warn_no_address_try(wifi)
			};
		case 'link_local_only':
			return {
				title: msgs.network_warn_link_local_only_title,
				body: msgs.network_warn_link_local_only_body,
				tryText: msgs.network_warn_link_local_only_try(wifi)
			};
		case 'no_gateway':
			return {
				title: msgs.network_warn_no_gateway_title,
				body: msgs.network_warn_no_gateway_body,
				tryText: msgs.network_warn_no_gateway_try(wifi)
			};
		case 'no_dns':
			return {
				title: msgs.network_warn_no_dns_title,
				body: msgs.network_warn_no_dns_body,
				tryText: msgs.network_warn_no_dns_try(wifi)
			};
		default:
			return { title: msgs.network_warn_other_title, body: null, tryText: null };
	}
}

/** The sentence for a failed join (GET /network/wifi/join `problem.code`). */
export function joinFailureText(code: string | null | undefined, msgs: Messages): string {
	switch (code) {
		case 'wrong_password':
			return msgs.network_fail_wrong_password;
		case 'wrong_credentials':
			return msgs.network_fail_wrong_credentials;
		case 'server_name_mismatch':
			return msgs.network_fail_server_name_mismatch;
		case 'server_not_trusted':
			return msgs.network_fail_server_not_trusted;
		case 'timeout':
			return msgs.network_fail_timeout;
		case 'not_permitted':
			return msgs.network_fail_not_permitted;
		default:
			return msgs.network_fail_failed;
	}
}

/** Where a refusal of POST /network/wifi/join is shown: beside a field, or in the dialog. */
export type JoinField =
	| 'password'
	| 'identity'
	| 'anonymousIdentity'
	| 'method'
	| 'serverName'
	| 'dialog';

// Each refusal code shown beside a field; every other code is shown in the dialog.
const REFUSAL_FIELDS = new Map<string, JoinField>([
	['password_required', 'password'],
	['password_invalid', 'password'],
	['password_length', 'password'],
	['identity_required', 'identity'],
	['identity_invalid', 'identity'],
	['anonymous_identity_invalid', 'anonymousIdentity'],
	['method_required', 'method'],
	['inner_method_invalid', 'method'],
	['server_name_required', 'serverName'],
	['server_name_invalid', 'serverName']
]);

export function refusalField(code: string): JoinField {
	return REFUSAL_FIELDS.get(code) ?? 'dialog';
}

// The sentence for each refusal code; every other code reads network_refusal_other.
const REFUSAL_TEXTS = new Map<string, (msgs: Messages) => string>([
	['ssid_invalid', (msgs) => msgs.network_refusal_ssid_invalid],
	['password_required', (msgs) => msgs.network_refusal_password_required],
	['password_invalid', (msgs) => msgs.network_refusal_password_invalid],
	['password_length', (msgs) => msgs.network_refusal_password_length],
	['identity_required', (msgs) => msgs.network_refusal_identity_required],
	['identity_invalid', (msgs) => msgs.network_refusal_identity_invalid],
	['anonymous_identity_invalid', (msgs) => msgs.network_refusal_anonymous_identity_invalid],
	['method_required', (msgs) => msgs.network_refusal_method_required],
	['server_name_required', (msgs) => msgs.network_refusal_server_name_required],
	['server_name_invalid', (msgs) => msgs.network_refusal_server_name_invalid],
	['inner_method_invalid', (msgs) => msgs.network_refusal_inner_method_invalid],
	['no_wifi_device', (msgs) => msgs.network_no_wifi_device],
	['not_permitted', (msgs) => msgs.network_refusal_not_permitted],
	['join_in_progress', (msgs) => msgs.network_refusal_join_in_progress]
]);

export function refusalText(code: string, msgs: Messages): string {
	const text = REFUSAL_TEXTS.get(code);
	return text ? text(msgs) : msgs.network_refusal_other;
}

/** The problem codes of a 409 {message, problems}, or null for any other error. */
export function refusalCodes(error: unknown): string[] | null {
	if (typeof error !== 'object' || error === null) return null;
	const e = error as { status?: unknown; detail?: unknown };
	if (e.status !== 409 || typeof e.detail !== 'object' || e.detail === null) return null;
	const problems = (e.detail as { problems?: unknown }).problems;
	if (!Array.isArray(problems)) return null;
	return problems.map((p) =>
		p && typeof p === 'object' && typeof p.code === 'string' ? p.code : ''
	);
}

/**
 * What Settings > Network does after a refused or failed forget of a saved
 * network: 'reread' when no HTTP answer came (the unit may have forgotten
 * it), 'confirm' for the network in use when the forget was not forced,
 * otherwise the refusal to show: not permitted, gone (404), Wi-Fi not
 * available (501), the service not answering (503), or a failure.
 */
export type ForgetOutcome =
	| 'reread'
	| 'confirm'
	| 'not_permitted'
	| 'gone'
	| 'not_available'
	| 'service_unavailable'
	| 'failed';

export function forgetOutcome(error: unknown, force: boolean): ForgetOutcome {
	const status = (error as { status?: unknown } | null)?.status;
	if (typeof status !== 'number') return 'reread';
	return forgetRefusalByCode(refusalCodes(error), force) ?? forgetRefusalByStatus(status);
}

// The problem codes of a 409 that decide a forget's outcome, or null.
function forgetRefusalByCode(codes: string[] | null, force: boolean): ForgetOutcome | null {
	if (!codes) return null;
	if (codes.includes('connection_active') && !force) return 'confirm';
	return codes.includes('not_permitted') ? 'not_permitted' : null;
}

function forgetRefusalByStatus(status: number): ForgetOutcome {
	if (status === 404) return 'gone';
	if (status === 501) return 'not_available';
	if (status === 503) return 'service_unavailable';
	return 'failed';
}

// The backend's _LINE_BREAKS: a value with one would end its passwd-file line early.
const LINE_BREAK = /[\n\r\0]/;
// The backend's _has_control_character: an ASCII control character (below
// 32, or 127), which wpa_supplicant refuses in a WPA2/WPA3 passphrase.
// eslint-disable-next-line no-control-regex -- matching control characters is the purpose
const CONTROL_CHARACTER = /[\u0000-\u001f\u007f]/;

/** The length the backend measures: bytes of UTF-8, not UTF-16 units. */
function utf8Length(value: string): number {
	return new TextEncoder().encode(value).length;
}

// Labels of letters, digits and inner hyphens; at least two; the last not all
// digits: the backend's rule (app/core/network.py, _valid_server_name).
const LABEL = '[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?';
const HOSTNAME = new RegExp(`^${LABEL}(?:\\.${LABEL})+$`);

export function validServerName(name: string): boolean {
	if (!HOSTNAME.test(name)) return false;
	return !/^\d+$/.test(name.slice(name.lastIndexOf('.') + 1));
}

export interface JoinForm {
	ssid: string;
	security: WifiSecurity;
	password: string;
	identity: string;
	serverName: string;
	anonymousIdentity: string;
}

/**
 * The refusal codes the form can find before anything is sent: those of the
 * backend's join_problems (app/core/network_credentials.py), in its order,
 * for what the form can hold. method_required and inner_method_invalid
 * cannot arise, since the form always sends a method and, for PEAP,
 * MSCHAPv2.
 */
export function joinFormProblems(form: JoinForm): string[] {
	const codes: string[] = [];
	if (!form.ssid || utf8Length(form.ssid) > 32 || LINE_BREAK.test(form.ssid))
		codes.push('ssid_invalid');
	if (form.security === 'password') codes.push(...passphraseProblems(form.password));
	else if (form.security === 'enterprise') codes.push(...enterpriseProblems(form));
	return codes;
}

// A WPA2/WPA3 passphrase: given, with no control character, 8 to 63 bytes.
function passphraseProblems(password: string): string[] {
	if (!password) return ['password_required'];
	if (CONTROL_CHARACTER.test(password)) return ['password_invalid'];
	const length = utf8Length(password);
	return length < 8 || length > 63 ? ['password_length'] : [];
}

// An institutional network: the password, the username and the outer
// identity without line breaks, and a valid sign-in server name, in the
// backend's order.
function enterpriseProblems(form: JoinForm): string[] {
	const codes: string[] = [];
	if (!form.password) codes.push('password_required');
	else if (LINE_BREAK.test(form.password)) codes.push('password_invalid');
	if (!form.identity) codes.push('identity_required');
	else if (LINE_BREAK.test(form.identity)) codes.push('identity_invalid');
	if (form.anonymousIdentity && LINE_BREAK.test(form.anonymousIdentity))
		codes.push('anonymous_identity_invalid');
	if (!form.serverName) codes.push('server_name_required');
	else if (!validServerName(form.serverName)) codes.push('server_name_invalid');
	return codes;
}
