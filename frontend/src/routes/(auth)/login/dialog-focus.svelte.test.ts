// NEH-433: the Forgot password dialog takes the keyboard focus when it opens
// from the keyboard, and gives it back to the link that opened it.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent } from 'vitest/browser';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import LoginPage from './+page.svelte';

beforeEach(() => {
	locale.set('en');
	authStore.clearSession();
	vi.spyOn(globalThis, 'fetch').mockImplementation(
		async () =>
			new Response(JSON.stringify({ status: 'ok' }), {
				status: 200,
				headers: { 'Content-Type': 'application/json' }
			})
	);
});

afterEach(() => {
	vi.restoreAllMocks();
});

describe('login page: Forgot password and the keyboard focus', () => {
	for (const close of ['{Enter}', '{Escape}']) {
		it(`opens with the focus on Close and gives it back to the link on ${close}`, async () => {
			render(LoginPage);
			const link = page.getByRole('button', { name: en.login_forgot_link });
			(link.element() as HTMLElement).focus();
			await userEvent.keyboard('{Enter}');
			const dialog = page.getByRole('dialog', { name: en.login_forgot_dialog_aria });
			await expect.element(dialog.getByRole('button', { name: en.common_close })).toHaveFocus();
			await userEvent.keyboard(close);
			await expect.element(dialog).not.toBeInTheDocument();
			await expect.element(link).toHaveFocus();
		});
	}
});
