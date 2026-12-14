// The live alignment view's arithmetic (NEH-462): what AlignmentCardDialog
// draws from a reading of the card, whether Captua took it from the
// camera's preview (POST /cameras/alignment-live/{n}) or from a photograph.
// The component only renders what these functions return.
//
// Signs are the backend's, positive toward the back: a positive yaw_deg
// means the lens points toward the back, a positive position_mm that the
// camera sits toward the back of the pane's centre. On the meter and in the
// drawings the front is at the left and the back at the right, so a
// positive value puts the meter's marker right of centre, turns the drawn
// camera clockwise and shifts it to the right; the correction runs the
// other way (src/lib/alignment.ts words it).
//
// The meter has five zones, red, amber, green, amber, red, of 25, 16.7,
// 16.6, 16.7 and 25 % of its width. A value's distance from the centre is
// piecewise linear in its size: 0 to the good limit covers 0 to 8.3 %, the
// good to the acceptable limit 8.3 to 25 %, and the acceptable limit to
// three times it 25 to 50 %, where the marker stops. The limits are the
// backend's when the answer carries them, yaw 0.5° / 1.5° and position
// 3 mm / 10 mm otherwise.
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

export type LiveLimitPair = [good: number, acceptable: number];

export interface LiveLimits {
	yaw_deg: LiveLimitPair;
	position_mm: LiveLimitPair;
}

export const DEFAULT_LIVE_LIMITS: LiveLimits = { yaw_deg: [0.5, 1.5], position_mm: [3, 10] };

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

function validPair(pair: unknown): pair is LiveLimitPair {
	return (
		Array.isArray(pair) &&
		pair.length === 2 &&
		pair.every((n) => typeof n === 'number' && Number.isFinite(n) && n > 0) &&
		pair[0] < pair[1]
	);
}

/** The answer's limits where they are well formed, the defaults otherwise. */
export function liveLimits(given?: Partial<LiveLimits> | null): LiveLimits {
	return {
		yaw_deg: validPair(given?.yaw_deg) ? given.yaw_deg : DEFAULT_LIVE_LIMITS.yaw_deg,
		position_mm: validPair(given?.position_mm) ? given.position_mm : DEFAULT_LIVE_LIMITS.position_mm
	};
}

const GREEN_HALF = 8.3;
const AMBER_END = 25;
const RED_END = 50;

/** Where the meter's marker stands, in % of the meter's width from its left (front) end. */
export function meterPosition(value: number, [good, acceptable]: LiveLimitPair): number {
	const size = Math.abs(value);
	let offset: number;
	if (size <= good) offset = (size / good) * GREEN_HALF;
	else if (size <= acceptable)
		offset = GREEN_HALF + ((size - good) / (acceptable - good)) * (AMBER_END - GREEN_HALF);
	else offset = AMBER_END + ((size - acceptable) / (2 * acceptable)) * (RED_END - AMBER_END);
	offset = Math.min(offset, RED_END);
	return value < 0 ? 50 - offset : 50 + offset;
}

function clamp(value: number, limit: number): number {
	return Math.max(-limit, Math.min(limit, value));
}

/** The drawn camera's turn about its screw, in degrees, clockwise for a positive yaw. */
export function turnAngle(yawDeg: number): number {
	return clamp(yawDeg * 8, 20);
}

/** The drawn camera's shift along its bar, in drawing units, to the right for a positive position. */
export function slideShift(positionMm: number): number {
	return clamp(positionMm * 3, 40);
}

/** The way back to zero for a value the backend reads positive toward the back. */
export function correctionOf(value: number): AlignmentDirection {
	return value > 0 ? 'toward_front' : 'away_from_front';
}

export type TurnArrow = 'clockwise' | 'counterclockwise';
export type SlideArrow = 'left' | 'right';

/** The turn the correction asks for, as drawn: counter-clockwise for a positive yaw; none in band good. */
export function turnArrow(yawDeg: number, band: AlignmentBand): TurnArrow | null {
	if (band === 'good') return null;
	return yawDeg > 0 ? 'counterclockwise' : 'clockwise';
}

/** The slide the correction asks for, as drawn: to the left (the front) for a positive position; none in band good. */
export function slideArrow(positionMm: number, band: AlignmentBand): SlideArrow | null {
	if (band === 'good') return null;
	return positionMm > 0 ? 'left' : 'right';
}

function bandOf(value: number, [good, acceptable]: LiveLimitPair): AlignmentBand {
	const size = Math.abs(value);
	return size <= good ? 'good' : size <= acceptable ? 'acceptable' : 'adjust';
}

interface CardView {
	read: boolean;
	// Null when the card was not read.
	band: AlignmentBand | null;
	value: number;
	magnitude: number;
	// The meter's marker in % from the left; null when the card was not read.
	marker: number | null;
	correction: AlignmentDirection;
	// The correction is asked for "a little" (band acceptable).
	little: boolean;
}

export interface TurnView extends CardView {
	angle: number;
	arrow: TurnArrow | null;
}

export interface SlideView extends CardView {
	shift: number;
	arrow: SlideArrow | null;
}

function cardView(
	read: boolean,
	value: number | undefined,
	band: AlignmentBand | undefined,
	limits: LiveLimitPair
): CardView {
	const v = read ? (value ?? 0) : 0;
	const b = read ? (band ?? bandOf(v, limits)) : null;
	return {
		read,
		band: b,
		value: v,
		magnitude: Math.abs(v),
		marker: read ? meterPosition(v, limits) : null,
		correction: correctionOf(v),
		little: b === 'acceptable'
	};
}

/** The turn card: the camera's yaw on its screw. */
export function turnView(r: AlignmentReadingFields, limits: LiveLimits): TurnView {
	const view = cardView(r.read, r.yaw_deg, r.yaw_band, limits.yaw_deg);
	return {
		...view,
		angle: view.read ? turnAngle(view.value) : 0,
		arrow: view.band ? turnArrow(view.value, view.band) : null
	};
}

/** The slide card: the camera's position along its bar against the pane's centre. */
export function slideView(r: AlignmentReadingFields, limits: LiveLimits): SlideView {
	const view = cardView(r.read, r.position_mm, r.position_band, limits.position_mm);
	return {
		...view,
		shift: view.read ? slideShift(view.value) : 0,
		arrow: view.band ? slideArrow(view.value, view.band) : null
	};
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
