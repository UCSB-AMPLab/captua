// The recapture turn on the capture screen (+page.svelte): the summary, and
// the guide through a volume's rejected records. The screen creates one and
// keeps every effect.
//
// The recapture turn (0.2.0), from GET /records/to-retake/summary: an
// empty volume while the turn is `recaptures` gets the block panel instead
// of the capture controls (an admin may capture anyway), and an empty
// volume while the turn is `new` gets the green band that says it may be
// started. Opened with the `recordId` of a rejected record, the screen
// guides the operator through the volume's rejected records in sequence
// order: each successful retake opens the next, "Saltar por ahora" defers
// the record to the back, and the end panel shows once the volume has
// nothing pending. A failed reload after a retake pauses the guide with a
// retry; until the next state is on screen, ordinary capture stays blocked.
// While the guide is open, the thumbnails of the next record or two are
// loaded ahead, so that the next modal, which opens on thumbnails, shows
// them at once (0.3.1). Full-size images are never loaded ahead.
//
// Version: 0.5.0

import { takesPartInWorkflow } from '$lib/unit-mode';
import { recordsApi, type Record as ApiRecord } from '$lib/api';
import { deferToBack, guideNextId, guideOrder, readRetakeSummary } from '$lib/recapture-turn';
import { newestOnly } from '$lib/newest-only';
import type { ScreenState } from './capture-screen-state.svelte';
import type { ScreenVolume } from './capture-screen-volume.svelte';

// Called here, defined in the capture module, which the screen creates after
// this one, and filled in by the screen once it exists.
export interface TurnLate {
	openRecord: (record: ApiRecord) => void;
}

export function createScreenTurn(screen: ScreenState, vol: ScreenVolume, late: TurnLate) {
	// Resolves whether a summary of the contract's shape is on screen from a
	// read started no earlier than this call. A failed read keeps the last one
	// for the turn's panels; the guide does not go on from it
	// (afterGuidedRetake). Of overlapping reads only the newest is assigned
	// (newestOnly, NEH-317), so an older answer never replaces a newer one.
	const readSummary = newestOnly(
		() => recordsApi.toRetakeSummary(),
		(raw) => {
			const summary = readRetakeSummary(raw);
			if (summary) screen.retakeSummary = summary;
			return summary !== null;
		},
		(e) => console.error('[LivePreview] Error loading the recapture summary:', e)
	);

	// The testing account (NEH-391) takes no part in the recapture turn: it
	// never reads the summary, so the block panel, the unlock band and the
	// guide never appear for it.
	async function loadRetakeSummary(): Promise<boolean> {
		if (!takesPartInWorkflow(screen.userRole) || !screen.volumeChosen) return false;
		return (await readSummary()).ok;
	}

	function isPending(id: number): boolean {
		return screen.pendingIds.includes(id) && screen.records.some((r) => r.id === id);
	}

	// The most records the guide has known it must retake.
	function updateGuideTotal() {
		if (!screen.guide) return;
		screen.guide.total = Math.max(
			screen.guide.total,
			screen.guide.retaken + screen.pendingIds.length
		);
	}

	// Opens the next record to retake in the order. The end panel shows only
	// when the summary lists nothing pending for the volume; a pending record
	// the order lacks joins its back. The open modal stays up until one of the
	// two replaces it, so that capture stays blocked in between.
	async function advanceGuide() {
		if (!screen.guide) return;
		const pending = screen.pendingIds.filter((id) => screen.records.some((r) => r.id === id));
		if (pending.length > 0) {
			const missing = pending.filter((id) => !screen.guide!.order.includes(id));
			if (missing.length > 0) screen.guide.order = [...screen.guide.order, ...missing];
			updateGuideTotal();
			const nextId = guideNextId(screen.guide.order, isPending);
			const next = nextId === null ? undefined : screen.records.find((r) => r.id === nextId);
			if (next) late.openRecord(next);
			return;
		}
		screen.guideEnd = {
			turnNew: screen.retakeSummary?.turn.state === 'new',
			other: screen.retakeSummary?.volumes.find((v) => v.volumeId !== screen.volumeId) ?? null
		};
		screen.inspectedRecord = null;
		screen.guide = null;
	}

	// After a successful retake in the guide: read the records and the
	// summary again, then go on. If either read fails the guide pauses, and
	// goes on only after a round in which both were read, so that it never
	// takes the summary from before the retake (and its first pending record)
	// as current.
	async function afterGuidedRetake() {
		if (!screen.guide) return;
		screen.guide.retaken += 1;
		const at = screen.visit;
		const [loaded, summarised] = await Promise.all([vol.loadRecords(), loadRetakeSummary()]);
		// Another volume meanwhile: the answer is the old visit's (NEH-440).
		if (screen.visit !== at) return;
		if (!loaded || !summarised) {
			screen.guidePaused = true;
			screen.inspectedRecord = null;
			return;
		}
		await advanceGuide();
	}

	async function retryGuide() {
		if (screen.guideRetrying) return;
		screen.guideRetrying = true;
		const at = screen.visit;
		try {
			const [loaded, summarised] = await Promise.all([vol.loadRecords(), loadRetakeSummary()]);
			if (screen.visit !== at || !loaded || !summarised) return;
			screen.guidePaused = false;
			await advanceGuide();
		} finally {
			screen.guideRetrying = false;
		}
	}

	function skipGuided() {
		if (
			!screen.guide ||
			!screen.inspectedRecord ||
			screen.filled ||
			screen.anotherBusy ||
			screen.leaving
		)
			return;
		screen.guide.order = deferToBack(screen.guide.order, screen.inspectedRecord.id);
		advanceGuide();
	}

	/**
	 * Opens the retake modal of the arrival's record. A record the summary
	 * lists as pending starts the guide through the volume's others, in the
	 * summary's order. Without the summary the modal opens as a single retake.
	 */
	async function openArrivalRecord(target: ApiRecord, at: number, summaryLoad: Promise<boolean>) {
		late.openRecord(target);
		screen.cameFromRecapture = true;
		screen.arrivalSettled = true;
		const summarised = await summaryLoad;
		if (
			summarised &&
			screen.visit === at &&
			isPending(target.id) &&
			screen.inspectedRecord?.id === target.id
		) {
			const order = guideOrder(
				screen.pendingIds.filter((id) => screen.records.some((r) => r.id === id)),
				target.id
			);
			screen.guide = { order, retaken: 0, total: order.length };
		}
	}

	return {
		loadRetakeSummary,
		isPending,
		updateGuideTotal,
		advanceGuide,
		afterGuidedRetake,
		retryGuide,
		skipGuided,
		openArrivalRecord
	};
}

export type ScreenTurn = ReturnType<typeof createScreenTurn>;
