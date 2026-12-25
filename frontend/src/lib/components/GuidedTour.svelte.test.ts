// The guided tour on the page (NEH-95, NEH-318): the first-time dialog, the
// steps whose control is there, the tour that opens by itself on a screen's
// first visit, and stepping aside for an open panel or dialog.
//
// Version: 0.5.1
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';
import { page, userEvent } from 'vitest/browser';

const nav = vi.hoisted(() => ({ go: (_href: string) => {} }));
vi.mock('$app/stores', async () => {
	const { writable } = await import('svelte/store');
	const store = writable({ url: new URL('http://localhost/dashboard') });
	nav.go = (href) => store.set({ url: new URL(href, 'http://localhost') });
	return { page: { subscribe: store.subscribe } };
});
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { get } from 'svelte/store';
import { en } from '$lib/i18n/en';
import { locale } from '$lib/i18n';
import { tour } from '$lib/tour';
import { unitState } from '$lib/unit-mode';
import { authStore } from '$lib/stores/auth';
import GuidedTour from './GuidedTour.svelte';

const CAPTURE = '/live-preview?projectId=1&volumeId=5';
const CAPTURE_TARGETS = [
	'imagenes-camaras',
	'revisar-camaras',
	'boton-captura',
	'pares-capturados',
	'ir-a-revisar'
];
let made: HTMLElement[] = [];

function put(...targets: string[]) {
	for (const target of targets) {
		const el = document.createElement('button');
		el.dataset.tour = target;
		el.textContent = target;
		document.body.append(el);
		made.push(el);
	}
	return made[made.length - 1];
}

const heading = (name: string) => expect.element(page.getByRole('heading', { name, exact: true }));
const box = () => document.querySelector('.tour-box');
const settle = () => new Promise((r) => setTimeout(r, 150));

function clearMarks() {
	for (const key of Object.keys(localStorage))
		if (key.startsWith('captua_tour')) localStorage.removeItem(key);
}

beforeEach(() => {
	locale.set('en');
	clearMarks();
	nav.go('/dashboard');
	authStore.setSession({ id: 3, username: 'op', email: null, role: 'operator', is_active: true });
});

afterEach(() => {
	tour.stop();
	unitState.set(null);
	authStore.clearSession();
	clearMarks();
	made.forEach((el) => el.remove());
	made = [];
});

describe('the first-time dialog', () => {
	it('starts the overview tour on "Take the tour", and is not shown again', async () => {
		put('camaras', 'menu-cuenta');
		render(GuidedTour);
		tour.offerIfFirstTime(3);
		await heading(en.tour_invite_title).toBeVisible();
		expect(box()).toBeNull();
		await page.getByRole('button', { name: en.tour_take }).click();
		await heading(en.tour_cameras_title).toBeVisible();
		tour.stop();
		tour.offerIfFirstTime(3);
		expect(get(tour).offeredTo).toBeNull();
	});

	it.each(['button', 'Escape'])('declined with %s: no tour opens by itself', async (how) => {
		put(...CAPTURE_TARGETS);
		render(GuidedTour);
		tour.offerIfFirstTime(3);
		await heading(en.tour_invite_title).toBeVisible();
		if (how === 'Escape') await userEvent.keyboard('{Escape}');
		else await page.getByRole('button', { name: en.tour_invite_decline }).click();
		await expect.poll(() => document.querySelector('.ti-card')).toBeNull();
		nav.go(CAPTURE);
		await settle();
		expect(box()).toBeNull();
		tour.offerIfFirstTime(3);
		expect(get(tour).offeredTo).toBeNull();
	});

	it('asks again after a reload without an answer', () => {
		tour.offerIfFirstTime(3);
		tour.stop();
		tour.offerIfFirstTime(3);
		expect(get(tour).offeredTo).toBe(3);
	});
});

describe('the steps', () => {
	it('are those whose control is on the page, each with its highlight', async () => {
		put('paginas', 'capturar', 'exportar'); // no Send for review
		nav.go('/dashboard/projects/1/volumes/5');
		render(GuidedTour);
		tour.start('volume');
		for (const [n, title] of [
			en.tour_pages_title,
			en.tour_continue_title,
			en.tour_export_title
		].entries()) {
			await heading(title).toBeVisible();
			await expect.element(page.getByText(`${n + 1} / 3`)).toBeVisible();
			expect(document.querySelector('.tour-spot')).not.toBeNull();
			await page.getByRole('button', { name: n < 2 ? en.tour_next : en.tour_finish }).click();
		}
		await expect.poll(box).toBeNull();
		expect(get(tour).active).toBe(false);
	});

	it('wait, with nothing shown, until a control appears', async () => {
		render(GuidedTour);
		tour.start('overview');
		await settle();
		expect(box()).toBeNull();
		put('camaras');
		await heading(en.tour_cameras_title).toBeVisible();
	});

	it('go back and forth with the arrow keys', async () => {
		put('camaras', 'menu-cuenta');
		render(GuidedTour);
		tour.start('overview');
		await heading(en.tour_cameras_title).toBeVisible();
		await userEvent.keyboard('{ArrowRight}');
		await heading(en.tour_again_title).toBeVisible();
		await userEvent.keyboard('{ArrowLeft}');
		await heading(en.tour_cameras_title).toBeVisible();
	});
});

describe('a screen’s first visit, once the tours were accepted', () => {
	function accept() {
		tour.offerIfFirstTime(3);
		tour.accept();
	}

	it('opens the capture tour once, and ends the one before', async () => {
		put('camaras', ...CAPTURE_TARGETS);
		render(GuidedTour);
		accept();
		await heading(en.tour_cameras_title).toBeVisible();
		nav.go(CAPTURE);
		await heading(en.tour_pictures_title).toBeVisible();
		nav.go('/dashboard');
		await expect.poll(box).toBeNull();
		nav.go(CAPTURE);
		await settle();
		expect(box()).toBeNull();
	});

	it('leaves the capture screen without a volume alone', async () => {
		put(...CAPTURE_TARGETS);
		render(GuidedTour);
		accept();
		nav.go('/live-preview');
		await settle();
		expect(box()).toBeNull();
	});

	it('is not used up while a dialog hides the tour', async () => {
		put(...CAPTURE_TARGETS);
		const dialog = document.createElement('div');
		dialog.setAttribute('aria-modal', 'true');
		document.body.append(dialog);
		made.push(dialog);
		render(GuidedTour);
		accept();
		nav.go(CAPTURE);
		await settle();
		expect(box()).toBeNull();
		nav.go('/dashboard');
		await settle();
		dialog.remove();
		nav.go(CAPTURE);
		await heading(en.tour_pictures_title).toBeVisible();
	});
});

it('steps aside while the control it points at is open, and comes back', async () => {
	const line = put('fisqua-estado');
	unitState.set({
		mode: 'fisqua',
		projectsEnabled: false,
		projectsShown: false,
		defaultProjectId: null,
		prerequisites: { backup: [], fisqua: [] },
		keptVolumes: []
	});
	render(GuidedTour);
	tour.start('volume');
	await heading(en.tour_follow_title).toBeVisible();
	line.setAttribute('aria-expanded', 'true');
	await expect.poll(box).toBeNull();
	await userEvent.keyboard('{Escape}');
	expect(get(tour).active).toBe(true);
	line.setAttribute('aria-expanded', 'false');
	await heading(en.tour_follow_title).toBeVisible();
});
