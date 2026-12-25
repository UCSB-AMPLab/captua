// The guided tours (NEH-95). A new operator does not know where to start,
// and the team is not at the archive to explain. There are three short tours,
// one per screen: the overview, the capture screen and the volume page.
//
// On the first sign-in a dialog offers them (`offerIfFirstTime`). Accepted,
// the overview's tour starts at once, and the capture and volume tours start
// the first time each of those screens is opened. Declined, none starts by
// itself. Take the tour, in the account menu, opens the current screen's.
//
// Every step points at a control of the screen it belongs to. A step whose
// control is not on the page (Send for review in an empty volume) is left out
// of the tour and of its count, so the tour never explains something the
// operator cannot see. GuidedTour reads which controls are there.
//
// The tour never navigates: opening another page ends it.
//
// The steps follow the unit's mode (NEH-318). The overview points at Projects
// while projects are shown, at Queue for whoever cannot create volumes in
// Fisqua mode (canCreateVolumes), and at Volumes otherwise. In Fisqua mode the
// volume page has a step on the line that shows Fisqua's review.
//
// Version: 0.5.1

import { derived, writable } from 'svelte/store';
import { browser } from '$app/environment';
import { authStore, userRole } from './stores/auth';
import { STORAGE_KEYS, readStoredStrict, writeStored } from './storage-keys';
import { canCreateVolumes, projectsShownIn, unitState, type UnitState } from './unit-mode';
import type { TourSide } from './tour-position';

export type TourScreen = 'overview' | 'capture' | 'volume';

export type TourLesson =
	| 'cameras'
	| 'work'
	| 'again'
	| 'pictures'
	| 'check'
	| 'shoot'
	| 'pairs'
	| 'review'
	| 'pages'
	| 'continue'
	| 'send'
	| 'follow'
	| 'export';

export type TourStep = {
	/** What the step teaches; the tour's position is kept by it. */
	lesson: TourLesson;
	/** Prefix of the `<id>_title` and `<id>_body` strings. */
	id: string;
	/** The `data-tour` value of the control the step points at. */
	target: string;
	/** Side of the control where the box is tried first. */
	side: TourSide;
};

export function tourKeys(step: TourStep) {
	return { title: `${step.id}_title`, body: `${step.id}_body` };
}

/** The control no tour box may cover, on any step. */
export const NEVER_COVERED = 'boton-captura';

const VOLUME = /^\/dashboard\/projects\/\d+\/volumes\/\d+/;
const CAPTURE = /^\/live-preview\/?$/;
const DASHBOARD = /^\/dashboard(\/|$)/;

/** The tour a page has. Every page with the side menu has the overview's. */
export function tourScreenOf(pathname: string): TourScreen | null {
	if (CAPTURE.test(pathname)) return 'capture';
	if (VOLUME.test(pathname)) return 'volume';
	return DASHBOARD.test(pathname) ? 'overview' : null;
}

function workStep(state: UnitState | null, role: string | null | undefined): TourStep {
	if (state?.mode === 'fisqua' && !canCreateVolumes(role, state))
		return { lesson: 'work', id: 'tour_queue', target: 'menu-queue', side: 'right' };
	if (projectsShownIn(state))
		return { lesson: 'work', id: 'tour_projects', target: 'menu-projects', side: 'right' };
	return { lesson: 'work', id: 'tour_volumes', target: 'menu-volumes', side: 'right' };
}

const CAPTURE_STEPS: TourStep[] = [
	{ lesson: 'pictures', id: 'tour_pictures', target: 'imagenes-camaras', side: 'bottom' },
	{ lesson: 'check', id: 'tour_check', target: 'revisar-camaras', side: 'bottom' },
	{ lesson: 'shoot', id: 'tour_shoot', target: 'boton-captura', side: 'top' },
	{ lesson: 'pairs', id: 'tour_pairs', target: 'pares-capturados', side: 'top' },
	{ lesson: 'review', id: 'tour_review', target: 'ir-a-revisar', side: 'bottom' }
];

const FOLLOW: TourStep = {
	lesson: 'follow',
	id: 'tour_follow',
	target: 'fisqua-estado',
	side: 'bottom'
};

function volumeSteps(fisqua: boolean): TourStep[] {
	return [
		{ lesson: 'pages', id: 'tour_pages', target: 'paginas', side: 'bottom' },
		{ lesson: 'continue', id: 'tour_continue', target: 'capturar', side: 'bottom' },
		{ lesson: 'send', id: 'tour_send', target: 'entregar', side: 'bottom' },
		...(fisqua ? [FOLLOW] : []),
		{ lesson: 'export', id: 'tour_export', target: 'exportar', side: 'left' }
	];
}

/** A screen's steps for the unit's state and the user's role, in order. */
export function tourSteps(
	screen: TourScreen,
	state: UnitState | null,
	role: string | null | undefined = null
): TourStep[] {
	if (screen === 'capture') return CAPTURE_STEPS;
	if (screen === 'volume') return volumeSteps(state?.mode === 'fisqua');
	return [
		{ lesson: 'cameras', id: 'tour_cameras', target: 'camaras', side: 'bottom' },
		workStep(state, role),
		{ lesson: 'again', id: 'tour_again', target: 'menu-cuenta', side: 'right' }
	];
}

/**
 * Where the tour stands among the steps on the page: at `lesson`, or, when
 * its control is not there, at the next step that is, or at the last one.
 */
export function tourPosition(
	all: TourStep[],
	shown: TourStep[],
	lesson: TourLesson | null
): number {
	const at = all.findIndex((s) => s.lesson === lesson);
	if (at === -1) return 0;
	const found = shown.findIndex((s) => all.indexOf(s) >= at);
	return found === -1 ? Math.max(0, shown.length - 1) : found;
}

// ── Persistence ─────────────────────────────────────────────────────────────
// Per account and per browser. On an appliance that stays in one archive,
// with one browser and the same operators, that amounts to per account. It
// does not follow the user to another unit; that would need a column in the
// User model, which has nowhere to store preferences.
//
// If a mark is lost, the tour is offered again; nothing worse happens.

type UserId = number | string | null | undefined;

// `unreadable` is the answer when storage cannot be read (private mode).
function marked(key: string, unreadable: boolean): boolean {
	try {
		return readStoredStrict(key) !== null;
	} catch {
		return unreadable;
	}
}

function mark(key: string) {
	if (browser) writeStored(key, new Date().toISOString());
}

/** The dialog was answered. Unreadable storage counts as answered, so that it does not open on every load. */
export function tourSeen(userId: UserId): boolean {
	if (!browser || userId == null) return true; // not offered without a user
	return marked(STORAGE_KEYS.tourSeen(userId), true);
}

/** Whether a screen's tour opens by itself: the tours were accepted and this one has not been shown. */
export function tourDue(userId: UserId, screen: TourScreen): boolean {
	if (!browser || userId == null) return false;
	return (
		marked(STORAGE_KEYS.tourAccepted(userId), false) &&
		!marked(STORAGE_KEYS.tourScreenSeen(userId, screen), true)
	);
}

/** A screen's tour has been on the page. */
export function markTourShown(userId: UserId, screen: TourScreen) {
	if (userId != null) mark(STORAGE_KEYS.tourScreenSeen(userId, screen));
}

// ── Store ───────────────────────────────────────────────────────────────────

export type TourState = {
	active: boolean;
	screen: TourScreen;
	/** The step shown; null is the first one. */
	lesson: TourLesson | null;
	/** The account the first-time dialog is open for; null while it is closed. */
	offeredTo: number | string | null;
};

const IDLE: TourState = { active: false, screen: 'overview', lesson: null, offeredTo: null };

function createTourStore() {
	const { subscribe, set, update } = writable<TourState>(IDLE);

	// A tour ends with the session that opened it: clearSession, which logout
	// and the sign-out of a session the backend rejected both call, stops it.
	// auth.ts cannot import this module, which imports auth.ts, so the tour
	// watches the auth store. A change of role with the session kept (the
	// dashboard revalidating it) leaves the tour open.
	let hadSession = false;
	authStore.subscribe(({ user }) => {
		if (hadSession && !user) set(IDLE);
		hadSession = !!user;
	});

	function answer(accepted: boolean) {
		update((s) => {
			if (s.offeredTo === null) return s;
			mark(STORAGE_KEYS.tourSeen(s.offeredTo));
			if (accepted) mark(STORAGE_KEYS.tourAccepted(s.offeredTo));
			return { ...IDLE, active: accepted };
		});
	}

	return {
		subscribe,

		/** Opens a screen's tour at its first step. */
		start(screen: TourScreen = 'overview') {
			set({ ...IDLE, active: true, screen });
		},

		/**
		 * Opens the first-time dialog for an account that has not answered it.
		 * The mark is written with the answer, so a page reloaded before it asks
		 * again.
		 */
		offerIfFirstTime(userId: UserId) {
			if (userId == null || tourSeen(userId)) return;
			update((s) => (s.active ? s : { ...IDLE, offeredTo: userId }));
		},

		/** "Take the tour": starts the overview's tour. */
		accept: () => answer(true),

		/** "Not now", Escape, or a tap outside the dialog. */
		decline: () => answer(false),

		goTo(lesson: TourLesson) {
			update((s) => (s.active ? { ...s, lesson } : s));
		},

		stop() {
			set(IDLE);
		}
	};
}

export const tour = createTourStore();

/** The open tour's steps for the unit state last read and the signed-in user. */
export const currentTourSteps = derived([tour, unitState, userRole], ([$tour, $state, $role]) =>
	tourSteps($tour.screen, $state, $role)
);
