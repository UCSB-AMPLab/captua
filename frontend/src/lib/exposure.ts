// The unit's exposure (NEH-346): one white balance, ISO, shutter speed and
// aperture for both cameras, chosen by an administrator in Settings > Cameras
// and set by Captua on the cameras (backend capture/exposure.py,
// app/core/unit_exposure.py). Until an administrator chooses, each camera
// keeps its own settings and nothing is refused.
//
// What the screens read:
// - GET /cameras/exposure (readExposureReport): `state` (`not_set`, `set`,
//   `unsupported` when Captua sets nothing on this kind of camera), the
//   settings Captua sets on it (`settable`), the chosen `values` (null
//   before a choice; a null value is left to the camera), the choices every
//   open camera offers, and each open camera with its role and state.
// - a device row's `exposure` (readDeviceExposure): what was read from the
//   camera, the choices it offers, the chosen settings it did not take
//   (`unconfirmed`), those it reads with another value (`differs`) and those
//   it reads as automatic that the unit did not choose so (`automatic`).
//
// A camera whose white balance or ISO is automatic chooses its own for every
// picture, so the two pages of an opening, and one opening and the next, can
// differ in brightness and color (NEH-513). That happens when the unit's
// value is left to the camera and the camera reads it as automatic, and
// when the unit's value is itself automatic ("Auto", a Canon "AWB" choice;
// isAutomaticValue reads values as the backend's is_automatic does). Once an
// administrator has chosen, "Needs attention" names those cameras, and
// Settings names those settings beside "Save". A setting the unit chose with
// another value is not named, even when a camera reads it as automatic:
// Captua sets the unit's value back before the next picture. Shutter speed
// and aperture on automatic are not named.
//
// Roles are pages, as in the backend: role 'left' is the camera that
// photographs the left page, which the interface calls the right camera.
// No import of api.ts, so the tests run in plain node.
//
// Version: 0.5.0

import type { Messages } from './i18n';

export const EXPOSURE_KEYS = ['white_balance', 'iso', 'shutter_speed', 'aperture'] as const;
export type ExposureKey = (typeof EXPOSURE_KEYS)[number];
export type ExposureValues = Record<ExposureKey, string | null>;

export interface DeviceExposure {
	settable: ExposureKey[];
	read: Partial<Record<ExposureKey, string | null>>;
	choices: Partial<Record<ExposureKey, string[]>>;
	unconfirmed: ExposureKey[];
	differs: ExposureKey[];
	automatic: ExposureKey[];
}

export interface ExposureCamera extends DeviceExposure {
	index: number;
	role: 'left' | 'right' | null;
}

export interface ExposureReport {
	state: 'not_set' | 'set' | 'unsupported';
	settable: ExposureKey[];
	values: ExposureValues | null;
	setAt: string | null;
	setBy: string | null;
	choices: Partial<Record<ExposureKey, string[]>>;
	cameras: ExposureCamera[];
}

type Obj = { [k: string]: unknown };
const isObj = (v: unknown): v is Obj => !!v && typeof v === 'object' && !Array.isArray(v);
const isKey = (v: unknown): v is ExposureKey =>
	typeof v === 'string' && (EXPOSURE_KEYS as readonly string[]).includes(v);

function keys(v: unknown): ExposureKey[] {
	return Array.isArray(v) ? EXPOSURE_KEYS.filter((k) => v.includes(k)) : [];
}

function strings(v: unknown): string[] {
	return Array.isArray(v) ? v.filter((s): s is string => typeof s === 'string') : [];
}

function choicesOf(v: unknown): Partial<Record<ExposureKey, string[]>> {
	const out: Partial<Record<ExposureKey, string[]>> = {};
	if (!isObj(v)) return out;
	for (const [k, list] of Object.entries(v)) {
		const listed = strings(list);
		if (isKey(k) && listed.length) out[k] = listed;
	}
	return out;
}

/** A device row's `exposure`, or null when the row has none (a backend that predates it). */
export function readDeviceExposure(raw: unknown): DeviceExposure | null {
	if (!isObj(raw)) return null;
	const read: Partial<Record<ExposureKey, string | null>> = {};
	if (isObj(raw.read)) {
		for (const [k, v] of Object.entries(raw.read)) {
			if (isKey(k)) read[k] = typeof v === 'string' ? v : null;
		}
	}
	return {
		settable: keys(raw.settable),
		read,
		choices: choicesOf(raw.choices),
		unconfirmed: keys(raw.unconfirmed),
		differs: keys(raw.differs),
		automatic: keys(raw.automatic)
	};
}

function strOrNull(v: unknown): string | null {
	return typeof v === 'string' ? v : null;
}

function stateOf(raw: unknown): ExposureReport['state'] | null {
	return raw === 'not_set' || raw === 'set' || raw === 'unsupported' ? raw : null;
}

/** The report's values, or null when they are not an object; each one not a string is null. */
function valuesOf(raw: unknown): ExposureValues | null {
	if (!isObj(raw)) return null;
	return {
		white_balance: strOrNull(raw.white_balance),
		iso: strOrNull(raw.iso),
		shutter_speed: strOrNull(raw.shutter_speed),
		aperture: strOrNull(raw.aperture)
	};
}

/** A camera row with its index and role, or none for a row without a numeric index. */
function cameraOf(c: unknown): ExposureCamera[] {
	if (!isObj(c) || typeof c.index !== 'number') return [];
	const exposure = readDeviceExposure(c);
	if (!exposure) return [];
	const role = c.role === 'left' || c.role === 'right' ? c.role : null;
	return [{ ...exposure, index: c.index, role }];
}

/** The GET /cameras/exposure answer, or null for another shape. */
export function readExposureReport(raw: unknown): ExposureReport | null {
	if (!isObj(raw)) return null;
	const state = stateOf(raw.state);
	if (!state) return null;
	return {
		state,
		settable: keys(raw.settable),
		values: valuesOf(raw.values),
		setAt: strOrNull(raw.set_at),
		setBy: strOrNull(raw.set_by),
		choices: choicesOf(raw.choices),
		cameras: Array.isArray(raw.cameras) ? raw.cameras.flatMap(cameraOf) : []
	};
}

/** The camera, by the interface's name, at `index` with `role` ('left' page is the right camera). */
export function cameraName(m: Messages, role: 'left' | 'right' | null, index: number): string {
	if (role === 'left') return m.exposure_camera_right;
	if (role === 'right') return m.exposure_camera_left;
	return m.exposure_camera_n(index + 1);
}

/** A setting's name in the interface. */
export function settingName(m: Messages, key: ExposureKey): string {
	return {
		white_balance: m.exposure_white_balance,
		iso: m.exposure_iso,
		shutter_speed: m.exposure_shutter_speed,
		aperture: m.exposure_aperture
	}[key];
}

/** A list of settings inside a sentence, in the catalogue's language. */
export function settingNames(m: Messages, list: ExposureKey[]): string {
	return m.exposure_names(list);
}

/** The settings named when they are automatic (NEH-513). */
const WARNED_AUTOMATIC: readonly ExposureKey[] = ['white_balance', 'iso'];

/**
 * Whether a value means the camera chooses it, as the backend reads it
 * (capture/exposure.py, is_automatic): "auto" as a whole word or the whole
 * text, case and surrounding spaces aside, and for white balance a value
 * that starts with "awb".
 */
export function isAutomaticValue(key: ExposureKey, value: unknown): boolean {
	if (typeof value !== 'string') return false;
	const text = value.trim().toLowerCase();
	if (text.split(/\s+/).includes('auto') || text === 'auto') return true;
	return key === 'white_balance' && text.startsWith('awb');
}

/** An open camera named in "Needs attention", with the white balance and ISO it chooses itself. */
export interface AutomaticCamera extends ExposureCamera {
	warned: ExposureKey[];
}

/**
 * The white balance and ISO a camera chooses itself with the unit's values:
 * a value left to the camera that it reads as automatic, and a value the
 * unit chose as automatic.
 */
function warnedFor(values: ExposureValues | null, camera: ExposureCamera): ExposureKey[] {
	return WARNED_AUTOMATIC.filter((k) => {
		const value = values?.[k] ?? null;
		if (value === null) return camera.automatic.includes(k);
		return isAutomaticValue(k, value);
	});
}

/**
 * What "Needs attention" says about the exposure, for an administrator, or
 * null for nothing: `not_set` while no administrator has chosen on a unit
 * whose cameras take a choice; `unconfirmed`, with the cameras that did not
 * take a chosen value; otherwise `automatic`, with the cameras that choose
 * their own white balance or ISO for every picture.
 */
export type ExposureAttention =
	| { kind: 'not_set' }
	| { kind: 'unconfirmed'; cameras: ExposureCamera[] }
	| { kind: 'automatic'; cameras: AutomaticCamera[] }
	| null;

export function exposureAttention(report: ExposureReport | null): ExposureAttention {
	if (!report || report.state === 'unsupported') return null;
	if (report.state === 'not_set') return { kind: 'not_set' };
	const unconfirmed = report.cameras.filter((c) => c.unconfirmed.length > 0);
	if (unconfirmed.length) return { kind: 'unconfirmed', cameras: unconfirmed };
	const automatic = report.cameras
		.map((c) => ({ ...c, warned: warnedFor(report.values, c) }))
		.filter((c) => c.warned.length > 0);
	return automatic.length ? { kind: 'automatic', cameras: automatic } : null;
}

/**
 * The white balance and ISO that stay automatic when the choice on screen
 * is saved: one chosen as automatic, and one left to the cameras (blank in
 * `chosen`) while an open camera reads it as automatic. The camera's own
 * reading counts, not only `automatic`: that list leaves out a value the
 * unit saved as automatic, which still stays so once the choice is
 * cleared. Empty for a unit
 * whose cameras take no choice.
 */
export function automaticLeft(
	report: ExposureReport | null,
	chosen: Record<ExposureKey, string>
): ExposureKey[] {
	if (!report || report.state === 'unsupported') return [];
	return WARNED_AUTOMATIC.filter(
		(k) =>
			report.settable.includes(k) &&
			(chosen[k]
				? isAutomaticValue(k, chosen[k])
				: report.cameras.some((c) => c.automatic.includes(k) || isAutomaticValue(k, c.read[k])))
	);
}

/**
 * Whether a value only says that the camera chooses the setting ("auto",
 * "implicit auto"), so the interface can say it in its own words. A white
 * balance such as "AWB White Priority" also names a variant and is kept.
 */
function saysOnlyAutomatic(key: ExposureKey, value: string): boolean {
	if (key === 'white_balance') return value.trim().toLowerCase() === 'auto';
	return isAutomaticValue(key, value);
}

/** One value read from a camera, for a row that already names its setting (NEH-519). */
export function readValue(m: Messages, key: ExposureKey, value: string): string {
	return saysOnlyAutomatic(key, value) ? m.exposure_auto_value : value;
}

/** The names of automatic settings: in full, or short for the Compact capture screen's rail. */
function automaticNames(m: Messages, short: boolean) {
	return short
		? {
				whiteBalance: m.exposure_short_white_balance,
				iso: m.exposure_short_iso,
				shutter: m.exposure_short_shutter,
				aperture: m.exposure_short_aperture,
				both: m.exposure_short_shutter_aperture
			}
		: {
				whiteBalance: m.exposure_auto_white_balance,
				iso: m.exposure_auto_iso,
				shutter: m.exposure_auto_shutter,
				aperture: m.exposure_auto_aperture,
				both: m.exposure_auto_shutter_aperture
			};
}

/** Shutter speed and aperture for readValues: one entry when both are automatic. */
function shutterAndAperture(
	names: ReturnType<typeof automaticNames>,
	read: DeviceExposure['read']
): string[] {
	const { shutter_speed: shutter, aperture } = read;
	const autoShutter = !!shutter && saysOnlyAutomatic('shutter_speed', shutter);
	const autoAperture = !!aperture && saysOnlyAutomatic('aperture', aperture);
	if (autoShutter && autoAperture) return [names.both];
	const out: string[] = [];
	if (shutter) out.push(autoShutter ? names.shutter : shutter);
	if (autoAperture) out.push(names.aperture);
	else if (aperture) out.push(/^\d/.test(aperture) ? `f/${aperture}` : aperture);
	return out;
}

/**
 * The capture screen's line under the preview for one camera: the values read
 * from it, in the order white balance, ISO, shutter speed, aperture, leaving
 * out what was not read. A setting the camera chooses itself is named in the
 * interface's language (NEH-519), with `short` in the forms that keep to one
 * line of the Compact capture screen's rail. Empty when nothing was read.
 */
export function readValues(
	m: Messages,
	exposure: DeviceExposure | null | undefined,
	short = false
): string[] {
	if (!exposure) return [];
	const names = automaticNames(m, short);
	const { white_balance: wb, iso } = exposure.read;
	const out: string[] = [];
	if (wb) out.push(saysOnlyAutomatic('white_balance', wb) ? names.whiteBalance : wb);
	if (iso) out.push(saysOnlyAutomatic('iso', iso) ? names.iso : `ISO ${iso}`);
	return [...out, ...shutterAndAperture(names, exposure.read)];
}

/** The PUT body of a choice of exposure in Settings: a setting left blank is left to the camera (null). */
export function exposureChoiceBody(chosen: Record<ExposureKey, string>): ExposureValues {
	return {
		white_balance: chosen.white_balance || null,
		iso: chosen.iso || null,
		shutter_speed: chosen.shutter_speed || null,
		aperture: chosen.aperture || null
	};
}

/**
 * What Settings says of a choice of exposure that was not saved: a value the
 * cameras refused, cameras that offer no choices, or a failure.
 */
export function exposureSaveFailure(error: unknown): 'refused' | 'no_choices' | 'failed' {
	const code = (error as { detail?: { code?: string } })?.detail?.code;
	if (code === 'exposure_choice_refused') return 'refused';
	if (code === 'exposure_choices_unknown') return 'no_choices';
	return 'failed';
}
