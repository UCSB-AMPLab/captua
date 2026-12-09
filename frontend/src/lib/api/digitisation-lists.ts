// The digitisation list requests (importsApi): importing a list, the queue in
// Cola and its done marks; the volumes ready to send; and their shapes.
//
// Version: 0.5.0

import type { StatusCounts } from './activity';
import { SLOW_REQUEST_TIMEOUT_MS, apiRequest } from './client';

// ============================================================================
// DIGITISATION LISTS AND RETAKES
// ============================================================================

// GET /volumes/to-send (NEH-457): a volume sent to review before that
// holds records promote would send, with no retake of a rejection left.
// `toSend` is how many records promote would send; most first, then by name.
export interface VolumeToSend {
	volumeId: number;
	projectId: number | null;
	name: string;
	filenameStem: string | null;
	toSend: number;
}

// One item of an imported digitisation list, in list order. `action` is
// the item's optional action field, unvalidated; `volumeId` the volume
// on this unit whose stem is the item's, null when there is none, and
// `status` that volume's record counts, null without a volume. `notes` is
// the item's notes, or null when it has none.
// `projectId` is the volume's own project. `doneMark` is set when an admin
// or reviewer marked the item done by hand, with who and when.
export interface QueueDoneMark {
	by: string | null;
	at: string | null;
}

export interface QueueItem {
	position: number;
	sequence: number | null;
	referenceCode: string | null;
	filenameStem: string | null;
	title: string | null;
	notes: string | null;
	action: string | null;
	volumeId: number | null;
	projectId: number | null;
	status: StatusCounts | null;
	doneMark: QueueDoneMark | null;
	// The digitisation queue synced with Fisqua (contract 1.7). `itemId` is
	// the queue entry's id, null for a file's item; `assignee` the unit
	// username the entry is assigned to, or null; `withdrawn` true for an
	// entry Fisqua withdrew; `queueHidden` true when the item's volume was
	// taken off Cola by a withdrawn entry, on a file's item too; `retakes` a
	// spot recapture's records to capture again, [] otherwise. Optional, so
	// that an answer from a backend before 0.3.0 still reads.
	itemId?: string | null;
	assignee?: string | null;
	withdrawn?: boolean;
	queueHidden?: boolean;
	retakes?: QueueRetake[];
}

// One record a spot-recapture entry of the queue asks to capture again.
// `pairId` is Fisqua's id of the page pair, null for a single-image opening.
export interface QueueRetake {
	captuaRecordId: number;
	pairId: string | null;
	side: 'left' | 'right' | 'both';
}

// An imported list from GET /imports/digitisation-lists. `listFileMissing`
// is true when the unit has no readable copy of the file, and `items` is
// then empty.
export interface QueueList {
	listId: string;
	// `queue` for the digitisation queue synced with Fisqua (contract 1.7),
	// `file` for an imported file; absent from a backend before 0.3.0.
	source?: 'queue' | 'file';
	listName: string;
	projectId: number | null;
	importedAt: string | null;
	items: QueueItem[];
	listFileMissing: boolean;
}

// An item the import did not create, with the reason code from
// app/core/list_import.py's REASONS.
export interface ImportReject {
	position: number;
	referenceCode: string | null;
	referenceCodeTruncated: boolean;
	reason: string;
}

// The report POST /imports/digitisation-list returns.
export interface ImportReport {
	listId: string;
	listName: string;
	projectId: number;
	projectName: string;
	projectCreated: boolean;
	importedAt: string;
	created: number;
	skipped: number;
	volumes: {
		position: number;
		referenceCode: string;
		filenameStem: string;
		captuaCollectionId: number;
	}[];
	rejects: ImportReject[];
	reportStored: boolean;
	// False when the import worked but the unit could not keep the file.
	listStored: boolean;
}

export const importsApi = {
	/**
	 * Import a digitisation list file, sent unchanged as a multipart upload.
	 */
	async importList(file: File): Promise<ImportReport> {
		const body = new FormData();
		body.append('file', file);
		return apiRequest<ImportReport>('/imports/digitisation-list', {
			method: 'POST',
			body,
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * Every imported list, newest import first, with its items in list order.
	 */
	async lists(): Promise<QueueList[]> {
		return apiRequest<QueueList[]>('/imports/digitisation-lists');
	},

	/**
	 * Mark a list item done by hand, or take the mark off (admin or reviewer;
	 * an operator gets a 403). Returns the item's mark as the backend now
	 * holds it: null once taken off.
	 */
	async setDone(
		listId: string,
		position: number,
		done: boolean,
		itemId?: string
	): Promise<QueueDoneMark | null> {
		// A queue item's itemId goes with the mark (contract 1.7): the backend
		// answers 409 when the item at the position is another entry now.
		const body = itemId ? { done, itemId } : { done };
		const result = await apiRequest<{ doneMark: QueueDoneMark | null }>(
			`/imports/digitisation-lists/${encodeURIComponent(listId)}/items/${position}/done`,
			{ method: 'PUT', body: JSON.stringify(body) }
		);
		return result?.doneMark ?? null;
	}
};
