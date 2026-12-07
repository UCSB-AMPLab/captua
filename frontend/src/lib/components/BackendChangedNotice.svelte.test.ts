// The notice for a page whose unit now runs another release: shown over the
// whole page once an answer of another release has been refused
// (backend-version.ts), with one button, which reloads the page. Nothing
// closes it. The banner for a unit that is not answering stays away while it
// shows, since the page sends nothing more and its checks of the unit fail.
// It fits the unit's 800x480 screen and 1280x800 in both languages.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent } from 'vitest/browser';

import { locale, type Locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { es } from '$lib/i18n/es';
import { BackendChangedError, checkBackendAnswer } from '$lib/backend-version';
import { BACKEND_VERSION_HEADER } from '$lib/interface-version';
import { unitNotAnswering } from '$lib/unit-watch';
import '../../app.css';
import BackendChangedNotice from './BackendChangedNotice.svelte';
import UnitNotAnswering from './UnitNotAnswering.svelte';

function refuseAnAnswerOfAnotherRelease() {
	const response = new Response('{}', { status: 200 });
	response.headers.delete(BACKEND_VERSION_HEADER);
	expect(() => checkBackendAnswer(response, { latch: true })).toThrow(BackendChangedError);
}

beforeEach(() => locale.set('en'));
afterEach(() => {
	unitNotAnswering.set(false);
	vi.restoreAllMocks();
});

describe('the notice that the unit’s software has changed', () => {
	it('is not shown while every answer is of this build', async () => {
		render(BackendChangedNotice, { props: { onReload: vi.fn() } });
		await expect.poll(() => document.querySelector('[data-backend-changed]')).toBeNull();
	});

	it('covers the page once an answer is refused, and its one button reloads', async () => {
		const onReload = vi.fn();
		render(BackendChangedNotice, { props: { onReload } });

		refuseAnAnswerOfAnotherRelease();

		const dialog = page.getByRole('alertdialog', { name: en.backend_changed_title });
		await expect.element(dialog).toBeVisible();
		await expect.element(page.getByText(en.backend_changed_body)).toBeVisible();
		expect(document.querySelectorAll('[data-backend-changed] button')).toHaveLength(1);
		await page.getByRole('button', { name: en.unit_not_answering_reload }).click();
		expect(onReload).toHaveBeenCalledTimes(1);
	});

	it('is not closed by Escape', async () => {
		render(BackendChangedNotice, { props: { onReload: vi.fn() } });
		refuseAnAnswerOfAnotherRelease();
		await expect.element(page.getByRole('alertdialog')).toBeVisible();

		await userEvent.keyboard('{Escape}');

		await expect.element(page.getByRole('alertdialog')).toBeVisible();
	});

	it('keeps the banner for a unit that is not answering away', async () => {
		const { container } = render(UnitNotAnswering, { props: { onReload: vi.fn() } });
		unitNotAnswering.set(true);
		await expect.element(page.getByText(en.unit_not_answering)).toBeVisible();

		refuseAnAnswerOfAnotherRelease();

		await expect.poll(() => container.querySelector('[data-unit-not-answering]')).toBeNull();
	});

	for (const lang of ['en', 'es'] as Locale[]) {
		for (const [w, h] of [
			[800, 480],
			[1280, 800]
		] as const) {
			it(`fits at ${w}x${h} in ${lang}`, async () => {
				await page.viewport(w, h);
				locale.set(lang);
				render(BackendChangedNotice, { props: { onReload: vi.fn() } });
				refuseAnAnswerOfAnotherRelease();
				const msgs = lang === 'en' ? en : es;
				await expect.element(page.getByText(msgs.backend_changed_body)).toBeVisible();
				const card = document.querySelector('[data-backend-changed] [role="alertdialog"]')!;
				const box = card.getBoundingClientRect();
				expect(box.right).toBeLessThanOrEqual(w);
				expect(box.bottom).toBeLessThanOrEqual(h);
				expect(box.top).toBeGreaterThanOrEqual(0);
			});
		}
	}
});
