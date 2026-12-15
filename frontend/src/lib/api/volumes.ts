// The volume requests (volumesApi): the volume itself, its records and
// images, sending for review, the exchange of odd and even pages, adoption,
// the offsite copy, freeing space, and the USB copy of a testing volume; and
// the volume shapes.
//
// Version: 0.5.0

import type { ColourCardSummary } from '../colour-card';
import { SLOW_REQUEST_TIMEOUT_MS, apiRequest, apiRequestBlob, getApiBase } from './client';
import type { VolumeToSend } from './digitisation-lists';
import type { MissingOpeningsCreate, Record, RecordStatusChange } from './records';
import type {
	AdoptPlan,
	AdoptResult,
	FreePlan,
	OffsiteJobStart,
	OffsiteJobStatus,
	VolumeOffsiteState
} from './system';
import type { UsbCopyStatus } from './usb-copy';

// ============================================================================
// VOLUMES API
// ============================================================================

/** GET /volumes/{id}/exchange-pages: the counts, and the refusal an exchange would meet now, or null. */
export interface ExchangePagesPlan {
	volume_id: number;
	records: number;
	images: number;
	colour_card_shots: number;
	refusal: { code: string; message: string } | null;
}

/** POST /volumes/{id}/exchange-pages: the counts, and whether the volume's manifest was annotated. */
export interface ExchangePagesResult {
	volume_id: number;
	records: number;
	images: number;
	colour_card_shots: number;
	manifest_annotated: boolean;
	manifest_error: string | null;
}

export interface Volume {
	record_count?: number; // only some backend endpoints return it
	// Date of the most recently modified record in the volume: when it was
	// last worked on. Unlike updated_at, which changes only when the volume's
	// own row is edited. Null when the volume has no records (NEH-247).
	last_activity_at?: string | null;
	id: number;
	name: string;
	description?: string;
	// Null for a nested volume, which belongs to its parent, not a project.
	project_id?: number | null;
	parent_volume_id?: number;
	created_by?: string;
	created_at: string;
	updated_at?: string;
	archival_metadata?: { [key: string]: string };
	// Volume identity (exchange contract 1.1 §3), from VolumeRead.
	// filename_stem: the lowercase slug every file name in the volume starts
	// with; null on a volume created before stems existed, which cannot
	// capture until an operator gives it one.
	filename_stem?: string | null;
	// The Fisqua reference code; written once.
	external_id?: string | null;
	date?: string | null;
	date_start?: string | null; // ISO date (YYYY-MM-DD)
	date_end?: string | null; // ISO date (YYYY-MM-DD)
	sequence?: number | null;
	custom_attributes?: string | null; // JSON text
	// Read-only. Raised by the backend at every capture and upload; never decreases.
	capture_counter?: number;
	// Read-only. True when the volume has a stem and has captured: the stem
	// can no longer change, and DELETE refuses the volume (409) even once its
	// records are moved out.
	stem_reserved?: boolean;
	// Read-only (contract 1.7). The unit username the Fisqua queue assigned
	// the volume to, or null; and when a withdrawn queue entry took the
	// volume off Cola, null while it is shown.
	assignee_username?: string | null;
	queue_hidden_at?: string | null;
	// Read-only here (NEH-320): whether Captua keeps the volume on the unit,
	// copying none of its images offsite and sending none of its manifests.
	// Absent from an older backend.
	kept_on_unit?: boolean;
	// Read-only. True for a volume or volume of the testing role's; when
	// it is set, the instant after which the backend may remove it.
	testing?: boolean;
	testing_expires_at?: string | null;
	// Read-only (NEH-340): the volume's colour card shots, from the database
	// alone; {enabled: false} while the unit does not ask for them or in a
	// testing volume. Absent from an older backend.
	colour_card?: ColourCardSummary | null;
	// Read-only (NEH-419): when an adoption moved the volume's captures into
	// another volume, which closes it to captures and new records; null
	// otherwise. Absent from an older backend.
	captures_adopted_at?: string | null;
	// Read-only (NEH-424): the volume that adoption moved the captures into,
	// with `deleted` true once it has been deleted; null when no adoption
	// closed the volume or the adoption did not record its target. Absent
	// from an older backend.
	captures_adopted_into?: {
		id: number;
		name: string | null;
		external_id: string | null;
		deleted: boolean;
	} | null;
	// Read-only (NEH-420): whether an unfinished adoption's journal names the
	// volume, which refuses most changes to it. Set by the list and the
	// detail reads only.
	adoption_unfinished?: boolean;
}

export interface VolumeWithChildren extends Volume {
	child_volumes: Volume[];
	record_count?: number;
}

// The volume identity fields a create or update may carry (VolumeCreate /
// VolumeUpdate on the backend). capture_counter and stem_reserved are
// read-only and absent here.
export interface VolumeIdentityData {
	filename_stem?: string | null;
	external_id?: string | null;
	date?: string | null;
	date_start?: string | null;
	date_end?: string | null;
	sequence?: number | null;
	custom_attributes?: string | null;
}

export interface CreateVolumeData extends VolumeIdentityData {
	name: string;
	description?: string;
	project_id?: number;
	parent_volume_id?: number;
	created_by?: string;
	archival_metadata?: { [key: string]: string };
	// Keep the new volume on the unit (NEH-320); admin only outside offline
	// mode, where every new volume is kept whatever is sent.
	kept_on_unit?: boolean;
}

export interface UpdateVolumeData extends VolumeIdentityData {
	name?: string;
	description?: string;
	parent_volume_id?: number;
	archival_metadata?: { [key: string]: string };
}

export const volumesApi = {
	/**
	 * Get the count of volumes matching the given filters.
	 */
	async count(params?: { project_id?: number; parent_volume_id?: number }): Promise<number> {
		const queryParams = new URLSearchParams();
		if (params?.project_id !== undefined)
			queryParams.set('project_id', params.project_id.toString());
		if (params?.parent_volume_id !== undefined)
			queryParams.set('parent_volume_id', params.parent_volume_id.toString());
		const query = queryParams.toString();
		const result = await apiRequest<{ count: number }>(`/volumes/count${query ? '?' + query : ''}`);
		return result.count;
	},

	/**
	 * Get all volumes (optionally filtered)
	 */
	async list(params?: {
		project_id?: number;
		parent_volume_id?: number;
		skip?: number;
		limit?: number;
	}): Promise<Volume[]> {
		const queryParams = new URLSearchParams();
		if (params?.project_id !== undefined)
			queryParams.set('project_id', params.project_id.toString());
		if (params?.parent_volume_id !== undefined)
			queryParams.set('parent_volume_id', params.parent_volume_id.toString());
		if (params?.skip !== undefined) queryParams.set('skip', params.skip.toString());
		if (params?.limit !== undefined) queryParams.set('limit', params.limit.toString());

		const query = queryParams.toString();
		return apiRequest<Volume[]>(`/volumes/${query ? '?' + query : ''}`);
	},

	/**
	 * Get the complete set of volumes matching the given filters.
	 *
	 * GET /volumes/ is paginated (backend default limit=100, max 1000 per
	 * page), so a bare list() call silently truncates any project past the
	 * page size (NEH-121). Pages through skip/limit until a short page arrives.
	 * Stable pagination relies on the backend's ORDER BY id.
	 */
	async listAll(params?: { project_id?: number; parent_volume_id?: number }): Promise<Volume[]> {
		const PAGE = 1000; // backend's maximum page size
		const all: Volume[] = [];
		for (let skip = 0; ; skip += PAGE) {
			const page = await this.list({ ...params, skip, limit: PAGE });
			all.push(...page);
			if (page.length < PAGE) return all;
		}
	},

	/**
	 * Get a single volume by ID
	 */
	async get(id: number): Promise<Volume> {
		return apiRequest<Volume>(`/volumes/${id}`);
	},

	/**
	 * Get volume with hierarchy (children, record counts)
	 */
	async getHierarchy(id: number): Promise<VolumeWithChildren> {
		return apiRequest<VolumeWithChildren>(`/volumes/${id}/hierarchy`);
	},

	/**
	 * Create a new volume
	 */
	async create(data: CreateVolumeData): Promise<Volume> {
		return apiRequest<Volume>('/volumes/', {
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Update a volume
	 */
	async update(id: number, data: UpdateVolumeData): Promise<Volume> {
		return apiRequest<Volume>(`/volumes/${id}`, {
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS,
			method: 'PATCH',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Move all records from one volume to another.
	 * Call before delete() to preserve contents.
	 */
	async moveRecords(
		fromId: number,
		toId: number
	): Promise<{ moved: number; target_volume_id: number }> {
		return apiRequest(`/volumes/${fromId}/move-records?target_volume_id=${toId}`, {
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS,
			method: 'POST'
		});
	},

	/**
	 * Delete a volume
	 */
	async delete(id: number): Promise<void> {
		await apiRequest(`/volumes/${id}`, {
			method: 'DELETE'
		});
	},

	/**
	 * Set the order of a volume's records.
	 * ordered_ids: every record ID of the volume, each once, in the desired
	 * order; the backend sets their sequence to 1..N. A list that leaves a
	 * record out, repeats one or names one from another volume is refused (422).
	 */
	async reorderRecords(volumeId: number, ordered_ids: number[]): Promise<{ reordered: number }> {
		return apiRequest(`/volumes/${volumeId}/records/reorder`, {
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS,
			method: 'PATCH',
			body: JSON.stringify({ ordered_ids })
		});
	},

	/**
	 * Mark openings never captured (NEH-316): the backend inserts that many
	 * placeholders (missing_side 'both') right after `afterRecordId`, moving
	 * every later record's sequence up; no file is renamed. Returns the
	 * placeholders, in order. 409 when the volume keeps changing meanwhile,
	 * 422 for a record of another volume.
	 */
	async markMissingOpenings(volumeId: number, data: MissingOpeningsCreate): Promise<Record[]> {
		return apiRequest<Record[]>(`/volumes/${volumeId}/records/missing-opening`, {
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS,
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Renumber the volume's records: the backend sets their `sequence` to
	 * 1..N in the current display order, in one transaction. No file is
	 * renamed. `renumbered` is the number of records. If the commit fails
	 * (500), every sequence stays as it was.
	 */
	async renumberImages(volumeId: number): Promise<{ renumbered: number }> {
		return apiRequest(`/volumes/${volumeId}/images/renumber`, {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * Dry run of moving the source volume's captures into the target
	 * (NEH-419); admin only. Changes nothing and calls no bucket; a refusal is
	 * in the plan (`may_adopt` false, `refusals`), not an error.
	 */
	async planAdoptInto(sourceId: number, targetId: number): Promise<AdoptPlan> {
		return apiRequest<AdoptPlan>(`/volumes/${sourceId}/adopt-into/${targetId}`, {
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * Move the source volume's captures into the target (NEH-419); admin only.
	 * 409 or 503 with `detail.codes` when refused (nothing changed); 500 with
	 * `detail.restored` when it failed after it began to move files
	 * (app/api/volumes.py adopt_into). Read by adoptFailureOf in adoption.ts.
	 * `requestId`: the page's id for the move, a UUID (newClientCaptureId).
	 */
	async adoptInto(sourceId: number, targetId: number, requestId: string): Promise<AdoptResult> {
		return apiRequest<AdoptResult>(`/volumes/${sourceId}/adopt-into/${targetId}`, {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS,
			// The page's id for this move (app/core/adoption_requests.py): a second POST with it
			// never starts a second move, and GET /system/adoption/requests/{id} answers its outcome.
			body: JSON.stringify({ client_request_id: requestId })
		});
	},

	/** The volume's offsite state (NEH-227). `signal` lets the caller abort it. */
	async getOffsiteState(volumeId: number, signal?: AbortSignal): Promise<VolumeOffsiteState> {
		return apiRequest<VolumeOffsiteState>(`/volumes/${volumeId}/offsite`, { signal });
	},

	/**
	 * Dry run of freeing the volume from the card (NEH-248): what would be
	 * removed and what would stay, and why. Admin and operator. Changes nothing.
	 * GET /volumes/{id}/offsite/free (plan_free in app/core/offsite_free.py).
	 */
	async planFree(volumeId: number): Promise<FreePlan> {
		return apiRequest<FreePlan>(`/volumes/${volumeId}/offsite/free`, {
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/** Start freeing the volume from the card; 202 with a job to poll. Admin and operator. */
	async startFree(volumeId: number): Promise<OffsiteJobStart> {
		return apiRequest<OffsiteJobStart>(`/volumes/${volumeId}/offsite/free`, {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/** Start copying the volume's freed files back to the card; 202 with a job to poll. Admin only. */
	async startRestore(volumeId: number): Promise<OffsiteJobStart> {
		return apiRequest<OffsiteJobStart>(`/volumes/${volumeId}/offsite/restore`, {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * Release a volume Captua keeps on the unit (NEH-320), and every kept
	 * volume inside it; admin only. Answers the volume's offsite state. 409
	 * `not_kept_on_unit`; 409 `kept_parent` while the volume that holds it is
	 * kept (that one is released first, and this one with it); 409
	 * `kept_volumes_changed` when the volumes inside it changed during the
	 * request (try again). In Fisqua mode each volume's codes are checked with
	 * Fisqua first, and a refusal of any of them refuses the whole release, as
	 * on create (`unknown_reference_code`, `fisqua_unreachable`, `fisqua_no_lookup`).
	 */
	async releaseFromUnit(volumeId: number): Promise<VolumeOffsiteState> {
		return apiRequest<VolumeOffsiteState>(`/volumes/${volumeId}/release-from-unit`, {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * Keep a volume on the unit (NEH-320), and every volume inside it; admin
	 * only. Answers the volume's offsite state. 409 `already_kept_on_unit`;
	 * `already_left_unit` once a file of it, or of any volume inside it, was
	 * copied offsite or a manifest sent (nothing is kept then);
	 * `kept_volumes_changed` when the volumes inside it changed during the
	 * request (try again).
	 */
	async keepOnUnit(volumeId: number): Promise<VolumeOffsiteState> {
		return apiRequest<VolumeOffsiteState>(`/volumes/${volumeId}/keep-on-unit`, {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/** The state of a free or restore job, with its result once done: a free job for admin and operator, a restore job for admin. */
	async getOffsiteJob(
		volumeId: number,
		jobId: string,
		signal?: AbortSignal
	): Promise<OffsiteJobStatus> {
		return apiRequest<OffsiteJobStatus>(`/volumes/${volumeId}/offsite/jobs/${jobId}`, {
			signal
		});
	},

	/**
	 * The volume's capture manifest for Fisqua, as the file to save: the body
	 * unchanged and its Content-Disposition (null when the browser may not read
	 * it, cross-origin). Admins and operators only. Throws ApiError 409 with
	 * detail {message, problems} when Fisqua would refuse the file
	 * (export_capture_manifest in app/api/volumes.py).
	 */
	async downloadCaptureManifest(
		volumeId: number
	): Promise<{ blob: Blob; contentDisposition: string | null }> {
		const { blob, headers } = await apiRequestBlob(`/volumes/${volumeId}/capture-manifest`, {
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
		return { blob, contentDisposition: headers.get('Content-Disposition') };
	},

	/**
	 * Hand the volume over for review: every record to send becomes
	 * in_review (NEH-260). A captured record with no image and no missing
	 * side stays captured, and `left_without_image` says how many there
	 * were (NEH-463; absent from a backend before 0.5.0). Refuses with 422
	 * if a record to send still carries a rejected image, naming all of them
	 * at once rather than stopping at the first — nothing is changed when it
	 * refuses.
	 */
	async promote(
		volumeId: number
	): Promise<{ volume_id: number; promoted: number; left_without_image?: number }> {
		return apiRequest<{ volume_id: number; promoted: number; left_without_image?: number }>(
			`/volumes/${volumeId}/promote`,
			{
				method: 'POST',
				timeoutMs: SLOW_REQUEST_TIMEOUT_MS
			}
		);
	},

	/**
	 * The volumes with new records to send to review (GET
	 * /volumes/to-send, NEH-457): those whose page offers "Send N new
	 * records". Admin and operator only.
	 */
	async toSend(): Promise<VolumeToSend[]> {
		return apiRequest<VolumeToSend[]>('/volumes/to-send');
	},

	/**
	 * The status history of the volume's records, newest first (GET
	 * /volumes/{id}/status-changes). A deleted record's rows stay, with
	 * record_id null.
	 */
	async statusChanges(volumeId: number): Promise<RecordStatusChange[]> {
		return apiRequest<RecordStatusChange[]>(`/volumes/${volumeId}/status-changes`);
	},

	/**
	 * Take the handover back: the volume's in_review records return to
	 * captured, for an operator who handed a tomo over too early (NEH-260).
	 * Records a reviewer has already approved or rejected are left alone.
	 */
	async takeBack(volumeId: number): Promise<{ volume_id: number; taken_back: number }> {
		return apiRequest<{ volume_id: number; taken_back: number }>(`/volumes/${volumeId}/take-back`, {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * What exchanging the volume's pages would change, and the refusal it
	 * would meet now (backend app.core.page_exchange); admin only.
	 */
	async exchangePagesPlan(volumeId: number): Promise<ExchangePagesPlan> {
		return apiRequest<ExchangePagesPlan>(`/volumes/${volumeId}/exchange-pages`);
	},

	/** Exchange the page roles of every record of the volume (NEH-408); admin only. */
	async exchangePages(volumeId: number): Promise<ExchangePagesResult> {
		return apiRequest<ExchangePagesResult>(`/volumes/${volumeId}/exchange-pages`, {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * Trigger a BagIt export for the volume (all records must be approved).
	 * Returns metadata about the generated zip including a download_url.
	 */
	async exportBagit(volumeId: number): Promise<{
		job_id: string;
		state: string;
		status_url: string;
	}> {
		return apiRequest(`/volumes/${volumeId}/export`, {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * Poll the state or progress of a background export job.
	 */
	async getExportStatus(
		volumeId: number,
		jobId: string
	): Promise<{
		job_id: string;
		state: 'queued' | 'running' | 'done' | 'failed';
		done: number;
		total: number;
		zip_filename: string | null;
		error: string | null;
		detail: unknown;
		download_url?: string;
	}> {
		return apiRequest(`/volumes/${volumeId}/export/status/${jobId}`);
	},

	/**
	 * Returns the URL to download the most recent BagIt export zip.
	 */
	getExportDownloadUrl(volumeId: number): string {
		return `${getApiBase()}/volumes/${volumeId}/export/download`;
	},

	/**
	 * Start copying a testing volume's pictures to a USB drive, named as the
	 * drive list gives it. 202 with the job's id; a refusal carries
	 * `detail.code` (usb_not_eligible 422, usb_copy_busy 409).
	 */
	async startUsbCopy(volumeId: number, device: string): Promise<{ job_id: string }> {
		return apiRequest(`/volumes/${volumeId}/usb-copy`, {
			method: 'POST',
			body: JSON.stringify({ device }),
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/** Poll the state and progress of a copy to a USB drive. */
	async getUsbCopyStatus(volumeId: number, jobId: string): Promise<UsbCopyStatus> {
		return apiRequest(`/volumes/${volumeId}/usb-copy/status/${jobId}`);
	}
};
