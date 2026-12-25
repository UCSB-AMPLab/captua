// The steps of the three guided tours (NEH-95) follow the unit's mode and
// the user's role (NEH-318), and the tour keeps its place by lesson while
// steps come and go.
//
// Version: 0.5.1
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/environment', () => ({ browser: false }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));

import { get } from 'svelte/store';
import { es } from './i18n/es';
import { en } from './i18n/en';
import {
	currentTourSteps,
	tour,
	tourDue,
	tourKeys,
	tourPosition,
	tourScreenOf,
	tourSteps,
	type TourScreen
} from './tour';
import { unitState, type UnitState } from './unit-mode';
import { authStore } from './stores/auth';

function state(over: Partial<UnitState> = {}): UnitState {
	return {
		mode: 'offline',
		projectsEnabled: false,
		projectsShown: false,
		defaultProjectId: null,
		prerequisites: { backup: [], fisqua: [] },
		keptVolumes: [],
		...over
	};
}

const SHOWN = state({ projectsEnabled: true, projectsShown: true });
const FISQUA = state({ mode: 'fisqua' });
const SCREENS: TourScreen[] = ['overview', 'capture', 'volume'];
const lessons = (...args: Parameters<typeof tourSteps>) => tourSteps(...args).map((s) => s.lesson);

afterEach(() => {
	tour.stop();
	unitState.set(null);
	authStore.clearSession();
});

describe('the tour of a page', () => {
	it.each([
		['/dashboard', 'overview'],
		['/dashboard/volumes', 'overview'],
		['/dashboard/projects/4', 'overview'],
		['/dashboard/projects/4/volumes/7', 'volume'],
		['/live-preview', 'capture'],
		['/login', null],
		['/quick-scan', null]
	])('%s: %s', (path, screen) => {
		expect(tourScreenOf(path)).toBe(screen);
	});
});

describe('the steps', () => {
	it('of the overview point at where the volumes are', () => {
		const work = (s: UnitState | null, role?: string) => tourSteps('overview', s, role)[1].target;
		expect(work(SHOWN, 'operator')).toBe('menu-projects');
		expect(work(state(), 'operator')).toBe('menu-volumes');
		expect(work(FISQUA, 'operator')).toBe('menu-queue');
		expect(work(FISQUA, 'reviewer')).toBe('menu-queue');
		// An administrator still creates volumes in Fisqua mode.
		expect(work(FISQUA, 'admin')).toBe('menu-volumes');
	});

	it('of the volume page follow Fisqua’s review in Fisqua mode only', () => {
		expect(lessons('volume', state())).toEqual(['pages', 'continue', 'send', 'export']);
		expect(lessons('volume', FISQUA)).toEqual(['pages', 'continue', 'send', 'follow', 'export']);
	});

	it('have a title and a body in both languages', () => {
		for (const catalog of [es, en] as unknown as Record<string, unknown>[])
			for (const screen of SCREENS)
				for (const s of [SHOWN, state(), FISQUA])
					for (const step of tourSteps(screen, s, 'operator'))
						for (const key of Object.values(tourKeys(step)))
							expect(catalog[key], key).toMatch(/\S/);
	});
});

describe('the position', () => {
	const all = tourSteps('volume', state());

	it('starts at the first step on the page', () => {
		expect(tourPosition(all, all, null)).toBe(0);
	});

	it('stays on the lesson when an earlier step goes', () => {
		expect(tourPosition(all, all.slice(1), 'send')).toBe(1);
	});

	it('moves to the next step on the page when its own goes, or to the last', () => {
		const without = (lesson: string) => all.filter((s) => s.lesson !== lesson);
		expect(without('send')[tourPosition(all, without('send'), 'send')].lesson).toBe('export');
		expect(without('export')[tourPosition(all, without('export'), 'export')].lesson).toBe('send');
		expect(tourPosition(all, [], 'send')).toBe(0);
	});
});

describe('the store', () => {
	it('gives the open tour’s steps for the unit and the user', () => {
		unitState.set(FISQUA);
		authStore.setSession({ id: 1, username: 'o', email: null, role: 'operator', is_active: true });
		tour.start('overview');
		expect(get(currentTourSteps)[1].lesson).toBe('work');
		expect(get(currentTourSteps)[1].id).toBe('tour_queue');
		tour.start('capture');
		expect(get(currentTourSteps)).toHaveLength(5);
	});

	it('offers nothing and opens nothing by itself on the server', () => {
		tour.offerIfFirstTime(1);
		expect(get(tour).offeredTo).toBeNull();
		expect(tourDue(1, 'capture')).toBe(false);
	});
});
