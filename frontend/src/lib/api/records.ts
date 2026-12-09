// The record requests (recordsApi) and the record shapes: statuses,
// rejections, missing openings, annotations, and the records waiting for a
// retake with the summary of the recapture turn.
//
// Version: 0.5.0

import type { FocalLengthWarning } from '../focal-length';
import { apiRequest, getApiBase } from './client';

// ============================================================================
// RECORDS API
// ============================================================================

export interface RecordImage {
	id: number;
	record_id: number;
	filename: string;
	file_path: string;
	thumbnail_path?: string;
	file_size?: number;
	format: string;
	resolution_width?: number;
	resolution_height?: number;
	capture_id?: string;
	pair_id?: string;
	sequence?: number;
	role?: string; // "left", "right", "single", "overview"
	uploaded_by?: string;
	created_at?: string;
	// NEH-208: false once a recapture has superseded this image — it stays
	// queryable via recordsApi.listRejections but drops out of the default
	// images list/gallery/export.
	is_current: boolean;
	superseded_at?: string;
	// NEH-248: set when the master, or a RAW master's preview, was freed from
	// the card with its verified object offsite (RecordImageRead in
	// app/schemas/record.py). Stored offsite, not missing. Absent from a
	// backend that predates freeing.
	master_freed_at?: string | null;
	preview_freed_at?: string | null;
}

/**
 * GET and POST /records/images/{id}/full-size (app/core/full_size_fetch.py):
 * a freed image's full-size file, fetched again from the offsite copy for
 * 24 hours.
 */
export interface FullSizeStatus {
	image_id: number;
	state: 'none' | 'fetching' | 'ready' | 'failed';
	fetched_at: string | null;
	expires_at: string | null;
	bytes: number | null;
	/** Whether this person may start a fetch now; `refusal` says why not. */
	can_fetch: boolean;
	refusal: string | null;
	error: { code: string; message: string } | null;
}

// Every status a record can be in; see Record.status.
export type RecordStatus = 'captured' | 'in_review' | 'rejected' | 'approved' | 'excluded';

export interface Record {
	id: number;
	title: string;
	description?: string;
	author?: string;
	date?: string;
	custom_attributes?: string;
	project_id?: number;
	volume_id?: number;
	created_by?: string;
	created_at?: string;
	modified_at?: string;
	images: RecordImage[];
	// QA workflow. NEH-208 removed the "captured" resting state and sent a
	// record straight into the queue; NEH-260 brought it back, because the
	// handover is a deliberate act an operator performs on a whole volume
	// rather than something that happens to each record as it is shot. A
	// captured record is still the operator's: it is not in anyone's queue, and
	// it is the only status a record can be MOVED from (`is_movable`,
	// records.py). Deletion follows a different rule, which an earlier version
	// of this comment ran together with the move rule: `delete_record` refuses
	// only `in_review` and `approved`, and only for non-admins — so a rejected
	// record is deletable by any contributor, and an admin can delete one in
	// any status.
	// 'excluded' is Fisqua's third QC decision (contract 1.6): the record is not
	// a page of the volume, and no retake is asked for. Only a Fisqua decision
	// sets it, no route moves it, and it is never pending. Only an admin may
	// delete it or one of its images, and no one may add an image to it (409).
	status: RecordStatus;
	sequence?: number;
	// Which camera setup produced this document — set once at capture time.
	// It does not decide what a rejection flags: the backend flags every
	// current image of the record, whatever its capture_mode (reject_record,
	// records.py).
	capture_mode: 'single' | 'dual';
	// The page of a dual opening only one camera photographed (0.3.2): set
	// only on a dual record with one current image, which is the other page,
	// and cleared by a dual retake. Such a record is pending until then and is
	// never sent for review (promote leaves it captured; PATCH to in_review
	// answers 422). Absent from a backend before 0.3.2.
	// Since contract 1.9 (NEH-316) it may also be 'both': a placeholder for a
	// whole opening never captured, a dual record with no image, inserted by
	// POST /volumes/{id}/records/missing-opening. A dual capture into the
	// record clears it.
	missing_side?: MissingSide | null;
	// What a placeholder should hold, the note on it and the Fisqua request
	// it came from (kept after it is captured into), and why the operator
	// closed a missing record without capturing it, with the note on that
	// (POST /records/{id}/close-missing). A closed record is not pending and
	// goes to review with its volume. Absent from a backend before 0.3.3.
	missing_expected?: string | null;
	missing_note?: string | null;
	missing_request_id?: string | null;
	closed_reason?: ClosedReason | null;
	closed_note?: string | null;
	// The focal length warnings of the record's latest capture (NEH-302,
	// $lib/focal-length), its flag; null or absent when it has none, and from
	// a backend before 0.5.0.
	focal_length_warnings?: FocalLengthWarning[] | null;
}

// The page or pages of a dual opening never photographed: one page, or
// 'both' for a placeholder (NEH-316).
export type MissingSide = 'left' | 'right' | 'both';

// Why a missing record was closed without capturing it, as
// POST /records/{id}/close-missing takes it. 'other' needs a note: the
// backend answers 422 without one.
export const CLOSED_REASONS = [
	'foliation_skip',
	'leaf_missing_from_volume',
	'captured_elsewhere',
	'other'
] as const;
export type ClosedReason = (typeof CLOSED_REASONS)[number];

// POST /volumes/{id}/records/missing-opening. `count` is 1 to 50, or
// null when the number is not known, which the backend takes as one.
export interface MissingOpeningsCreate {
	afterRecordId: number;
	count: number | null;
	expected: string | null;
	note: string | null;
}

// POST /records/{id}/close-missing. A refusal is a 409 whose detail.code is
// `not_missing` or `already_closed`.
export interface CloseMissingRequest {
	reason: ClosedReason;
	note: string | null;
}

// The predefined rejection reasons, mirroring the backend's
// PREDEFINED_REJECTION_REASONS and the annotation feature's error types.
// `other` needs a comment saying what is wrong: the backend answers 422
// without one.
export const PREDEFINED_REJECTION_REASONS = [
	'blur',
	'glare',
	'shadow',
	'focus',
	'exposure',
	'dirt',
	'framing',
	'obstruction',
	'other'
] as const;
export type PredefinedRejectionReason = (typeof PREDEFINED_REJECTION_REASONS)[number];

export interface RejectRecordData {
	predefined_reason: PredefinedRejectionReason;
	comment?: string;
}

// One row of GET /volumes/{id}/status-changes. `changed_at` is naive UTC
// (read it with parseApiDate). `note` is null except on a change into
// 'excluded', where it holds Fisqua's optional reason (contract 1.6).
export interface RecordStatusChange {
	id: number;
	record_id: number | null;
	volume_id: number | null;
	from_status: RecordStatus;
	to_status: RecordStatus;
	changed_by: string | null;
	changed_at: string;
	note: string | null;
}

export interface RecordRejection {
	id: number;
	record_id: number;
	predefined_reason: string;
	comment?: string | null;
	// The image of a pair Fisqua rejected (contract 1.3), by its role; null
	// for a rejection of the whole opening, every local rejection included.
	side?: RejectionSide | null;
	rejected_by?: string | null;
	rejected_at?: string;
	images: RecordImage[];
}

export type RejectionSide = 'left' | 'right' | 'both';

export interface RecordAnnotation {
	id: number;
	record_id: number;
	error_types: string[];
	note?: string | null;
	created_at?: string;
	created_by?: string;
}

export interface CreateRecordAnnotationData {
	error_types?: string[];
	note?: string;
}

export interface CreateRecordData {
	title: string;
	description?: string;
	author?: string;
	date?: string;
	custom_attributes?: string;
	project_id?: number;
	volume_id?: number;
	created_by?: string;
}

export interface UpdateRecordData {
	title?: string;
	description?: string;
	author?: string;
	date?: string;
	custom_attributes?: string;
	project_id?: number | null;
	volume_id?: number | null;
}

export const recordsApi = {
	/**
	 * Get the count of records matching the given filters.
	 */
	async count(params?: { project_id?: number; volume_id?: number }): Promise<number> {
		const queryParams = new URLSearchParams();
		if (params?.project_id !== undefined)
			queryParams.set('project_id', params.project_id.toString());
		if (params?.volume_id !== undefined) queryParams.set('volume_id', params.volume_id.toString());
		const query = queryParams.toString();
		const result = await apiRequest<{ count: number }>(`/records/count${query ? '?' + query : ''}`);
		return result.count;
	},

	/**
	 * Get all records (optionally filtered)
	 */
	async list(params?: {
		volume_id?: number;
		project_id?: number;
		orphaned?: boolean;
		skip?: number;
		limit?: number;
	}): Promise<Record[]> {
		// In this order, each only when given.
		const queryParams = new URLSearchParams();
		for (const key of ['volume_id', 'project_id', 'orphaned', 'skip', 'limit'] as const) {
			const value = params?.[key];
			if (value !== undefined) queryParams.set(key, value.toString());
		}

		const query = queryParams.toString();
		return apiRequest<Record[]>(`/records/${query ? '?' + query : ''}`);
	},

	/**
	 * Get the complete set of records matching the given filters.
	 *
	 * GET /records/ is paginated (backend default limit=100, max 1000 per page),
	 * so a bare list() call silently truncates any volume past the page
	 * size (NEH-163). Pages through skip/limit until a short page arrives.
	 * Stable pagination relies on the backend's ORDER BY id.
	 */
	async listAll(params?: {
		volume_id?: number;
		project_id?: number;
		orphaned?: boolean;
	}): Promise<Record[]> {
		const PAGE = 1000; // backend's maximum page size
		const all: Record[] = [];
		for (let skip = 0; ; skip += PAGE) {
			const page = await this.list({ ...params, skip, limit: PAGE });
			all.push(...page);
			if (page.length < PAGE) return all;
		}
	},

	/**
	 * Get a single record by ID (with all images)
	 */
	async get(id: number): Promise<Record> {
		return apiRequest<Record>(`/records/${id}`);
	},

	/**
	 * Create a new record
	 */
	async create(data: CreateRecordData): Promise<Record> {
		return apiRequest<Record>('/records/', {
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Update a record
	 */
	async update(id: number, data: UpdateRecordData): Promise<Record> {
		return apiRequest<Record>(`/records/${id}`, {
			method: 'PATCH',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Delete a record (cascades to all images)
	 */
	async delete(id: number): Promise<void> {
		await apiRequest(`/records/${id}`, {
			method: 'DELETE'
		});
	},

	/**
	 * Get all images for a specific record
	 */
	async getImages(recordId: number): Promise<RecordImage[]> {
		return apiRequest<RecordImage[]>(`/records/${recordId}/images`);
	},

	/**
	 * Get thumbnail URL for a record image
	 */
	getImageThumbnailUrl(imageId: number): string {
		return `${getApiBase()}/records/images/${imageId}/thumbnail`;
	},

	/**
	 * Get file download URL for a record image: the stored master, unchanged
	 * (a RAW master comes back as RAW bytes). For an <img>, use
	 * getImagePreviewUrl.
	 */
	getImageFileUrl(imageId: number): string {
		return `${getApiBase()}/records/images/${imageId}/file`;
	},

	/**
	 * Get a browser-displayable URL for a record image: a JPEG/PNG/WebP master
	 * itself, or a RAW master's JPEG preview. The backend answers 404 when
	 * there is none (RAW without a preview, TIFF) and never sends RAW bytes.
	 */
	getImagePreviewUrl(imageId: number): string {
		return `${getApiBase()}/records/images/${imageId}/preview`;
	},

	/**
	 * The image's reduced preview, a JPEG 1,600 px on its longer side, which
	 * Captua keeps on the card after a free (NEH-353). 404 when it has none.
	 */
	getImageReducedUrl(imageId: number): string {
		return `${getApiBase()}/records/images/${imageId}/reduced`;
	},

	/**
	 * A freed image's full-size file, fetched again from the offsite copy and
	 * kept for 24 hours (NEH-353). 404 when there is none or its day is over.
	 */
	getImageFullSizeFileUrl(imageId: number): string {
		return `${getApiBase()}/records/images/${imageId}/full-size/file`;
	},

	/** Whether a freed image's full-size file is on the unit, being fetched, or may be fetched (NEH-353). */
	async getFullSizeStatus(imageId: number, signal?: AbortSignal): Promise<FullSizeStatus> {
		return apiRequest<FullSizeStatus>(
			`/records/images/${imageId}/full-size`,
			signal ? { signal } : {}
		);
	},

	/** Fetch a freed image's full-size file from the offsite copy for 24 hours; admin and operator (NEH-353). */
	async fetchFullSize(imageId: number): Promise<FullSizeStatus> {
		return apiRequest<FullSizeStatus>(`/records/images/${imageId}/full-size`, { method: 'POST' });
	},

	/**
	 * Delete a specific image (file + thumbnail + DB row)
	 */
	async deleteImage(imageId: number): Promise<void> {
		await apiRequest(`/records/images/${imageId}`, { method: 'DELETE' });
	},

	/**
	 * Change the QA status of a single record.
	 * Rejection is not reachable here — it requires the mandatory-reason
	 * reject() below (NEH-208). The backend's transitions are
	 * captured -> in_review (the operator hands one record over),
	 * in_review -> approved, approved/rejected -> in_review to undo a
	 * mistake, and rejected -> captured (an operator or admin prepares a
	 * retake, which is why this accepts 'captured'). in_review -> captured is deliberately absent: taking a handover
	 * back is a whole-volume act, so it goes through
	 * volumesApi.takeBack() and not through here (NEH-260).
	 */
	async updateStatus(id: number, status: 'captured' | 'in_review' | 'approved'): Promise<Record> {
		return apiRequest<Record>(`/records/${id}/status`, {
			method: 'PATCH',
			body: JSON.stringify({ status })
		});
	},

	/**
	 * Reject a record's current capture with a mandatory predefined reason.
	 * Flags every current image (both sides of a dual-camera pair, or the
	 * single image) as pending recapture. The backend flags every current
	 * image and does not consult capture_mode; the frontend just reflects
	 * `response.images` (only current images are returned).
	 */
	async reject(id: number, data: RejectRecordData): Promise<Record> {
		return apiRequest<Record>(`/records/${id}/reject`, {
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * List a record's rejection history (newest first), each with the
	 * image(s) it flagged at the time.
	 */
	async listRejections(id: number): Promise<RecordRejection[]> {
		return apiRequest<RecordRejection[]>(`/records/${id}/rejections`);
	},

	/**
	 * Close a missing record (a page or a whole opening never captured)
	 * without capturing it (NEH-316). Returns the record, closed.
	 */
	async closeMissing(id: number, data: CloseMissingRequest): Promise<Record> {
		return apiRequest<Record>(`/records/${id}/close-missing`, {
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Every rejected record on the unit, across all volumes, the one whose
	 * latest rejection is oldest first, each with that rejection.
	 */
	async toRetake(): Promise<RecordToRetake[]> {
		return apiRequest<RecordToRetake[]>('/records/to-retake');
	},

	/**
	 * How many records are waiting to be retaken, for the sidebar badge.
	 */
	async toRetakeCount(): Promise<number> {
		const result = await apiRequest<{ count: number }>('/records/to-retake/count');
		return result.count;
	},

	/**
	 * The recaptures pending on the unit, per volume, and whose turn it is
	 * (0.2.0): `recaptures` while a new volume must wait for the retakes of
	 * one volume, `new` once they are finished, `free` with nothing pending.
	 * Read through readRetakeSummary in $lib/recapture-turn, which turns an
	 * answer of another shape into null.
	 */
	async toRetakeSummary(): Promise<RetakeSummary> {
		return apiRequest<RetakeSummary>('/records/to-retake/summary');
	},

	/**
	 * List a record's QA annotations (flagged errors + notes), newest first.
	 */
	async getAnnotations(recordId: number): Promise<RecordAnnotation[]> {
		return apiRequest<RecordAnnotation[]>(`/records/${recordId}/annotations`);
	},

	/**
	 * Add an annotation (flagged error and/or note) to a record.
	 */
	async addAnnotation(
		recordId: number,
		data: CreateRecordAnnotationData
	): Promise<RecordAnnotation> {
		return apiRequest<RecordAnnotation>(`/records/${recordId}/annotations`, {
			method: 'POST',
			body: JSON.stringify(data)
		});
	},

	/**
	 * Delete a single annotation.
	 */
	async deleteAnnotation(annotationId: number): Promise<void> {
		await apiRequest(`/records/annotations/${annotationId}`, { method: 'DELETE' });
	}
};

// A pending record from GET /records/to-retake, with its latest rejection.
// `reason` is one of PREDEFINED_REJECTION_REASONS; the four rejection
// fields are null when the backend has no rejection row for the record, as
// for a record that misses a side (0.3.2). `rejectedAt` is naive UTC (read
// it with parseApiDate). `pendingReason` says why the record is pending:
// rejected, prepared for retake (its rejected image still current), or
// missing a side, which `missingSide` names (null otherwise).
export interface RecordToRetake {
	recordId: number;
	title: string;
	sequence: number | null;
	// The volume and its project; null when the record has none.
	volumeId: number | null;
	projectId: number | null;
	// The volume's name and stem.
	name: string | null;
	filenameStem: string | null;
	reason: string | null;
	comment: string | null;
	rejectedBy: string | null;
	rejectedAt: string | null;
	// The latest rejection's side (contract 1.3, RecordRejection.side); null
	// for the whole opening, absent from a backend before 0.4.1.
	rejectionSide?: RejectionSide | null;
	pendingReason: PendingReason;
	missingSide: MissingSide | null;
	// For a missing record: what it should hold, the note on it, and the
	// Fisqua request it came from (NEH-316); null otherwise, and absent from
	// a backend before 0.3.3. The list is ordered by volume, then by sequence.
	missingExpected?: string | null;
	missingNote?: string | null;
	requestId?: string | null;
}

export type PendingReason = 'rejected' | 'prepared' | 'missing_side';

// GET /records/to-retake/summary (0.2.0). `pending` counts the volume's
// pending records, `total` its records with at least one rejection, leaving
// out those now excluded, and `excluded` (0.2.1) its records Fisqua excluded,
// which are never pending.
// A record is pending when it is rejected, or captured with a current image
// that still carries its rejection (prepared for retake); the records alone
// do not show the second. `pendingRecordIds` lists every pending record of
// the volume by sequence, then id, and `firstPendingRecordId` is its first.
// Only volumes with something pending are listed, most pending first.
// A record that misses a side (0.3.2) is pending too: `missingSideRecordIds`
// lists those of `pendingRecordIds`, in the same order. It counts in
// `pending` and not in `total`, which counts rejections, so `pending` may
// exceed `total` (read both through retakeProgress in $lib/recapture-turn).
// The field is absent from a backend before 0.3.2.
export interface RetakeSummaryVolume {
	volumeId: number;
	projectId: number;
	name: string;
	filenameStem: string | null;
	pending: number;
	total: number;
	excluded: number;
	firstPendingRecordId: number;
	pendingRecordIds: number[];
	missingSideRecordIds?: number[];
}

export type RecaptureTurnState = 'free' | 'new' | 'recaptures';

export interface RetakeSummary {
	pendingRecords: number;
	volumes: RetakeSummaryVolume[];
	// `unlockedBy` names the volume whose finished retakes opened a `new`
	// turn; null otherwise.
	turn: { state: RecaptureTurnState; unlockedBy: { volumeId: number; name: string } | null };
}

// The 409 codes of the recapture turn (0.2.0), in `detail.code`: a capture
// that would start an empty volume during the retake turn, and the
// promotion of a volume with rejected records (`detail.pending` is how
// many). They are defined in $lib/recapture-turn, which reads them and
// loads no API client, so that its tests run in plain node.
export { RECAPTURE_TURN_CODE, RECAPTURES_PENDING_CODE } from '../recapture-turn';
