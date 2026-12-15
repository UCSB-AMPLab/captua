// The capture of the capture screen's viewport (LiveViewport): the capture
// button's and the capture key's capture, "Retake the last opening", and
// the guards around them, with their state. LiveViewport creates one and
// keeps every effect and lifecycle hook that drives it, in the order they
// run.
//
// A capture still in flight after 10 s gets a line saying the unit is still
// working on it. A capture request that ends in a timeout (nginx's 504 or
// the request layer's TimeoutError) is not reported as failed: the capture
// may have been stored (src/lib/capture-check.ts). Each capture request
// carries a fresh client_capture_id (NEH-401). The viewport says the
// capture may have been saved and checks: the button and the capture key
// stay locked, and the viewport asks the backend for that id every 5 s,
// until the capture is stored (then everything happens as after a
// successful capture, and the line says it was saved), or the backend no
// longer knows the id (then the error banner says no capture was saved),
// or the check cannot learn the outcome (then the banner says so); in
// both of the last two the controls are free. Unmounting, or another
// volume, stops the check. The page's `captureGate` is the one gate for
// starting any capture on the screen: this viewport takes it for its
// request and its check, and takes no capture while anything else holds it
// (`captureBusy`). A request belongs to the volume it began in: once the
// volume has changed, or the viewport is gone, its answer shows nothing and
// starts no check, the still-working timer is cancelled, and the last
// capture shown in last-pair mode goes.
//
// "Retake the last opening" (NEH-388) sits to the left of the capture
// button, past "Refocus" when there is one: the page passes `retakeLast` while it has a
// record this screen captured or retook last that the backend would retake.
// Pressing it shows the confirmation in its place; Confirm calls
// `retakeLast`, which retakes through the image window's path and its
// gate. The capture key and the pedal never press it or confirm it, and
// take no capture while the confirmation shows. Its width is what the
// board leaves beside the buttons around the capture button.
//
// In the page's set-up view (`setupView`, no volume chosen, NEH-351) the
// previews and their controls work, and there is no capture button; the
// capture key takes no capture (`captureReady` is false without a volume).
//
// A capture refused because a lens reads AF (NEH-335) is handed to the
// page's `askCaptureAnyway`, with the gate still held; "Capture anyway"
// sends the same capture again with allow_lens_af, once, under a fresh
// client_capture_id. Otherwise the banner shows the refusal's message.
// A capture refused because a camera's recorded alignment needs adjusting
// (NEH-462) goes the same way: an administrator's "Capture anyway" adds
// allow_misaligned_camera. The page answers with the allowances the
// resend carries, those of the attempt so far and the new one, so a
// resend refused for the other reason is asked about once more.
// Each attempt records the page's visit (`visitNow`) when it starts; once
// the visit has changed (another volume, even if the screen came back to
// this one), the attempt ends silently: no question, no resend, no banner.
//
// A capture refused because another person's quick scan holds the cameras
// (NEH-354) gets the banner's message with that person's name; an
// administrator also gets "Release the cameras" in the banner,
// to end the hold (the person's pictures stay) and clear the banner; a
// release that fails says so in the banner.
//
// The capture key (NEH-228): a USB digitization pedal behaves as a keyboard
// that sends a single key, different for each device. The unit stores the
// key, assigned in Settings > Capture key (NEH-336,
// src/lib/capture-key-unit.ts); LiveViewport reads it (`chords`). With none
// stored, the space bar (an ordinary keyboard) and b (the project's foot
// pedal) both trigger a capture; once a key is stored, only that key does.
//
// Version: 0.5.0

import { tick, untrack } from 'svelte';
import { get } from 'svelte/store';
import { browser } from '$app/environment';
import { m } from '$lib/i18n';
import { camerasApi, quickScanApi } from '$lib/api';
import { cameraHoldOf } from '$lib/quick-scan';
import { cameraStatus, type CaptureNotice } from '$lib/stores/cameras';
import {
	ownsEvent,
	shouldTrigger,
	type CaptureChord,
	type OwnsEventContext
} from '$lib/capture-key';
import { defaultRecordTitle } from '$lib/record-title';
import { isConflict } from '$lib/volume-stem';
import {
	CaptureFailed,
	CaptureNotSaved,
	CaptureOutcomeUnknown,
	captureErrorText
} from '$lib/capture-errors';
import {
	checkCaptureRequest,
	createCaptureGate,
	createReconciler,
	isCaptureAbandoned,
	isCaptureInProgress,
	isCaptureTimeout,
	mayReport,
	newClientCaptureId,
	whenSlow,
	type CaptureGate,
	type Reconciler
} from '$lib/capture-check';
import { userRole } from '$lib/stores/auth';
import type { CaptureAllowance } from '$lib/alignment';
import { openDialogsOutside } from '$lib/dialog';
import type { PreviewFeed } from './live-viewport-feed.svelte';

// What the capture reads from LiveViewport: its props, as they are now, and
// the state it derives from them.
export interface ViewportCaptureOptions {
	projectName: () => string;
	volumeId: () => number;
	cameraMode: () => 'single' | 'double';
	// The camera that takes the left page.
	leftIdx: () => number;
	rotateDeg: () => Record<number, number>;
	swapLocked: () => boolean;
	// Ready, with a stem, and nothing blocking capture.
	canCapture: () => boolean;
	// A modal has the keyboard, and the capture key's chords.
	modalOpen: () => boolean;
	chords: () => readonly CaptureChord[];
	// The grid dialog's backdrop: any open dialog outside it is not LiveViewport's.
	gridBackdrop: () => HTMLElement | null;
	// LiveViewport has been unmounted.
	destroyed: () => boolean;
	visitNow: () => (() => number) | undefined;
	retakeLast: () => (() => Promise<void>) | undefined;
	captureGate: () => CaptureGate | undefined;
	captureReconciler: () => Reconciler | undefined;
	captureCheck: () =>
		| {
				confirmed: (
					recordId: number | null | undefined,
					imageIds: readonly number[] | null | undefined
				) => void;
				reread?: () => Promise<unknown>;
		  }
		| undefined;
	onCaptureDone: () => void;
	onStemRefused: () => (() => Promise<boolean>) | undefined;
	onCaptureRefused: () => ((error: unknown) => void) | undefined;
	askCaptureAnyway: () =>
		| ((
				error: unknown,
				single: boolean,
				visit: number,
				allowed: CaptureAllowance
		  ) => Promise<CaptureAllowance | null>)
		| undefined;
}

export function createViewportCapture(o: ViewportCaptureOptions, feed: PreviewFeed) {
	let isCapturing = $state(false);
	let captureFlash = $state(false);

	// NEH-388: the confirmation of "Retake the last opening" is showing. It
	// goes when the record it names changes or the button goes.
	let retakeConfirming = $state(false);
	let retakeConfirmFor: number | null = null;
	let retakeCancelBtn = $state<HTMLButtonElement | undefined>();
	let retakeLastBtn = $state<HTMLButtonElement | undefined>();
	let captureBtn = $state<HTMLButtonElement | undefined>();

	async function askRetakeLast() {
		if (!o.retakeLast() || isCapturing || !o.canCapture()) return;
		retakeConfirming = true;
		await tick();
		retakeCancelBtn?.focus();
	}

	async function cancelRetakeLast() {
		retakeConfirming = false;
		await tick();
		retakeLastBtn?.focus();
	}

	// Confirm takes its own button away; once the retake has settled, sent,
	// refused or failed, focus goes to the button if it still shows, else to
	// the capture button.
	async function confirmRetakeLast() {
		retakeConfirming = false;
		const retakeLast = o.retakeLast();
		if (!retakeLast || isCapturing || !o.canCapture()) return;
		await retakeLast();
		await tick();
		if (o.destroyed()) return;
		if (retakeLastBtn?.isConnected) retakeLastBtn.focus();
		else captureBtn?.focus();
	}

	const gate: CaptureGate = untrack(() => o.captureGate()) ?? createCaptureGate();
	const reconciler: Reconciler = untrack(() => o.captureReconciler()) ?? createReconciler();
	// This viewport's background asks: stopped on unmount and when the volume changes.
	const ownAsks = new Set<() => void>();
	function stopOwnAsks() {
		for (const stop of ownAsks) stop();
		ownAsks.clear();
	}

	// The check of a capture that ended in a timeout, and the still-working
	// timer of the request in flight: both stop on unmount and when the volume
	// changes.
	let checkController: AbortController | null = null;
	let cancelSlow: (() => void) | null = null;

	// Whether the notice in the shared camera status is this viewport's, so
	// that leaving clears it and nothing else's.
	let ownsNotice = false;
	function notice(value: CaptureNotice | null) {
		ownsNotice = value !== null;
		cameraStatus.reportNotice(value);
	}

	// What is true once the backend has stored a capture, however the screen
	// learnt it (the request's answer, the check after a timeout, the
	// background asks): the page told of the record and its images
	// (`confirmed`, which makes it the last record), the flash, the banner
	// cleared (`clearBanner`), the page's read of the records, and in
	// last-pair mode the capture's images. The viewport has nothing more to
	// do after a capture: it opens, closes and navigates nothing. `imageIds`
	// are in camera order (camera 0, then 1). `may` is the capture's
	// mayReport (src/lib/capture-check.ts) (NEH-388).
	function captureStored(
		recordId: number | null | undefined,
		imageIds: number[],
		clearBanner: () => void
	) {
		o.captureCheck()?.confirmed(recordId, imageIds);
		// The flash fires only once the backend has confirmed the capture: it
		// is the only success signal the operator sees, and if it always fired,
		// a failed capture would look identical to a good one and the page
		// would be lost unnoticed until review or export (NEH-72).
		captureFlash = true;
		setTimeout(() => {
			captureFlash = false;
		}, 150);

		clearBanner();
		o.onCaptureDone();
		// Not awaited: the thumbnails must not hold up the next capture.
		feed.lastCaptureIds = imageIds;
		if (feed.lastPair) feed.showCapturedPair(imageIds);
	}

	// The unit could not say whether the capture was stored: the records are
	// read again, the banner says so, and, when the unit may still answer,
	// the request is asked about in the background (keepAsking).
	async function outcomeUnknown(
		id: string,
		dual: boolean,
		retry: boolean,
		may: () => boolean,
		current: () => boolean
	) {
		notice(null);
		await o.captureCheck()?.reread?.();
		if (!may()) return;
		const error = new CaptureOutcomeUnknown('new', !dual);
		cameraStatus.reportFailure(captureErrorText(error, get(m), get(userRole)), error);
		error.whenFound(() => cameraStatus.clearFailure(error));
		if (retry) keepAsking(id, error, may, current);
	}

	function keepAsking(
		id: string,
		error: CaptureOutcomeUnknown,
		may: () => boolean,
		current: () => boolean
	) {
		const stop = reconciler.start({
			id,
			lookup: (key) => camerasApi.captureRequest(key),
			onStored: (answer) => {
				ownAsks.delete(stop);
				if (!current()) return;
				// This attempt's message goes wherever it still shows.
				error.markFound();
				// A newer capture has started since: it owns the last
				// record, the panes and the banner; only the records
				// are read again.
				if (!may()) {
					void o.captureCheck()?.reread?.();
					return;
				}
				captureStored(answer.record_id, answer.image_ids ?? [], () => {});
				// The notice takes the banner's place: not over a failure
				// written since.
				if (!get(cameraStatus).captureError) notice('found');
			}
		});
		ownAsks.add(stop);
	}

	// A capture whose request ended in a timeout, or in a 409
	// capture_in_progress: the controls stay locked (isCapturing) while the
	// backend is asked for `id`. A stored answer is the request's own answer,
	// image ids in camera order. An unknown outcome reads the records again
	// before the controls are free, and, while asking again can still learn
	// it, the reconciler goes on asking in the background: a capture found
	// then removes this attempt's message wherever it still shows, and goes
	// through captureStored, as a success does, while mayReport allows it;
	// after a newer capture it only reads the records again.
	async function checkTimedOut(
		id: string,
		dual: boolean,
		may: () => boolean,
		current: () => boolean
	) {
		const controller = new AbortController();
		checkController = controller;
		notice('maybe_saved');
		const outcome = await checkCaptureRequest({
			id,
			lookup: (key) => camerasApi.captureRequest(key),
			signal: controller.signal
		});
		if (checkController === controller) checkController = null;
		if (outcome.kind === 'stopped') return;
		if (!may()) return;
		if (outcome.kind === 'not-saved') {
			notice(null);
			cameraStatus.reportFailure(captureErrorText(new CaptureNotSaved(), get(m), get(userRole)));
			return;
		}
		if (outcome.kind === 'unknown') {
			await outcomeUnknown(id, dual, outcome.retry, may, current);
			return;
		}
		const { record_id, image_ids } = outcome.answer;
		captureStored(record_id, image_ids ?? [], () => {
			if (may()) cameraStatus.reportSuccess();
		});
		notice('found');
	}

	function handleCapture() {
		return capture({});
	}

	// One capture attempt, as its steps (sendCapture, captureRefused) see it.
	interface Attempt {
		// One id per attempt: the request and the check after a timeout name it.
		clientCaptureId: string;
		dual: boolean;
		left: number;
		// The visit this attempt belongs to.
		at: number;
		// What "Capture anyway" allowed for this attempt.
		allowed: CaptureAllowance;
		// Still in the visit the request began in, with the viewport mounted.
		current: () => boolean;
		// Asked after the last await before every write to the banner.
		may: () => boolean;
	}

	// The visit an attempt starting now belongs to, and whether it still
	// applies: still in that visit (the volume, without the page's visit),
	// with the viewport mounted.
	function attemptScope(): { at: number; current: () => boolean } {
		const volume = o.volumeId();
		const visitNow = o.visitNow();
		const at = visitNow?.() ?? 0;
		return {
			at,
			current: () => !o.destroyed() && (visitNow ? visitNow() === at : o.volumeId() === volume)
		};
	}

	// One capture; `allowed` is what "Capture anyway" allowed for its resend.
	async function capture(allowed: CaptureAllowance) {
		if (isCapturing || !o.canCapture()) return;
		const release = gate.acquire();
		if (!release) return;
		const ticket = gate.serial();
		isCapturing = true;
		const { at, current } = attemptScope();
		const may = () => mayReport(gate, ticket, current);
		const attempt: Attempt = {
			clientCaptureId: newClientCaptureId(),
			dual: o.cameraMode() === 'double',
			left: o.leftIdx(),
			at,
			allowed,
			current,
			may
		};
		// Set when "Capture anyway" was chosen: the capture is sent again, allowed.
		let resendWith: CaptureAllowance | null = null;
		notice(null);
		const stopSlow = whenSlow(() => {
			if (may()) notice('still_working');
		});
		cancelSlow = stopSlow;

		try {
			const result = await sendCapture(attempt, stopSlow);
			// The answer belongs to the volume the request began in.
			if (!current()) return;

			if (!result.success) {
				// The backend's `error` is English; captureErrorText turns it into
				// the catalogue's message below.
				throw new CaptureFailed(result.error, result);
			}

			captureStored(result.record_id, result.image_ids ?? [], () => {
				if (may()) cameraStatus.reportSuccess();
			});
		} catch (error) {
			resendWith = await captureRefused(error, attempt);
		} finally {
			isCapturing = false;
			release();
			if (resendWith) void capture(resendWith);
		}
	}

	// The capture request, single or dual; the slow notice stops when it answers.
	async function sendCapture(a: Attempt, stopSlow: () => void) {
		const payload = {
			client_capture_id: a.clientCaptureId,
			project_name: o.projectName(),
			volume_id: o.volumeId() || undefined,
			record_title: defaultRecordTitle(),
			...a.allowed
		};
		try {
			if (a.dual) {
				return await camerasApi.captureDual({
					...payload,
					left_camera_index: a.left,
					rotate_deg_cam0: o.rotateDeg()[0] ?? 0,
					rotate_deg_cam1: o.rotateDeg()[1] ?? 0
				});
			}
			return await camerasApi.capture({
				...payload,
				camera_index: 0,
				rotate_deg: o.rotateDeg()[0] ?? 0
			});
		} finally {
			stopSlow();
			if (cancelSlow === stopSlow) cancelSlow = null;
			if (a.may()) notice(null);
		}
	}

	/**
	 * A capture that failed or was refused. Returns what "Capture anyway"
	 * allows when the capture is to be sent again, once the gate is free;
	 * null otherwise.
	 */
	async function captureRefused(error: unknown, a: Attempt): Promise<CaptureAllowance | null> {
		console.error('[LiveViewport] Capture error:', error);
		if (!a.current() || (await settledWithoutAsking(error, a))) return null;
		// The stem read can outlast the visit: an earlier visit's attempt ends silently.
		if (!a.current()) return null;
		o.onCaptureRefused()?.(error);
		return askOrReport(error, a);
	}

	/**
	 * A failure that needs no question: a timeout or a capture in progress is
	 * looked up by its id; an id closed before this request reached the
	 * backend saved nothing for this attempt (the next press takes a new
	 * id); and a 409 for a volume with no stem is said by the needs-stem
	 * banner, in the catalogue's words, not the backend's English text.
	 */
	async function settledWithoutAsking(error: unknown, a: Attempt): Promise<boolean> {
		if (isCaptureTimeout(error) || isCaptureInProgress(error)) {
			await checkTimedOut(a.clientCaptureId, a.dual, a.may, a.current);
			return true;
		}
		if (isCaptureAbandoned(error)) {
			if (a.may()) cameraStatus.reportFailure(captureErrorText(error, get(m), get(userRole)));
			return true;
		}
		const onStemRefused = o.onStemRefused();
		return isConflict(error) && !!onStemRefused && (await onStemRefused());
	}

	/**
	 * A lens on AF or a camera to adjust: the page asks, and "Capture anyway"
	 * returns what it allows, while still mounted and with no newer capture
	 * since. Otherwise the operator sees the catalogue's message for the
	 * error (every backend error is English; the console has the original).
	 * An attempt of an earlier visit ends silently.
	 */
	async function askOrReport(error: unknown, a: Attempt): Promise<CaptureAllowance | null> {
		const askCaptureAnyway = o.askCaptureAnyway();
		const anyway = askCaptureAnyway
			? await askCaptureAnyway(error, !a.dual, a.at, a.allowed)
			: null;
		if (!a.current()) return null;
		if (anyway) return a.may() ? anyway : null;
		// The stem re-read above may have outlived the volume or the viewport.
		if (a.may())
			cameraStatus.reportFailure(
				captureErrorText(error, get(m), get(userRole), !a.dual, a.left, o.swapLocked()),
				null,
				cameraHoldOf(error)
			);
		return null;
	}

	// An administrator releases the cameras another person's quick scan holds.
	let releasingCameras = $state(false);
	async function releaseCameras() {
		if (releasingCameras) return;
		releasingCameras = true;
		try {
			await quickScanApi.releaseHold();
			cameraStatus.reportSuccess();
		} catch (e) {
			console.error('[LiveViewport] Error releasing the cameras:', e);
			// The banner says so and keeps the button, to try again.
			cameraStatus.reportFailure(get(m).qs_release_failed, null, get(cameraStatus).hold);
		} finally {
			releasingCameras = false;
		}
	}

	// ---------------------------------------------------------------------------
	// CAPTURE KEY — keyboard handling (NEH-228)
	//
	// ownsEvent and shouldTrigger answer different questions and are called
	// separately: ownsEvent decides whether the event belongs to
	// capture (and therefore whether preventDefault is called), regardless of
	// whether this particular press should start a capture. Conflating them
	// lets a held pedal's repeats through to whatever has focus — the first
	// press is cancelled, but every repeat after it activates the focused
	// button instead of the camera.
	// ---------------------------------------------------------------------------

	// Held-key latch: set when a key press starts a capture and released on the
	// matching keyup. If the keyup never arrives (the window lost focus in the
	// middle of the press), blur and visibilitychange release it as well —
	// otherwise a pedal released out of focus would block capture until the
	// page is reloaded.
	let chordHeld = $state(false);
	// The release is compared against the physical `code` of the key that set
	// the latch, never against the chord's key: releasing the modifier before the
	// key changes what that key reports (Shift+2 sets the latch with key "@"
	// and releases with key "2"), and `code` does not change with modifiers.
	// null when the latch is not set, or when the device reported no usable
	// `code` on the press.
	//
	// A release that does arrive always clears the latch: it clears when the
	// two `code`s (the press's and the release's) match, and also when either
	// of them lacks a usable `code` — a release without an identifiable `code`
	// is still a release. This is deliberately a weak guard, the third of
	// three: the capture-in-progress flag and the repeat flag already prevent
	// a second real capture; this latch only keeps an operating-system key
	// repeat from slipping an extra capture in between the keydown and its
	// keyup. A latch stuck for lack of a `code` is worse than one released too
	// early.
	let heldCode = $state<string | null>(null);

	function ownsEventContext(): OwnsEventContext {
		return {
			chords: o.chords(),
			modalOpen: o.modalOpen(),
			activeElement: browser ? document.activeElement : null
		};
	}

	function clearChordLatch() {
		chordHeld = false;
		heldCode = null;
	}

	// A dialog that is not this component's (the focus check, the page's
	// viewer, the power confirmation) has the keyboard: no capture (NEH-339).
	function foreignDialogOpen(): boolean {
		return openDialogsOutside([o.gridBackdrop()]) > 0;
	}

	function handleWindowKeydown(event: KeyboardEvent) {
		if (foreignDialogOpen()) return;
		const ctx = ownsEventContext();
		if (!ownsEvent(event, ctx)) return;
		// Whenever the event belongs to capture, not only when it actually
		// starts one: otherwise every repeat after the first goes through to the
		// focused button.
		event.preventDefault();
		if (
			shouldTrigger(event, {
				...ctx,
				keyHeld: chordHeld,
				capturing: isCapturing,
				ready: o.canCapture() && !retakeConfirming
			})
		) {
			chordHeld = true;
			// The physical `code` is stored, not the chord's key: it is the only thing
			// that still identifies this key when the release arrives with the
			// modifiers already up. If the event carries no usable `code`,
			// heldCode stays null and the next keyup of any key releases the latch.
			heldCode = event.code || null;
			handleCapture();
		}
	}

	function handleWindowKeyup(event: KeyboardEvent) {
		// Compared against the physical `code` that set the latch, not the
		// chord's key; the latch also clears when either side lacks a usable
		// `code`. See the comments on `chordHeld` and `heldCode` above.
		if (!heldCode || !event.code || event.code === heldCode) {
			clearChordLatch();
		}
	}

	// Another volume: the check, the still-working timer and the background
	// asks of the old one stop, and its notice goes.
	function leaveVolume() {
		checkController?.abort();
		cancelSlow?.();
		stopOwnAsks();
		if (ownsNotice) notice(null);
	}

	// LiveViewport is unmounted.
	function teardown() {
		checkController?.abort();
		cancelSlow?.();
		stopOwnAsks();
		if (ownsNotice) cameraStatus.reportNotice(null);
	}

	// The record "Retake the last opening" names (null without the button):
	// the confirmation goes when it changes.
	function retakeFor(id: number | null) {
		if (id !== retakeConfirmFor) {
			retakeConfirmFor = id;
			retakeConfirming = false;
		}
	}

	return {
		get isCapturing() {
			return isCapturing;
		},
		get captureFlash() {
			return captureFlash;
		},
		get retakeConfirming() {
			return retakeConfirming;
		},
		get releasingCameras() {
			return releasingCameras;
		},
		get retakeCancelBtn() {
			return retakeCancelBtn;
		},
		set retakeCancelBtn(el: HTMLButtonElement | undefined) {
			retakeCancelBtn = el;
		},
		get retakeLastBtn() {
			return retakeLastBtn;
		},
		set retakeLastBtn(el: HTMLButtonElement | undefined) {
			retakeLastBtn = el;
		},
		get captureBtn() {
			return captureBtn;
		},
		set captureBtn(el: HTMLButtonElement | undefined) {
			captureBtn = el;
		},
		askRetakeLast,
		cancelRetakeLast,
		confirmRetakeLast,
		retakeFor,
		handleCapture,
		releaseCameras,
		handleWindowKeydown,
		handleWindowKeyup,
		clearChordLatch,
		leaveVolume,
		teardown
	};
}

export type ViewportCapture = ReturnType<typeof createViewportCapture>;
