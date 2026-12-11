// Delivery to Fisqua: what the volume view and Configuración say about it.
//
// A volume's state is `fisqua` on GET /volumes/{id}/offsite
// (volume_fisqua_state in app/core/fisqua_outbox.py), null when the unit has
// no Fisqua configured; the unit's is `fisqua` on GET /system/catalogue-backup
// (unit_fisqua_summary in the same file).
//
// The volume's line is its newest manifest that is still the volume's
// handover: a superseded or withdrawn manifest is kept in the history only.
// Once that manifest is delivered, the line is Fisqua's status for it. A
// refusal by Captua (`not_exportable`) holds capture_manifest problems, shown
// in the catalogue's words (capture-manifest.ts); a refusal by Fisqua, and
// Fisqua's status, hold Fisqua's own problems, whose rule names are Fisqua's
// (`id-reused`, `run-started`, …) and not the catalogue's, so they are shown
// as Fisqua wrote them, marked as Fisqua's. The backend's own English
// (`last_error`) is never shown.
//
// The unit-level configuration error (401, 403, 404 or a redirect) stops
// sending and polling for every volume until the scanner's Fisqua settings
// change, and is shown on both.
//
// The module imports only types from the API client, so the wording is tested
// in the server project.
//
// Version: 0.5.0

import type { Messages, StringMessageKey } from './i18n';
import type {
	FisquaConfigError,
	FisquaOutboxEntry,
	FisquaProblem,
	FisquaRunResult,
	FisquaVolumeStatus,
	UnitFisquaSummary,
	VolumeFisquaState
} from '$lib/api';
import { dayRelation, formatBackupDate, formatBackupTime } from './catalogue-backup';
import { manifestProblemViews } from './capture-manifest';
import { parseApiDate } from './pipeline';

/** How the line reads: healthy, under way, needing someone, or neither. */
export type FisquaTone = 'ok' | 'progress' | 'attention' | 'neutral';

export interface FisquaProblemView {
	text: string;
	/** The records concerned, as a line; null when the problem names none. */
	records: string | null;
	/** True for Fisqua's own text, shown as Fisqua wrote it. */
	fromFisqua: boolean;
}

export interface FisquaHistoryItem {
	kind: string;
	label: string;
	/** When the manifest was queued, "today at 09:30"; null when unreadable. */
	when: string | null;
}

export interface VolumeFisquaView {
	/** The outbox state (`waiting_for_upload`, `sending`, …) or `status_<Fisqua's status>`. */
	kind: string;
	tone: FisquaTone;
	label: string;
	/** "checked today at 09:30" for Fisqua's status; null otherwise. */
	detail: string | null;
	problems: FisquaProblemView[];
	/**
	 * `problems` on a refusal; `notes` for Fisqua's status entries on a volume
	 * it has not refused (e.g. `unlisted-object`), which do not refuse it.
	 */
	problemsKind: 'problems' | 'notes';
	/** How many more Fisqua left out of the list (`problems-truncated`). */
	omitted: number;
	/** The unit-level stop, as a warning; null when there is none. */
	configError: string | null;
	/** The volume's other manifests, newest first. */
	history: FisquaHistoryItem[];
	/** Fisqua's `object-missing` refusal, an incident to investigate; null otherwise. */
	incident: FisquaIncidentView | null;
}

/** One object a manifest named that Fisqua did not find in the masters bucket. */
export interface FisquaMissingObject {
	/** The manifest's objectKey or previewObjectKey. */
	key: string;
	captureId: string | null;
	/** "Master file" or "Preview", from Fisqua's `kind` (capture, preview), or the kind as given. */
	kind: string | null;
	/** The role's label (left, right, single image), or the role as Fisqua gave it. */
	role: string | null;
}

export interface FisquaIncidentView {
	text: string;
	missing: FisquaMissingObject[];
}

/**
 * Contract §9.2: every object a manifest names must be in the masters bucket
 * when it arrives; otherwise Fisqua refuses it (422) with this rule, one
 * problem per missing object: {rule, message, objectKey, captureId, role,
 * kind}, with `kind` "capture" or "preview". Captua had verified
 * those objects, so it is shown as an incident, not as Fisqua's message.
 */
const RULE_OBJECT_MISSING = 'object-missing';

/**
 * Written by Captua's backend, not by Fisqua, for a 400 or 413 whose answer
 * named no problems (read_send_answer in app/core/fisqua_http.py), so never
 * shown as Fisqua's text.
 */
const RULE_BAD_REQUEST = 'bad-request';
const RULE_TOO_LARGE = 'payload-too-large';
/** Ends a list Fisqua cut, with `omitted`, the number left out (contract §9.2). */
const RULE_TRUNCATED = 'problems-truncated';
/** A note: an object under the volume's prefix that the manifest does not name. */
const RULE_UNLISTED_OBJECT = 'unlisted-object';
/**
 * A note: an object the manifest names, of those Fisqua's pipeline does not
 * read (not a page's master), that is not in the masters bucket
 * (inventoryNotes in Fisqua's app/lib/capture/manifest.ts).
 */
const RULE_MISSING_OBJECT = 'missing-object';

/** The sum of the `omitted` counts of the list's `problems-truncated` entries. */
function omittedOf(problems: FisquaProblem[] | null | undefined): number {
	if (!Array.isArray(problems)) return 0;
	let omitted = 0;
	for (const p of problems) {
		if (typeof p !== 'object' || p === null || p.rule !== RULE_TRUNCATED) continue;
		if (typeof p.omitted === 'number' && Number.isInteger(p.omitted) && p.omitted > 0)
			omitted += p.omitted;
	}
	return omitted;
}

function roleLabel(role: unknown, msgs: Messages): string | null {
	if (typeof role !== 'string' || !role) return null;
	if (role === 'left') return msgs.vol_role_left;
	if (role === 'right') return msgs.vol_role_right;
	if (role === 'single') return msgs.fisqua_role_single;
	return role;
}

function kindLabel(kind: unknown, msgs: Messages): string | null {
	if (typeof kind !== 'string' || !kind) return null;
	if (kind === 'capture') return msgs.fisqua_kind_capture;
	if (kind === 'preview') return msgs.fisqua_kind_preview;
	return kind;
}

function objectMissingIncident(
	problems: FisquaProblem[] | null | undefined,
	msgs: Messages
): FisquaIncidentView | null {
	if (!Array.isArray(problems)) return null;
	const missing = problems.filter(
		(p) => typeof p === 'object' && p !== null && p.rule === RULE_OBJECT_MISSING
	);
	if (missing.length === 0) return null;
	return {
		text: msgs.fisqua_incident_object_missing,
		missing: missing
			.filter((p) => typeof p.objectKey === 'string' && p.objectKey)
			.map((p) => ({
				key: p.objectKey as string,
				captureId: typeof p.captureId === 'string' && p.captureId ? p.captureId : null,
				kind: kindLabel(p.kind, msgs),
				role: roleLabel(p.role, msgs)
			}))
	};
}

/**
 * STATES in app/core/fisqua_contract.py (contract §9.3): received → registered
 * → preparing_review (Fisqua tiles the previews for capture QC) →
 * in_capture_qc → retakes_requested or approved → queued → running →
 * review_pending (review of the processed output) → published. A volume
 * whose retakes come back goes through preparing_review again.
 */
const FISQUA_STATES = [
	'received',
	'registered',
	'preparing_review',
	'in_capture_qc',
	'retakes_requested',
	'approved',
	'queued',
	'running',
	'review_pending',
	'published',
	'refused',
	'superseded',
	'failed',
	'unknown'
] as const;
type FisquaStatusName = (typeof FISQUA_STATES)[number];

const STATUS_TONE: Record<FisquaStatusName, FisquaTone> = {
	received: 'progress',
	registered: 'progress',
	preparing_review: 'progress',
	in_capture_qc: 'progress',
	// Someone has to capture records again.
	retakes_requested: 'attention',
	approved: 'ok',
	queued: 'progress',
	running: 'progress',
	review_pending: 'progress',
	published: 'ok',
	refused: 'attention',
	superseded: 'neutral',
	failed: 'attention',
	// Not final: Fisqua is asked again.
	unknown: 'neutral'
};

const STATUS_LABEL: Record<FisquaStatusName, StringMessageKey> = {
	received: 'fisqua_st_received',
	registered: 'fisqua_st_registered',
	preparing_review: 'fisqua_st_preparing_review',
	in_capture_qc: 'fisqua_st_in_capture_qc',
	retakes_requested: 'fisqua_st_retakes_requested',
	approved: 'fisqua_st_approved',
	queued: 'fisqua_st_queued',
	running: 'fisqua_st_running',
	review_pending: 'fisqua_st_review_pending',
	published: 'fisqua_st_published',
	refused: 'fisqua_st_refused',
	superseded: 'fisqua_st_superseded',
	failed: 'fisqua_st_failed',
	unknown: 'fisqua_st_unknown'
};

function statusLabel(name: FisquaStatusName, msgs: Messages): string {
	return msgs[STATUS_LABEL[name]];
}

function dateOf(iso: string | null | undefined): Date | null {
	if (typeof iso !== 'string' || !iso) return null;
	const when = parseApiDate(iso);
	return Number.isNaN(when.getTime()) ? null : when;
}

function whenArgs(iso: string | null | undefined, now: Date, locale: string) {
	const when = dateOf(iso);
	if (!when) return null;
	return [
		dayRelation(when, now),
		formatBackupDate(when, now, locale),
		formatBackupTime(when, locale)
	] as const;
}

/** A text with something in it, trimmed; null for anything else. */
function trimmedText(value: unknown): string | null {
	return typeof value === 'string' && value.trim() ? value.trim() : null;
}

/**
 * Captua's own words for a problem: the rules Captua's backend writes, and
 * Fisqua's notes that name an object key. Null for every other problem.
 */
function captuaWords(p: FisquaProblem, msgs: Messages): string | null {
	if (p.rule === RULE_BAD_REQUEST) return msgs.fisqua_rule_bad_request;
	if (p.rule === RULE_TOO_LARGE) return msgs.fisqua_rule_payload_too_large;
	const key = typeof p.objectKey === 'string' && p.objectKey ? p.objectKey : null;
	if (key === null) return null;
	if (p.rule === RULE_UNLISTED_OBJECT) return msgs.fisqua_note_unlisted_object(key);
	if (p.rule === RULE_MISSING_OBJECT) return msgs.fisqua_note_missing_object(key);
	return null;
}

/**
 * One entry of Fisqua's list as a line, or null for the truncation entry, an
 * entry that is not an object, and one with neither a message nor a rule.
 */
function fisquaProblemView(p: unknown, msgs: Messages): FisquaProblemView | null {
	if (typeof p !== 'object' || p === null) return null;
	const problem = p as FisquaProblem;
	if (problem.rule === RULE_TRUNCATED) return null;
	const own = captuaWords(problem, msgs);
	if (own !== null) return { text: own, records: null, fromFisqua: false };
	const text = trimmedText(problem.message) ?? trimmedText(problem.rule);
	if (text === null) return null;
	return { text: msgs.fisqua_problem_from_fisqua(text), records: null, fromFisqua: true };
}

/** Fisqua's problems: its message as it wrote it, or its rule when it sent no message. */
function fisquaProblemViews(
	problems: FisquaProblem[] | null | undefined,
	msgs: Messages
): FisquaProblemView[] {
	if (!Array.isArray(problems)) return [];
	return problems.flatMap((p) => {
		const view = fisquaProblemView(p, msgs);
		return view ? [view] : [];
	});
}

function captuaProblemViews(
	problems: FisquaProblem[] | null | undefined,
	msgs: Messages
): FisquaProblemView[] {
	if (!Array.isArray(problems)) return [];
	return manifestProblemViews(problems, msgs).map(({ text, records }) => ({
		text,
		records,
		fromFisqua: false
	}));
}

/** The line of a failed send, with its next attempt when the row names one. */
function failedLine(
	row: FisquaOutboxEntry,
	now: Date,
	locale: string,
	msgs: Messages
): { kind: string; tone: FisquaTone; label: string } {
	const args = whenArgs(row.next_attempt_at, now, locale);
	return {
		kind: 'failed',
		tone: 'attention',
		label: args ? msgs.fisqua_out_failed(...args) : msgs.fisqua_out_failed_no_time
	};
}

/** The line of a refused send: refused by Fisqua, or not exportable. */
function refusedLine(
	row: FisquaOutboxEntry,
	msgs: Messages
): { kind: string; tone: FisquaTone; label: string } {
	return row.refusal === 'fisqua'
		? { kind: 'refused_by_fisqua', tone: 'attention', label: msgs.fisqua_out_refused_by_fisqua }
		: { kind: 'not_exportable', tone: 'attention', label: msgs.fisqua_out_not_exportable };
}

/** The kind and label of an outbox row, as the current line or in the history. */
function outboxLine(
	row: FisquaOutboxEntry,
	now: Date,
	locale: string,
	msgs: Messages
): { kind: string; tone: FisquaTone; label: string } {
	switch (row.state) {
		case 'waiting_for_upload':
			return { kind: 'waiting_for_upload', tone: 'progress', label: msgs.fisqua_out_waiting };
		case 'ready':
		case 'sending':
			return { kind: 'sending', tone: 'progress', label: msgs.fisqua_out_sending };
		case 'failed':
			return failedLine(row, now, locale, msgs);
		case 'delivered':
			return { kind: 'delivered', tone: 'progress', label: msgs.fisqua_out_delivered };
		case 'refused':
			return refusedLine(row, msgs);
		case 'superseded':
			return { kind: 'superseded', tone: 'neutral', label: msgs.fisqua_out_superseded };
		case 'withdrawn':
			return { kind: 'withdrawn', tone: 'neutral', label: msgs.fisqua_out_withdrawn };
		default:
			return { kind: 'none', tone: 'neutral', label: msgs.fisqua_out_none };
	}
}

/** The warning for the unit-level stop, or null when Fisqua accepts the configuration. */
export function fisquaConfigErrorText(
	error: FisquaConfigError | null | undefined,
	msgs: Messages
): string | null {
	if (!error) return null;
	switch (error.reason) {
		case 'token':
			return msgs.fisqua_cfg_token;
		case 'not_found':
			return msgs.fisqua_cfg_not_found;
		case 'redirect':
			return msgs.fisqua_cfg_redirect;
		case 'version':
			return msgs.fisqua_cfg_version;
		default:
			return msgs.fisqua_cfg_other;
	}
}

const HISTORY_ONLY = ['superseded', 'withdrawn'];

/** The parts of the volume's line that depend on its current manifest. */
type FisquaLine = Pick<
	VolumeFisquaView,
	'kind' | 'tone' | 'label' | 'detail' | 'problems' | 'problemsKind' | 'omitted' | 'incident'
>;

/** The volume's other manifests, newest first, each with when it was queued. */
function historyOf(
	outbox: FisquaOutboxEntry[],
	current: FisquaOutboxEntry | null,
	now: Date,
	locale: string,
	msgs: Messages
): FisquaHistoryItem[] {
	return outbox
		.filter((row) => row !== current)
		.map((row) => {
			const { kind, label } = outboxLine(row, now, locale, msgs);
			const args = whenArgs(row.created_at, now, locale);
			return { kind, label, when: args ? msgs.fisqua_when(...args) : null };
		});
}

function isObjectMissing(p: unknown): boolean {
	return typeof p === 'object' && p !== null && (p as FisquaProblem).rule === RULE_OBJECT_MISSING;
}

/**
 * The problems of a refused manifest: for Fisqua's refusal, its
 * object-missing entries as an incident and the others as Fisqua's
 * problems; for Captua's, the capture manifest problems in the catalogue's
 * words.
 */
function refusalProblems(
	row: FisquaOutboxEntry,
	msgs: Messages
): Pick<FisquaLine, 'problems' | 'omitted' | 'incident'> {
	if (row.refusal !== 'fisqua') {
		return { problems: captuaProblemViews(row.problems, msgs), omitted: 0, incident: null };
	}
	const others = Array.isArray(row.problems)
		? row.problems.filter((p) => !isObjectMissing(p))
		: null;
	return {
		problems: fisquaProblemViews(others, msgs),
		omitted: omittedOf(others),
		incident: objectMissingIncident(row.problems, msgs)
	};
}

/**
 * Fisqua's word on the current manifest: its status when the manifest is
 * delivered and the status is for it (one with no manifest id is Fisqua's
 * latest on the volume); null otherwise.
 */
function statusOfCurrent(
	current: FisquaOutboxEntry,
	status: VolumeFisquaState['status']
): FisquaVolumeStatus | null {
	if (current.state !== 'delivered' || !status) return null;
	return status.manifest_id === null || status.manifest_id === current.manifest_id ? status : null;
}

/** The kind, tone and label for Fisqua's status name; null when the name is not a string. */
function statusHeadline(
	name: unknown,
	msgs: Messages
): Pick<FisquaLine, 'kind' | 'tone' | 'label'> | null {
	if (typeof name !== 'string') return null;
	if ((FISQUA_STATES as readonly string[]).includes(name)) {
		const known = name as FisquaStatusName;
		return { kind: `status_${known}`, tone: STATUS_TONE[known], label: statusLabel(known, msgs) };
	}
	return { kind: 'status_other', tone: 'neutral', label: msgs.fisqua_st_other };
}

/**
 * The line for Fisqua's status: its headline (the outbox line's when the
 * status has no name), when it was checked, and its problems, which are
 * notes unless the status is `refused`.
 */
function statusLine(
	outbox: Pick<FisquaLine, 'kind' | 'tone' | 'label'>,
	status: FisquaVolumeStatus,
	now: Date,
	locale: string,
	msgs: Messages
): FisquaLine {
	const headline = statusHeadline(status.status, msgs);
	const args = whenArgs(status.status_checked_at, now, locale);
	return {
		...(headline ?? outbox),
		detail: headline && args ? msgs.fisqua_checked(...args) : null,
		problems: fisquaProblemViews(status.problems, msgs),
		problemsKind: status.status !== 'refused' ? 'notes' : 'problems',
		omitted: omittedOf(status.problems),
		incident: null
	};
}

/** The line for the volume's current manifest. */
function currentLine(
	current: FisquaOutboxEntry,
	status: VolumeFisquaState['status'],
	now: Date,
	locale: string,
	msgs: Messages
): FisquaLine {
	const outbox = outboxLine(current, now, locale, msgs);
	const line: FisquaLine = {
		...outbox,
		detail: null,
		problems: [],
		problemsKind: 'problems',
		omitted: 0,
		incident: null
	};
	if (current.state === 'refused') return { ...line, ...refusalProblems(current, msgs) };
	const own = statusOfCurrent(current, status);
	return own ? statusLine(outbox, own, now, locale, msgs) : line;
}

/** The volume's Fisqua line, or null when the unit has no Fisqua configured (or the backend predates it). */
export function volumeFisquaView(
	fisqua: VolumeFisquaState | null | undefined,
	now: Date,
	locale: string,
	msgs: Messages
): VolumeFisquaView | null {
	if (!fisqua) return null;
	const outbox = Array.isArray(fisqua.outbox) ? fisqua.outbox : [];
	const current = outbox.find((row) => !HISTORY_ONLY.includes(row.state)) ?? null;
	const configError = fisquaConfigErrorText(fisqua.config_error, msgs);
	const line: FisquaLine = current
		? currentLine(current, fisqua.status, now, locale, msgs)
		: {
				kind: 'none',
				tone: 'neutral',
				label: msgs.fisqua_out_none,
				detail: null,
				problems: [],
				problemsKind: 'problems',
				omitted: 0,
				incident: null
			};
	return {
		kind: line.kind,
		tone: configError ? 'attention' : line.tone,
		label: line.label,
		detail: line.detail,
		problems: line.problems,
		problemsKind: line.problemsKind,
		omitted: line.omitted,
		configError,
		history: historyOf(outbox, current, now, locale, msgs),
		incident: line.incident
	};
}

export type UnitFisquaLevel = 'on' | 'off' | 'attention';

export interface UnitFisquaView {
	level: UnitFisquaLevel;
	lines: string[];
	/** The unit-level stop; null when there is none. */
	warning: string | null;
}

function sendLine(run: FisquaRunResult | null | undefined, msgs: Messages): string {
	if (!run) return msgs.fisqua_unit_send_none;
	switch (run.status) {
		case 'done':
			return msgs.fisqua_unit_send_done(
				run.delivered ?? 0,
				run.refused ?? 0,
				run.failed ?? 0,
				run.waiting ?? 0
			);
		case 'config_error':
			return msgs.fisqua_unit_send_config_error;
		case 'error':
			return msgs.fisqua_unit_send_error;
		case 'stopped':
			return msgs.fisqua_unit_send_stopped;
		default:
			return msgs.fisqua_unit_send_other;
	}
}

function pollLine(run: FisquaRunResult | null | undefined, msgs: Messages): string {
	if (!run) return msgs.fisqua_unit_poll_none;
	switch (run.status) {
		case 'done':
			return msgs.fisqua_unit_poll_done(run.asked ?? 0, run.answered ?? 0);
		case 'config_error':
			return msgs.fisqua_unit_poll_config_error;
		case 'error':
			return msgs.fisqua_unit_poll_error;
		case 'cooling_down':
			return msgs.fisqua_unit_poll_cooling;
		default:
			return msgs.fisqua_unit_poll_other;
	}
}

/**
 * The unit's Fisqua row for Configuración, or null when there is none to show:
 * the backend sends no Fisqua summary, or the unit's mode does not use the
 * link (Scanner only, Offsite copy only; NEH-319). Fisqua is one of three
 * modes, so the other two say nothing about it. A backend that sends no
 * mode_allows predates the modes and counts as using the link.
 */
export function unitFisquaView(
	summary: UnitFisquaSummary | null | undefined,
	msgs: Messages
): UnitFisquaView | null {
	if (!summary || typeof summary.configured !== 'boolean') return null;
	if (summary.mode_allows === false) return null;
	if (!summary.configured) return { level: 'off', lines: [msgs.fisqua_unit_off], warning: null };
	const env =
		summary.environment === 'staging'
			? msgs.fisqua_unit_env_staging
			: msgs.fisqua_unit_env_production;
	const warning = fisquaConfigErrorText(summary.config_error, msgs);
	return {
		level: warning ? 'attention' : 'on',
		lines: [env, sendLine(summary.last_send, msgs), pollLine(summary.last_poll, msgs)],
		warning
	};
}
