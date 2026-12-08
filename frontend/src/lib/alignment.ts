// Camera alignment with the printed card (NEH-462): what the interface says
// about a reading, and the capture refusal it can set.
//
// The backend (capture/alignment_card.py) returns codes and numbers only:
// the rotation of the camera about its lens axis, its tilt (about the gutter
// side and along the gutter), where the card's gutter side falls against the
// picture's edge, the DPI on the card, and a band for each (good, acceptable,
// adjust; the limits are the backend's). `alignmentAdvice` turns a reading
// into the lines a person reads, in order, each a catalogue message: what to
// do with the camera in plain words, and the numbers only under "Details"
// (`alignmentDetails`). The signs are the backend's:
// - rotation_deg > 0: the card's gutter side is turned clockwise on screen,
//   so the camera is turned counterclockwise as seen from behind it, and is
//   to be turned clockwise;
// - tilt_about_gutter_deg > 0: the lens points toward the card's outer edge,
//   so the camera is to be tipped toward the gutter;
// - tilt_along_gutter_deg > 0: the lens points toward end B of the card, so
//   it is to be tipped toward end A.
// A turn or a tip is asked for "a little" in the band acceptable, plainly in
// the band adjust, and not at all in the band good.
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

// What "Capture anyway" allowed for a capture's resend: the lens on AF
// question's (NEH-335) and this file's (an administrator only). A resend
// carries every allowance of its attempt so far.
export type CaptureAllowance = { allow_lens_af?: true; allow_misaligned_camera?: true };

// The reading's fields this file reads; api.ts's AlignmentResult has them all.
export interface AlignmentReadingFields {
	read: boolean;
	why?: string;
	markers_found?: number[];
	markers_missing?: { id: number; outside_picture: boolean }[];
	card_too_small?: boolean;
	rotation_deg?: number;
	rotation_band?: AlignmentBand;
	tilt_deg?: number;
	tilt_about_gutter_deg?: number;
	tilt_along_gutter_deg?: number;
	tilt_band?: AlignmentBand;
	band?: AlignmentBand;
	gutter?: {
		inside: boolean;
		distance_mm: number;
		signed_mm: number;
		end_a_signed_mm: number;
		end_b_signed_mm: number;
		outside_beyond_tolerance: boolean;
	} | null;
	dpi_along_gutter?: number;
	dpi_across_gutter?: number;
	card_fill_fraction?: number;
	focal_assumed?: boolean;
}

// A tilt component below this (degrees) is not worth a line of advice.
const TILT_COMPONENT_MIN_DEG = 0.1;

/** What the reading says of the card itself: too small, markers outside the picture or not read. */
function cardLines(r: AlignmentReadingFields, msgs: Messages): string[] {
	const lines: string[] = [];
	if (r.card_too_small) lines.push(msgs.align_too_small);
	const missing = r.markers_missing ?? [];
	if (missing.some((m) => m.outside_picture)) lines.push(msgs.align_marker_outside);
	if (missing.some((m) => !m.outside_picture)) lines.push(msgs.align_marker_unread);
	return lines;
}

/** The rotation line: no change in the band good (or with no band), otherwise which way to turn. */
function rotationLine(r: AlignmentReadingFields, msgs: Messages): string {
	const band = r.rotation_band ?? 'good';
	if (band === 'good') return msgs.align_rotation_ok;
	return msgs.align_turn((r.rotation_deg ?? 0) > 0, band === 'acceptable');
}

/**
 * The tilt lines: no change in the band good (or with no band), otherwise
 * one line for each component, about the gutter and along it, of at least
 * TILT_COMPONENT_MIN_DEG.
 */
function tiltLines(r: AlignmentReadingFields, msgs: Messages): string[] {
	const band = r.tilt_band ?? 'good';
	if (band === 'good') return [msgs.align_tilt_ok];
	const little = band === 'acceptable';
	const aboutGutter = r.tilt_about_gutter_deg ?? 0;
	const along = r.tilt_along_gutter_deg ?? 0;
	const lines: string[] = [];
	if (Math.abs(aboutGutter) >= TILT_COMPONENT_MIN_DEG)
		lines.push(msgs.align_tip_gutter(aboutGutter > 0, little));
	if (Math.abs(along) >= TILT_COMPONENT_MIN_DEG)
		lines.push(msgs.align_tip_end(along > 0 ? 'A' : 'B', little));
	return lines;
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
		rotationLine(r, msgs),
		...tiltLines(r, msgs),
		...gutterLines(r, msgs),
		...(r.focal_assumed ? [msgs.align_focal_assumed] : [])
	];
}

/** The rows of "Details" for the rotation and the tilts, 0 for an angle the reading lacks. */
function angleRows(r: AlignmentReadingFields, msgs: Messages): [string, string][] {
	return [
		[msgs.align_d_rotation, msgs.align_d_degrees(r.rotation_deg ?? 0)],
		[msgs.align_d_tilt, msgs.align_d_degrees(r.tilt_deg ?? 0)],
		[msgs.align_d_tilt_gutter, msgs.align_d_degrees(r.tilt_about_gutter_deg ?? 0)],
		[msgs.align_d_tilt_along, msgs.align_d_degrees(r.tilt_along_gutter_deg ?? 0)]
	];
}

/** The numbers under "Details": [label, value] pairs in the language of `msgs`. */
export function alignmentDetails(r: AlignmentReadingFields, msgs: Messages): [string, string][] {
	if (!r.read) return [];
	const rows = angleRows(r, msgs);
	if (r.gutter) {
		rows.push([
			msgs.align_d_gutter,
			msgs.align_d_gutter_value(
				r.gutter.signed_mm,
				r.gutter.end_a_signed_mm,
				r.gutter.end_b_signed_mm
			)
		]);
	}
	rows.push([
		msgs.align_d_dpi,
		msgs.align_d_dpi_value(r.dpi_along_gutter ?? 0, r.dpi_across_gutter ?? 0)
	]);
	rows.push([msgs.align_d_fill, msgs.align_d_percent((r.card_fill_fraction ?? 0) * 100)]);
	rows.push([msgs.align_d_markers, msgs.align_d_markers_value((r.markers_found ?? []).length)]);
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

// The card's PDFs, served from the unit (frontend/static/alignment-card/).
export const CARD_PDF = {
	letter: '/alignment-card/captua-alignment-card-letter.pdf',
	a4: '/alignment-card/captua-alignment-card-a4.pdf'
} as const;
