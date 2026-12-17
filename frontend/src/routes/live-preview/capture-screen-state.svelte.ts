// The capture screen's state (+page.svelte): every value that more than one
// part of the screen reads or writes, as fields of one object the screen
// creates once. Each field keeps the initialiser and each derived value the
// expression it had in the screen; derived values keep their order. The
// screen passes its stores in as getters (`page`, `userRole`, `unitState`,
// `m`, `dialogOpen`, `cameraStatus`), so the derived values follow them as
// before. Nothing here starts a request or an effect: the parts of the
// screen act on the state (capture-screen-capture, -volume, -turn and
// -orientation.svelte.ts), and the screen keeps every effect.
//
// Version: 0.5.0

import type { Page } from '@sveltejs/kit';
import type { Readable } from 'svelte/store';
import { untrack } from 'svelte';
import {
	canOverrideRecaptureTurn,
	canSaveCameraSetup,
	stemFormTarget,
	takesPartInWorkflow
} from '$lib/unit-mode';
import {
	type Record as ApiRecord,
	type CameraDevice,
	type CameraSetup,
	type QueueItem,
	type RetakeSummary,
	type RetakeSummaryVolume
} from '$lib/api';
import { createCaptureGate, createKnownRecords, createReconciler } from '$lib/capture-check';
import { type CaptureInstruction as Instruction } from '$lib/queue';
import { preferredRetakeVolume } from '$lib/recapture-turn';
import { leftIndexFromRoles } from '$lib/camera-roles';
import { type FocalLengthNotice } from '$lib/focal-length';
import { type LensAfSide } from '$lib/lens-af';
import { ColourCardCheck } from './colour-card-check.svelte';
import { volumeIdParam } from '$lib/old-volume-addresses';
import type { m as messages } from '$lib/i18n';
import type { userRole as userRoleStore } from '$lib/stores/auth';
import type { unitState } from '$lib/unit-mode';
import type { cameraStatus } from '$lib/stores/cameras';

type StoreValue<T> = T extends Readable<infer V> ? V : never;

// The screen's stores, read through the component so that they track.
export interface ScreenInputs {
	page: () => Page;
	userRole: () => StoreValue<typeof userRoleStore>;
	unitState: () => StoreValue<typeof unitState>;
	m: () => StoreValue<typeof messages>;
	dialogOpen: () => boolean;
	cameraStatus: () => StoreValue<typeof cameraStatus>;
}

// The inputs, set before any field of ScreenState is initialised (a derived
// class initialises its fields after its base's constructor has run).
class ScreenInputsHolder {
	constructor(protected readonly p: ScreenInputs) {}
}

export class ScreenState extends ScreenInputsHolder {
	get page() {
		return this.p.page();
	}
	get userRole() {
		return this.p.userRole();
	}
	get unitState() {
		return this.p.unitState();
	}
	get m() {
		return this.p.m();
	}
	get dialogOpen() {
		return this.p.dialogOpen();
	}
	get cameraStatus() {
		return this.p.cameraStatus();
	}

	projectId = $derived(Number(this.page.url.searchParams.get('projectId')) || 0);

	// ?volumeId=, or the 0.4.x ?collectionId= (volumeIdParam; to be removed in 0.6.0).
	volumeId = $derived(Number(volumeIdParam(this.page.url.searchParams)) || 0);

	// Set when the operator arrives from Book view's "Recapture image" button
	// (NEH-209) for one record. The page opens that record's retake modal
	// directly, so the operator does not have to find it again in the
	// thumbnail strip.
	recordId = $derived(Number(this.page.url.searchParams.get('recordId')) || 0);

	// NEH-351: opened without a volume (the Overview's "Check cameras", or a
	// bare /live-preview), the screen is a set-up view: the previews, "Check
	// cameras" and the camera step work as with a volume, and nothing that
	// captures into a volume is on screen or sent. Every request that names
	// the volume or the project waits on `volumeChosen`.
	volumeChosen = $derived(this.projectId > 0 && this.volumeId > 0);

	// A successful retake that came from that flow returns to Book view instead
	// of staying on /live-preview. A retake started from a thumbnail on this
	// page does not navigate anywhere.
	cameFromRecapture = $state(false);

	// NEH-225: a volume opens in the mode of its last record in sequence, read
	// from the first successful read of its records (modeFromRecords); an empty
	// volume, or a last record without a usable capture_mode, opens in
	// two-camera mode. After that first read only the radios and an opened
	// retake (openRecord) set it, so no later read overrides the operator's
	// choice. Another volume clears `modeSet` (leaveVolume).
	cameraMode = $state<'single' | 'double'>('double');

	modeSet = $state(false);

	// The arrival's `recordId`, if any, has been opened (or is not among the
	// records): until then the colour card check waits, as the record sets
	// the mode (NEH-340).
	arrivalSettled = $state(untrack(() => !this.page.url.searchParams.get('recordId')));

	// How many roles saves the page has taken in (see applyDevices). Not
	// reactive: nothing renders from it.
	rolesSaves = 0;

	// Detected camera devices, reported by `CameraControls` through
	// `onDevicesChange` on mount and after every device-list refresh.
	devices = $state<CameraDevice[]>([]);

	// Per-camera capture rotation (clockwise degrees): 0 | 90 | 180 | 270
	// Default 90° — most digitisation rigs use vertical (portrait) orientation.
	// This default only holds until the device list arrives — onDevicesChange
	// below reseeds it from what the appliance actually remembers (NEH-71).
	rotateDeg = $state<{ [cam: number]: number }>({ 0: 90, 1: 90 });

	// PUTs of the orientation in flight, by camera index: the camera check
	// (NEH-339) holds that camera's "Turn" while one is.
	orientationPuts = $state<Record<number, number>>({});

	savingOrientation = $derived(
		Object.fromEntries(
			Object.entries(this.orientationPuts).map(([cam, n]) => [cam, n > 0])
		) as Record<number, boolean>
	);

	// Bodies whose last orientation save failed, by camera index: the
	// hardware_id the failed PUT was sent for. The screen keeps the new
	// orientation, and captures send it, but the stored one is the previous
	// one, so a notice under the viewer says so and offers "Retry". The notice
	// shows only while that body is the one at the index, and the next save
	// for that body that succeeds removes it.
	orientationFailed = $state<Record<number, string>>({});

	orientationFailedCams = $derived(
		Object.entries(this.orientationFailed)
			.map(([cam, hw]) => [Number(cam), hw] as const)
			.filter(([cam, hw]) => this.devices.find((d) => d.index === cam)?.hardware_id === hw)
			.map(([cam]) => cam)
			.sort((a, b) => a - b)
	);

	// NEH-389: the cameras a turn left 180° from their role's default.
	upsideDownCams = $state<number[]>([]);

	projectName = $state<string>('');

	// The top bar shows the volume name next to the project. Without it the
	// operator has nothing on screen that says which volume the captures go
	// into, and a wrong volume is discovered only afterwards.
	volumeName = $state<string>('');

	// Whether the volume has no stem (filename_stem). The backend refuses
	// every capture into such a volume, so the viewport disables capture and
	// links to the volume's form, where an operator gives it one.
	volumeNeedsStem = $state(false);

	// The list item's notes and action. `listInstruction` is undefined when
	// the lists fail or no list has an item for this volume; the volume's
	// custom_attributes are used then. No band shows until the lists request
	// has answered or failed (0.3.0), so that notes the lists would replace,
	// such as a withdrawn volume's, never show for a moment.
	listInstruction = $state<Instruction | null | undefined>(undefined);

	attributesInstruction = $state<Instruction | null>(null);

	listsSettled = $state(false);

	instruction = $derived(
		!this.listsSettled
			? null
			: this.listInstruction !== undefined
				? this.listInstruction
				: this.attributesInstruction
	);

	// The banner's way to a stem: the volume form on the project page, or on
	// Volúmenes while projects are hidden (NEH-313); an operator in Fisqua
	// mode, who cannot give one, gets a note instead (NEH-311).
	stemTarget = $derived(
		stemFormTarget(this.userRole, this.unitState, this.projectId, this.volumeId)
	);

	stemFormHref = $derived(this.stemTarget.href ?? '');

	stemNote = $derived(this.stemTarget.note ? this.m.pd_fisqua_codes_readonly : '');

	records = $state<ApiRecord[]>([]);

	selectedRecordId = $state<number | null>(null);

	// The record open in `ImageViewerModal`; null when the modal is closed.
	inspectedRecord = $state<ApiRecord | null>(null);

	// Whether this unit can restore freed files, from the volume's offsite state
	// (NEH-380), for the inspected record's image screen. Read when a record is
	// inspected, for the roles the backend gives that state to; unset otherwise.
	volumeRestorable = $state<{ volumeId: number; restorable: boolean | undefined } | null>(null);

	isLoading = $state(false);

	// The first load of the volume's records succeeded, so an empty list
	// means an empty volume.
	recordsLoaded = $state(false);

	// ---------------------------------------------------------------------------
	// The recapture turn (0.2.0)
	// ---------------------------------------------------------------------------
	// Null until it arrives, and when it cannot be loaded: then nothing is
	// blocked here, and the backend still refuses what the turn forbids.
	retakeSummary = $state<RetakeSummary | null>(null);

	// The items of the stored lists, newest list first, so that the block
	// names the volume Cola puts first.
	queueItems = $state<QueueItem[]>([]);

	// An admin chose to capture anyway; the operator started the volume.
	turnOverride = $state(false);

	unlockDismissed = $state(false);

	isAdmin = $derived(canOverrideRecaptureTurn(this.userRole));

	isEmptyVolume = $derived(this.volumeId > 0 && this.recordsLoaded && this.records.length === 0);

	turnState = $derived(
		this.retakeSummary && this.retakeSummary.pendingRecords > 0
			? this.retakeSummary.turn.state
			: 'free'
	);

	blocked = $derived(this.isEmptyVolume && this.turnState === 'recaptures' && !this.turnOverride);

	unlockShown = $derived(this.isEmptyVolume && this.turnState === 'new' && !this.unlockDismissed);

	blockNext = $derived(preferredRetakeVolume(this.retakeSummary, this.queueItems));

	// The guided retake. `order` holds the volume's records to retake, by
	// sequence from the one the guide opened on; "Saltar por ahora" moves a
	// record to its back, so skipped records come back last, in the order they
	// were skipped. `retaken` counts the retakes done in the guide, and
	// `total` is the most records the guide has known to do. Null outside it.
	//
	// What is still to retake is the backend's pending: rejected, or captured
	// with a current image that still carries its rejection (prepared for
	// retake), which the records do not show. It comes from the volume's
	// `pendingRecordIds` in the summary, read again after every retake; the
	// guide goes on only from a round in which it was read.
	guide = $state<{ order: number[]; retaken: number; total: number } | null>(null);

	// Set when nothing is left to retake: whether the turn is now `new`, and
	// another volume with retakes to go on with.
	guideEnd = $state<{ turnNew: boolean; other: RetakeSummaryVolume | null } | null>(null);

	// The records or the summary could not be read again after a retake: the
	// guide waits, with the error and a retry, and opens nothing until both are.
	guidePaused = $state(false);

	guideRetrying = $state(false);

	// The folios the next record's rejection names, for the guide's footer.
	guideNextFolios = $state<string | null>(null);

	volumeEntry(): RetakeSummaryVolume | null {
		return this.retakeSummary?.volumes.find((v) => v.volumeId === this.volumeId) ?? null;
	}

	// The volume's pending records, from the summary; none when the summary
	// does not list the volume.
	pendingIds = $derived(this.volumeEntry()?.pendingRecordIds ?? []);

	guideDone = $derived(this.guide ? this.guide.retaken : 0);

	// k of "Recaptura k de N": the retakes done so far, plus the open one.
	guidePosition = $derived(this.guide ? Math.min(this.guide.retaken + 1, this.guide.total) : 0);

	// ---------------------------------------------------------------------------
	// Capturing into a placeholder (NEH-317)
	// ---------------------------------------------------------------------------
	// Set once the placeholder open in the modal is filled: which placeholder,
	// and the record filled last, after which "Capture another here" inserts
	// the next one.
	filled = $state<{ holeId: number; lastId: number } | null>(null);

	anotherBusy = $state(false);

	anotherError = $state<string | null>(null);

	closingPlaceholder = $state(false);

	// The records could not be read again after a fill or an insertion: the
	// panel cannot say where the next opening goes, so "Capture another here"
	// waits for a successful retry. The record filled last is kept.
	refreshFailed = $state(false);

	refreshing = $state(false);

	// Shared with LiveViewport (bound): whether camera 1 takes the left page.
	swapped = $state(false);

	// Counts the captures made here rather than in LiveViewport (retakes and
	// placeholders). LiveViewport clears the last capture it shows on each, as
	// such a capture may have superseded it (NEH-334).
	pageCaptures = $state(0);

	// True while one of the captures made here is in flight, so LiveViewport
	// asks the cameras for no preview frame meanwhile (NEH-334).
	pageCapturing = $state(false);

	// NEH-381: the one gate for starting a capture, held while any capture of
	// the screen is in flight or being checked; `captureBusy` mirrors it for
	// what the screen disables.
	captureBusy = $state(false);

	// What the screen knows the server holds, for the volume on screen; the
	// gate starts no capture until it holds a successful read (`baselineReady`
	// mirrors that, for what the screen disables).
	readonly known = createKnownRecords();

	baselineReady = $state(false);

	// A read of the records failed before any had succeeded for this volume.
	recordsUnread = $state(false);

	readonly captureGate = createCaptureGate(
		(busy) => (this.captureBusy = busy),
		() => this.known.ready
	);

	// Capture controls are usable only with the gate free and the baseline read.
	captureLocked = $derived(this.captureBusy || !this.baselineReady);

	// Colour card shots (NEH-340). Whether the volume is a testing volume,
	// once the volume has been read (or its read failed): until then, the
	// check holds.
	volumeKnown = $state(false);

	volumeTesting = $state(false);

	// Set by the step while it is mounted: a shot in flight (LiveViewport asks
	// for no preview frame), and any of its requests in flight. The page
	// clears both whenever the step is removed, for any reason.
	colourCardShooting = $state(false);

	colourCardStepBusy = $state(false);

	// The step's requests take the capture gate through this, so that the
	// step's own hold does not count as the gate being held by a capture.
	stepHoldsGate = $state(false);

	// Whether the volume can be asked at all, the unit's setting aside; and
	// with the setting as last read (each read reads it afresh first).
	colourCardEligible = $derived(
		this.volumeChosen &&
			takesPartInWorkflow(this.userRole) &&
			!(this.volumeKnown && (this.volumeTesting || this.volumeNeedsStem))
	);

	// The unit's setting as the store holds it now (on while not known).
	colourCardSettingOn = $derived(this.unitState?.colourCardShots !== false);

	colourCardAsks = $derived(this.colourCardEligible && this.colourCardSettingOn);

	// The rule (colour-card-check.svelte.ts owns `need`, the verdict of the
	// latest stamped evidence, and `firstPending`, the first check of the
	// visit within its bound):
	// - capture is held while the volume is eligible and either the first
	//   check is pending, or the setting is on and `need` is true; a capture
	//   in flight finishes as usual;
	// - the step is shown while the volume is eligible, the camera set-up
	//   needs nothing, and either the setting is on with `need` true and the
	//   capture gate free (the step's own hold of it aside), or the step has
	//   a request in flight;
	// - the setting seen off, in the store, from anyone's read, is evidence
	//   of "not needed" stamped then; seen on again, a read is requested;
	// - a read may start only while every input below allows it, and the
	//   one effect after it is the only thing that tells the check so.
	readonly colourCard = new ColourCardCheck({
		volumeId: () => this.volumeId,
		asks: () => this.colourCardAsks && this.volumeKnown
	});

	pageCheckController: AbortController | null = null;

	cancelSlow: (() => void) | null = null;

	// The background asks for captures of this screen whose outcome is
	// unknown (NEH-401), LiveViewport's included: stopped when the screen goes
	// or the volume changes.
	readonly reconciler = createReconciler();

	// Whether the notice in the shared camera status is this page's.
	ownsNotice = false;

	destroyed = false;

	// The visit of the volume on screen: up on every change of volume and when the screen goes.
	visit = 0;

	// The open "Capture anyway" question, with how its answer is handed back.
	// Raw, so that the object held is the one asked (answerLensAf compares it).
	lensAf = $state.raw<{ side: LensAfSide; resolve: (anyway: boolean) => void } | null>(null);

	// The open question after a camera to adjust (NEH-462), as lensAf.
	alignAsk = $state.raw<{
		side: LensAfSide;
		mayOverride: boolean;
		resolve: (anyway: boolean) => void;
	} | null>(null);

	// The volume's open focal length notice (NEH-302); null when none is open
	// or none was read.
	focalNotice = $state<FocalLengthNotice | null>(null);

	focalHeld = $derived(this.focalNotice !== null);

	leftCameraIndex = $derived(this.swapped ? 1 : 0);

	// NEH-388: the record captured or retaken last on this screen, in this
	// volume, and the ids of its current images as the capture answer (or,
	// without them, the first read after it) gave them, sorted. Not reactive.
	lastRecordId = $state<number | null>(null);

	lastImageIds: number[] | null = null;

	// ---------------------------------------------------------------------------
	// The focus check (NEH-339)
	// ---------------------------------------------------------------------------
	// Set once the capabilities report DSLR settings; only then is there a
	// "Refocus" button and an automatic check.
	dslrUnit = $state(false);

	refocusOpen = $state(false);

	// The camera check (NEH-339), opened from the top bar.
	cameraCheckOpen = $state(false);

	// True while LiveViewport's own capture is in flight (bound from it).
	viewportCapturing = $state(false);

	// ---------------------------------------------------------------------------
	// Which camera is which (NEH-343)
	// ---------------------------------------------------------------------------
	// The last answer from GET /cameras/setup; null until one arrives.
	cameraSetup = $state<CameraSetup | null>(null);

	setupNeeded = $derived(this.cameraSetup?.needs_setup === true);

	// The first read of the set-up has settled, answered or failed. Until it
	// has, capture is held as while set-up is needed, with nothing on screen.
	setupAnswered = $state(false);

	captureHeld = $derived(this.setupNeeded || !this.setupAnswered);

	// Saving which camera is which, orientation, focus, zoom and the camera
	// settings: not for the testing account (NEH-391). When the cameras need
	// set-up it cannot give, a note blocks the screen in place of the step.
	canSetUp = $derived(canSaveCameraSetup(this.userRole));

	setupBlocked = $derived(this.setupNeeded && !this.canSetUp);

	// "Change which camera is which", from the camera check.
	whichByHand = $state(false);

	// The alignment step (NEH-462), an administrator's.
	isAdminUser = $derived(this.userRole === 'admin');

	alignmentStepOpen = $state(false);

	// The bodies of the last device listing, to ask again when they change.
	lastHardwareKey: string | null = null;

	// Colour card shots (NEH-340): when the check may read, and what is held
	// and shown (the rule is stated where `colourCard` is created).
	colourCardMayRead = $derived(
		this.colourCardEligible &&
			this.volumeKnown &&
			this.modeSet &&
			this.arrivalSettled &&
			!this.recordsUnread &&
			this.setupAnswered &&
			!this.setupNeeded &&
			!this.whichByHand &&
			!this.cameraCheckOpen &&
			!this.captureBusy
	);

	colourCardHeld = $derived(
		this.colourCardEligible &&
			(this.colourCard.firstPending || (this.colourCardSettingOn && this.colourCard.requestedStep))
	);

	colourCardShown = $derived(
		this.volumeChosen &&
			this.colourCardEligible &&
			!this.setupNeeded &&
			((this.colourCardSettingOn &&
				this.colourCard.requestedStep &&
				(!this.captureBusy || this.stepHoldsGate)) ||
				this.colourCardStepBusy)
	);

	// The left camera the saved roles decide; null when they decide nothing.
	// The roles come from the set-up alone (its confirmed pair); `devices`
	// only says at which index each body is. They order the pair in either
	// mode: in single-camera mode LiveViewport shows and captures camera 0
	// whatever `swapped` says, while the pair views and captures the page
	// makes there (the camera check, the focus check, a placeholder missing
	// both pages) still read leftCameraIndex.
	rolesLeft = $derived(leftIndexFromRoles(this.devices, this.cameraSetup));

	// Set once the first load has settled (records, volume, recapture summary,
	// and the retake modal of a `recordId`), so the check never opens before
	// the screen knows whether something else is on it.
	screenSettled = $state(false);

	// Something that must be dealt with first: any open dialog, wherever it
	// comes from (the registry in src/lib/dialog.ts, which every dialog joins
	// through `dismissible` or `trapFocus`), the recapture-turn block panel,
	// the guide's pause or end panel; or a capture in flight. The check waits
	// until none shows.
	focusCheckWaits = $derived(
		!this.screenSettled ||
			this.dialogOpen ||
			this.blocked ||
			this.guidePaused ||
			this.guideEnd !== null ||
			this.viewportCapturing ||
			this.pageCapturing ||
			this.captureBusy ||
			this.cameraCheckOpen
	);

	// The volume's records in their order, for the neighbours of a placeholder.
	ordered = $derived(
		[...this.records].sort(
			(a, b) => (a.sequence ?? Infinity) - (b.sequence ?? Infinity) || a.id - b.id
		)
	);

	// The slot the panel describes: around the placeholder, or, once it is
	// filled, right after the record filled last.
	neighbours = $derived.by(() => {
		if (this.filled) {
			const last = this.filled.lastId;
			const i = this.ordered.findIndex((r) => r.id === last);
			return {
				prev: i >= 0 ? this.ordered[i] : null,
				next: i >= 0 && i < this.ordered.length - 1 ? this.ordered[i + 1] : null
			};
		}
		const cur = this.inspectedRecord;
		const i = cur ? this.ordered.findIndex((r) => r.id === cur.id) : -1;
		return {
			prev: i > 0 ? this.ordered[i - 1] : null,
			next: i >= 0 && i < this.ordered.length - 1 ? this.ordered[i + 1] : null
		};
	});

	// The sequence of the record the opening goes after.
	afterSequence = $derived(
		this.neighbours.prev?.sequence ?? Math.max(0, (this.inspectedRecord?.sequence ?? 1) - 1)
	);

	// Set while the screen goes on from a record (continueAfterCapture): the
	// modal stays locked, and a filled placeholder keeps its after-panel with
	// no Capture, until the guide has opened the next record, paused or ended,
	// or the page has left.
	leaving = $state(false);
}

export function createScreenState(p: ScreenInputs): ScreenState {
	return new ScreenState(p);
}

// NEH-514: the focal length each body's last camera test read, by hardware
// id. The body is taken when the test starts, so a body swapped while the
// test runs never gets the reading. A body with no serial of its own carries
// its position's id (`<model>_idx<n>`, capture/backends/gphoto2_listing.py
// and chdk_enumeration.py), which another body at that position would share:
// no reading is kept for it.
export const POSITION_ID = /_idx\d+$/;

export class FocalReadings {
	values = $state<Record<string, number | null>>({});
	readonly #devices: () => CameraDevice[];

	constructor(devices: () => CameraDevice[]) {
		this.#devices = devices;
	}

	/** A test of the camera at `index` starts: its body's reading is cleared, and the function returned records the test's reading for that body. */
	start(index: number): (mm: number | null) => void {
		const id = this.#devices().find((d) => d.index === index)?.hardware_id;
		if (!id || POSITION_ID.test(id)) return () => {};
		delete this.values[id];
		return (mm) => {
			if (this.#devices().some((d) => d.hardware_id === id)) this.values[id] = mm;
		};
	}

	/** Forget the readings of bodies no longer listed. */
	prune(devices: CameraDevice[]): void {
		const ids = new Set(devices.map((d) => d.hardware_id));
		for (const id of Object.keys(this.values)) if (!ids.has(id)) delete this.values[id];
	}
}
