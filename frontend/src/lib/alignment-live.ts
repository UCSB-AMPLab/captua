// The live alignment view's arithmetic (NEH-462): what AlignmentCardDialog
// draws from a reading of the card, whether Captua took it from the
// camera's preview (POST /cameras/alignment-live/{n}) or from a photograph.
// The component only renders what these functions return.
//
// The view is built on the aim: where the camera points along the gutter,
// against the pane's centre, in mm. Signs are the backend's, positive toward
// the back. On the meter the front is at the left end and the back at the
// right, so a positive aim puts the marker right of centre, and the advice
// is to point the camera the other way.
//
// The meter runs linearly from the acceptable limit plus the good limit
// toward the front (its left end) to as far toward the back (its right
// end), 20 mm each way with the default limits; a larger aim puts the
// marker at the end. Its zones are drawn from the limits: good across the centre,
// acceptable on either side of it, adjust beyond. The limits are the
// backend's when the answer carries them, aim 5 mm / 15 mm and yaw 3°
// otherwise. The turn advice is given only for a photograph that puts the
// yaw in the band adjust; a live frame has no yaw band.
//
// The operator stands at the front of the scanner, so the words say toward
// the front as toward you and toward the back as away from you. The aim
// card's arrows (alignmentArrows) show the same direction on the drawing
// and on the meter.
//
// The cameras are listed left camera first. A role names a page: the
// camera that holds role `right` (the odd/recto page) is the left camera,
// since each camera photographs the page across the gutter.
//
// No import of api.ts, so the tests run in plain node: a preview frame that
// failed is matched by shape (`status`, `detail.code`), as
// PREVIEW_FRAME_FAILED_CODE in api/cameras.ts.
//
// Version: 0.5.0

import type { AlignmentBand, AlignmentDirection, AlignmentReadingFields } from './alignment';

export type AimLimits = [good: number, acceptable: number];

export interface LiveLimits {
	aim_mm: AimLimits;
	yaw_deg: [adjust: number];
}

export const DEFAULT_LIVE_LIMITS: LiveLimits = { aim_mm: [5, 15], yaw_deg: [3] };

/** The wait between one live reading's answer and the next request. */
export const LIVE_POLL_MS = 400;
/** Failed preview frames in a row after which the live reading stops. */
export const LIVE_FRAME_FAILURES_MAX = 5;
/** Continuous live reading after which Captua pauses it: a camera is not left in live view unattended. */
export const LIVE_LIMIT_MS = 10 * 60 * 1000;

export type Role = 'left' | 'right';
export type CameraSide = 'left' | 'right';

/** The roles in tab order: the left camera (role right) first. */
export const LIVE_ROLES: readonly Role[] = ['right', 'left'];

/** The camera that holds a role: role left (the even/verso page) is the right camera. */
export function cameraOfRole(role: Role): CameraSide {
	return role === 'left' ? 'right' : 'left';
}

export function otherRole(role: Role): Role {
	return role === 'left' ? 'right' : 'left';
}

function positive(n: unknown): n is number {
	return typeof n === 'number' && Number.isFinite(n) && n > 0;
}

function validAim(pair: unknown): pair is AimLimits {
	return Array.isArray(pair) && pair.length === 2 && pair.every(positive) && pair[0] < pair[1];
}

function validYaw(limit: unknown): limit is [number] {
	return Array.isArray(limit) && limit.length === 1 && positive(limit[0]);
}

/** The answer's limits where they are well formed, the defaults otherwise. */
export function liveLimits(given?: Partial<LiveLimits> | null): LiveLimits {
	return {
		aim_mm: validAim(given?.aim_mm) ? given.aim_mm : DEFAULT_LIVE_LIMITS.aim_mm,
		yaw_deg: validYaw(given?.yaw_deg) ? given.yaw_deg : DEFAULT_LIVE_LIMITS.yaw_deg
	};
}

/** How far toward the front or the back each end of the meter stands, in mm. */
function aimSpan([good, acceptable]: AimLimits): number {
	return acceptable + good;
}

/** Where the meter's marker stands, in % of the meter's width from its left (front) end. */
export function aimMarker(aimMm: number, limits: LiveLimits): number {
	const span = aimSpan(limits.aim_mm);
	const share = Math.max(-1, Math.min(1, aimMm / span));
	return 50 + share * 50;
}

export interface MeterZone {
	band: AlignmentBand;
	// % of the meter's width.
	width: number;
}

/** The meter's zones from its left (front) end: adjust, acceptable, good, acceptable, adjust. */
export function aimZones(limits: LiveLimits): MeterZone[] {
	const [good, acceptable] = limits.aim_mm;
	const span = aimSpan(limits.aim_mm);
	const outer = ((span - acceptable) / span) * 50;
	const middle = ((acceptable - good) / span) * 50;
	const centre = (good / span) * 100;
	return [
		{ band: 'adjust', width: outer },
		{ band: 'acceptable', width: middle },
		{ band: 'good', width: centre },
		{ band: 'acceptable', width: middle },
		{ band: 'adjust', width: outer }
	];
}

/** The way back to zero for a value the backend reads positive toward the back. */
export function correctionOf(value: number): AlignmentDirection {
	return value > 0 ? 'toward_front' : 'toward_back';
}

function aimBandOf(aimMm: number, [good, acceptable]: AimLimits): AlignmentBand {
	const size = Math.abs(aimMm);
	return size <= good ? 'good' : size <= acceptable ? 'acceptable' : 'adjust';
}

export interface AimView {
	read: boolean;
	// Null when the card was not read.
	band: AlignmentBand | null;
	value: number;
	magnitude: number;
	// The meter's marker in % from the left; null when the card was not read.
	marker: number | null;
	// Which way the camera is to point.
	direction: AlignmentDirection;
}

/** The aim card: where the camera points along the gutter, and which way to correct it. */
export function aimView(r: AlignmentReadingFields, limits: LiveLimits): AimView {
	const value = r.read ? (r.aim_mm ?? 0) : 0;
	return {
		read: r.read,
		band: r.read ? (r.aim_band ?? aimBandOf(value, limits.aim_mm)) : null,
		value,
		magnitude: Math.abs(value),
		marker: r.read ? aimMarker(value, limits) : null,
		direction: correctionOf(value)
	};
}

/** Which way to turn the camera on its screw: only for a photograph whose yaw is in the band adjust. */
export function turnAdvice(r: AlignmentReadingFields): AlignmentDirection | null {
	if (!r.read || r.yaw_band !== 'adjust') return null;
	return correctionOf(r.yaw_deg ?? 0);
}

export interface AlignmentArrows {
	// The curved arrow around the screw on the drawing: which way the lens is to swing.
	drawing: AlignmentDirection | null;
	// The arrow on the meter, from the marker toward the centre.
	meter: AlignmentDirection | null;
}

/**
 * The arrows of the aim card. The drawing shows the turn when a photograph
 * asks for one, else the aim while its band is not good (turning the camera
 * on its screw moves the aim); the meter shows the aim while its band is not
 * good. No arrow for a card that was not read.
 */
export function alignmentArrows(aim: AimView, turn: AlignmentDirection | null): AlignmentArrows {
	const aimArrow = aim.read && aim.band !== null && aim.band !== 'good' ? aim.direction : null;
	return { drawing: turn ?? aimArrow, meter: aimArrow };
}

export type LiveStatus =
	| { kind: 'not_read'; why: string }
	| { kind: 'too_small' }
	| { kind: 'marker_unread' }
	| { kind: 'uncalibrated' }
	| { kind: 'good' }
	| { kind: 'live' };

/**
 * The status line of a live reading, one sentence: why the card was not
 * read; else the card's own condition (too small, squares not read); else
 * that the figures are approximate until the camera has photographed the
 * card; else what to do in band good; else that the reading is live.
 */
export function liveStatus(r: AlignmentReadingFields, calibrated: boolean): LiveStatus {
	if (!r.read) return { kind: 'not_read', why: r.why ?? 'no_markers' };
	if (r.card_too_small) return { kind: 'too_small' };
	const found = new Set(r.markers_found ?? []);
	if ((r.markers_expected_in_view ?? []).some((id) => !found.has(id)))
		return { kind: 'marker_unread' };
	if (!calibrated) return { kind: 'uncalibrated' };
	if (r.band === 'good') return { kind: 'good' };
	return { kind: 'live' };
}

/** True for the 503 `preview_frame_failed`: the camera sent no frame this time, and the next request may get one. */
export function isLiveFrameFailed(error: unknown): boolean {
	if (typeof error !== 'object' || error === null) return false;
	if ((error as { status?: unknown }).status !== 503) return false;
	const detail = (error as { detail?: unknown }).detail;
	return (
		typeof detail === 'object' &&
		detail !== null &&
		(detail as { code?: unknown }).code === 'preview_frame_failed'
	);
}
