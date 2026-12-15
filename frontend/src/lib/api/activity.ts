// The activity requests (activityApi): the counts of records by status and
// the daily activity of the calendar.
//
// Version: 0.5.0

import { apiRequest } from './client';

// ============================================================================
// ACTIVITY API
// ============================================================================

// Records per status in one volume. All five keys are always present.
// `excluded` counts the records Fisqua excluded (contract 1.6).
export interface StatusCounts {
	captured: number;
	in_review: number;
	rejected: number;
	approved: number;
	excluded: number;
}

export interface VolumeActivity {
	volume_id: number;
	status_counts: StatusCounts;
	// Sum of the five status counts, excluded records included.
	record_count: number;
	// Newest status change among the volume's records (deleted records
	// included), naive UTC ISO string; null when there has been none.
	last_status_change_at: string | null;
}

/** One local calendar day of activity, from GET /activity/daily. */
export interface DailyActivity {
	date: string; // YYYY-MM-DD, a local calendar day
	captured_images: number;
	// Records approved, rejected or excluded that day.
	reviewed_records: number;
}

export const activityApi = {
	/**
	 * Per-volume status counts for every volume, or only the
	 * project's when project_id is given. Volumes with no records are
	 * included with zero counts.
	 */
	async volumes(params?: { project_id?: number }): Promise<VolumeActivity[]> {
		const queryParams = new URLSearchParams();
		if (params?.project_id !== undefined)
			queryParams.set('project_id', params.project_id.toString());
		const query = queryParams.toString();
		return apiRequest<VolumeActivity[]>(`/activity/volumes${query ? '?' + query : ''}`);
	},

	/**
	 * Per-day totals, oldest first, `days` entries ending today. The day
	 * boundaries follow the browser's time zone. `timeZone` is its IANA name,
	 * with which the backend dates each event by that zone's offset at the
	 * time, so days on either side of a daylight-saving change are counted
	 * correctly; null sends no zone. `tzOffsetMinutes` (`new Date().getTimezoneOffset()`) is sent
	 * as well; the backend uses it, one offset for the whole window, only when
	 * no zone name arrives.
	 */
	async daily(
		days = 182,
		timeZone: string | null = browserTimeZone(),
		tzOffsetMinutes = new Date().getTimezoneOffset()
	): Promise<DailyActivity[]> {
		const queryParams = new URLSearchParams({ days: String(days) });
		if (timeZone) queryParams.set('tz', timeZone);
		queryParams.set('tz_offset_minutes', String(tzOffsetMinutes));
		return apiRequest<DailyActivity[]>(`/activity/daily?${queryParams.toString()}`);
	}
};

/**
 * The browser's IANA time zone (e.g. America/Bogota), or null where Intl
 * does not report one.
 */
export function browserTimeZone(): string | null {
	try {
		return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
	} catch {
		return null;
	}
}
