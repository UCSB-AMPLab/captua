// The volume on the capture screen (+page.svelte): its reads (the project,
// the volume, the digitisation lists and the records), the camera mode the
// records open in, and what another volume clears. The screen creates one
// and keeps every effect.
//
// The same rule holds for the screen's reads (NEH-440): the volume read on
// arrival, the stem read again after a 409, and the reads after a retake,
// in the guide or out of it, apply their answer only while the visit they
// started in is current.
//
// Version: 0.5.0

import { takesPartInWorkflow } from '$lib/unit-mode';
import {
	recordsApi,
	projectsApi,
	volumesApi,
	importsApi,
	type Record as ApiRecord
} from '$lib/api';
import { needsStem } from '$lib/volume-stem';
import { captureInstruction, instructionForVolume } from '$lib/queue';
import { newestOnly } from '$lib/newest-only';
import type { ScreenState } from './capture-screen-state.svelte';

// Called here, defined in modules the screen creates after this one, and
// filled in by the screen once they exist.
export interface VolumeLate {
	showAnotherError: (message: string | null, from?: unknown) => void;
	setLastRecord: (id: number | null, imageIds?: readonly number[] | null) => void;
	readFocalNotice: () => Promise<void>;
	loadRetakeSummary: () => Promise<boolean>;
}

export function createScreenVolume(screen: ScreenState, late: VolumeLate) {
	function modeFromRecords(list: readonly ApiRecord[]): 'single' | 'double' {
		let last: ApiRecord | undefined;
		for (const r of list) if (!last || (r.sequence ?? 0) >= (last.sequence ?? 0)) last = r;
		return last?.capture_mode === 'single' ? 'single' : 'double';
	}

	function chooseMode(mode: 'single' | 'double') {
		screen.modeSet = true;
		screen.cameraMode = mode;
	}

	// Another volume on the same screen: every piece of state that names a
	// record, an image or a capture target of the old volume is cleared before
	// any control is usable again, and the new volume's records are read;
	// until that read succeeds the gate starts no capture. What the screen
	// knew of the old volume itself (name, missing stem, testing, notes, its
	// project's name and its Fisqua list item) is cleared too, and the new
	// volume, its project and the digitisation lists are read; no instruction
	// band shows until the lists have answered again.
	function leaveVolume() {
		screen.volumeKnown = false;
		screen.volumeName = '';
		screen.projectName = '';
		screen.listInstruction = undefined;
		screen.listsSettled = false;
		screen.volumeNeedsStem = false;
		screen.volumeTesting = false;
		screen.attributesInstruction = null;
		screen.known.reset();
		screen.modeSet = false;
		screen.baselineReady = false;
		screen.recordsUnread = false;
		screen.records = [];
		screen.recordsLoaded = false;
		screen.selectedRecordId = null;
		screen.inspectedRecord = null;
		screen.cameFromRecapture = false;
		screen.guide = null;
		screen.guideEnd = null;
		screen.guidePaused = false;
		screen.guideNextFolios = null;
		screen.filled = null;
		late.showAnotherError(null);
		screen.closingPlaceholder = false;
		screen.refreshFailed = false;
		screen.refreshing = false;
		screen.leaving = false;
		late.setLastRecord(null);
		screen.colourCard.reset();
		screen.focalNotice = null;
		if (screen.volumeChosen) {
			void readProject();
			void loadRecords();
			void readVolume();
			readLists();
		}
		void late.readFocalNotice();
	}

	// The project's name, for this visit (NEH-440).
	function readProject(): Promise<void> {
		const at = screen.visit;
		return projectsApi
			.get(screen.projectId)
			.then((p) => {
				if (screen.visit !== at) return;
				screen.projectName = p.name;
			})
			.catch((e) => console.error('[LivePreview] Error loading project:', e));
	}

	// The digitisation lists, for this visit's instruction band and the
	// recapture block: not for the testing account, whose band reads the
	// volume's own notes. An answer after another volume applies nothing
	// (NEH-440).
	function readLists() {
		if (!takesPartInWorkflow(screen.userRole)) {
			screen.listsSettled = true;
			return;
		}
		const at = screen.visit;
		importsApi
			.lists()
			.then((lists) => {
				if (screen.visit !== at) return;
				screen.listInstruction = instructionForVolume(lists, screen.volumeId);
				screen.queueItems = lists.flatMap((l) => l.items);
			})
			.catch((e) => console.error('[LivePreview] Error loading digitisation lists:', e))
			.finally(() => {
				if (screen.visit === at) screen.listsSettled = true;
			});
	}

	// The volume's name, missing stem, testing flag and notes, for this
	// visit: an answer that arrives after another volume applies nothing
	// (NEH-440), and only this visit's answer marks the volume as known.
	function readVolume(): Promise<void> {
		const at = screen.visit;
		return volumesApi
			.get(screen.volumeId)
			.then((c) => {
				if (screen.visit !== at) return;
				screen.volumeName = c.name;
				screen.volumeNeedsStem = needsStem(c);
				screen.volumeTesting = c.testing === true;
				screen.attributesInstruction = captureInstruction(c.custom_attributes);
			})
			.catch((e) => console.error('[LivePreview] Error loading volume:', e))
			.finally(() => {
				if (screen.visit === at) screen.volumeKnown = true;
			});
	}

	function currentImageIds(record: ApiRecord): number[] {
		return (record.images ?? []).map((img) => img.id).sort((a, b) => a - b);
	}

	/**
	 * The volume's reads on arrival (onMount), in this order: the project, the
	 * records, the focal-length notice, the volume, and the digitisation
	 * lists. Returns the ones the arrival waits for; the notice opens over the
	 * screen when it comes, and the lists' band can arrive late.
	 */
	function startVolumeReads(): Promise<void>[] {
		const tasks: Promise<void>[] = [readProject(), loadRecords().then(() => {})];
		void late.readFocalNotice();
		tasks.push(readVolume());
		// The retake modal below (NEH-209) must never wait for the lists.
		readLists();
		return tasks;
	}

	// Resolves whether the records on screen come from a read started no
	// earlier than this call. Of overlapping reads (after a capture, a retry,
	// the guide moving on) only the newest is assigned (newestOnly, NEH-317):
	// an older answer is discarded whoever asked for it, so a slow read never
	// puts an older snapshot over a newer one.
	let loadsInFlight = 0;

	// A read is assigned only while the screen is on the volume it was made for.
	const readRecords = newestOnly(
		() => {
			const volume = screen.volumeId;
			return recordsApi.listAll({ volume_id: volume }).then((data) => ({ volume, data }));
		},
		({ volume, data }) => {
			if (volume !== screen.volumeId) return false;
			screen.records = data;
			screen.known.listed(data);
			if (!screen.modeSet) {
				chooseMode(modeFromRecords(data));
			}
			// A last record whose capture answer gave no image ids takes them from here.
			if (screen.lastRecordId !== null && screen.lastImageIds === null) {
				const last = data.find((r) => r.id === screen.lastRecordId);
				if (last) screen.lastImageIds = currentImageIds(last);
			}
			screen.baselineReady = true;
			screen.recordsLoaded = true;
			if (data.length > 0 && !screen.selectedRecordId) {
				screen.selectedRecordId = data[0].id;
			}
			return true;
		},
		(error) => console.error('[LivePreview] Error loading records:', error)
	);

	async function loadRecords(): Promise<boolean> {
		// Without a volume there are no records to read (NEH-351): a list with
		// no volume_id would be every volume's.
		if (!screen.volumeChosen) return false;
		loadsInFlight++;
		screen.isLoading = true;
		try {
			const { ok } = await readRecords();
			// NEH-381: until one read of the volume has succeeded, a failed read
			// says why capture is unavailable, with a retry (recordsUnread).
			if (ok) screen.recordsUnread = false;
			else if (!screen.baselineReady) screen.recordsUnread = true;
			return ok;
		} finally {
			screen.isLoading = --loadsInFlight > 0;
		}
	}

	// The read of the records after a capture whose outcome is unknown, and
	// after the background asks find it (NEH-401). The screen captures only
	// over records it has read since then: a read that fails puts the volume
	// back where it was before its first successful read, with
	// lv_records_unread and its Retry, and the gate starting no capture
	// (known.ready), until a read succeeds.
	async function rereadAfterUnknown(): Promise<boolean> {
		const at = screen.visit;
		const ok = await loadRecords();
		if (!ok && screen.volumeChosen && screen.visit === at) {
			screen.known.reset();
			screen.baselineReady = false;
			screen.recordsUnread = true;
		}
		return ok;
	}

	// Reads the volume again after a capture 409, and records whether it has
	// no stem. Resolves true when that is why the backend refused. The turn is
	// read again too, as a 409 may be the recapture turn's.
	// An answer after another volume sets nothing and resolves false (NEH-440).
	async function recheckStem(): Promise<boolean> {
		if (!screen.volumeChosen) return false;
		const at = screen.visit;
		late.loadRetakeSummary();
		try {
			const c = await volumesApi.get(screen.volumeId);
			if (screen.visit !== at) return false;
			screen.volumeNeedsStem = needsStem(c);
		} catch (e) {
			console.error('[LivePreview] Error loading volume:', e);
		}
		return screen.visit === at && screen.volumeNeedsStem;
	}

	return {
		modeFromRecords,
		chooseMode,
		leaveVolume,
		readProject,
		readLists,
		readVolume,
		currentImageIds,
		startVolumeReads,
		loadRecords,
		rereadAfterUnknown,
		recheckStem
	};
}

export type ScreenVolume = ReturnType<typeof createScreenVolume>;
