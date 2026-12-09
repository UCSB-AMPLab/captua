// The request layer of the API client: the base address, the session cookie,
// CSRF and interface-version headers, the time limits, the error classes
// (AuthError, ApiError), the sign-out that ends a rejected session, and
// apiRequest() and apiRequestBlob(), which every resource module sends its
// requests through. The other modules import from here; this module imports
// none of them. Code outside src/lib/api/ imports it through $lib/api.
//
// Version: 0.5.0

import { browser } from '$app/environment';
import { goto } from '$app/navigation';
import { env } from '$env/dynamic/public';
import { get } from 'svelte/store';
import { resolveApiBase } from '../api-base';
import { fetchFromBackend } from '../backend-version';
import { m } from '../i18n';
import { INTERFACE_VERSION, INTERFACE_VERSION_HEADER } from '../interface-version';
import { authStore } from '../stores/auth';
import { sessionRenewals } from '../session-keepalive';

// See api-base.ts for which base applies where.
export function getApiBase(): string {
	return resolveApiBase(browser, env);
}

// The session is an httpOnly cookie the backend sets at login (NEH-61). No
// script reads it, and no URL carries a token. The browser attaches the cookie
// to a fetch made with credentials: 'include' (needed in development, where
// the API is on another origin) and, by itself, to <img src> and download
// links. The backend refuses a cookie-authenticated request whose method is
// not GET, HEAD or OPTIONS unless it carries X-Requested-With (its CSRF
// check); every request from here carries it. Every request also carries the
// version of this interface build (interface-version.ts): the backend refuses
// a request that can change something from any other build.
// How long Salir waits for POST /auth/logout before it clears the local
// session anyway, so a backend that accepts the connection and never answers
// cannot leave the operator looking signed in.
export const LOGOUT_TIMEOUT_MS = 5000;

export const CSRF_HEADER = 'X-Requested-With';
const CSRF_HEADER_VALUE = 'XMLHttpRequest';

type HeaderMap = { [key: string]: string };

// Header pairs from any HeadersInit form: a plain object, an array of pairs,
// or a Headers object (whose names come back lower-cased).
function headerPairs(headers: HeadersInit | undefined): [string, string][] {
	if (!headers) return [];
	if (headers instanceof Headers) {
		const pairs: [string, string][] = [];
		headers.forEach((value, name) => pairs.push([name, value]));
		return pairs;
	}
	if (Array.isArray(headers)) return headers.map(([name, value]) => [name, value]);
	return Object.entries(headers);
}

// Merges header sets into one plain object, later sets winning. Names are
// compared without case, as HTTP compares them, so no header goes out twice.
function mergeHeaders(...sets: (HeadersInit | undefined)[]): HeaderMap {
	const out: HeaderMap = {};
	for (const set of sets) {
		for (const [name, value] of headerPairs(set)) {
			for (const existing of Object.keys(out)) {
				if (existing.toLowerCase() === name.toLowerCase()) delete out[existing];
			}
			out[name] = value;
		}
	}
	return out;
}

// RequestInit for every fetch to the API, apiRequest()'s and those outside it
// (camera preview polling, the image ZIP download, the image probes, logout,
// power): it sends the session cookie, the CSRF header and the interface's
// version, and keeps the caller's other options and headers.
export function sessionRequestInit(init: RequestInit = {}): RequestInit {
	return {
		...init,
		credentials: 'include',
		headers: mergeHeaders(init.headers, {
			[CSRF_HEADER]: CSRF_HEADER_VALUE,
			[INTERFACE_VERSION_HEADER]: INTERFACE_VERSION
		})
	};
}

// Every request to the backend, apiRequest()'s and those sent with fetch
// directly, here and in the components: no request once an answer of another
// release has been refused in this page, and a successful answer is handed on
// only when it states this build's own release (backend-version.ts). In the
// browser a refused answer raises the notice that asks for a reload; on the
// frontend's own server it is refused and nothing more.
export function backendFetch(input: string, init: RequestInit = {}): Promise<Response> {
	return fetchFromBackend((url, options) => fetch(url, options), input, init, {
		latch: browser,
		message: get(m).backend_changed_title
	});
}

// Thrown for 401/403 responses so callers that care can distinguish an
// auth failure from any other API error (most existing catch blocks just
// read `.message`, which still works since this extends Error).
// `detail` is the response's structured detail when it had one, as on
// ApiError: the 403 for an operator in Fisqua mode carries
// `{code: "volumes_from_fisqua", message}` (NEH-311). Undefined for a
// string detail, which every 401 has.
export class AuthError extends Error {
	status: number;
	detail?: unknown;
	constructor(status: number, message: string, detail?: unknown) {
		super(message);
		this.name = 'AuthError';
		this.status = status;
		this.detail = detail;
	}
}

// Thrown for any other non-ok response so callers that need the raw
// `detail` payload (e.g. the export endpoint's structured
// `{ message, blocking_record_ids }` body) can inspect it, while
// `.message` still reads as a normal string for existing catch blocks
// that only care about the text (most of them).
//
// `status` is the HTTP status of the response, so a caller can tell a 429
// (login throttle) or a 5xx (backend still booting behind Nginx) from any
// other failure. `retryAfter` is the raw `Retry-After` header, or null when
// the response had none or the browser did not expose it.
export class ApiError extends Error {
	detail?: unknown;
	status?: number;
	retryAfter: string | null;
	constructor(
		message: string,
		detail?: unknown,
		status?: number,
		retryAfter: string | null = null
	) {
		super(message);
		this.name = 'ApiError';
		this.detail = detail;
		this.status = status;
		this.retryAfter = retryAfter;
	}
}

// Endpoints where a 401 means "bad input" (wrong credentials, wrong old
// password), not "your session is dead" — there's either no session yet or
// the session is perfectly valid, so these must NOT trigger the global
// clear-session-and-redirect below.
const SESSION_EXEMPT_ENDPOINTS = ['/auth/login', '/auth/password-reset'];

// Whether a failed response means this tab's session is dead and must be
// cleared. Shared by apiRequest() and apiRequestBlob(); the reasoning is in
// the comment above its use in apiRequest(). A request whose signal was
// aborted (by its caller, or by its time limit) has no say: its caller has
// stopped listening, and a 401 for it can arrive after a sign-in that the
// clearing would undo (NEH-415).
function isDeadSession(status: number, endpoint: string, signal?: AbortSignal | null): boolean {
	if (signal?.aborted) return false;
	if (status !== 401) return false;
	if (SESSION_EXEMPT_ENDPOINTS.some((p) => endpoint.startsWith(p))) return false;
	return authStore.isAuthenticated();
}

// Time limits for requests made through apiRequest() and apiRequestBlob()
// (NEH-356). A request with no complete answer by then is aborted and
// rejects with a TimeoutError whose message is the existing "request failed"
// text, so a caller's handling of a failed fetch applies to it. A call passes
// `timeoutMs` to use another limit; a caller's own `signal` still cancels the
// request, with its own reason.
//
// On the appliance every request goes through nginx, whose
// proxy_read_timeout is 120 s, and 300 s for POST /cameras/capture and
// /cameras/capture/dual: a backend still silent by then has been answered
// with a 504, which the caller sees as an ApiError with status 504.
// A limit above 120 s ends only a request that nothing answers at all (nginx
// down, a dropped link), or one made straight to the backend in development.
// A limit below 120 s (REQUEST_TIMEOUT_MS, HEALTH_REQUEST_TIMEOUT_MS,
// SESSION_REFRESH_TIMEOUT_MS, POWER_REQUEST_TIMEOUT_MS) can end a request the
// backend is still working on: the caller sees the TimeoutError, and the
// backend may still complete the work, so a change can be made although the
// page reported a failure.
//
// REQUEST_TIMEOUT_MS: requests that only read or write the catalogue.
export const REQUEST_TIMEOUT_MS = 60_000;
// Requests that wait on Fisqua (a code check: 10 s to connect, 60 s to read;
// a change of unit mode: up to two such calls), on the offsite bucket, on a
// system command, on files moved on disk, on one transaction over a whole
// volume, or on an upload.
export const SLOW_REQUEST_TIMEOUT_MS = 150_000;
// Every /cameras request. On the backend a capture can take about 225 s per
// camera before any wait for the camera's lock, and any other camera request
// waits for that lock while a capture holds it; behind nginx such a request
// is answered with a 504 at 120 s, a capture at 300 s, the same moment as
// this limit. Either timeout of a capture sends the capture screen into its
// check of the capture's id (src/lib/capture-check.ts). For the other camera
// requests this limit exists only to free the screen when nothing answers
// at all.
export const CAMERA_REQUEST_TIMEOUT_MS = 300_000;
// GET /health answers at once; the login page and the wait after a reboot
// ask it again when it fails.
export const HEALTH_REQUEST_TIMEOUT_MS = 15_000;
// POST /auth/refresh answers at once. Short because a sign-out waits for a
// renewal in flight before it sends its logout (see signOut below): a
// renewal nobody answers holds a sign-out back by at most this.
export const SESSION_REFRESH_TIMEOUT_MS = 10_000;
// POST /system/offsite and /system/offsite/import (NEH-341) answer when the
// save has ended, which the backend bounds at 28 minutes: the listing of the
// bucket (60 s), the stop of the schedulers and offsite jobs (600 s), the
// provisioning script (900 s, then 30 s after SIGTERM and 30 s after
// SIGKILL) and the listing with the saved config (60 s)
// (app/core/offsite_settings.py, provision_runner.py,
// fisqua_pairing_service.STOP_BOUND_SECONDS). This limit is above that bound.
export const OFFSITE_SAVE_TIMEOUT_MS = 30 * 60_000;
// POST /system/power answers once the order is logged; the helper that
// carries it out (bounded at 30 s) runs after the answer.
export const POWER_REQUEST_TIMEOUT_MS = 60_000;

// `timeoutMs`: the limit in milliseconds. A value that is not a positive
// finite number (Infinity, NaN, 0, a negative number, null) means
// REQUEST_TIMEOUT_MS.
export type ApiRequestOptions = RequestInit & { timeoutMs?: number };

function timeLimit(timeoutMs: unknown): number {
	return typeof timeoutMs === 'number' && Number.isFinite(timeoutMs) && timeoutMs > 0
		? timeoutMs
		: REQUEST_TIMEOUT_MS;
}

// Runs `send` with a signal that aborts after the limit or when the caller's
// signal aborts, and settles at either even if `send` is still reading a
// body. The timer is cleared however `send` ends. Exported for the requests
// that call fetch directly and for tests.
export async function withTimeLimit<T>(
	options: ApiRequestOptions,
	send: (init: RequestInit) => Promise<T>
): Promise<T> {
	const { timeoutMs, signal: callerSignal, ...init } = options;
	const controller = new AbortController();
	const timedOut = new DOMException(get(m).api_request_failed, 'TimeoutError');
	const onCallerAbort = () => controller.abort(callerSignal?.reason);
	if (callerSignal?.aborted) onCallerAbort();
	else callerSignal?.addEventListener('abort', onCallerAbort, { once: true });
	const timer = setTimeout(() => controller.abort(timedOut), timeLimit(timeoutMs));
	const aborted = new Promise<never>((_resolve, reject) => {
		if (controller.signal.aborted) reject(controller.signal.reason);
		controller.signal.addEventListener('abort', () => reject(controller.signal.reason), {
			once: true
		});
	});
	try {
		return await Promise.race([send({ ...init, signal: controller.signal }), aborted]);
	} catch (error) {
		// An older fetch rejects an aborted request with its own AbortError
		// rather than the signal's reason.
		if (controller.signal.aborted) throw controller.signal.reason;
		throw error;
	} finally {
		clearTimeout(timer);
		callerSignal?.removeEventListener('abort', onCallerAbort);
	}
}

// Sign-out is the last auth request this tab sends (NEH-355).
//
// Three requests change the session cookie, all sent from authApi: POST
// /auth/login and POST /auth/refresh set it, POST /auth/logout deletes it
// (app/api/auth.py: login, refresh_token, logout; no other endpoint sets or
// deletes it). A refresh processed after the logout would leave a valid
// eight-hour cookie in a tab that shows nobody signed in, so each sign-out
// sends its logout only once no refresh of this tab is in flight or can
// start, and no login of this tab is sent before that logout has ended:
//
// - Refresh is sent only by the keepalive, through sessionRenewals, which
//   starts no renewal once stop() has been called, until resume(); the
//   only caller of authApi.refreshSession() is that keepalive
//   (routes/+layout.svelte). Every sign-out calls stop() before it sends any
//   request and waits for the renewal in flight at that moment to settle. It
//   settles when its answer has been read, or when SESSION_REFRESH_TIMEOUT_MS
//   aborts it. The browser stores a
//   Set-Cookie when the response headers arrive and reads no response of an
//   aborted request, so whatever cookie that refresh brings is stored before
//   the logout is sent.
// - Login (authApi.login) first waits for every sign-out begun before it
//   (pendingSignOut), so its cookie comes after their logouts; only then does
//   it resume renewals.
// - The sign-outs are authApi.logout() (Salir in AccountMenu; the login page
//   closing a session whose role it does not know) and endRejectedSession(),
//   the sign-out for a session the backend has rejected: apiRequest() and
//   apiRequestBlob() call it on a 401 (through endDeadSession(), which also
//   goes to /login), and the dashboard layout calls it when /users/me answers
//   401 or 403 and the record is still set. It clears this tab's record at
//   once and sends a logout only when a renewal was in flight: the backend
//   has just refused the cookie, so without a renewal there is no valid
//   cookie to delete; a renewal sent before the refusal may still bring a
//   new one, and the logout follows it. No other code clears the record of
//   the session.
//
// This orders the requests of one tab only. On sign-out the backend ends
// every session of the user (the testing account excepted, which several
// people share), so another tab, or a request replayed with an earlier
// cookie, is refused afterwards. The cookie is shared by the tabs of one
// browser, so a logout this tab sends late also deletes the cookie of a
// sign-in made meanwhile in another tab, and ends that session too when it
// is the same user's.
export let pendingSignOut: Promise<void> = Promise.resolve();

// A sign-out that fails still counts as ended: a rejection kept in
// pendingSignOut would make every later sign-in of this page fail.
export function signOut(work: Promise<void>): Promise<void> {
	const ended = work.catch(() => undefined);
	pendingSignOut = Promise.all([pendingSignOut, ended]).then(() => undefined);
	return work;
}

// POST /auth/logout, ended after LOGOUT_TIMEOUT_MS. Never rejects: with the
// backend unreachable or too slow, nothing more can be done from the page.
export async function sendLogoutRequest(): Promise<void> {
	try {
		await withTimeLimit({ timeoutMs: LOGOUT_TIMEOUT_MS }, (init) =>
			backendFetch(`${getApiBase()}/auth/logout`, sessionRequestInit({ ...init, method: 'POST' }))
		);
	} catch {
		// The cookie then stays until it expires.
	}
}

// The sign-out for a session the backend has rejected (see the comment above).
export function endRejectedSession(): void {
	authStore.clearSession();
	signOut(
		sessionRenewals.stop().then((wasInFlight) => (wasInFlight ? sendLogoutRequest() : undefined))
	);
}

// The sign-out on a 401 that means this tab's session is dead (isDeadSession),
// and after the user's own password change, which has ended every session of
// the user, this one included.
export function endDeadSession(): void {
	endRejectedSession();
	if (!window.location.pathname.startsWith('/login')) {
		goto('/login');
	}
}

// The text of an error answer, and its detail when the detail is structured
// (undefined for a string detail): the detail's message, or the detail as
// JSON when it has none, or the detail as text (an empty string, 0 and false
// included), or "HTTP <status>" for an answer with no detail or a null one,
// or the request-failed text for a body that is not JSON.
async function errorDetailOf(response: Response): Promise<{ message: string; detail: unknown }> {
	const errorData = await response.json().catch(() => ({ detail: get(m).api_request_failed }));
	const detail = errorData.detail ?? `HTTP ${response.status}`;
	// Some endpoints (e.g. the export blockers check) return a structured
	// `detail` object instead of a string. Stringifying that object
	// directly would throw "[object Object]" at callers, so pull out a
	// readable message while keeping the raw detail available via ApiError.
	if (typeof detail !== 'object' || detail === null) {
		return { message: String(detail), detail: undefined };
	}
	return { message: (detail as { message?: string }).message || JSON.stringify(detail), detail };
}

// The error for an answer that is not ok, shared by apiRequest() and
// apiRequestBlob(): an AuthError for a 401 or 403, an ApiError for anything
// else, each with the detail's text as its message. A 401 that means this
// tab's session is dead also ends the session first (endDeadSession).
async function throwResponseError(
	response: Response,
	endpoint: string,
	signal: RequestInit['signal']
): Promise<never> {
	const { message, detail } = await errorDetailOf(response);

	// 401 means the session cookie is missing/invalid/expired (or its user
	// was deactivated) — the session is genuinely dead, so clear it globally.
	// Unless this tab had no session at all, which isDeadSession() checks.
	// A 401 cannot mean "your session died" when there was no session, and
	// reading it that way broke first-run setup: POST /auth/register on the
	// first-user path 401s on a wrong bootstrap token (auth.py), the
	// redirect fired, and the operator landed on /login — which on a fresh
	// appliance has no account to log into. The setup page has handled that
	// 401 all along and never got to render it.
	// Logging out in another tab clears the cookie for every tab but leaves
	// this tab's authStore holding the old user, which the route guards read.
	// The next request then gets a 401 while this tab still shows itself as
	// signed in; the user in authStore counts as a session here, so that 401
	// clears it.
	// 403 means the session is fine but the role/permission check for this one
	// action failed (RoleChecker and every per-resource permission check in
	// the backend run strictly after get_current_user, which is what raises
	// 401 — so a 403 nearly always means a valid, active session. The
	// exceptions are POST /auth/login, which returns 403 for an inactive user
	// with no session at all, and POST /auth/register, which returns 403 when
	// the caller's otherwise valid session belongs to an inactive user; and
	// the backend's CSRF check returns 403 for a cookie-authenticated state
	// change without X-Requested-With. All are harmless here, because a 403
	// never clears the session). Treating it the same as a dead session would silently log a
	// user out of a perfectly good session over a single denied action, and
	// would swallow the inline "you can't do that" errors that callers
	// (e.g. project member management, bulk status changes) already show.
	// Only meaningful in the browser: clears the stale/rejected session and
	// routes to /login so the UI never keeps rendering as a broken
	// "logged-in" shell against a session the backend has already rejected.
	if (isDeadSession(response.status, endpoint, signal) && browser) {
		endDeadSession();
	}

	if (response.status === 401 || response.status === 403) {
		// Pass the extracted string, not the raw detail: if an auth error ever
		// carries a structured detail body, Error.message must stay readable.
		throw new AuthError(response.status, message, detail);
	}

	throw new ApiError(message, detail, response.status, response.headers.get('Retry-After'));
}

// API request helper with authentication
export function apiRequest<T>(endpoint: string, options: ApiRequestOptions = {}): Promise<T> {
	return withTimeLimit(options, (init) => sendApiRequest<T>(endpoint, init));
}

async function sendApiRequest<T>(endpoint: string, options: RequestInit): Promise<T> {
	// An absolute endpoint (the backend's loopback address, which the quick
	// scan screen asks for its USB copy on the unit) is sent as it is.
	const base = /^https?:\/\//.test(endpoint) ? '' : getApiBase();

	// A FormData body (a file upload) goes without a Content-Type, so the
	// browser writes the multipart one with its boundary.
	const isMultipart = typeof FormData !== 'undefined' && options.body instanceof FormData;

	const response = await backendFetch(
		`${base}${endpoint}`,
		sessionRequestInit({
			...options,
			headers: mergeHeaders(
				isMultipart ? {} : { 'Content-Type': 'application/json' },
				options.headers
			)
		})
	);

	if (!response.ok) await throwResponseError(response, endpoint, options.signal);

	if (response.status === 204 || response.headers.get('content-length') === '0') {
		return undefined as T;
	}

	return response.json();
}

// Sibling of apiRequest() for endpoints that return a binary body (e.g. a
// captured image) instead of JSON. apiRequest() always calls
// response.json() on success, which would corrupt a binary payload, so a
// caller that needs the raw blob (and its response headers) needs its own
// helper rather than a special case inside apiRequest(). Same credentials,
// same 401/403 handling, same error-body parsing into the thrown Error's
// message and the same time limits as apiRequest().
export function apiRequestBlob(
	endpoint: string,
	options: ApiRequestOptions = {}
): Promise<{ blob: Blob; headers: Headers }> {
	return withTimeLimit(options, (init) => sendApiRequestBlob(endpoint, init));
}

async function sendApiRequestBlob(
	endpoint: string,
	options: RequestInit
): Promise<{ blob: Blob; headers: Headers }> {
	const base = getApiBase();

	const response = await backendFetch(`${base}${endpoint}`, sessionRequestInit(options));

	if (!response.ok) await throwResponseError(response, endpoint, options.signal);

	return { blob: await response.blob(), headers: response.headers };
}
