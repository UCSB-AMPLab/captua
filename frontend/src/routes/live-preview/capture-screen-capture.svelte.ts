// The captures made on the capture screen itself (+page.svelte), with their
// state and the guards around them: a retake from the image window,
// "Retake the last opening" from the viewport, a placeholder's fill and
// "Capture another here" (all through pageCapture), the questions after a
// lens on AF or a camera to adjust, the focal length notice, and the record
// captured last. The screen creates one and keeps every effect.
//
// Capturing into a placeholder (NEH-317): a record for a whole opening
// never captured (missing_side 'both') opens in the same modal, which
// shows where the opening goes between its neighbours, the note (under
// "From Fisqua review" when it came from a Fisqua request), what it should
// hold, the line that separates order from file names, and a link to the
// close dialog. It is always filled by a dual capture into the record.
// After that capture the modal asks whether another opening is missing
// there: "Capture another here" inserts a new record right after the one
// just filled (afterRecordId) and asks again; "That was the last one" goes
// on as a retake does (the guide's next record, or back to the volume).
// Closing the placeholder goes on the same way. No record has a folio, so
// the texts name the record the opening goes after by its sequence
// (cap_title, cap_another_q); the app has no next capture number for a
// volume, so cap_order_note uses its variant without one. Going on from the after-panel keeps the modal locked, with no
// Capture, until the guide has moved on (`leaving`). After the fill and
// after each "Capture another here" the records are read again, and the
// panel describes the next slot: after
// the record filled last. While the after-panel shows, Skip is disabled;
// Close goes on as "That was the last one" does, and nothing closes the
// modal while "Capture another here" runs. Both dual captures send the
// same left_camera_index as the viewport (the `swapped` state, bound to
// LiveViewport), and "Capture another here" the default record title
// (NEH-181), as the viewport's capture does.
//
// A capture that ends in a timeout (NEH-381), from a retake, a
// placeholder's fill or "Capture another here", is not reported as failed:
// the backend may have stored it (src/lib/capture-check.ts). Every capture
// request carries a fresh client_capture_id (NEH-401). The modal says the
// capture may have been saved and stays locked, its capture still
// running, while the page asks the backend for that id every 5 s
// (pageCapture). Stored, the screen goes on as after a successful capture;
// not saved, the modal shows that no capture was saved, as it shows a
// failure; and when the check cannot learn the outcome, it says so.
// LiveViewport checks its own captures the same way.
//
// "Retake the last opening" (NEH-388): the page keeps the record captured
// or retaken last on this screen (`lastRecordId`): set by every capture
// answer or check that confirmed a record in this volume (LiveViewport's,
// through captureCheck.confirmed, and the page's own, through
// pageCapture), cleared by another volume. LiveViewport shows the button
// beside the capture button while that record is among the volume's
// records in a status the backend retakes (captured or rejected), is not
// an open placeholder, and was captured in the mode on screen. Its
// Confirm goes through handleRetake and retake, the image window's path,
// with the same gate and timeout check; it stays on this screen afterwards.
//
// A lens on AF (NEH-335): a capture from any path (LiveViewport's, a
// retake, "Retake the last opening", "Capture another here") that the
// backend refuses with 409 lens_on_af opens one dialog (LensAfDialog,
// askCaptureAnyway), which names the camera by its page. "Capture anyway"
// sends the same capture again with allow_lens_af and a fresh
// client_capture_id, once; "Cancel" sends nothing more, and the path
// shows the refusal's message where it shows its errors. Each attempt
// belongs to one visit of a volume: `visit` goes up on every change of
// volume and when the screen goes, and every path records it when its
// attempt starts. The dialog opens, and its answer, the resend and the
// refusal's message apply, only while `visit` is still the recorded one;
// otherwise the attempt ends silently, its gate released, even after a
// return to the same volume. A change of visit also answers an open
// dialog "no" and closes it.
//
// A camera whose recorded alignment needs adjusting (NEH-462,
// src/lib/alignment.ts): a capture from any of those paths that the
// backend refuses with 409 camera_alignment_adjust opens
// AlignmentRefusalDialog through the same askCaptureAnyway. An
// administrator's "Capture anyway" sends it again with
// allow_misaligned_camera; anyone else is told that only an administrator
// can capture meanwhile, and the path shows the refusal's message. Each
// resend carries every allowance of its attempt so far, so a resend
// refused for the other reason is asked about once more, and never twice
// for the same one.
//
// A focal length that changed (NEH-302, src/lib/focal-length.ts): after
// every capture stored from any path, on arrival, on a change of volume
// and after a capture the backend refused with 409
// focal_length_notice_open, the page reads the volume's open notice
// (GET /cameras/focal-length-notice). While one is open,
// FocalLengthNoticeDialog shows it over everything and nothing here
// captures: LiveViewport's capture button is disabled and its capture
// key ignored (captureBlocked, otherModalOpen), and a retake or
// "Capture another here" is refused with fl_needed. Its one answer,
// "Continue anyway", closes it for the volume; anyone who may capture
// may close it. An answer read in an earlier visit applies nothing.
//
// A retake from the image window names the images the window shows
// (NEH-406); refused with 409 record_changed, the screen reads the records
// again and the window shows the record as it is now, with a line saying
// that it was changed on another screen.
//
// Version: 0.5.0

import { goto } from '$app/navigation';
import { camerasApi, type Record as ApiRecord, type CaptureResponse } from '$lib/api';
import { cameraStatus } from '$lib/stores/cameras';
import { isConflict } from '$lib/volume-stem';
import {
	CaptureFailed,
	captureErrorText,
	refusalReread,
	isRecordChanged,
	unknownOutcomeOf
} from '$lib/capture-errors';
import { mayReport, runPageCapture, type CaptureAttempt } from '$lib/capture-check';
import { defaultRecordTitle } from '$lib/record-title';
import { alignmentRefusal, type CaptureAllowance } from '$lib/alignment';
import { focalLengthWarnings } from '$lib/focal-length';
import { lensAfCameras, lensAfSide } from '$lib/lens-af';
import type { CaptureNotice } from '$lib/stores/cameras';
import type { ScreenState } from './capture-screen-state.svelte';
import type { ScreenVolume } from './capture-screen-volume.svelte';
import type { ScreenTurn } from './capture-screen-turn.svelte';
import type { ScreenOrientation } from './capture-screen-orientation.svelte';

export function createScreenCapture(
	screen: ScreenState,
	vol: ScreenVolume,
	turn: ScreenTurn,
	orient: ScreenOrientation,
	o: { noteFocusActivity: () => void }
) {
	function openRecord(record: ApiRecord) {
		// A new record in the modal: no after-panel of the one before.
		screen.filled = null;
		showAnotherError(null);
		screen.refreshFailed = false;
		screen.refreshing = false;
		vol.chooseMode(record.capture_mode === 'dual' ? 'double' : 'single');
		screen.selectedRecordId = record.id;
		screen.inspectedRecord = record;
	}

	function closeInspected() {
		if (screen.anotherBusy || screen.leaving) return;
		// Out of the after-panel: on as "That was the last one" goes.
		if (screen.filled) {
			continueAfterCapture();
			return;
		}
		screen.inspectedRecord = null;
		screen.guide = null;
	}

	// The error anotherError shows; set together through showAnotherError, so
	// that a capture found stored later removes its own message only (NEH-401).
	let anotherErrorFrom: unknown = null;

	function showAnotherError(message: string | null, from: unknown = null) {
		screen.anotherError = message;
		anotherErrorFrom = from;
	}

	// Each refresh belongs to the fill it started from (`filled`): if the
	// operator has moved on meanwhile, its result is dropped, so a slow read
	// never marks the next placeholder's panel as stale.
	async function refreshAfterFill() {
		const from = screen.filled;
		const ok = await vol.loadRecords();
		if (screen.filled === from) screen.refreshFailed = !ok;
	}

	async function retryRefresh() {
		if (screen.refreshing) return;
		const from = screen.filled;
		screen.refreshing = true;
		try {
			await refreshAfterFill();
		} finally {
			if (screen.filled === from) screen.refreshing = false;
		}
	}

	function notice(value: CaptureNotice | null) {
		screen.ownsNotice = value !== null;
		cameraStatus.reportNotice(value);
	}

	// What handleRetake throws for an attempt of an earlier visit: nothing is shown for it.
	class AttemptEnded extends Error {
		constructor() {
			super('');
			this.name = 'AttemptEnded';
		}
	}

	// Asks whether to capture anyway after a 409 lens_on_af or
	// camera_alignment_adjust, for the attempt of visit `at` whose resend so
	// far carries `allowed`. Resolves with the allowances the next resend
	// carries (`allowed` and the new one) on "Capture anyway", and null,
	// without a dialog, for any other error, a refusal `allowed` already
	// answers and an attempt of an earlier visit; null on "Cancel", on
	// "Close" (a camera to adjust, for anyone but an administrator) and when a
	// change of visit closed the dialog first (closeLensAf).
	function askCaptureAnyway(
		error: unknown,
		single: boolean,
		at: number,
		allowed: CaptureAllowance = {}
	): Promise<CaptureAllowance | null> {
		if (screen.destroyed || screen.visit !== at) return Promise.resolve(null);
		const cameras = allowed.allow_lens_af ? null : lensAfCameras(error);
		const align = allowed.allow_misaligned_camera ? null : alignmentRefusal(error);
		if (!cameras && !align) return Promise.resolve(null);
		closeLensAf();
		return new Promise((resolve) => {
			if (cameras) {
				const asked = {
					side: lensAfSide(cameras, screen.leftCameraIndex, single),
					resolve: (anyway: boolean) =>
						resolve(
							anyway && screen.lensAf === asked && !screen.destroyed && screen.visit === at
								? { ...allowed, allow_lens_af: true }
								: null
						)
				};
				screen.lensAf = asked;
			} else if (align) {
				const asked = {
					side: lensAfSide(align.cameras, screen.leftCameraIndex, single),
					mayOverride: align.mayOverride,
					resolve: (anyway: boolean) =>
						resolve(
							anyway &&
								align.mayOverride &&
								screen.alignAsk === asked &&
								!screen.destroyed &&
								screen.visit === at
								? { ...allowed, allow_misaligned_camera: true }
								: null
						)
				};
				screen.alignAsk = asked;
			}
		});
	}

	// The dialog's own answer, for the dialog open now.
	function answerLensAf(anyway: boolean) {
		const open = screen.lensAf;
		open?.resolve(anyway);
		if (screen.lensAf === open) screen.lensAf = null;
	}

	function answerAlignment(anyway: boolean) {
		const open = screen.alignAsk;
		open?.resolve(anyway);
		if (screen.alignAsk === open) screen.alignAsk = null;
	}

	// Answers the open question "no" and closes it: another volume, the screen going.
	function closeLensAf() {
		const open = screen.lensAf;
		screen.lensAf = null;
		open?.resolve(false);
		const openAlign = screen.alignAsk;
		screen.alignAsk = null;
		openAlign?.resolve(false);
	}

	// Reads the volume's open notice; an answer after another volume, or a
	// failed read, changes nothing (the backend still refuses the capture).
	async function readFocalNotice() {
		if (!screen.volumeChosen) return;
		const at = screen.visit;
		const id = screen.volumeId;
		try {
			const notice = await camerasApi.getFocalLengthNotice(id);
			if (screen.destroyed || screen.visit !== at) return;
			screen.focalNotice = notice
				? { ...notice, warnings: focalLengthWarnings(notice.warnings) }
				: null;
		} catch (error) {
			console.error('[LivePreview] Error reading the focal length notice:', error);
		}
	}

	// "Continue anyway": closes the notice for the volume; throws when not saved.
	async function dismissFocalNotice() {
		const at = screen.visit;
		await camerasApi.dismissFocalLengthNotice(screen.volumeId);
		if (screen.visit === at) screen.focalNotice = null;
	}

	function setLastRecord(id: number | null, imageIds?: readonly number[] | null) {
		screen.lastRecordId = id;
		screen.lastImageIds = id !== null && imageIds ? [...imageIds].sort((a, b) => a - b) : null;
	}

	// The statuses in which the backend accepts a retake (cameras.py).
	const RETAKE_STATUSES = ['captured', 'rejected'];

	function retakeable(record: ApiRecord | undefined): record is ApiRecord {
		if (!record || !RETAKE_STATUSES.includes(record.status) || isOpenPlaceholder(record))
			return false;
		// The backend refuses a retake in the other mode (lv_err_retake_mode).
		return (record.capture_mode === 'dual') === (screen.cameraMode === 'double');
	}

	const lastRecord = $derived.by(() => {
		const record =
			screen.lastRecordId === null
				? undefined
				: screen.records.find((r) => r.id === screen.lastRecordId);
		return retakeable(record) ? record : null;
	});

	// The record named by Confirm changed on another screen, or the records
	// could not be read again to tell (retakeLastRecord).
	class LastRecordChanged extends Error {}

	class LastRecordUnread extends Error {}

	// "Retake the last opening": the image window's retake, from the viewport.
	// With the gate held, the volume's records are read again first, and the
	// retake is sent only when the record is still listed and retakeable, and
	// holds the same current images as when this screen captured it; with no
	// ids known then (an answer without them, and no read since), that read
	// gives them. The retake names those images (`expected_image_ids`), and the
	// backend refuses it with 409 record_changed when another screen has
	// retaken the record meanwhile. Changed either way, nothing is sent or
	// stored and the button goes. Every write to the viewport's banner is made
	// after the last await before it, and only while mayReport says so.
	async function retakeLastRecord() {
		const record = lastRecord;
		if (!record) return;
		const kept = screen.lastImageIds;
		// The capture's number once the gate let it in; before that, the
		// number of the latest capture, for a refusal made before the gate.
		let ticket = screen.captureGate.serial();
		let sending = false;
		let expected: number[] | undefined;
		// The attempt is this visit's: its reports apply only while it lasts.
		const at = screen.visit;
		const current = () => !screen.destroyed && screen.visit === at;
		const precheck = async () => {
			sending = true;
			ticket = screen.captureGate.serial();
			if (!(await vol.loadRecords())) throw new LastRecordUnread();
			const fresh = screen.records.find((r) => r.id === record.id);
			if (!retakeable(fresh)) throw new LastRecordChanged();
			const now = vol.currentImageIds(fresh);
			if (kept !== null && now.join(',') !== kept.join(',')) throw new LastRecordChanged();
			expected = now;
		};
		try {
			await handleRetake(record, true, precheck, () => expected);
			// The gate refused it (held meanwhile): nothing happened to report.
			if (sending && mayReport(screen.captureGate, ticket, current)) cameraStatus.reportSuccess();
		} catch (error) {
			// An attempt of an earlier visit: nothing to report.
			if (error instanceof AttemptEnded) return;
			await reportRetakeLastFailure(error, record, () =>
				mayReport(screen.captureGate, ticket, current)
			);
		}
	}

	async function reportLastRecordChanged(
		error: unknown,
		record: ApiRecord,
		mayReportNow: () => boolean
	) {
		if (screen.lastRecordId === record.id) setLastRecord(null);
		if (isRecordChanged(error)) await vol.loadRecords();
		if (mayReportNow())
			cameraStatus.reportFailure(screen.m.lv_retake_last_changed(record.capture_mode !== 'dual'));
	}

	/**
	 * What the viewport's banner says of a failed "Retake the last opening",
	 * written only while `mayReportNow` says so: a record changed (on another
	 * screen, or as the 409 record_changed says, after which the records are
	 * read again) takes the button away; records that could not be read again,
	 * or any other failure, in its own words.
	 */
	async function reportRetakeLastFailure(
		error: unknown,
		record: ApiRecord,
		mayReportNow: () => boolean
	) {
		if (error instanceof LastRecordChanged || isRecordChanged(error)) {
			await reportLastRecordChanged(error, record, mayReportNow);
		} else if (error instanceof LastRecordUnread) {
			if (mayReportNow()) cameraStatus.reportFailure(screen.m.lv_records_unread);
		} else if (mayReportNow()) {
			const unknown = unknownOutcomeOf(error);
			cameraStatus.reportFailure(error instanceof Error ? error.message : String(error), unknown);
			unknown?.whenFound(() => cameraStatus.clearFailure(unknown));
		}
	}

	function isOpenPlaceholder(record: ApiRecord): boolean {
		return record.missing_side === 'both' && !record.closed_reason;
	}

	// After a retake, or once a placeholder is done with: the guide's next
	// record, or back where the operator came from, or the records again.
	async function continueAfterCapture() {
		if (screen.leaving) return;
		screen.leaving = true;
		// What it clears after its awaits is this visit's only (NEH-440): another
		// volume meanwhile has cleared it already, and its new state stays.
		const at = screen.visit;
		try {
			if (screen.guide) {
				await turn.afterGuidedRetake();
				return;
			}

			// The modal stays mounted, and so locked, until the screen has moved
			// on: while it is open LiveViewport takes no capture (otherModalOpen).
			// Coming from "Recapture image" in Book view (NEH-209), go back there
			// instead of staying on /live-preview: the retake is finished, and the
			// operator sees the result right where they asked for it. A retake
			// started from a thumbnail on this page does not navigate anywhere.
			// A navigation that fails falls back to reading the records and the
			// summary in place: the capture itself succeeded.
			try {
				if (screen.cameFromRecapture && screen.projectId && screen.volumeId) {
					try {
						await goto(`/dashboard/projects/${screen.projectId}/volumes/${screen.volumeId}`);
						return;
					} catch (error) {
						console.error('[LivePreview] Error going back to the volume:', error);
					}
				}
				await Promise.all([vol.loadRecords(), turn.loadRetakeSummary()]);
			} finally {
				if (screen.visit === at) screen.inspectedRecord = null;
			}
		} finally {
			// Released whatever happened, a failed reload included.
			if (screen.visit === at) {
				screen.leaving = false;
				screen.filled = null;
				showAnotherError(null);
				screen.refreshFailed = false;
				screen.refreshing = false;
			}
		}
	}

	// Another opening is missing at the same place: a dual capture inserted
	// right after the record just filled, which the next one follows in turn.
	async function captureAnother() {
		const start = screen.filled;
		if (
			!start ||
			screen.anotherBusy ||
			screen.leaving ||
			screen.refreshFailed ||
			screen.refreshing ||
			screen.captureLocked
		)
			return;
		const held = heldReason();
		if (held) {
			showAnotherError(held);
			return;
		}
		screen.anotherBusy = true;
		showAnotherError(null);
		try {
			await captureAnotherOnce(start, {}, screen.visit);
		} finally {
			screen.anotherBusy = false;
		}
	}

	// One request of "Capture another here", for the attempt of visit `at`;
	// `allowed` is what "Capture anyway" allowed for it.
	async function captureAnotherOnce(
		start: NonNullable<typeof screen.filled>,
		allowed: CaptureAllowance,
		at: number
	) {
		let anyway: CaptureAllowance | null = null;
		try {
			// The same fields as LiveViewport's capture, inserted after the record filled last.
			const sent = await pageCapture(
				null,
				[start.lastId],
				'another',
				false,
				(clientCaptureId) =>
					camerasApi.captureDual({
						client_capture_id: clientCaptureId,
						project_name: screen.projectName,
						volume_id: screen.volumeId ?? undefined,
						record_title: defaultRecordTitle(),
						afterRecordId: start.lastId,
						left_camera_index: screen.leftCameraIndex,
						rotate_deg_cam0: screen.rotateDeg[0] ?? 0,
						rotate_deg_cam1: screen.rotateDeg[1] ?? 0,
						...allowed
					}),
				{
					stored: async (result) => {
						const recordId = result.record_id;
						screen.pageCaptures += 1;
						o.noteFocusActivity();
						// Only if the panel is still where the capture started: the
						// next insertion goes after the record just stored.
						if (recordId != null && screen.filled === start) {
							screen.filled = { holeId: start.holeId, lastId: recordId };
							await refreshAfterFill();
						}
					},
					// The panel stays where it is.
					next: async () => {}
				}
			);
			if (sent === null) return;
			if (!sent.result.success) throw new CaptureFailed(sent.result.error, sent.result);
		} catch (error) {
			console.error('[LivePreview] Error capturing another opening:', error);
			anyway = await askCaptureAnyway(error, false, at, allowed);
			// An attempt of an earlier visit ends silently.
			if (screen.visit !== at) return;
			if (!anyway) {
				rereadAfterRefusal(error);
				showAnotherError(
					captureErrorText(
						error,
						screen.m,
						screen.userRole,
						false,
						screen.leftCameraIndex,
						screen.rolesLeft !== null
					),
					error
				);
				unknownOutcomeOf(error)?.whenFound(() => {
					if (anotherErrorFrom === error) showAnotherError(null);
				});
			}
		}
		if (anyway) await captureAnotherOnce(start, anyway, at);
	}

	function handlePlaceholderClosed() {
		screen.closingPlaceholder = false;
		continueAfterCapture();
	}

	const viewportCheck = {
		confirmed: (
			recordId: number | null | undefined,
			imageIds: readonly number[] | null | undefined
		) => {
			screen.known.confirmed(recordId);
			if (recordId != null) setLastRecord(recordId, imageIds);
		},
		reread: vol.rereadAfterUnknown
	};

	// Sends a capture made here (a retake, a fill, "Capture another here")
	// through runPageCapture (src/lib/capture-check.ts), which says what it
	// resolves and when it sends nothing. `target` is the record it captures
	// into, null for a new one; `names` are the records the request names
	// (its record_id, its afterRecordId). `send` puts the id it is given in
	// the request as its client_capture_id. `attempt` and `single` name what
	// the operator is told to check when the outcome is unknown.
	// What follows a stored capture comes in two parts, given by the caller:
	// `after.stored`, what is now true (the counters, the cursor, the records
	// read again), and `after.next`, where the screen goes next (a window
	// closed or replaced, the guide moved on, a navigation, the placeholder
	// panel's question). After the request's answer, or the check, both run,
	// in that order, awaited, their errors the caller's. A capture the
	// background asks find later runs `stored` only, after the records are
	// read again, and only while mayReport allows it (after a newer capture
	// the records are read again and nothing else); minutes later the
	// operator decides where to go, and the "capture was saved" notice tells
	// them. Its "could not find out" message goes wherever it still shows:
	// each place that shows it registers how (CaptureOutcomeUnknown.whenFound).
	async function pageCapture(
		target: number | null,
		names: number[],
		attempt: CaptureAttempt,
		single: boolean,
		send: (clientCaptureId: string) => Promise<CaptureResponse>,
		after: {
			stored: (result: CaptureResponse) => Promise<void>;
			next: (result: CaptureResponse) => Promise<void>;
		},
		precheck?: () => Promise<void>
	): Promise<{ result: CaptureResponse } | null> {
		// The attempt is this visit's: what it stores and shows applies only while it lasts.
		const at = screen.visit;
		const stored = async (result: CaptureResponse) => {
			// A capture this volume confirmed is the last one (NEH-388).
			setLastRecord(target ?? result.record_id ?? null, result.image_ids);
			// The capture may have opened a focal length notice (NEH-302).
			void readFocalNotice();
			await after.stored(result);
		};
		const sent = await runPageCapture({
			gate: screen.captureGate,
			known: screen.known,
			target,
			names,
			current: () => !screen.destroyed && screen.visit === at,
			send,
			lookup: (id) => camerasApi.captureRequest(id),
			notice,
			onCapturing: (capturing) => (screen.pageCapturing = capturing),
			onCheck: (controller) => (screen.pageCheckController = controller),
			onSlowTimer: (cancel) => (screen.cancelSlow = cancel),
			precheck,
			attempt,
			single,
			reread: vol.rereadAfterUnknown,
			reconciler: screen.reconciler,
			onReconciled: (answer, may) => {
				void (async () => {
					await vol.rereadAfterUnknown();
					if (!may()) return;
					await stored(answer);
					// The notice takes the banner's place: not over a failure written since.
					if (may() && !screen.cameraStatus.captureError) notice('found');
				})().catch((error) =>
					console.error('[LivePreview] Error completing a capture found later:', error)
				);
			}
		});
		if (sent && sent.result.success && screen.visit === at) {
			await stored(sent.result);
			if (screen.visit === at) await after.next(sent.result);
		}
		return sent;
	}

	// A capture refused because the unit was not ready for it (NEH-427,
	// NEH-425): the camera set-up is read as on loading, so WhichCamera opens,
	// or the colour card state is asked for again, so ColourCardStep opens. A
	// camera list the backend could not read is read again by nothing here.
	function rereadAfterRefusal(error: unknown) {
		const reread = refusalReread(error);
		if (reread === 'camera_setup') void orient.checkSetup();
		else if (reread === 'colour_card') screen.colourCard.request();
		else if (reread === 'focal_length') void readFocalNotice();
	}

	// Retake of a record from the image modal. When the record is 'rejected'
	// and a new capture arrives with the same `record_id`, the backend
	// (cameras.py, NEH-208) keeps the previous images as history: it marks them
	// `is_current=false` instead of deleting them, so they remain available
	// for audit through `GET /records/{id}/rejections`. The frontend must NOT
	// delete them itself (NEH-209).
	// `fromViewport`: "Retake the last opening" (NEH-388), which has no window
	// to close and stays on this screen; its `precheck` runs with the gate
	// held, before anything is sent, and its errors are thrown on as they are.
	async function handleRetake(
		record: ApiRecord,
		fromViewport = false,
		precheck?: () => Promise<void>,
		expectedImageIds?: () => number[] | undefined
	) {
		// The modal shows a thrown error's message; this one is the catalogue's.
		const held = heldReason();
		if (held) throw new Error(held);
		// The retake is sent in the record's mode (retake).
		const single = !(record.capture_mode === 'dual' || record.missing_side === 'both');
		const at = screen.visit;
		try {
			await retakeAllowingAnyway(
				(allowed) => retake(record, fromViewport, precheck, expectedImageIds, allowed),
				single,
				at
			);
		} catch (error) {
			throw await retakeError(error, record, fromViewport, single, at);
		}
	}

	// What holds every capture now, in the words the screen shows; null when nothing does.
	function heldReason(): string | null {
		if (screen.volumeNeedsStem) return screen.m.lv_needs_stem;
		if (screen.captureHeld) return screen.m.camwhich_needed;
		if (screen.colourCardHeld) return screen.m.cc_needed;
		if (screen.focalHeld) return screen.m.fl_needed;
		return null;
	}

	// A lens on AF or a camera to adjust: "Capture anyway" sends the same
	// retake again, allowed. Each answer adds an allowance, so this ends.
	async function retakeAllowingAnyway(
		send: (allowed: CaptureAllowance) => Promise<void>,
		single: boolean,
		at: number
	) {
		let allowed: CaptureAllowance = {};
		for (;;) {
			try {
				await send(allowed);
				return;
			} catch (error) {
				const anyway = await askCaptureAnyway(error, single, at, allowed);
				if (screen.visit !== at) throw new AttemptEnded();
				if (!anyway) throw error;
				allowed = anyway;
			}
		}
	}

	/**
	 * The error a failed retake (handleRetake) is thrown on with. Ended
	 * attempts, and a changed or unread last record, go on as they are, as
	 * does a record changed for "Retake the last opening". A record the
	 * window's retake found changed is read again first. Otherwise the error
	 * carries the catalogue's text, after the volume and what the unit
	 * refused are read again.
	 */
	async function retakeError(
		error: unknown,
		record: ApiRecord,
		fromViewport: boolean,
		single: boolean,
		at: number
	): Promise<unknown> {
		if (error instanceof AttemptEnded) return error;
		if (
			error instanceof LastRecordChanged ||
			error instanceof LastRecordUnread ||
			(fromViewport && isRecordChanged(error))
		)
			return error;
		// The window's retake named the images it showed, and another screen
		// had replaced them (NEH-406): the records are read again, the window
		// is given the record as it is now, and says why nothing was captured.
		if (isRecordChanged(error)) return recordChangedError(error, record, single, at);
		console.error('[LivePreview] Error during retake:', error);
		const noStem = isConflict(error) && (await vol.recheckStem());
		if (screen.visit !== at) return new AttemptEnded();
		if (noStem) return new Error(screen.m.lv_needs_stem, { cause: error });
		rereadAfterRefusal(error);
		// The backend's text is English; the modal shows the catalogue's.
		// The cause lets the window remove the message once the capture is found.
		return new Error(
			captureErrorText(
				error,
				screen.m,
				screen.userRole,
				single,
				screen.leftCameraIndex,
				screen.rolesLeft !== null
			),
			{
				cause: error
			}
		);
	}

	async function recordChangedError(
		error: unknown,
		record: ApiRecord,
		single: boolean,
		at: number
	): Promise<Error> {
		const read = await vol.loadRecords();
		if (screen.visit !== at) return new AttemptEnded();
		const fresh = read ? screen.records.find((r) => r.id === record.id) : undefined;
		if (fresh && screen.inspectedRecord?.id === record.id) screen.inspectedRecord = fresh;
		return new Error(screen.m.lvm_retake_changed(single), { cause: error });
	}

	// The image window's retake (NEH-406) names the current images the window
	// shows, so a retake made meanwhile on another screen is refused with 409
	// record_changed instead of being replaced without anyone knowing. A record
	// the window shows with no image (a placeholder) names none, as before.
	function retakeFromWindow(record: ApiRecord): Promise<void> {
		const shown = vol.currentImageIds(record);
		return handleRetake(record, false, undefined, shown.length > 0 ? () => shown : undefined);
	}

	// `expectedImageIds`, read when the request is sent, names the images a
	// retake from the viewport or the image window replaces (NEH-388, NEH-406).
	async function retake(
		record: ApiRecord,
		fromViewport = false,
		precheck?: () => Promise<void>,
		expectedImageIds?: () => number[] | undefined,
		allow: CaptureAllowance = {}
	) {
		// A retake is sent in the mode of the record retaken, whatever the screen
		// shows (the backend refuses another mode). A placeholder is a whole
		// opening, closed or not: only a dual capture fills it. An open one gets
		// the after-panel.
		const hole = isOpenPlaceholder(record);
		const dual = record.capture_mode === 'dual' || record.missing_side === 'both';
		const sent = await pageCapture(
			record.id,
			[record.id],
			'retake',
			!dual,
			(clientCaptureId) =>
				dual
					? camerasApi.captureDual({
							client_capture_id: clientCaptureId,
							project_name: screen.projectName,
							volume_id: screen.volumeId ?? undefined,
							record_id: record.id,
							expected_image_ids: expectedImageIds?.(),
							// The roles of the new images: the same camera on the left as in the viewport.
							left_camera_index: screen.leftCameraIndex,
							rotate_deg_cam0: screen.rotateDeg[0] ?? 0,
							rotate_deg_cam1: screen.rotateDeg[1] ?? 0,
							...allow
						})
					: camerasApi.capture({
							client_capture_id: clientCaptureId,
							project_name: screen.projectName,
							camera_index: 0,
							volume_id: screen.volumeId ?? undefined,
							record_id: record.id,
							expected_image_ids: expectedImageIds?.(),
							rotate_deg: screen.rotateDeg[0] ?? 0,
							...allow
						}),
			{
				stored: () => retakeStored(fromViewport),
				next: () => retakeNext(record, hole, fromViewport)
			},
			precheck
		);
		if (sent === null) return;

		if (!sent.result.success) {
			throw new CaptureFailed(sent.result.error, sent.result);
		}
	}

	// What is true once a retake or a placeholder's fill is stored
	// (pageCapture's `after.stored`): the counters, and for "Retake the last
	// opening" the records and the turn read again.
	async function retakeStored(fromViewport: boolean) {
		screen.pageCaptures += 1;
		o.noteFocusActivity();
		if (fromViewport) await Promise.all([vol.loadRecords(), turn.loadRetakeSummary()]);
	}

	// Where the screen goes after a retake or a placeholder's fill whose
	// request was answered (pageCapture's `after.next`); never after one the
	// background asks find later.
	async function retakeNext(record: ApiRecord, hole: boolean, fromViewport: boolean) {
		// A placeholder filled: the modal stays, and asks whether another
		// opening is missing there (NEH-317).
		if (hole) {
			// Only if the modal still shows that placeholder.
			if (screen.inspectedRecord?.id === record.id && screen.filled === null) {
				screen.filled = { holeId: record.id, lastId: record.id };
				await refreshAfterFill();
			}
			return;
		}

		// From the viewport: the screen stays as it is.
		if (fromViewport) return;

		// In the guide, the next rejected record opens instead (0.2.0).
		// The modal stays open, its retake still running, until the next state
		// is on screen: LiveViewport takes no capture meanwhile.
		await continueAfterCapture();
	}

	return {
		openRecord,
		closeInspected,
		showAnotherError,
		refreshAfterFill,
		retryRefresh,
		notice,
		AttemptEnded,
		askCaptureAnyway,
		answerLensAf,
		answerAlignment,
		closeLensAf,
		readFocalNotice,
		dismissFocalNotice,
		setLastRecord,
		retakeable,
		get lastRecord() {
			return lastRecord;
		},
		LastRecordChanged,
		LastRecordUnread,
		retakeLastRecord,
		reportLastRecordChanged,
		reportRetakeLastFailure,
		isOpenPlaceholder,
		continueAfterCapture,
		captureAnother,
		captureAnotherOnce,
		handlePlaceholderClosed,
		viewportCheck,
		pageCapture,
		rereadAfterRefusal,
		handleRetake,
		heldReason,
		retakeAllowingAnyway,
		retakeError,
		recordChangedError,
		retakeFromWindow,
		retake,
		retakeStored,
		retakeNext
	};
}

export type ScreenCapture = ReturnType<typeof createScreenCapture>;
