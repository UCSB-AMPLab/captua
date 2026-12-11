// Camera alignment with the printed card (NEH-462): what the interface says
// about a reading, and the capture refusal it can set.
//
// The backend (capture/alignment_card.py) returns codes and numbers only:
// the camera's yaw (the lens axis's lean along the gutter, from the camera
// turned on its screw) and its position along the gutter against the
// pane's centre, each with a band (good, acceptable, adjust; the limits are
// the backend's), the camera's band (the worse of the two), the rotation
// about the lens axis and the tilt about the gutter side, where the card's
// gutter side falls against the picture's edge, and the DPI on the card.
// `alignmentAdvice` turns a reading into the lines a person reads, in
// order, each a catalogue message: what to do with the camera in plain
// words, and the numbers only under "Details" (`alignmentDetails`). Only
// yaw and position are adjustable at the camera's screw, so only they get
// advice; rotation and tilt appear under "Details" alone. Directions are
// "toward the front" and "away from the front": the front is the end of the
// glass nearest the operator, where the card's front end lies. The signs
// are the backend's, positive toward the back:
// - yaw_deg > 0: the lens points toward the back, so the camera is to be
//   turned on its screw to point more toward the front;
// - position_mm > 0: the camera is toward the back of the pane's centre, so
//   it is to slide that far toward the front.
// A turn is asked for "a little" in the band acceptable, plainly in the
// band adjust, and not at all in the band good; a slide gives its distance.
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
export type AlignmentDirection = 'toward_front' | 'away_from_front';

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
	yaw_deg?: number;
	yaw_band?: AlignmentBand;
	position_mm?: number;
	position_band?: AlignmentBand;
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

/** What the reading says of the card itself: too small, or squares in view that were not read. */
function cardLines(r: AlignmentReadingFields, msgs: Messages): string[] {
	const lines: string[] = [];
	if (r.card_too_small) lines.push(msgs.align_too_small);
	const found = new Set(r.markers_found ?? []);
	if ((r.markers_expected_in_view ?? []).some((id) => !found.has(id)))
		lines.push(msgs.align_marker_unread);
	return lines;
}

/** The way back to zero for a value the backend reads positive toward the back. */
function correction(value: number): AlignmentDirection {
	return value > 0 ? 'toward_front' : 'away_from_front';
}

/** The yaw line: no change in the band good (or with no band), otherwise which way to turn. */
function yawLine(r: AlignmentReadingFields, msgs: Messages): string {
	const band = r.yaw_band ?? 'good';
	if (band === 'good') return msgs.align_yaw_ok;
	return msgs.align_yaw(correction(r.yaw_deg ?? 0), band === 'acceptable');
}

/** The position line: no change in the band good (or with no band), otherwise how far to slide, and where. */
function positionLine(r: AlignmentReadingFields, msgs: Messages): string {
	const band = r.position_band ?? 'good';
	if (band === 'good') return msgs.align_position_ok;
	const mm = r.position_mm ?? 0;
	return msgs.align_position(Math.abs(mm), correction(mm));
}

/** Where the gutter edge falls; none when the reading has no gutter. */
function gutterLines(r: AlignmentReadingFields, msgs: Messages): string[] {
	const g = r.gutter;
	if (!g) return [];
	return [
		g.inside
			? msgs.align_gutter_inside(g.distance_mm)
			: msgs.align_gutter_outside(g.distance_mm, g.outside_beyond_tolerance)
	];
}

/** The lines of advice for one camera's reading, in the order they are shown. */
export function alignmentAdvice(r: AlignmentReadingFields, msgs: Messages): string[] {
	if (!r.read) return [msgs.align_not_read(r.why ?? 'no_markers')];
	return [
		...cardLines(r, msgs),
		yawLine(r, msgs),
		positionLine(r, msgs),
		...gutterLines(r, msgs),
		...(r.focal_assumed ? [msgs.align_focal_assumed] : [])
	];
}

/** The numbers under "Details": [label, value] pairs in the language of `msgs`, 0 for a number the reading lacks. */
export function alignmentDetails(r: AlignmentReadingFields, msgs: Messages): [string, string][] {
	if (!r.read) return [];
	const rows: [string, string][] = [
		[msgs.align_d_yaw, msgs.align_d_degrees(r.yaw_deg ?? 0)],
		[msgs.align_d_position, msgs.align_d_position_value(r.position_mm ?? 0)],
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
