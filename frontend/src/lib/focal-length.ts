// A camera whose zoom moved during a volume (NEH-302). The backend reads each
// capture's focal length from its EXIF and draws two warnings from it
// (app/core/focal_length.py): `pair`, the two images of an opening taken at
// focal lengths 2 mm or more apart, and `volume`, a camera 2 mm or more from
// its focal length at the start of the volume. A capture whose warning is
// new opens a notice; until an operator dismisses it, the volume's page
// captures are refused with 409 `focal_length_notice_open`. The record
// keeps the warnings of its latest capture as its flag. The same list holds
// `sharpness` (app/core/sharpness.py): a picture markedly less sharp than
// its camera's earlier pictures in the volume, which shares the notice and
// names no focal length; and `page_edge` (app/core/page_edges.py, NEH-520):
// a page that reaches the edge of its photo, which shares the notice too.
//
// Roles in the warnings are pages, as in the backend: 'left' is the camera
// that photographs the left page, which the interface calls the right
// camera, as lv_camera_in_sentence does; 'single' is the one camera of
// single-camera mode. No import of api.ts, so the tests run in plain node.
//
// Version: 0.5.2

export type FocalLengthRole = 'left' | 'right' | 'single';

/** An edge of the photo the page reaches: `outer` is the one away from the spine, `sides` both of one camera's. */
export type PageEdge = 'top' | 'bottom' | 'outer' | 'sides';

export type FocalLengthWarning =
	| { kind: 'pair'; left: number; right: number }
	| { kind: 'volume'; role: FocalLengthRole; start: number; now: number }
	| { kind: 'sharpness'; role: FocalLengthRole; score: number; baseline: number }
	| { kind: 'page_edge'; role: FocalLengthRole; edges: PageEdge[] };

export interface FocalLengthNotice {
	record_id: number;
	sequence?: number | null;
	warnings: FocalLengthWarning[];
	raised_at: string;
}

/** The camera, by the interface's name, that took the page `role`. */
export type FocalLengthCamera = 'left' | 'right' | 'single';

export function cameraOfRole(role: FocalLengthRole): FocalLengthCamera {
	if (role === 'left') return 'right';
	if (role === 'right') return 'left';
	return 'single';
}

function isNumber(v: unknown): v is number {
	return typeof v === 'number' && Number.isFinite(v);
}

function isRole(v: unknown): v is FocalLengthRole {
	return v === 'left' || v === 'right' || v === 'single';
}

const PAGE_EDGES: readonly PageEdge[] = ['top', 'bottom', 'outer', 'sides'];

/** The known edges of a `page_edge` warning, each once, in the order the text names them. */
function readEdges(v: unknown): PageEdge[] {
	return Array.isArray(v) ? PAGE_EDGES.filter((edge) => v.includes(edge)) : [];
}

type WarningReader = (item: Record<string, unknown>) => FocalLengthWarning | null;

/** Each kind's reader: the warning with only its own fields, or null when it is not well formed. */
const READERS: Record<string, WarningReader> = {
	pair: (item) =>
		isNumber(item.left) && isNumber(item.right)
			? { kind: 'pair', left: item.left, right: item.right }
			: null,
	volume: (item) =>
		isRole(item.role) && isNumber(item.start) && isNumber(item.now)
			? { kind: 'volume', role: item.role, start: item.start, now: item.now }
			: null,
	sharpness: (item) =>
		isRole(item.role) && isNumber(item.score) && isNumber(item.baseline)
			? { kind: 'sharpness', role: item.role, score: item.score, baseline: item.baseline }
			: null,
	page_edge: (item) => {
		const edges = readEdges(item.edges);
		return isRole(item.role) && edges.length > 0
			? { kind: 'page_edge', role: item.role, edges }
			: null;
	}
};

/** One warning with only its own fields, or null when it is not well formed or of no known kind. */
function readWarning(w: unknown): FocalLengthWarning | null {
	if (typeof w !== 'object' || w === null) return null;
	const item = w as Record<string, unknown>;
	const reader =
		typeof item.kind === 'string' && Object.hasOwn(READERS, item.kind)
			? READERS[item.kind]
			: undefined;
	return reader ? reader(item) : null;
}

/** The well-formed warnings of a record or a notice; anything else is dropped. */
export function focalLengthWarnings(value: unknown): FocalLengthWarning[] {
	if (!Array.isArray(value)) return [];
	const out: FocalLengthWarning[] = [];
	for (const w of value) {
		const warning = readWarning(w);
		if (warning) out.push(warning);
	}
	return out;
}

/** Whether a 409 is the backend's `focal_length_notice_open`. */
export function isFocalLengthNoticeOpen(error: unknown): boolean {
	if (typeof error !== 'object' || error === null) return false;
	if ((error as { status?: unknown }).status !== 409) return false;
	const detail = (error as { detail?: unknown }).detail;
	if (typeof detail !== 'object' || detail === null) return false;
	return (detail as { code?: unknown }).code === 'focal_length_notice_open';
}

/** Whether any of the warnings is about a focal length, not a sharpness or a page at the edge of its photo. */
export function hasFocalLengthWarning(warnings: FocalLengthWarning[]): boolean {
	return warnings.some((w) => w.kind === 'pair' || w.kind === 'volume');
}

/**
 * The cameras whose zoom ring the operator should check: those a `volume`
 * warning names, or, when only the pair warns, both cameras (or the one
 * camera in single-camera mode).
 */
export function camerasToCheck(warnings: FocalLengthWarning[]): FocalLengthCamera[] | 'both' {
	const moved = new Set<FocalLengthCamera>();
	for (const w of warnings) if (w.kind === 'volume') moved.add(cameraOfRole(w.role));
	if (moved.size === 0) return 'both';
	if (moved.has('left') && moved.has('right')) return 'both';
	return [...moved];
}
