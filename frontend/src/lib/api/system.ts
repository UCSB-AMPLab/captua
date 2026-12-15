// The unit's system requests (systemApi, fisquaApi): the testing space, unit
// settings and time zone, kept volumes, the Fisqua pairing and description
// search, the offsite settings, the system log, storage, adoption repairs,
// the catalogue backup, power, and the shapes they use.
//
// Version: 0.5.0

import { get } from 'svelte/store';
import { type PairingStatus, readPairingStatus } from '../fisqua-pairing';
import { m } from '../i18n';
import {
	ApiError,
	OFFSITE_SAVE_TIMEOUT_MS,
	POWER_REQUEST_TIMEOUT_MS,
	SLOW_REQUEST_TIMEOUT_MS,
	apiRequest,
	backendFetch,
	getApiBase,
	sessionRequestInit,
	withTimeLimit
} from './client';
import type { UsbDriveList } from './usb-copy';

// =============================================================================
// System API
// =============================================================================

export interface SystemLogEntry {
	id: number;
	created_at: string; // ISO 8601 datetime
	level: string; // INFO | WARN | ERR
	category: string; // access | activity | capture | system
	actor: string | null;
	action: string;
	subject: string | null;
	detail: string | null;
}

export interface StorageInfo {
	projects_path: string;
	is_override: boolean;
	override_invalid?: boolean;
	total_bytes: number;
	used_bytes: number;
	free_bytes: number;
	available: boolean;
	/** The space Captua keeps for its own work (CAPTUA_STORAGE_RESERVE_GB); absent from an older backend. */
	reserve_bytes?: number;
	/** free_bytes less the reserve, never below 0; absent from an older backend. */
	usable_free_bytes?: number;
	/** Freed images fetched at full size for 24 hours (NEH-353); part of used_bytes. Absent from an older backend. */
	temporary_full_size?: { files: number; bytes: number };
}

/** One volume of GET /system/storage/freeable (app/core/offsite_free.py, freeable_volumes). */
export interface FreeableVolume {
	volume_id: number;
	project_id: number | null;
	name: string;
	filename_stem: string;
	/** The files freeing would remove: masters and RAW previews still on the card. */
	files: number;
	/** Their bytes as the database holds them; a preview's size is not held, so it adds nothing. */
	bytes: number;
	unmeasured_files: number;
}

export interface FreeableVolumes {
	volumes: FreeableVolume[];
	total: { volumes: number; files: number; bytes: number; unmeasured_files: number };
	/**
	 * The volumes left out of `volumes` and `total` because they have a record
	 * that sending to review would send (`captured` and not pending: an open
	 * missing record or one prepared for a retake does not count); absent
	 * from an older backend.
	 */
	volumes_with_unsent_records?: number;
	/** False in offline mode, where freeing is refused (`off_in_this_mode`). */
	mode_allows: boolean;
	/** The free jobs queued or running on the unit; absent from an older backend. */
	jobs?: { volume_id: number; job_id: string; state: 'queued' | 'running' }[];
	/**
	 * Whether freed files can be brought back to this unit: false when it has
	 * no read access to the bucket (CAPTUA_OFFSITE_READ_REMOTE). Absent from an
	 * older backend, which says nothing either way.
	 */
	restorable?: boolean;
}

export interface StorageDevice {
	name: string;
	path: string; // e.g. /dev/sda2
	size: string; // human-readable e.g. "29G"
	fstype: string | null;
	mountpoint: string | null;
	label: string | null;
	removable: boolean;
	type: string;
}

/**
 * GET /system/offsite (NEH-341), admin only: the unit's offsite settings,
 * from the backend process's settings and the rclone config. The
 * application key is never in it. `restartRequired` while a provisioning
 * run may have changed the settings that process read.
 */
export interface OffsiteSettings {
	configured: boolean;
	bucketName: string | null;
	tenant: string | null;
	applicationKeyId: string | null;
	cataloguePublicKey: string | null;
	restartRequired: boolean;
}

/** The five values of POST /system/offsite, and whether a different stored key is replaced. */
export interface OffsiteForm {
	bucketName: string;
	applicationKeyId: string;
	applicationKey: string;
	tenant: string;
	cataloguePublicKey: string;
	replace: boolean;
}

/**
 * The answer of a verified save. `stickFile` is null for the form; for an
 * import, whether Captua deleted captua-offsite.txt from the stick. A
 * refusal is an ApiError whose detail is {code, message, key?, line?,
 * stickFile?}: 400 `not_a_drive`, 422 for a value or the file, 409 otherwise.
 */
export interface OffsiteSaveResult {
	outcome: 'restarting' | 'restart_needed' | 'unchanged';
	stickFile: 'deleted' | 'not_deleted' | null;
}

/**
 * GET /system/catalogue-backup (NEH-249): when the catalogue (the database,
 * not the image files) was last verified at the offsite destination.
 * `enabled` is false when no destination was configured at install;
 * `last_verified_at` is null on a unit that has never completed a verified
 * dump. `object` and `detail` describe that last verified dump.
 */
export interface CatalogueBackupStatus {
	enabled: boolean;
	/** Whether the unit's mode takes the catalogue dump (backup and fisqua; NEH-319). Absent from an older backend: allowed. */
	mode_allows?: boolean;
	last_verified_at: string | null; // ISO 8601 datetime
	object: string | null;
	detail: string | null;
	/** The image upload's unit-level summary (NEH-227); absent from an older backend. */
	images?: UnitImageUploadSummary;
	/** Delivery to Fisqua at the unit level; absent from an older backend. */
	fisqua?: UnitFisquaSummary;
}

/**
 * `images` of GET /system/catalogue-backup: unit_upload_summary in
 * app/core/image_upload.py, totals over every volume with a stem.
 * `misconfigured` is the backend's English reason, never shown.
 */
export interface UnitImageUploadSummary {
	enabled: boolean;
	/** Whether the unit's mode copies images offsite (backup and fisqua; NEH-319). Absent from an older backend: allowed. */
	mode_allows?: boolean;
	tenant: string | null;
	misconfigured: string | null;
	volumes: number;
	volumes_received: number;
	total: number;
	verified: number;
	pending: number;
	refused: number;
	last_verified_at: string | null; // ISO 8601 datetime
	/** The volumes Captua keeps on the unit (NEH-320), left out of every count above, and their files. Absent from an older backend. */
	kept_volumes?: number;
	kept_files?: number;
	last_run: unknown;
	/** Whether the upload schedule is running a pass now. Absent from a backend before 0.4.1. */
	running?: boolean;
	/** The offsite hold (app/core/offsite_hold.py): nothing is copied while it exists. */
	held?: boolean;
}

/** One object of a volume refused because the bucket already held another file at its key. */
export interface OffsiteRefusal {
	image_id: number;
	kind: 'capture' | 'preview';
	reason: string | null;
	key: string;
	local_sha1: string | null;
	remote_sha1: string | null;
	refused_at: string;
}

/**
 * GET /volumes/{id}/offsite: volume_upload_state in
 * app/core/image_upload.py, the volume's received indicator. `received` is
 * true when the volume has objects to upload and every one is verified.
 */
export interface VolumeOffsiteState {
	/** Whether this unit can restore freed files (NEH-380); absent from an older backend. */
	restorable?: boolean;
	volume_id: number;
	filename_stem: string | null;
	uploadable: boolean;
	total: number;
	verified: number;
	pending: number;
	refused: number;
	last_verified_at: string | null; // ISO 8601 datetime
	received: boolean;
	refusals: OffsiteRefusal[];
	// The objects whose local file was freed from the card, and their bytes
	// (_object_counts in app/core/image_upload.py); counted among `verified`
	// too. Absent from a backend that predates freeing.
	freed_files?: number;
	freed_bytes?: number;
	/** Delivery to Fisqua (volume_fisqua_state in app/core/fisqua_outbox.py); null when the unit has no Fisqua configured, absent from an older backend. */
	fisqua?: VolumeFisquaState | null;
	/** Whether Captua keeps the volume on the unit (NEH-320); `pending` is then 0. Absent from an older backend. */
	kept_on_unit?: boolean;
}

/**
 * A problem on a Fisqua outbox row or status. A refusal by Captua
 * (`not_exportable`) holds capture_manifest problems, plus
 * `reference_code_differs`: {rule, message, record_ids, image_ids}. A refusal by
 * Fisqua, and Fisqua's status, hold Fisqua's own problems: {rule, message, …},
 * with Fisqua's rule names (`id-reused`, `reference-code`, …) and its text.
 */
export interface FisquaProblem {
	rule?: string;
	message?: string;
	record_ids?: number[];
	image_ids?: number[];
	[key: string]: unknown;
}

/** One manifest of a volume in the Fisqua outbox (_OUTBOX_FIELDS in app/core/fisqua_outbox.py). States: app/models/fisqua.py. */
export interface FisquaOutboxEntry {
	manifest_id: string;
	stem: string | null;
	state:
		| 'waiting_for_upload'
		| 'ready'
		| 'sending'
		| 'delivered'
		| 'refused'
		| 'failed'
		| 'superseded'
		| 'withdrawn'
		| string;
	created_at: string; // naive UTC ISO 8601
	attempts: number;
	next_attempt_at: string | null;
	last_attempt_at: string | null;
	/** The backend's English, never shown. */
	last_error: string | null;
	refusal: 'not_exportable' | 'fisqua' | string | null;
	problems: FisquaProblem[] | null;
	response: unknown;
	external_id: string | null;
	delivered_at: string | null;
}

/** Fisqua's latest word on the volume (fisqua_status). `status` is one of STATES in app/core/fisqua_contract.py, or null. */
export interface FisquaVolumeStatus {
	status: string | null;
	status_at: string | null;
	status_checked_at: string | null;
	problems: FisquaProblem[] | null;
	manifest_id: string | null;
}

/** The unit-level stop while Fisqua refuses this unit's configuration (config_error in app/core/fisqua_outbox.py). */
export interface FisquaConfigError {
	at: string | null;
	status_code: number | null;
	/** `version`: Fisqua does not read the manifests this version of Captua writes. */
	reason: 'token' | 'not_found' | 'redirect' | 'version' | string | null;
	config_fingerprint: string;
}

export interface VolumeFisquaState {
	environment: 'production' | 'staging' | string | null;
	config_error: FisquaConfigError | null;
	/** Newest first, at most 20. */
	outbox: FisquaOutboxEntry[];
	status: FisquaVolumeStatus | null;
}

/** `fisqua` of GET /system/catalogue-backup: unit_fisqua_summary in app/core/fisqua_outbox.py. */
export interface UnitFisquaSummary {
	configured: boolean;
	/** Whether the unit's mode calls Fisqua (fisqua mode only; NEH-319). Absent from an older backend: allowed. */
	mode_allows?: boolean;
	environment: 'production' | 'staging' | string | null;
	config_error: FisquaConfigError | null;
	/** run_fisqua_outbox's result since the backend started; null before the first run. */
	last_send: FisquaRunResult | null;
	/** poll_fisqua_status's result since the backend started; null before the first poll. */
	last_poll: FisquaRunResult | null;
}

/**
 * A send run: {status, promoted, not_exportable, delivered, refused, failed, waiting};
 * a poll: {status, asked, calls, answered, recovered}. `status` is "done",
 * "config_error", "error", "stopped", "no_transport" or "disabled"; the counts
 * are absent from the early returns.
 */
export interface FisquaRunResult {
	status: string;
	promoted?: number;
	not_exportable?: number;
	delivered?: number;
	refused?: number;
	failed?: number;
	waiting?: number;
	asked?: number;
	calls?: number;
	answered?: number;
	recovered?: number;
}

/** One file of a free or restore: the dry run's and the job result's `files` and `refused` entries (_Object.entry in app/core/offsite_free.py). */
export interface OffsiteFileEntry {
	image_id: number;
	kind: 'capture' | 'preview';
	path: string;
	key: string;
	bytes?: number;
	/** Why the file was not freed or restored; only in `refused`. */
	reason?: string;
}

/** GET /volumes/{id}/offsite/free: plan_free in app/core/offsite_free.py. */
// Moving a hand-made volume's captures into a volume from Fisqua (NEH-419):
// the dry run, GET /volumes/{source}/adopt-into/{target} (AdoptPlanRead
// in app/schemas/volume.py), with the fields the dialog reads.
export interface AdoptPlan {
	source_id: number;
	target_id: number;
	may_adopt: boolean;
	// Refusal codes in order (app/core/adopt_captures.py REFUSAL_CODES), with details per code.
	refusals: string[];
	details: { [code: string]: unknown };
	source_stem?: string | null;
	target_stem?: string | null;
	project_changes: boolean;
	records: number;
	images_current: number;
	images_superseded: number;
	// Every image of the source, current and superseded; `renames` holds the first `limit` (50).
	renames_count: number;
	renames_truncated: boolean;
	renames: { image_id: number; old_name: string; new_name: string }[];
	colour_card_set_ids: number[];
	shot_renames: { shot_id: number; old_name: string; new_name: string }[];
}

// What a POST of the adoption did (AdoptResultRead). `target_lines_pending`
// or `recovery_pending`: a last step is left for the next start.
export interface AdoptResult {
	source_id: number;
	target_id: number;
	records: number;
	images: number;
	files_renamed: number;
	colour_card_sets: number;
	colour_card_shots: number;
	target_lines_pending: boolean;
	recovery_pending: boolean;
}

// GET /system/adoption (app/core/adopt_repair.py report): the adoption whose
// journal is still on the unit, or null, and `running`: what holds the
// adoption lock now (an adoption from the moment it takes the lock, a
// recovery or a repair), or null. Admin only.
export interface UnfinishedAdoptionReport {
	running?: null | {
		request_id: string | null;
		kind: string | null;
		started_at: string | null;
		source: { id: number; name: string; filename_stem: string | null } | null;
		target: { id: number; name: string; filename_stem: string | null } | null;
	};
	unfinished: null | {
		// The journal's own run id, which the repair names.
		run_id?: string | null;
		source: { id: number; name: string; filename_stem: string | null } | null;
		target: { id: number; name: string; filename_stem: string | null } | null;
		state: 'recovering' | 'blocked';
		reason: string;
		missing: {
			kind: string;
			name: string;
			repairable: boolean;
			why_not: string | null;
			needs_storage: boolean;
		}[];
		repair_available: boolean;
		repair_refusal: string | null;
	};
}

// POST /system/adoption/repair: how the recovery that the repair ran again ended.
export interface AdoptionRepairAnswer {
	result: 'finished' | 'reverted' | 'unfinished';
	reason?: string | null;
	code?: string | null;
	// The volumes of the journal the repair read.
	source?: { id: number; name: string; filename_stem: string | null } | null;
	target?: { id: number; name: string; filename_stem: string | null } | null;
}

// GET /system/adoption/requests/{id} (app/core/adoption_requests.py state_of).
export interface AdoptionRequestState {
	state: 'running' | 'busy' | 'applied' | 'refused' | 'failed' | 'reverted' | 'interrupted';
	source_id?: number;
	target_id?: number;
	started_at?: string | null;
	ended_at?: string | null;
	result?: Partial<AdoptResult> | null;
	status?: number;
	detail?: unknown;
	message?: string | null;
	restored?: boolean | null;
	journal_kept?: boolean | null;
}

export interface FreePlan {
	volume_id: number;
	filename_stem: string;
	would_free: { files: number; bytes: number };
	files: OffsiteFileEntry[];
	refused: OffsiteFileEntry[];
	local_sha1_checked: boolean;
	/**
	 * Whether freed files can be brought back to this unit: false when it has
	 * no read access to the bucket (CAPTUA_OFFSITE_READ_REMOTE). Absent from an
	 * older backend, which says nothing either way.
	 */
	restorable?: boolean;
}

/** The 202 of POST /offsite/free and /offsite/restore (_job_body in app/api/volumes.py). */
export interface OffsiteJobStart {
	job_id: string;
	state: OffsiteJobState;
	action: 'free' | 'restore';
	status_url: string;
}

export type OffsiteJobState = 'queued' | 'running' | 'done' | 'failed';

/** The result of a finished job: _free_work's or _restore_work's in app/core/offsite_free.py. */
export interface OffsiteJobResult {
	volume_id: number;
	filename_stem: string;
	freed?: { files: number; bytes: number };
	restored?: { files: number; bytes: number };
	files: OffsiteFileEntry[];
	refused: OffsiteFileEntry[];
	manifest: string | null;
	/**
	 * Whether freed files can be brought back to this unit: false when it has
	 * no read access to the bucket (CAPTUA_OFFSITE_READ_REMOTE). Absent from an
	 * older backend, which says nothing either way.
	 */
	restorable?: boolean;
}

/** GET /volumes/{id}/offsite/jobs/{job_id}: OffsiteJob.to_dict in app/core/offsite_free.py. */
export interface OffsiteJobStatus {
	job_id: string;
	volume_id: number;
	action: 'free' | 'restore';
	state: OffsiteJobState;
	result: OffsiteJobResult | null;
	error: string | null;
}

export type PowerAction = 'poweroff' | 'reboot';

/**
 * Error from the power call that keeps the HTTP status, needed to tell 501
 * (power control unavailable — a development machine) from a real error.
 * powerControl() calls fetch directly, not through apiRequest().
 */
export class PowerControlError extends Error {
	status: number;
	/** The refusal's code when the backend sent one (409 `usb_copy_running`). */
	code?: string;
	constructor(status: number, message: string, code?: string) {
		super(message);
		this.name = 'PowerControlError';
		this.status = status;
		this.code = code;
	}
}

// GET /system/unit (NEH-311, NEH-313); read through $lib/unit-mode.
export interface UnitSettings {
	mode: 'offline' | 'backup' | 'fisqua';
	projectsEnabled: boolean;
	projectsShown: boolean;
	defaultProjectId: number | null;
	prerequisites: { backup: string[]; fisqua: string[] };
	/** The volumes Captua keeps on the unit (NEH-320); absent from an older backend. */
	keptVolumes?: KeptVolume[];
	/** The unit's language, the sign-in page's (NEH-336). */
	defaultLanguage?: 'es' | 'en';
	/** The unit's capture key (NEH-336); null for the built-in default. */
	captureKey?: {
		key: string;
		ctrl: boolean;
		alt: boolean;
		meta: boolean;
		shift: boolean;
	} | null;
	/** Whether operators are asked for colour card shots (NEH-340); absent from an older backend. */
	colourCardShots?: boolean;
	/** Who chose the mode (NEH-373); null when Captua chose it or nobody knows, and always for the testing account. */
	modeSetBy?: string | null;
	/** When the mode was chosen, ISO 8601 UTC (NEH-373); null when nobody knows. */
	modeSetAt?: string | null;
	/** The unit's Captua release (NEH-347); "unknown" when it cannot be read. Absent from an older backend. */
	version?: string;
}

/**
 * GET /system/timezone (NEH-347, every signed-in role): the zone the unit
 * keeps, null when it cannot be read; the zones the unit lists; and whether
 * this caller can set it (an administrator, on a unit whose helper has the
 * verb).
 */
export interface UnitTimezone {
	zone: string | null;
	zones: string[];
	canSet: boolean;
}

/** A volume Captua keeps on the unit: `files` is the count it would copy offsite. */
export interface KeptVolume {
	id: number;
	name: string;
	files: number;
}

/** What an admin leaving Scanner only mode decides for the kept volumes (NEH-320). */
export type KeptVolumesDecision = 'include' | 'keep';

/** One of Fisqua's descriptions, in the shape of its 1.8 and 1.10 answers. */
export interface DescriptionMatch {
	referenceCode: string;
	title: string;
	// The ISAD(G) level (src/lib/description-search.ts, levelLabel).
	level: string | null;
	dates: { display: string | null; start: string | null; end: string | null };
}

/** The search's answer: `search` is false from a Fisqua without contract 1.10. */
export interface DescriptionSearchAnswer {
	results: DescriptionMatch[];
	search?: boolean;
}

export const fisquaApi = {
	/**
	 * Fisqua's descriptions matching `q` (NEH-321, contract 1.10), for the
	 * new-volume form. `signal` lets the form abort an older query.
	 */
	async searchDescriptions(q: string, signal?: AbortSignal): Promise<DescriptionSearchAnswer> {
		return apiRequest<DescriptionSearchAnswer>(`/fisqua/descriptions?q=${encodeURIComponent(q)}`, {
			signal
		});
	}
};

// GET and PUT /system/testing, PATCH /system/testing/account (NEH-391), admin only.
export interface TestingSpace {
	enabled: boolean;
	/** Null until a testing account exists. */
	username: string | null;
	account_active: boolean;
	/** Days without a capture after which a testing volume is removed. */
	expiry_days: number;
	projects: number;
	volumes: number;
	/** GB of free space kept for real work: below it the testing account's captures are refused. */
	reserve_gb?: number;
	/** Free space now, in GB; null when it cannot be read. */
	free_gb?: number | null;
}

/** What POST /system/testing/clear removed, and the volumes it left because they were being captured into. */
export interface TestingCleared {
	projects: number;
	volumes: number;
	skipped: number;
}

export const systemApi = {
	/** The USB drives the unit can copy a testing volume to (testing account and admin). */
	async getTestingUsb(): Promise<UsbDriveList> {
		return apiRequest<UsbDriveList>('/system/testing/usb');
	},

	/** The testing space: its state, account and counts (admin). */
	async getTesting(): Promise<TestingSpace> {
		return apiRequest<TestingSpace>('/system/testing');
	},

	/**
	 * Switch the testing space on or off, and set its term (admin). Switching
	 * on with no account needs `username` and `password`; switching off takes
	 * neither. A refusal carries `detail.code`.
	 */
	async setTesting(body: {
		enabled: boolean;
		username?: string;
		password?: string;
		expiry_days?: number;
		reserve_gb?: number;
	}): Promise<TestingSpace> {
		return apiRequest<TestingSpace>('/system/testing', {
			method: 'PUT',
			body: JSON.stringify(body),
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/** Remove every testing project and volume now, with their pictures (admin); the account and the settings stay. */
	async clearTesting(): Promise<TestingCleared> {
		return apiRequest<TestingCleared>('/system/testing/clear', {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/** Rename the testing account or give it a new password (admin); a new password ends its open sessions. */
	async updateTestingAccount(body: {
		username?: string;
		password?: string;
	}): Promise<TestingSpace> {
		return apiRequest<TestingSpace>('/system/testing/account', {
			method: 'PATCH',
			body: JSON.stringify(body),
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/** The unit's time zone, the zones it lists and whether the caller can set it (NEH-347). */
	async getTimezone(): Promise<UnitTimezone> {
		return apiRequest<UnitTimezone>('/system/timezone');
	},

	/**
	 * Set the unit's time zone (admin); answers the zone read back after the
	 * set. A refusal carries `detail.code`: 422 unknown_zone, 503
	 * timezone_unavailable, 500 timezone_set_failed.
	 */
	async setTimezone(zone: string): Promise<{ zone: string | null }> {
		return apiRequest<{ zone: string | null }>('/system/timezone', {
			method: 'PUT',
			body: JSON.stringify({ zone })
		});
	},

	/** The unit's mode and projects setting, for every role. */
	async unit(): Promise<UnitSettings> {
		return apiRequest<UnitSettings>('/system/unit');
	},

	/**
	 * Change the mode, the projects setting, or both (admin). Only the fields
	 * given are sent; the backend refuses any other key (422). A refused
	 * switch is a 409 whose detail is {message, problems: [{code, message}]};
	 * leaving offline mode with kept volumes and no `keptVolumes` is such a 409
	 * with the problem `kept_volumes_decision`. `defaultLanguage` sets the
	 * unit's language (NEH-336).
	 */
	async setUnit(body: {
		mode?: UnitSettings['mode'];
		projectsEnabled?: boolean;
		keptVolumes?: KeptVolumesDecision;
		defaultLanguage?: 'es' | 'en';
		colourCardShots?: boolean;
	}): Promise<UnitSettings> {
		return apiRequest<UnitSettings>('/system/unit', {
			method: 'PUT',
			body: JSON.stringify(body),
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	/**
	 * Set the unit's capture key, or null for the built-in default (admin and
	 * operator; reviewer and testing get a 403). Returns the whole unit body.
	 */
	async setCaptureKey(chord: UnitSettings['captureKey']): Promise<UnitSettings> {
		return apiRequest<UnitSettings>('/system/unit/capture-key', {
			method: 'PUT',
			body: JSON.stringify({ capture_key: chord ?? null })
		});
	},

	/**
	 * Linking the unit to a Fisqua workspace by a code (NEH-345), admin only.
	 * GET is also the card's heartbeat: the backend ends a session nobody has
	 * read for 30 s. Every answer goes through readPairingStatus, which keeps
	 * only the fields of the contract. A refusal is a 422 (`unit_name`) or a
	 * 409 whose detail carries the code; pairingErrorCode reads it.
	 */
	async getPairing(signal?: AbortSignal): Promise<PairingStatus> {
		const status = readPairingStatus(await apiRequest<unknown>('/system/pairing', { signal }));
		if (!status) throw new ApiError(get(m).api_request_failed);
		return status;
	},

	/** Ask for a code; with a session already running, the backend answers with its state. */
	async startPairing(unitName: string): Promise<PairingStatus | null> {
		return readPairingStatus(
			await apiRequest<unknown>('/system/pairing', {
				method: 'POST',
				body: JSON.stringify({ unitName }),
				timeoutMs: SLOW_REQUEST_TIMEOUT_MS
			})
		);
	},

	/** A new code after `lapsed`, within the renewal window. */
	async renewPairing(): Promise<PairingStatus | null> {
		return readPairingStatus(
			await apiRequest<unknown>('/system/pairing/renew', {
				method: 'POST',
				timeoutMs: SLOW_REQUEST_TIMEOUT_MS
			})
		);
	},

	async cancelPairing(): Promise<PairingStatus | null> {
		return readPairingStatus(
			await apiRequest<unknown>('/system/pairing', {
				method: 'DELETE',
				timeoutMs: SLOW_REQUEST_TIMEOUT_MS
			})
		);
	},

	/** The unit's offsite settings (NEH-341), admin only; never the application key. */
	async getOffsite(signal?: AbortSignal): Promise<OffsiteSettings> {
		return apiRequest<OffsiteSettings>('/system/offsite', { signal });
	},

	/** The settings file to fill in, captua-offsite.txt, as a download link; it holds no value. */
	offsiteTemplateUrl(): string {
		return `${getApiBase()}/system/offsite/template`;
	},

	/**
	 * Save the five values typed at the unit. The application key travels in
	 * this body only. `signal` lets the caller end the request (the card does
	 * when it is unmounted).
	 */
	async saveOffsite(form: OffsiteForm, signal?: AbortSignal): Promise<OffsiteSaveResult> {
		return apiRequest<OffsiteSaveResult>('/system/offsite', {
			method: 'POST',
			body: JSON.stringify(form),
			timeoutMs: OFFSITE_SAVE_TIMEOUT_MS,
			signal
		});
	},

	/** Import captua-offsite.txt from a drive mounted directly under the mounts base. */
	async importOffsite(
		mountpoint: string,
		replace: boolean,
		signal?: AbortSignal
	): Promise<OffsiteSaveResult> {
		return apiRequest<OffsiteSaveResult>('/system/offsite/import', {
			method: 'POST',
			body: JSON.stringify({ mountpoint, replace }),
			timeoutMs: OFFSITE_SAVE_TIMEOUT_MS,
			signal
		});
	},

	async getLogs(params?: {
		limit?: number;
		category?: string;
		level?: string;
	}): Promise<SystemLogEntry[]> {
		const q = new URLSearchParams();
		if (params?.limit !== undefined) q.set('limit', params.limit.toString());
		if (params?.category) q.set('category', params.category);
		if (params?.level) q.set('level', params.level);
		const qs = q.toString();
		return apiRequest<SystemLogEntry[]>(`/system/logs${qs ? '?' + qs : ''}`);
	},

	async getStorage(): Promise<StorageInfo> {
		return apiRequest<StorageInfo>('/system/storage');
	},

	/** The adoption the unit could not settle, or `{unfinished: null}` (NEH-420). Admin only: 403 otherwise. */
	async getUnfinishedAdoption(): Promise<UnfinishedAdoptionReport> {
		return apiRequest<UnfinishedAdoptionReport>('/system/adoption');
	},

	/**
	 * Fetch the files the unfinished adoption lacks and run its recovery
	 * again (NEH-420); admin only. 409 or 503 with `detail.code` when it
	 * changed nothing (app/core/adopt_repair.py). Read by repairOutcomeOf in adoption.ts.
	 */
	async repairAdoption(runId: string | null): Promise<AdoptionRepairAnswer> {
		return apiRequest<AdoptionRepairAnswer>('/system/adoption/repair', {
			method: 'POST',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS,
			// The run id of the report read just before: another unfinished move is refused, 409 `journal_changed`.
			body: JSON.stringify(runId === null ? {} : { run_id: runId })
		});
	},

	/**
	 * What became of the move the page sent with `requestId` (NEH-419); admin
	 * only. `state`: running, busy, applied, refused, failed, reverted or
	 * interrupted; 404 with `state: "closed"` for an id the unit never saw,
	 * which it then never runs (app/core/adoption_requests.py). Read by
	 * requestStateOf in adoption.ts.
	 */
	async getAdoptionRequest(requestId: string): Promise<AdoptionRequestState> {
		return apiRequest<AdoptionRequestState>(`/system/adoption/requests/${requestId}`);
	},

	/** The real volumes that can be freed, largest first (NEH-380). Admin and operator. */
	async getFreeableVolumes(): Promise<FreeableVolumes> {
		return apiRequest<FreeableVolumes>('/system/storage/freeable');
	},

	/**
	 * Start a run of the offsite image upload now (POST /system/offsite/upload-run).
	 * Admin and operator. A refusal is an ApiError, status 409, whose detail
	 * is {code, message}: upload_running, off_in_this_mode, offsite_held,
	 * offsite_not_configured or upload_not_scheduled.
	 */
	async startOffsiteUpload(): Promise<{ status: 'started' }> {
		return apiRequest<{ status: 'started' }>('/system/offsite/upload-run', { method: 'POST' });
	},

	/** `signal` lets the caller abort it (the poll's 20 s timeout). */
	async getCatalogueBackup(signal?: AbortSignal): Promise<CatalogueBackupStatus> {
		return apiRequest<CatalogueBackupStatus>('/system/catalogue-backup', { signal });
	},

	async getStorageDevices(): Promise<StorageDevice[]> {
		return apiRequest<StorageDevice[]>('/system/storage/devices');
	},

	async mountDevice(device: string): Promise<{ mountpoint: string | null; message: string }> {
		return apiRequest('/system/storage/mount', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ device })
		});
	},

	async activateStorage(path: string): Promise<{ projects_path: string; message: string }> {
		return apiRequest('/system/storage/activate', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ path })
		});
	},

	async resetStorage(): Promise<{ projects_path: string; message: string }> {
		return apiRequest('/system/storage/activate', {
			method: 'DELETE',
			timeoutMs: SLOW_REQUEST_TIMEOUT_MS
		});
	},

	async unmountDevice(mountpoint: string): Promise<{ message: string; override_cleared: boolean }> {
		return apiRequest('/system/storage/mount', {
			method: 'DELETE',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ mountpoint })
		});
	},

	/**
	 * Powers off or reboots the unit.
	 *   200 → { message } (the backend shuts down or restarts seconds later)
	 *   501 → power control unavailable (e.g. a development environment)
	 *   401 → session expired
	 *   409 → refused while a quick scan's copy to a USB drive runs (code usb_copy_running)
	 * Throws PowerControlError with the status so the UI can show the right
	 * message. Calls fetch directly, not through apiRequest(), with
	 * POWER_REQUEST_TIMEOUT_MS: no answer by then rejects with the
	 * TimeoutError of withTimeLimit.
	 */
	async powerControl(action: PowerAction): Promise<{ message: string }> {
		const { response, data } = await withTimeLimit(
			{ timeoutMs: POWER_REQUEST_TIMEOUT_MS },
			async (init) => {
				const response = await backendFetch(
					`${getApiBase()}/system/power`,
					sessionRequestInit({
						...init,
						method: 'POST',
						headers: { 'Content-Type': 'application/json' },
						body: JSON.stringify({ action })
					})
				);
				// The body may be empty or not JSON (e.g. from a proxy); that must not
				// break the declared return type.
				const data: {
					message?: string;
					detail?: string | { code?: string; message?: string };
				} = await response.json().catch(() => ({}));
				return { response, data };
			}
		);
		if (!response.ok) {
			const detail = data.detail;
			const text = typeof detail === 'string' ? detail : detail?.message;
			throw new PowerControlError(
				response.status,
				text || data.message || `HTTP ${response.status}`,
				typeof detail === 'object' && detail ? detail.code : undefined
			);
		}
		return {
			message:
				typeof data.message === 'string' && data.message ? data.message : get(m).api_power_ack
		};
	}
};
