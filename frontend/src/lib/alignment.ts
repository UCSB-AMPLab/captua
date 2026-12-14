// Camera alignment with the printed card (NEH-462): what the interface says
// about a reading, and the capture refusal it can set.
//
// The backend (capture/alignment_card.py) returns codes and numbers only.
// The figure a person corrects is the aim: where the camera points along
// the gutter, against the pane's centre, with its band (good, acceptable,
// adjust). The camera's yaw (the lens axis's lean along the gutter, from the
// camera turned on its screw) and its position along the gutter come as
// plain figures; a photograph also judges the yaw (good, or adjust beyond
// its limit), and a live frame leaves it unjudged. The camera's band is the
// worse of the aim's and the yaw's. Rotation about the lens axis, tilt
// about the gutter side, where the card's gutter side falls against the
// picture's edge, and the DPI on the card are reported with no band. The
// advice is worded in src/lib/alignment-live.ts and AlignmentCardDialog;
// `alignmentDetails` gives the numbers under "Details". Directions are
// "toward the front" and "toward the back": the front is the end of the
// glass nearest the operator, where the card's front end lies. The signs
// are the backend's, positive toward the back.
//
// A capture into a real volume is refused 409 `camera_alignment_adjust`
// while a camera's recorded alignment is in the band adjust; the detail
// carries `cameras` (their indices) and `may_override` (the caller is an
// administrator, who may "Capture anyway" with allow_misaligned_camera).
// No import of api.ts, so the tests run in plain node: errors are matched
// by shape (`status`, `detail`). A reading refused because another person's
// quick scan holds the cameras (NEH-354) names that person.
//
// Version: 0.5.0

import type { Messages } from './i18n';
import { cameraHoldText } from './quick-scan';

export type AlignmentBand = 'good' | 'acceptable' | 'adjust';

// Which way the advice moves the camera along the gutter.
export type AlignmentDirection = 'toward_front' | 'toward_back';

// What "Capture anyway" allowed for a capture's resend: the lens on AF
// question's (NEH-335) and this file's (an administrator only). A resend
// carries every allowance of its attempt so far.
export type CaptureAllowance = { allow_lens_af?: true; allow_misaligned_camera?: true };

// The reading's fields this file reads; api.ts's AlignmentResult has them all.
export interface AlignmentReadingFields {
	read: boolean;
	why?: string;
	card?: 'left_camera' | 'right_camera' | null;
	markers_found?: number[];
	markers_expected_in_view?: number[];
	card_too_small?: boolean;
	aim_mm?: number;
	aim_band?: AlignmentBand;
	yaw_deg?: number;
	// Null on a live frame: only a photograph judges the yaw.
	yaw_band?: 'good' | 'adjust' | null;
	position_mm?: number;
	band?: AlignmentBand;
	rotation_deg?: number;
	tilt_deg?: number;
	tilt_about_gutter_deg?: number;
	gutter?: {
		inside: boolean;
		distance_mm: number;
		signed_mm: number;
		front_end_signed_mm: number;
		back_end_signed_mm: number;
		outside_beyond_tolerance: boolean;
	} | null;
	dpi_along_gutter?: number;
	dpi_across_gutter?: number;
	card_fill_fraction?: number;
	focal_assumed?: boolean;
}

/** The numbers under "Details": [label, value] pairs in the language of `msgs`, 0 for a number the reading lacks. */
export function alignmentDetails(r: AlignmentReadingFields, msgs: Messages): [string, string][] {
	if (!r.read) return [];
	const rows: [string, string][] = [
		[msgs.align_d_aim, msgs.align_d_mm(r.aim_mm ?? 0)],
		[msgs.align_d_yaw, msgs.align_d_degrees(r.yaw_deg ?? 0)],
		[msgs.align_d_position, msgs.align_d_mm(r.position_mm ?? 0)],
		[msgs.align_d_rotation, msgs.align_d_degrees(r.rotation_deg ?? 0)],
		[msgs.align_d_tilt_gutter, msgs.align_d_degrees(r.tilt_about_gutter_deg ?? 0)]
	];
	if (r.gutter) {
		rows.push([
			msgs.align_d_gutter,
			msgs.align_d_gutter_value(
				r.gutter.signed_mm,
				r.gutter.front_end_signed_mm,
				r.gutter.back_end_signed_mm
			)
		]);
	}
	rows.push([
		msgs.align_d_dpi,
		msgs.align_d_dpi_value(r.dpi_along_gutter ?? 0, r.dpi_across_gutter ?? 0)
	]);
	rows.push([msgs.align_d_fill, msgs.align_d_percent((r.card_fill_fraction ?? 0) * 100)]);
	// Squares read, of those in view large enough to be read (a square read is counted in view).
	const found = r.markers_found ?? [];
	const inView = new Set([...(r.markers_expected_in_view ?? []), ...found]);
	rows.push([msgs.align_d_markers, msgs.align_d_markers_value(found.length, inView.size)]);
	return rows;
}

/** The refusal of a capture while a camera's recorded alignment is to adjust, or null for any other error. */
export function alignmentRefusal(
	error: unknown
): { cameras: number[]; mayOverride: boolean } | null {
	if (typeof error !== 'object' || error === null) return null;
	if ((error as { status?: unknown }).status !== 409) return null;
	const detail = (error as { detail?: unknown }).detail;
	if (typeof detail !== 'object' || detail === null) return null;
	const { code, cameras, may_override } = detail as {
		code?: unknown;
		cameras?: unknown;
		may_override?: unknown;
	};
	if (code !== 'camera_alignment_adjust' || !Array.isArray(cameras) || cameras.length === 0)
		return null;
	if (!cameras.every((c) => typeof c === 'number')) return null;
	return { cameras: cameras as number[], mayOverride: may_override === true };
}

/** True for the 403 an override from anyone but an administrator gets. */
export function isAlignmentOverrideRefused(error: unknown): boolean {
	if (typeof error !== 'object' || error === null) return false;
	if ((error as { status?: unknown }).status !== 403) return false;
	const detail = (error as { detail?: unknown }).detail;
	return (
		typeof detail === 'object' &&
		detail !== null &&
		(detail as { code?: unknown }).code === 'alignment_override_admin_only'
	);
}

/** The error code of a refused alignment read, when it is one the interface words. */
export function alignmentReadRefusal(
	error: unknown
): 'alignment_unavailable' | 'alignment_role_unknown' | null {
	if (typeof error !== 'object' || error === null) return null;
	const detail = (error as { detail?: unknown }).detail;
	if (typeof detail !== 'object' || detail === null) return null;
	const code = (detail as { code?: unknown }).code;
	return code === 'alignment_unavailable' || code === 'alignment_role_unknown' ? code : null;
}

/** What the alignment card dialog says of a read of the card that failed or was refused. */
export function alignmentReadErrorText(error: unknown, msgs: Messages): string {
	// Another person's quick scan holds the cameras (NEH-354): named.
	const held = cameraHoldText(error, msgs);
	if (held !== null) return held;
	const refusal = alignmentReadRefusal(error);
	if (refusal === 'alignment_unavailable') return msgs.align_unavailable;
	if (refusal === 'alignment_role_unknown') return msgs.align_role_unknown;
	return msgs.align_failed;
}

// The cards' PDFs, served from the unit (frontend/static/alignment-card/):
// the left camera's card and the right camera's card, mirror images of each
// other, each on Letter and on A4.
export const CARD_PDF = {
	left: {
		letter: '/alignment-card/captua-alignment-card-left-letter.pdf',
		a4: '/alignment-card/captua-alignment-card-left-a4.pdf'
	},
	right: {
		letter: '/alignment-card/captua-alignment-card-right-letter.pdf',
		a4: '/alignment-card/captua-alignment-card-right-a4.pdf'
	}
} as const;
