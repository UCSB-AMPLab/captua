// The notice for a page whose unit now runs another release: shown over the
// whole page once an answer of another release has been refused
// (backend-version.ts), with one button, which reloads the page. Nothing
// closes it. The banner for a unit that is not answering stays away while it
// shows, since the page sends nothing more and its checks of the unit fail.
// It fits the unit's 800x480 screen and 1280x800 in both languages. While
// it shows, everything else on the page is inert, so that a dialog left open
// underneath can neither take the focus nor be activated from the keyboard.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent } from 'vitest/browser';

vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { locale, type Locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import { es } from '$lib/i18n/es';
import { BackendChangedError, checkBackendAnswer, resetBackendChanged } from '$lib/backend-version';
import { volumesApi, type Record as ApiRecord } from '$lib/api';
import { BACKEND_VERSION_HEADER } from '$lib/interface-version';
import { unitNotAnswering } from '$lib/unit-watch';
import '../../app.css';
import BackendChangedNotice from './BackendChangedNotice.svelte';
import UnitNotAnswering from './UnitNotAnswering.svelte';
import HandoverControls from './HandoverControls.svelte';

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

/** The child of <body> that holds `node`. */
function bodyChildOf(node: HTMLElement): HTMLElement {
	let el = node;
	while (el.parentElement && el.parentElement !== document.body) el = el.parentElement;
	return el;
}

describe('the page under the notice', () => {
	it('is inert while the notice shows, and not otherwise', async () => {
		const { container } = render(UnitNotAnswering, { props: { onReload: vi.fn() } });
		render(BackendChangedNotice, { props: { onReload: vi.fn() } });
		const wrapper = bodyChildOf(container);
		// Moved to <body> by a dialog (toBody), and one inert already.
		const moved = document.createElement('div');
		moved.innerHTML = '<button>covered</button>';
		document.body.append(moved);
		const inertBefore = document.createElement('div');
		inertBefore.inert = true;
		document.body.append(inertBefore);
		expect(wrapper.inert).toBe(false);
		expect(moved.inert).toBe(false);

		refuseAnAnswerOfAnotherRelease();
		await expect.element(page.getByRole('alertdialog')).toBeVisible();

		const notice = document.querySelector('[data-backend-changed]')!;
		expect(notice.parentElement).toBe(document.body);
		expect(notice.closest('[inert]')).toBeNull();
		expect(wrapper.inert).toBe(true);
		expect(moved.inert).toBe(true);
		// Added to <body> while it shows.
		const later = document.createElement('div');
		document.body.append(later);
		await expect.poll(() => later.inert).toBe(true);

		resetBackendChanged();
		await expect.poll(() => document.querySelector('[data-backend-changed]')).toBeNull();
		expect(wrapper.inert).toBe(false);
		expect(moved.inert).toBe(false);
		expect(later.inert).toBe(false);
		expect(inertBefore.inert).toBe(true);
		moved.remove();
		later.remove();
		inertBefore.remove();
	});

	it('keeps Tab, Shift+Tab and Enter from a dialog open underneath', async () => {
		locale.set('es');
		const promote = vi
			.spyOn(volumesApi, 'promote')
			.mockResolvedValue({ volume_id: 7, promoted: 1 });
		const records = [
			{
				id: 1,
				title: 'Registro 1',
				status: 'captured',
				capture_mode: 'single',
				images: [{ id: 1, record_id: 1, is_current: true }]
			}
		] as unknown as ApiRecord[];
		const screen = render(HandoverControls, { records, volumeId: 7, onChanged: vi.fn() });
		await screen.getByRole('button', { name: 'Enviar a revisión' }).click();
		await expect.element(screen.getByRole('dialog')).toBeVisible();
		(screen.getByRole('button', { name: 'Enviar', exact: true }).element() as HTMLElement).focus();
		const onReload = vi.fn();
		render(BackendChangedNotice, { props: { onReload } });

		refuseAnAnswerOfAnotherRelease();

		const reload = page.getByRole('button', { name: es.unit_not_answering_reload });
		await expect.element(reload).toHaveFocus();
		for (const key of [
			'{Tab}',
			'{Shift>}{Tab}{/Shift}',
			'{Tab}',
			'{Tab}',
			'{Shift>}{Tab}{/Shift}'
		]) {
			await userEvent.keyboard(key);
			await expect.element(reload).toHaveFocus();
		}
		// The dialog's own handler on the window, called as the browser calls it.
		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', cancelable: true }));
		await expect.element(reload).toHaveFocus();

		await userEvent.keyboard('{Enter}');
		expect(onReload).toHaveBeenCalledTimes(1);
		expect(promote).not.toHaveBeenCalled();
		await expect.element(screen.getByRole('dialog')).toBeVisible();
	});
});
