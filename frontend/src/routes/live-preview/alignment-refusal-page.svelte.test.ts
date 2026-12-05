// The capture screen's answer to a capture refused because a camera's
// recorded alignment needs adjusting (NEH-462). The backend answers 409
// `camera_alignment_adjust` with the cameras and `may_override`. The capture
// screen opens one dialog that names the camera by its page: an
// administrator is offered "Capture anyway", which sends the same capture
// again with `allow_misaligned_camera`; anyone else gets "Close", nothing
// more is sent, and the banner shows the refusal. A resend refused because
// a lens reads AF asks that question too, and the next resend carries both
// allowances. Every request is answered by a fetch mock keyed on the path,
// as in lens-af-page.svelte.test.ts, whose harness this is.
//
// Version: 0.5.0
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render } from 'vitest-browser-svelte';

const current = vi.hoisted(() => {
	const subs = new Set<(v: { url: URL }) => void>();
	return {
		url: '',
		subs,
		// Another volume on the same screen, as a navigation would give it.
		set(url: string) {
			this.url = url;
			for (const run of subs) run({ url: new URL(url) });
		}
	};
});
const BASE_URL = 'http://localhost/live-preview?projectId=2&collectionId=9';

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
import { cameraStatus } from '$lib/stores/cameras';
import { recordFocusActivity } from '$lib/focus-check';
import { clearChord } from '$lib/capture-key';
import { resetUnit } from '$lib/unit-mode';
import { locale } from '$lib/i18n';
import { en } from '$lib/i18n/en';
import '../../app.css';
import LivePreview from './+page.svelte';

function json(body: unknown, status = 200) {
	return new Response(JSON.stringify(body), {
		status,
		headers: { 'Content-Type': 'application/json' }
	});
}

type Img = {
	id: number;
	record_id: number;
	filename: string;
	file_path: string;
	format: string;
	role: string;
	is_current: boolean;
};
type Rec = {
	id: number;
	title: string;
	status: string;
	sequence: number;
	capture_mode: string;
	collection_id: number;
	images: Img[];
	missing_side: string | null;
	missing_expected: string | null;
	missing_note: string | null;
	missing_request_id: string | null;
	closed_reason: string | null;
	closed_note: string | null;
};

function img(id: number, recordId: number, role: string): Img {
	return {
		id,
		record_id: recordId,
		filename: `${id}.jpg`,
		file_path: `/${id}`,
		format: 'jpg',
		role,
		is_current: true
	};
}

function rec(id: number, sequence: number, mode: 'dual' | 'single'): Rec {
	return {
		id,
		title: `Par ${sequence}`,
		status: 'captured',
		sequence,
		capture_mode: mode,
		collection_id: 9,
		images:
			mode === 'dual'
				? [img(id * 10, id, 'left'), img(id * 10 + 1, id, 'right')]
				: [img(id * 10, id, 'single')],
		missing_side: null,
		missing_expected: null,
		missing_note: null,
		missing_request_id: null,
		closed_reason: null,
		closed_note: null
	};
}

const NOT_NEEDED = { needs_setup: false, reasons: [], confirmed_pair: { left: 'a', right: 'b' } };
const CARD_DONE = { enabled: true, needed: false, reason: null, status: 'present', sets: [] };
const OPEN_SET = {
	id: 5,
	number: 1,
	outcome: null,
	capture_mode: 'dual',
	cameras: [{ camera_index: 0 }, { camera_index: 1 }],
	shots: []
};

const served = {
	records: [] as Rec[],
	captures: [] as { path: string; body: Record<string, unknown> }[],
	nextId: 600,
	// The next captures are refused with these, in turn: [status, detail].
	refusals: [] as [number, Record<string, unknown>][],
	setup: NOT_NEEDED as Record<string, unknown>,
	setupReads: 0,
	card: CARD_DONE as Record<string, unknown>,
	cardReads: 0,
	// While set, a read of a volume waits for it (the stem read again after a 409).
	holdVolume: null as Promise<void> | null,
	heldVolumeReads: 0,
	// While set, the answer to a capture waits for it.
	holdCapture: null as Promise<void> | null
};

function serve() {
	return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
		const url = new URL(String(input), 'http://localhost');
		const path = url.pathname;
		const method = (init as RequestInit | undefined)?.method ?? 'GET';
		if (path.endsWith('/system/unit'))
			return json({
				mode: 'offline',
				projectsEnabled: true,
				projectsShown: true,
				defaultProjectId: null,
				prerequisites: { backup: [], fisqua: [] },
				colourCardShots: true
			});
		if (path.endsWith('/cameras/setup')) {
			served.setupReads++;
			return json(served.setup);
		}
		if (path.endsWith('/cameras/roles') && method === 'PUT')
			return json({ devices: [], setup: NOT_NEEDED });
		if (path.endsWith('/colour-card/sets') && method === 'POST') return json(OPEN_SET);
		if (path.endsWith('/colour-card/skip') && method === 'POST')
			return json({ ...OPEN_SET, outcome: 'skipped' });
		if (path.endsWith('/colour-card') && method === 'GET') {
			served.cardReads++;
			return json(served.card);
		}
		if (path.endsWith('/cameras/capabilities'))
			return json({ backend: 'gphoto2', live_preview: true, dslr_settings: false });
		if (path.includes('/cameras/preview/')) return new Response(null, { status: 404 });
		if (path.endsWith('/cameras/devices') || path.endsWith('/cameras/rescan'))
			return json([
				{
					index: 0,
					hardware_id: 'a',
					model: 'X',
					calibrated: false,
					role: 'left',
					role_confirmed: true
				},
				{
					index: 1,
					hardware_id: 'b',
					model: 'X',
					calibrated: false,
					role: 'right',
					role_confirmed: true
				}
			]);
		if (path.endsWith('/records/to-retake/summary'))
			return json({ pendingRecords: 0, volumes: [], turn: { state: 'free', unlockedBy: null } });
		if (path.endsWith('/imports/digitisation-lists')) return json([]);
		if (/\/records\/\d+\/rejections$/.test(path)) return json([]);
		const volume = path.match(/\/collections\/(\d+)$/);
		if (volume && served.holdVolume) {
			served.heldVolumeReads++;
			await served.holdVolume;
		}
		if (volume)
			return json({
				id: Number(volume[1]),
				name: 'Tomo 17',
				project_id: 2,
				created_at: '2026-01-01T00:00:00',
				filename_stem: 'co-ahr-not-t017',
				custom_attributes: null
			});
		if (path.endsWith('/projects/2')) return json({ id: 2, name: 'AHR' });
		if (path.endsWith('/records/')) return json(served.records);
		if (path.endsWith('/cameras/capture') || path.endsWith('/cameras/capture/dual')) {
			const body = JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>;
			served.captures.push({ path, body });
			if (served.holdCapture) await served.holdCapture;
			const refusal = served.refusals.shift();
			if (refusal) return json({ detail: refusal[1] }, refusal[0]);
			const mode = path.endsWith('/dual') ? 'dual' : 'single';
			if (typeof body.record_id === 'number') {
				const target = served.records.find((r) => r.id === body.record_id)!;
				const fresh = rec(target.id, target.sequence, mode);
				target.images = fresh.images.map((i) => ({ ...i, id: i.id + 1000 }));
				target.missing_side = null;
				return json({
					success: true,
					record_id: target.id,
					image_ids: target.images.map((i) => i.id)
				});
			}
			const id = served.nextId++;
			let seq = Math.max(0, ...served.records.map((r) => r.sequence)) + 1;
			let at = served.records.length;
			if (typeof body.afterRecordId === 'number') {
				at = served.records.findIndex((r) => r.id === body.afterRecordId) + 1;
				seq = served.records[at - 1].sequence + 1;
				for (const r of served.records) if (r.sequence >= seq) r.sequence++;
			}
			const added = rec(id, seq, mode);
			served.records.splice(at, 0, added);
			return json({ success: true, record_id: id, image_ids: added.images.map((i) => i.id) });
		}
		return json([]);
	});
}

beforeEach(() => {
	locale.set('en');
	current.url = BASE_URL;
	served.records = [rec(41, 95, 'dual'), rec(43, 97, 'dual')];
	served.captures = [];
	served.nextId = 600;
	served.refusals = [];
	served.setup = NOT_NEEDED;
	served.setupReads = 0;
	served.card = CARD_DONE;
	served.cardReads = 0;
	served.holdVolume = null;
	served.heldVolumeReads = 0;
	served.holdCapture = null;
	localStorage.clear();
	clearChord();
	resetUnit();
	cameraStatus.reportSuccess();
	authStore.setSession({
		id: 1,
		username: 'operator',
		email: null,
		role: 'operator',
		is_active: true
	});
	recordFocusActivity(1, Date.now() + 60 * 60 * 1000);
});

afterEach(() => {
	vi.restoreAllMocks();
	authStore.clearSession();
	resetUnit();
	localStorage.clear();
	cameraStatus.reportSuccess();
	document.querySelectorAll('[data-colour-card]').forEach((n) => n.remove());
});

function words(el: Element): string {
	const copy = el.cloneNode(true) as HTMLElement;
	copy.querySelectorAll('.material-symbols-outlined').forEach((icon) => icon.remove());
	return copy.textContent?.trim() ?? '';
}
const buttonIn = (root: ParentNode | null, name: string) =>
	[...(root?.querySelectorAll('button') ?? [])].find(
		(b) => words(b) === name || b.getAttribute('aria-label') === name
	) as HTMLButtonElement | undefined;
const captureButton = () => document.querySelector('button.capture-btn') as HTMLButtonElement;
const banner = () => {
	const el = document.querySelector('.capture-error-banner');
	return el ? words(el) : '';
};
const viewportArea = () => document.querySelector('.camera-viewport')?.parentElement ?? null;
const confirmBox = () => document.querySelector('.retake-last-confirm') as HTMLElement | null;
// Lets the screen act on an answer: enough for a read it would start to be sent.
const settle = () => new Promise((resolve) => setTimeout(resolve, 300));

async function screenReady() {
	await vi.waitFor(() => expect(captureButton()?.disabled).toBe(false));
}

const ADJUST = (cameras: number[], mayOverride: boolean): [number, Record<string, unknown>] => [
	409,
	{ code: 'camera_alignment_adjust', message: 'English', cameras, may_override: mayOverride }
];
const AF = (cameras: number[]): [number, Record<string, unknown>] => [
	409,
	{ code: 'lens_on_af', message: 'English', cameras }
];
const alignDialog = () => document.querySelector('[data-alignment-refusal]') as HTMLElement | null;
const afDialog = () => document.querySelector('[data-lens-af]') as HTMLElement | null;

function signIn(role: 'admin' | 'operator') {
	authStore.setSession({ id: 1, username: role, email: null, role, is_active: true });
}

describe('capture screen: a capture refused while a camera needs adjusting (NEH-462)', () => {
	it('an administrator captures anyway: the capture is sent again, allowed', async () => {
		signIn('admin');
		serve();
		render(LivePreview);
		await screenReady();
		served.refusals = [ADJUST([1], true)];
		captureButton().click();
		await vi.waitFor(() => expect(alignDialog()).not.toBeNull());
		expect(words(alignDialog()!)).toContain(en.lv_align_title(false));
		expect(words(alignDialog()!)).toContain(en.lv_align_body('right'));
		expect(words(alignDialog()!)).toContain(en.lv_align_fix(false));
		expect(words(alignDialog()!)).toContain(en.lv_align_admin);
		expect(document.body.textContent).not.toContain('English');
		buttonIn(alignDialog(), en.lv_af_capture_anyway)!.click();
		await vi.waitFor(() => expect(served.captures).toHaveLength(2));
		expect(served.captures[0].body.allow_misaligned_camera ?? false).toBe(false);
		expect(served.captures[1].body.allow_misaligned_camera).toBe(true);
		expect(served.captures[1].body.allow_lens_af ?? false).toBe(false);
		expect(served.captures[1].body.client_capture_id).not.toBe(
			served.captures[0].body.client_capture_id
		);
		await vi.waitFor(() => expect(alignDialog()).toBeNull());
		await settle();
		expect(banner()).toBe('');
	});

	it('anyone else is told that only an administrator can capture, and nothing more is sent', async () => {
		serve();
		render(LivePreview);
		await screenReady();
		served.refusals = [ADJUST([0, 1], false)];
		captureButton().click();
		await vi.waitFor(() => expect(alignDialog()).not.toBeNull());
		expect(words(alignDialog()!)).toContain(en.lv_align_title(true));
		expect(words(alignDialog()!)).toContain(en.lv_align_body('both'));
		expect(words(alignDialog()!)).toContain(en.lv_align_fix(true));
		expect(words(alignDialog()!)).not.toContain(en.lv_align_fix(false));
		expect(words(alignDialog()!)).toContain(en.lv_align_ask_admin);
		expect(buttonIn(alignDialog(), en.lv_af_capture_anyway)).toBeUndefined();
		buttonIn(alignDialog(), en.common_close)!.click();
		await vi.waitFor(() => expect(banner()).toBe(en.lv_err_alignment('both')));
		await settle();
		expect(served.captures).toHaveLength(1);
	});

	it('a resend refused because a lens reads AF asks that too, and the next carries both allowances', async () => {
		signIn('admin');
		serve();
		render(LivePreview);
		await screenReady();
		served.refusals = [ADJUST([0], true), AF([0])];
		captureButton().click();
		await vi.waitFor(() => expect(buttonIn(alignDialog(), en.lv_af_capture_anyway)).toBeTruthy());
		buttonIn(alignDialog(), en.lv_af_capture_anyway)!.click();
		await vi.waitFor(() => expect(buttonIn(afDialog(), en.lv_af_capture_anyway)).toBeTruthy());
		buttonIn(afDialog(), en.lv_af_capture_anyway)!.click();
		await vi.waitFor(() => expect(served.captures).toHaveLength(3));
		expect(served.captures[2].body.allow_misaligned_camera).toBe(true);
		expect(served.captures[2].body.allow_lens_af).toBe(true);
		await settle();
		expect(served.captures).toHaveLength(3);
		expect(banner()).toBe('');
	});

	it('"Retake the last opening" goes the same way', async () => {
		signIn('admin');
		serve();
		render(LivePreview);
		await screenReady();
		captureButton().click();
		await vi.waitFor(() => expect(served.captures).toHaveLength(1));
		await vi.waitFor(() =>
			expect(buttonIn(viewportArea(), en.lv_retake_last(false))?.disabled).toBe(false)
		);
		buttonIn(viewportArea(), en.lv_retake_last(false))!.click();
		await vi.waitFor(() => expect(confirmBox()).not.toBeNull());
		served.refusals = [ADJUST([0], true)];
		buttonIn(confirmBox(), en.common_confirm)!.click();
		await vi.waitFor(() => expect(buttonIn(alignDialog(), en.lv_af_capture_anyway)).toBeTruthy());
		buttonIn(alignDialog(), en.lv_af_capture_anyway)!.click();
		await vi.waitFor(() => expect(served.captures).toHaveLength(3));
		expect(served.captures[1].body.record_id).toBe(600);
		expect(served.captures[2].body.record_id).toBe(600);
		expect(served.captures[2].body.allow_misaligned_camera).toBe(true);
		await settle();
		expect(banner()).toBe('');
	});
});
