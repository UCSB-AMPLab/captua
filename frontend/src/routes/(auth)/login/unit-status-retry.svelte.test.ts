// NEH-511: the kiosk can open the sign-in page before the backend answers.
// The page asks `/auth/setup/status` again every few seconds while the
// backend gives no answer (a network failure, a time limit, a 5xx, nginx's
// 502, 503 or 504), until one arrives: a unit with no account then goes to
// the first-run wizard, and any other unit gives the page its language. It
// stops asking when the page is left, when a sign-in starts, on a 4xx, and
// on an answer of another release.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent } from 'vitest/browser';

const gotoMock = vi.hoisted(() => vi.fn());
vi.mock('$app/navigation', () => ({ goto: gotoMock }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { get } from 'svelte/store';
import { authApi } from '$lib/api';
import { REQUEST_TIMEOUT_MS } from '$lib/api/client';
import { hasBackendChanged } from '$lib/backend-version';
import { BACKEND_VERSION_HEADER } from '$lib/interface-version';
import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { es } from '$lib/i18n/es';
import LoginPage from './+page.svelte';

type Answer = () => Response | Promise<Response>;

function json(body: unknown, status = 200, headers: Record<string, string> = {}) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json', ...headers }
	});
}

const noAccount: Answer = () => json({ needs_setup: true, default_language: 'en', local: false });
const spanishUnit: Answer = () =>
	json({ needs_setup: false, default_language: 'es', local: false });
const englishUnit: Answer = () =>
	json({ needs_setup: false, default_language: 'en', local: false });
const networkDown: Answer = () => Promise.reject(new TypeError('Failed to fetch'));
const gateway =
	(status: number): Answer =>
	() =>
		new Response('<html>Bad Gateway</html>', {
			status,
			headers: { 'Content-Type': 'text/html' }
		});
const hanging: Answer = () => new Promise<Response>(() => {});

// Each status request takes the next answer; the last one stays.
let answers: Answer[];
let signedIn: boolean;
// The answer to POST /auth/login; null signs in.
let loginAnswer: Answer | null;
let healthDown: boolean;
let asks: ReturnType<typeof vi.spyOn>;

const RETRY_WAIT = 3_000;
const asked = () => asks.mock.calls.length;

beforeEach(() => {
	vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
	locale.set('en');
	document.documentElement.lang = 'en';
	authStore.clearSession();
	gotoMock.mockReset();
	answers = [spanishUnit];
	signedIn = false;
	loginAnswer = null;
	healthDown = false;
	asks = vi.spyOn(authApi, 'setupStatus');
	vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
		const path = new URL(String(input), 'http://localhost').pathname;
		if (path === '/auth/setup/status') {
			const answer = answers.length > 1 ? answers.shift()! : answers[0];
			return answer();
		}
		if (path === '/auth/login') {
			if (loginAnswer) return loginAnswer();
			signedIn = true;
			return json({ access_token: null, token_type: 'cookie' });
		}
		if (path === '/users/me')
			return signedIn
				? json({
						id: 7,
						username: 'ana',
						email: null,
						role: 'operator',
						is_active: true,
						language: 'en'
					})
				: json({ detail: 'Not authenticated' }, 401);
		if (path === '/health' && healthDown) throw new TypeError('Failed to fetch');
		return json({ status: 'ok' });
	});
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
	authStore.clearSession();
	locale.set('en');
});

async function wait(ms: number) {
	await vi.advanceTimersByTimeAsync(ms);
}

describe('the unit status while the backend is not answering (NEH-511)', () => {
	it('asks again until an answer comes, then sends a unit with no account to the wizard', async () => {
		answers = [networkDown, gateway(503), noAccount];
		render(LoginPage);
		await expect.poll(asked).toBe(1);
		await wait(RETRY_WAIT);
		await expect.poll(asked).toBe(2);
		expect(gotoMock).not.toHaveBeenCalledWith('/setup');
		await wait(RETRY_WAIT);
		await expect.poll(asked).toBe(3);
		await expect.poll(() => gotoMock.mock.calls.some((c) => c[0] === '/setup')).toBe(true);
		await wait(RETRY_WAIT * 5);
		expect(asked()).toBe(3);
	});

	it('asks again after a request cut at its time limit', async () => {
		answers = [hanging, noAccount];
		render(LoginPage);
		await expect.poll(asked).toBe(1);
		await wait(REQUEST_TIMEOUT_MS);
		await wait(RETRY_WAIT);
		await expect.poll(asked).toBe(2);
		await expect.poll(() => gotoMock.mock.calls.some((c) => c[0] === '/setup')).toBe(true);
	});

	it("takes the unit's language from the answer and stops asking", async () => {
		answers = [gateway(502), spanishUnit];
		render(LoginPage);
		await expect.poll(asked).toBe(1);
		expect(get(locale)).toBe('en');
		await wait(RETRY_WAIT);
		await expect.poll(() => get(locale)).toBe('es');
		expect(document.documentElement.lang).toBe('es');
		expect(asked()).toBe(2);
		await wait(RETRY_WAIT * 5);
		expect(asked()).toBe(2);
		expect(gotoMock).not.toHaveBeenCalledWith('/setup');
	});

	it('stops asking once a sign-in starts, and does not navigate to the wizard', async () => {
		answers = [gateway(504)];
		render(LoginPage);
		await expect.poll(asked).toBe(1);
		await userEvent.fill(page.getByLabelText(en.common_username_label), 'ana');
		await userEvent.fill(
			page.getByLabelText(en.common_password_label, { exact: true }),
			'fake-pw8'
		);
		await userEvent.click(page.getByRole('button', { name: en.login_submit }));
		await expect.poll(() => signedIn).toBe(true);
		const before = asked();
		answers = [noAccount];
		await wait(RETRY_WAIT * 5);
		expect(asked()).toBe(before);
		expect(gotoMock).not.toHaveBeenCalledWith('/setup');
	});

	it('stops asking when the page is left', async () => {
		answers = [gateway(503)];
		const screen = render(LoginPage);
		await expect.poll(asked).toBe(1);
		screen.unmount();
		answers = [noAccount];
		await wait(RETRY_WAIT * 5);
		expect(asked()).toBe(1);
		expect(gotoMock).not.toHaveBeenCalled();
	});

	for (const status of [400, 404]) {
		it(`does not ask again after a ${status}`, async () => {
			answers = [() => json({ detail: 'x' }, status), noAccount];
			render(LoginPage);
			await expect.poll(asked).toBe(1);
			await wait(RETRY_WAIT * 5);
			expect(asked()).toBe(1);
			expect(gotoMock).not.toHaveBeenCalledWith('/setup');
		});
	}

	it('does not ask again after an answer of another release', async () => {
		answers = [
			() =>
				json({ needs_setup: true, default_language: 'en', local: false }, 200, {
					[BACKEND_VERSION_HEADER]: '0.0.1'
				}),
			noAccount
		];
		render(LoginPage);
		await expect.poll(asked).toBe(1);
		await expect.poll(hasBackendChanged).toBe(true);
		await wait(RETRY_WAIT * 5);
		expect(asked()).toBe(1);
		expect(gotoMock).not.toHaveBeenCalledWith('/setup');
	});

	it('asks again after a sign-in that opened no session', async () => {
		answers = [gateway(503)];
		loginAnswer = gateway(503);
		render(LoginPage);
		await expect.poll(asked).toBe(1);
		await userEvent.fill(page.getByLabelText(en.common_username_label), 'ana');
		await userEvent.fill(
			page.getByLabelText(en.common_password_label, { exact: true }),
			'fake-pw8'
		);
		await userEvent.click(page.getByRole('button', { name: en.login_submit }));
		await expect.element(page.getByText(en.login_error_backend_unavailable)).toBeVisible();
		answers = [noAccount];
		await wait(RETRY_WAIT);
		await expect.poll(() => gotoMock.mock.calls.some((c) => c[0] === '/setup')).toBe(true);
	});

	it('stops asking when the page is left during the wait', async () => {
		answers = [gateway(503)];
		const screen = render(LoginPage);
		await expect.poll(asked).toBe(1);
		await wait(1_000);
		const timers = vi.getTimerCount();
		screen.unmount();
		// The wait's timer is cleared at once, not left to run out.
		expect(vi.getTimerCount()).toBeLessThan(timers);
		answers = [noAccount];
		await wait(RETRY_WAIT * 5);
		expect(asked()).toBe(1);
		expect(gotoMock).not.toHaveBeenCalled();
	});

	it('shows the server as connected once the status is answered', async () => {
		healthDown = true;
		answers = [gateway(503), englishUnit];
		render(LoginPage);
		await expect.element(page.getByText(en.login_offline)).toBeVisible();
		await wait(RETRY_WAIT);
		await expect.element(page.getByText(en.login_connected)).toBeVisible();
	});

	for (const [name, empty] of [
		['an empty answer (204)', () => new Response(null, { status: 204 })],
		['a null answer', () => json(null)]
	] as const) {
		it(`does not ask again after ${name}`, async () => {
			answers = [empty, noAccount];
			render(LoginPage);
			await expect.poll(asked).toBe(1);
			await wait(RETRY_WAIT * 5);
			expect(asked()).toBe(1);
			expect(gotoMock).not.toHaveBeenCalledWith('/setup');
		});
	}

	async function failSignIn() {
		await userEvent.fill(page.getByLabelText(en.common_username_label), 'ana');
		await userEvent.fill(
			page.getByLabelText(en.common_password_label, { exact: true }),
			'fake-pw8'
		);
		await userEvent.click(page.getByRole('button', { name: en.login_submit }));
	}

	it("keeps the unavailable message, in the unit's language, once the unit answers", async () => {
		answers = [gateway(503)];
		loginAnswer = gateway(503);
		render(LoginPage);
		await expect.poll(asked).toBe(1);
		await failSignIn();
		await expect.element(page.getByText(en.login_error_backend_unavailable)).toBeVisible();
		answers = [spanishUnit];
		await wait(RETRY_WAIT);
		await expect.poll(() => get(locale)).toBe('es');
		await expect.element(page.getByRole('button', { name: es.login_submit })).toBeVisible();
		// The status route answering does not show that sign-in works again.
		await expect.element(page.getByText(es.login_error_backend_unavailable)).toBeVisible();
		expect(document.body.textContent).not.toContain(en.login_error_backend_unavailable);
	});

	it("shows a sign-in failure in the unit's language once it is applied", async () => {
		answers = [gateway(503)];
		loginAnswer = () => json({ detail: 'Incorrect username or password' }, 401);
		render(LoginPage);
		await expect.poll(asked).toBe(1);
		await failSignIn();
		await expect.element(page.getByText(en.login_error_bad_credentials)).toBeVisible();
		answers = [spanishUnit];
		await wait(RETRY_WAIT);
		await expect.poll(() => get(locale)).toBe('es');
		await expect.element(page.getByText(es.login_error_bad_credentials)).toBeVisible();
		expect(document.body.textContent).not.toContain(en.login_error_bad_credentials);
	});
});
