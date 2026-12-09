// The lines of Settings › Diagnostics › System activity (NEH-452): the
// SYSTEM_LOG_LIMIT most recent rows of system_logs, newest first, each
// worded in the interface's language from its action (`log_event_<action>`
// in the catalogues), with the person who acted (`actor`, or "system" for
// an event Captua wrote) and what it acted on (`subject`).
//
// The backend's `detail` is free text in English, kept beside the wording
// unless the wording already holds it: a role change names the old and the
// new role, translated, and a sign-in refused for a deactivated account
// says so (detail `account_inactive`, or `cuenta inactiva`, which older rows
// hold). The capture events about one camera store it as `camera <index>`,
// counted from zero; the line names it as the interface names a camera by
// its number (lv_camera_in_sentence), counted from one. An action this
// version does not know is shown as its name with spaces for the
// underscores.
//
// Each entry's time is the time alone for an entry from today, and the date
// before it for an older one, with the year when it is not this year
// (formatLogTime), in the interface language's format (format-date.ts).
//
// No import of api.ts, so this module runs in the node test project.
//
// Version: 0.5.0

import type { Messages } from './i18n';
import { formatApiDate } from './format-date';
import { parseApiDate } from './pipeline';

export const SYSTEM_LOG_LIMIT = 50;

/** The fields of a GET /system/logs row the wording reads. */
export interface LogRow {
	action: string;
	actor: string | null;
	subject: string | null;
	detail: string | null;
}

export interface LogLine {
	text: string;
	/** The backend's detail, when the wording does not already hold it. */
	detail: string | null;
}

type Wording = string | ((actor: string, subject: string) => string);

const INACTIVE_DETAILS = new Set(['account_inactive', 'cuenta inactiva']);

// The capture events whose subject is the camera, stored as `camera <index>`
// (capture/backends/gphoto2_exposure.py, gphoto2_capture.py and
// gphoto2_settings.py), the index counted from zero.
const CAMERA_SUBJECT_ACTIONS = new Set([
	'capture_format_mismatch',
	'capture_format_restore_failed',
	'capture_exposure_set_back',
	'capture_exposure_not_set_back'
]);
const CAMERA_SUBJECT = /^camera (\d+)$/;

/** A camera event's subject as the interface names a camera by its number; any other subject as it is. */
function subjectOf(log: LogRow, msgs: Messages): string {
	const subject = log.subject ?? '';
	if (!CAMERA_SUBJECT_ACTIONS.has(log.action)) return subject;
	const camera = subject.match(CAMERA_SUBJECT);
	return camera ? msgs.lv_camera_in_sentence({ number: Number(camera[1]) + 1 }) : subject;
}

function roleName(role: string, msgs: Messages): string {
	const names: Record<string, string> = {
		admin: msgs.role_admin,
		operator: msgs.role_operator,
		reviewer: msgs.role_reviewer,
		testing: msgs.role_testing
	};
	return names[role] ?? role;
}

// A role change, with the two roles in the interface language when the
// detail reads `<from> -> <to>`; otherwise the line without them, with the detail.
function roleChangeLine(
	actor: string,
	subject: string,
	detail: string | null,
	msgs: Messages
): LogLine {
	const roles = detail?.match(/^\s*(\S+)\s*->\s*(\S+)\s*$/);
	if (roles) {
		return {
			text: msgs.log_event_user_role_changed(
				actor,
				subject,
				roleName(roles[1], msgs),
				roleName(roles[2], msgs)
			),
			detail: null
		};
	}
	return { text: msgs.log_event_user_role_changed(actor, subject), detail };
}

export function describeLogEntry(log: LogRow, msgs: Messages): LogLine {
	const actor = log.actor ?? msgs.log_actor_system;
	const subject = subjectOf(log, msgs);
	const detail = log.detail || null;

	if (log.action === 'login_failed' && detail && INACTIVE_DETAILS.has(detail)) {
		return { text: msgs.log_event_login_failed_inactive(actor), detail: null };
	}
	if (log.action === 'user_role_changed') return roleChangeLine(actor, subject, detail, msgs);

	const wording = (msgs as unknown as Record<string, Wording | undefined>)[
		`log_event_${log.action}`
	];
	if (wording === undefined) {
		const name = log.action.replace(/_/g, ' ');
		return { text: subject ? `${name} ${subject}` : name, detail };
	}
	return {
		text: typeof wording === 'function' ? wording(actor, subject) : wording,
		detail
	};
}

const TIME: Intl.DateTimeFormatOptions = {
	hour: '2-digit',
	minute: '2-digit',
	second: '2-digit',
	hour12: false
};

/** When an entry was written: its time, with its date before it when it is not from `now`'s day. */
export function formatLogTime(iso: string, locale: 'es' | 'en', now: Date = new Date()): string {
	const at = parseApiDate(iso);
	if (Number.isNaN(at.getTime())) return iso;
	const time = formatApiDate(iso, locale, TIME);
	if (at.toDateString() === now.toDateString()) return time;
	const day: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short' };
	if (at.getFullYear() !== now.getFullYear()) day.year = 'numeric';
	return `${formatApiDate(iso, locale, day)} ${time}`;
}
