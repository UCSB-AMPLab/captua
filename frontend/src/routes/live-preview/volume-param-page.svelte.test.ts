// This suite pins the query parameter that names the capture screen's
// volume. The screen reads ?volumeId=, and for one release also the 0.4.x
// name ?collectionId=, which an open tab or a bookmark from before the update
// can still hold (to be removed in 0.6.0); ?volumeId= wins when both are
// given. The API is mocked.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

const pageUrl = vi.hoisted(() => ({ href: 'http://localhost/live-preview' }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/stores', () => ({
	page: {
		subscribe(run: (value: { url: URL }) => void) {
			run({ url: new URL(pageUrl.href) });
			return () => {};
		}
	}
}));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { authStore, type AuthUser } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { resetUnit } from '$lib/unit-mode';
import '../../app.css';
import LivePreview from './+page.svelte';

const operator: AuthUser = {
	id: 1,
	username: 'operator1',
	email: null,
	role: 'operator',
	is_active: true
};

function json(body: unknown, status = 200) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

function volume(id: number, name: string) {
	return {
		id,
		name,
		project_id: 2,
		created_at: '2026-01-01T00:00:00',
		filename_stem: `tomo${id}`,
		custom_attributes: null
	};
}

beforeEach(() => {
	locale.set('es');
	authStore.setSession(operator);
	vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
		const path = new URL(String(input), 'http://localhost').pathname;
		if (path.endsWith('/system/unit')) {
			return json({
				mode: 'offline',
				projectsEnabled: true,
				projectsShown: true,
				defaultProjectId: 2,
				prerequisites: { backup: [], fisqua: [] }
			});
		}
		if (path.endsWith('/volumes/9')) return json(volume(9, 'Tomo 9'));
		if (path.endsWith('/volumes/17')) return json(volume(17, 'Tomo 17'));
		if (path.endsWith('/projects/2')) return json({ id: 2, name: 'AHR' });
		if (path.endsWith('/records/to-retake/summary'))
			return json({ pendingRecords: 0, volumes: [], turn: { state: 'free', unlockedBy: null } });
		return json([]);
	});
});
afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
	resetUnit();
});

const shownVolume = (container: HTMLElement) =>
	container.querySelector('.bc-volume')?.textContent ?? '';

describe('the capture screen’s volume parameter', () => {
	it('opens the volume of ?collectionId= when there is no ?volumeId=', async () => {
		pageUrl.href = 'http://localhost/live-preview?projectId=2&collectionId=9';
		const screen = render(LivePreview);
		await expect.poll(() => shownVolume(screen.container)).toContain('Tomo 9');
	});

	it('opens the volume of ?volumeId= when both are given', async () => {
		pageUrl.href = 'http://localhost/live-preview?projectId=2&collectionId=9&volumeId=17';
		const screen = render(LivePreview);
		await expect.poll(() => shownVolume(screen.container)).toContain('Tomo 17');
		expect(shownVolume(screen.container)).not.toContain('Tomo 9');
	});
});
