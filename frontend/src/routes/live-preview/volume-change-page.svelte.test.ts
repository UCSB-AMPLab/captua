// The capture screen when its address names another volume while the page
// stays mounted (SvelteKit keeps the page when a history jump goes from one
// volume's capture screen to another's): what the screen knows about the old
// volume (its name, its missing stem, whether it is a testing volume, its
// Fisqua notes) is cleared, the new volume is read, and an answer about the
// old volume that arrives afterwards changes nothing. When the address also
// names another project, the project's name is cleared and read again, and
// the digitisation lists are read again for the new volume's instruction
// band (NEH-469).
// Every request is answered by a fetch mock keyed on the path; the page's
// URL is a store the tests can change.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

const current = vi.hoisted(() => {
	const subs = new Set<(v: { url: URL }) => void>();
	return {
		url: '',
		subs,
		set(url: string) {
			this.url = url;
			for (const run of subs) run({ url: new URL(url) });
		}
	};
});

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/stores', () => ({
	page: {
		subscribe(run: (value: { url: URL }) => void) {
			run({ url: new URL(current.url) });
			current.subs.add(run);
			return () => current.subs.delete(run);
		}
	}
}));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { authStore } from '$lib/stores/auth';
import { locale } from '$lib/i18n';
import { resetUnit } from '$lib/unit-mode';
import '../../app.css';
import LivePreview from './+page.svelte';

function json(body: unknown, status = 200) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

function volume(id: number, name: string, stem: string | null) {
	return {
		id,
		name,
		project_id: 2,
		created_at: '2026-01-01T00:00:00',
		filename_stem: stem,
		custom_attributes: null
	};
}

// Each volume's answer; a function lets a test hold it.
let volumes: { [id: number]: () => Response | Promise<Response> };
let volumeReads: number[];
// The digitisation lists' answer, and how many times they were read.
let lists: () => Response | Promise<Response>;
let listReads: number;

function listItem(position: number, volumeId: number, projectId: number, notes: string) {
	return {
		position,
		sequence: position,
		referenceCode: `co-ahr-${position}`,
		filenameStem: `co-ahr-${position}`,
		title: `Tomo ${position}`,
		notes,
		action: null,
		volumeId,
		projectId,
		status: null,
		doneMark: null
	};
}

const twoVolumeLists = [
	{
		listId: 'queue',
		listName: 'queue',
		projectId: 2,
		importedAt: '2026-10-27T15:00:00',
		listFileMissing: false,
		items: [listItem(1, 9, 2, 'Notas del tomo 17'), listItem(2, 10, 3, 'Notas del tomo 18')]
	}
];

beforeEach(() => {
	locale.set('es');
	current.url = 'http://localhost/live-preview?projectId=2&volumeId=9';
	volumeReads = [];
	lists = () => json([]);
	listReads = 0;
	authStore.setSession({ id: 1, username: 'op', email: null, role: 'operator', is_active: true });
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
		const vol = path.match(/\/volumes\/(\d+)$/);
		if (vol) {
			const id = Number(vol[1]);
			volumeReads.push(id);
			return volumes[id]();
		}
		if (path.endsWith('/imports/digitisation-lists')) {
			listReads++;
			return lists();
		}
		if (path.endsWith('/projects/2')) return json({ id: 2, name: 'AHR' });
		if (path.endsWith('/projects/3')) return json({ id: 3, name: 'Otro proyecto' });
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

const banner = (c: HTMLElement) => c.querySelector('.needs-stem-banner');
const volumeName = (c: HTMLElement) => c.querySelector('.bc-volume')?.textContent?.trim() ?? '';
const projectName = (c: HTMLElement) => c.querySelector('.bc-project')?.textContent?.trim() ?? '';
const band = (c: HTMLElement) => c.querySelector('.capture-instruction')?.textContent ?? '';

describe('capture screen: another volume on the same mounted page', () => {
	it('drops the old volume’s missing stem and name and reads the new volume', async () => {
		volumes = {
			9: () => json(volume(9, 'Tomo 17', null)),
			10: () => json(volume(10, 'Tomo 18', 'AHR-T18'))
		};
		const screen = render(LivePreview);
		await expect.poll(() => banner(screen.container)).not.toBeNull();
		await expect.poll(() => volumeName(screen.container)).toContain('Tomo 17');

		current.set('http://localhost/live-preview?projectId=2&volumeId=10');

		await expect.poll(() => volumeReads).toContain(10);
		await expect.poll(() => volumeName(screen.container)).toContain('Tomo 18');
		await expect.poll(() => banner(screen.container)).toBeNull();
	});

	it('shows the new volume’s missing stem when the old one had a stem', async () => {
		volumes = {
			9: () => json(volume(9, 'Tomo 17', 'AHR-T17')),
			10: () => json(volume(10, 'Tomo 18', null))
		};
		const screen = render(LivePreview);
		await expect.poll(() => volumeName(screen.container)).toContain('Tomo 17');
		expect(banner(screen.container)).toBeNull();

		current.set('http://localhost/live-preview?projectId=2&volumeId=10');

		await expect.poll(() => banner(screen.container)).not.toBeNull();
		await expect.poll(() => volumeName(screen.container)).toContain('Tomo 18');
	});

	it('applies nothing from the old volume’s answer once the new volume has been read', async () => {
		let release9: (r: Response) => void = () => {};
		volumes = {
			9: () => new Promise<Response>((r) => (release9 = r)),
			10: () => json(volume(10, 'Tomo 18', 'AHR-T18'))
		};
		const screen = render(LivePreview);
		await expect.poll(() => volumeReads).toContain(9);

		current.set('http://localhost/live-preview?projectId=2&volumeId=10');
		await expect.poll(() => volumeName(screen.container)).toContain('Tomo 18');

		release9(json(volume(9, 'Tomo 17', null)));
		await new Promise((r) => setTimeout(r, 100));
		expect(volumeName(screen.container)).toContain('Tomo 18');
		expect(banner(screen.container)).toBeNull();
	});

	it('reads the project and the lists again when another project’s volume is named (NEH-469)', async () => {
		volumes = {
			9: () => json(volume(9, 'Tomo 17', 'AHR-T17')),
			10: () => json({ ...volume(10, 'Tomo 18', 'RN-T18'), project_id: 3 })
		};
		lists = () => json(twoVolumeLists);
		const screen = render(LivePreview);
		await expect.poll(() => projectName(screen.container)).toBe('AHR');
		await expect.poll(() => band(screen.container)).toContain('Notas del tomo 17');

		let releaseLists: (r: Response) => void = () => {};
		lists = () => new Promise<Response>((r) => (releaseLists = r));
		current.set('http://localhost/live-preview?projectId=3&volumeId=10');

		await expect.poll(() => projectName(screen.container)).toBe('Otro proyecto');
		await expect.poll(() => listReads).toBe(2);
		// No band until the lists have been read again.
		expect(screen.container.querySelector('.capture-instruction')).toBeNull();

		releaseLists(json(twoVolumeLists));
		await expect.poll(() => band(screen.container)).toContain('Notas del tomo 18');
		expect(band(screen.container)).not.toContain('Notas del tomo 17');
	});
});
