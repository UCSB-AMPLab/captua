// The cameras of the capture screen (+page.svelte): their rotation and its
// saving, the upside-down marks, which camera is which and the alignment
// step. The screen creates one and keeps every effect.
//
// Which camera is which (NEH-343): the page asks GET /cameras/setup on
// loading, once it has its devices, after "Reconnect cameras", when the camera check
// opens, when the tab comes back into view, after a device listing
// that reports other bodies than the one before, and after a capture from
// LiveViewport, a retake or a "Capture another here" the backend refused
// with 409 camera_setup_needed (NEH-427) for any reason but a camera list
// it could not read; never on a timer. When
// set-up is needed, WhichCamera opens by itself over everything and
// cannot be dismissed, and nothing here captures: LiveViewport's capture
// button is disabled and its capture key ignored (captureBlocked, and
// otherModalOpen), a retake or placeholder capture is refused with the
// step's message, and the camera check and the Refocus dialog under the
// step leave their capture key to it (dialogsAbove in src/lib/dialog.ts).
// Capture is held the same way, with nothing shown, from loading until the
// newest set-up request outstanding has settled (captureHeld); a 404
// counts as an answer (no set-up needed), and so does a newest request
// that fails otherwise, which ends the hold and leaves capture as before.
// A read that fails keeps the last answer. "Change which camera is which"
// in the camera check's details opens the same step by hand, cancellable,
// over the check. A save returns to where the operator was. While set-up
// is needed the step's "Leave the capture screen" goes where the top
// bar's back button goes (handleBack); coming back shows the step again.
// The saved roles decide left and right: when set-up is not needed and the set-up's confirmed pair names two bodies that the
// latest listing has (leftIndexFromRoles), `swapped` is set from them, and
// LiveViewport hides its swap control (swapLocked). They order the pair in
// either mode; in single-camera mode LiveViewport's pane, preview and
// capture use camera 0 whatever `swapped` says, and `swapped` is kept for
// the return to dual mode. Everything that reads leftCameraIndex
// then follows the roles. With an old backend, or without a confirmed
// pair, `swapped` and the control are as before. `swapped` is not stored.
//
// What the capture screen knows about the cameras' set-up and roles
// (cameraSetup, setupAnswered) changes only through answers, and an answer
// is applied only if no newer answer has been applied or is outstanding
// from a later start. Why the writers below are complete:
// - Only two kinds of answer carry roles: GET /cameras/setup and the
//   answer to a save (PUT /cameras/roles). Device listings carry none that
//   is read here: leftIndexFromRoles takes the roles from the set-up's
//   confirmed pair and reads a listing only for each body's index, so a
//   listing, whenever it started, cannot put roles from before a save back.
//   Listings still reach `devices` and the rotations as they arrive.
// - Set-up reads are ordered by newestOnly (readSetup): only the newest
//   read's answer is assigned; checkSetup ends the first hold only once
//   the newest request outstanding has settled, so an overtaken read's
//   failure ends nothing.
// - A save's answer takes its place in the same order (rolesSaved calls
//   readSetup.supersede()): every read started before that answer arrived
//   is discarded, and a read started after it is newer and counts.
// So cameraSetup is written only in readSetup's apply and in rolesSaved,
// and setupAnswered only in checkSetup and rolesSaved. rolesLeft is
// derived from cameraSetup and `devices`, and `swapped` follows it in one
// effect, only while it is not null.
//
// An upside-down camera (NEH-389): a turn through handleRotateDegChange,
// the one writer every rotation control calls, that leaves a camera's
// orientation 180° from its role's default (`default_orientation` in the
// device rows), while the saved roles decide the pages (rolesLeft), marks
// that camera; the notice under the viewer shows while a marked camera is
// still 180° off, says the cameras may be stored the wrong way round, and
// opens the camera step. "Close" clears the marks; the next such turn
// marks again. It holds no capture. Without `default_orientation` (an
// older backend) nothing is marked; the testing account turns nothing.
//
// The alignment step (NEH-462, AlignmentCardDialog in mode `step`), an
// administrator's: opened on arrival with `alignment=1` (the Overview's
// notice) and after the pages of the cameras are saved while
// GET /cameras/alignment says the step is due. It waits while the cameras
// need set-up or "Which camera is this?" is open. "Check alignment with
// the card" in the camera check opens the same dialog as a check.
//
// Version: 0.5.0

import { canSaveCameraSetup } from '$lib/unit-mode';
import { camerasApi, type CameraDevice, type CameraRolesResponse } from '$lib/api';
import {
	seedRotation,
	createOrientationSaver,
	canSaveRotation,
	settlePendingRotations
} from '$lib/camera-orientation';
import { newestOnly } from '$lib/newest-only';
import { hardwareKey } from '$lib/camera-roles';
import type { ScreenState } from './capture-screen-state.svelte';
import type CameraControls from './CameraControls.svelte';

export function createScreenOrientation(
	screen: ScreenState,
	o: { controls: () => CameraControls | undefined }
) {
	// Which body (hardware_id) the operator manually rotated at each camera
	// index in this session — NOT reactive state: it's bookkeeping consulted
	// (and updated) alongside rotateDeg, never rendered on its own.
	let rotateTouched = new Map<number, string>();

	// Rotations changed while an index has no identified body (no device yet,
	// or one reported under a placeholder id): there is nothing to persist them
	// to, so they are kept here until the first identified body appears at the
	// index. That body takes the change unless it has a saved orientation of
	// its own, which wins (settlePendingRotations). Until then the change stays
	// on screen, so a reseed from an incomplete listing does not undo it.
	let rotatePending = new Map<number, number>();

	// Persists a rotation change to the backend, coalescing quick repeat taps
	// on the same camera into a single in-flight PUT.
	const saveOrientation = createOrientationSaver(
		(i, hw, deg) => {
			screen.orientationPuts = {
				...screen.orientationPuts,
				[i]: (screen.orientationPuts[i] ?? 0) + 1
			};
			return camerasApi
				.setOrientation(i, hw, deg)
				.then(
					() => {
						if (screen.orientationFailed[i] === hw) {
							const { [i]: _cleared, ...rest } = screen.orientationFailed;
							screen.orientationFailed = rest;
						}
					},
					(e) => {
						screen.orientationFailed = { ...screen.orientationFailed, [i]: hw };
						throw e;
					}
				)
				.finally(() => {
					screen.orientationPuts = {
						...screen.orientationPuts,
						[i]: (screen.orientationPuts[i] ?? 1) - 1
					};
				});
		},
		(i, e) => console.error('[LivePreview] Error saving orientation:', i, e)
	);

	// "Retry" in the notice: sends the orientation on screen again, for the
	// body whose save failed, through the same writer. Nothing turns.
	function retryOrientation(cam: number) {
		const device = screen.devices.find((d) => d.index === cam);
		if (!canSaveRotation(device) || device.hardware_id !== screen.orientationFailed[cam]) return;
		saveOrientation(cam, device.hardware_id, screen.rotateDeg[cam] ?? 0);
	}

	function upsideDown(cam: number, deg: number): boolean {
		if (!screen.canSetUp || screen.rolesLeft === null) return false;
		const expected = screen.devices.find((d) => d.index === cam)?.default_orientation;
		if (typeof expected !== 'number') return false;
		return (((deg - expected) % 360) + 360) % 360 === 180;
	}

	function markUpsideDown(cam: number, deg: number) {
		const others = screen.upsideDownCams.filter((c) => c !== cam);
		screen.upsideDownCams = upsideDown(cam, deg) ? [...others, cam] : others;
	}

	const upsideDownShown = $derived(
		screen.upsideDownCams.some((cam) => upsideDown(cam, screen.rotateDeg[cam] ?? 0))
	);

	// The camera's name inside the notice's sentence, from the same facts as
	// the label under its picture (LiveViewport's paneLabel): with the roles
	// confirmed in double mode, the side its page puts it on (the camera at
	// `rolesLeft` photographs the even/verso page, on the right); with them
	// unconfirmed, its number; in single mode, plainly "the camera".
	function orientationCameraName(cam: number): string {
		if (screen.cameraMode === 'single') return screen.m.lv_camera_in_sentence({ single: true });
		if (screen.rolesLeft !== null)
			return screen.m.lv_camera_in_sentence({ role: cam === screen.rolesLeft ? 'left' : 'right' });
		return screen.m.lv_camera_in_sentence({ number: cam + 1 });
	}

	// After the pages of the cameras are saved: the step, when it is due.
	async function offerAlignmentStep() {
		if (!screen.isAdminUser) return;
		try {
			const status = await camerasApi.getAlignment();
			if (!screen.destroyed && status.available && status.step_due) screen.alignmentStepOpen = true;
		} catch (e) {
			console.error('[LivePreview] Error reading the cameras alignment:', e);
		}
	}

	const readSetup = newestOnly(
		() => camerasApi.getSetup(),
		(setup) => {
			screen.cameraSetup = setup;
			return true;
		},
		(e) => console.error('[LivePreview] Error reading the camera set-up:', e)
	);

	// Resolves once the newest set-up request outstanding has settled,
	// answered or failed (newestOnly makes a caller whose own request was
	// discarded wait for that one), so only then does the first hold end. A
	// failed request that a newer one has overtaken ends nothing. Capture must
	// not depend on the health of this route: the newest failing ends the
	// hold too.
	async function checkSetup(): Promise<void> {
		await readSetup();
		screen.setupAnswered = true;
	}

	// The roles were saved: back to where the operator was. The save's
	// set-up supersedes every read started before it, so a read still pending
	// cannot put the set-up from before the save back on screen. The answer's
	// device rows go through applyDevices like a listing: a body with no saved
	// orientation takes the default of its new role, and a rotation turned by
	// hand in this session stays.
	function rolesSaved(answer: CameraRolesResponse) {
		readSetup.supersede();
		screen.rolesSaves += 1;
		void o.controls()?.refreshDevices();
		if (Array.isArray(answer?.devices) && answer.devices.length > 0) applyDevices(answer.devices);
		screen.cameraSetup = answer.setup;
		screen.setupAnswered = true;
		screen.whichByHand = false;
		void offerAlignmentStep();
	}

	// The only writer of `rotateDeg` (NEH-71): both the controls panel and the
	// `LiveViewport` overlay call this function, so there are never two copies
	// of the value drifting apart. If the index has no identified body (it was
	// disconnected, the mode is single and the right camera is selected, or the
	// body is reported under a placeholder id), only the local state changes,
	// and the change waits in `rotatePending` until a body is identified there.
	// Every device listing: reseeds the rotations, and asks for the camera
	// set-up on the first listing and whenever the bodies listed change
	// (NEH-343).
	//
	// A listing requested before the most recent roles save is never applied:
	// it can answer after the save with the rows from before it, and would put
	// a body's default rotation back to the one of its old role. The rule is
	// here, once, for every source of listings, each of which passes the value
	// of `rolesSaves` read when it requested the listing:
	//   - CameraControls: the read on mount and its retry loop, the reread
	//     after a white-balance calibration or a picked white balance, and the
	//     reconnect (all through `onDevicesChange`, stamped by `savesSeen`);
	//   - WhichCamera (`onDevices`): its listings are applied only while it is
	//     open and are never stamped, so they count as requested now; it closes
	//     on the save and ignores answers after that;
	//   - the answer of the roles save itself (`rolesSaved`): requested now.
	// CameraCheck lists devices for its own view and does not call this.
	// `rolesSaved` also asks CameraControls to list again, so the listings
	// dropped here are replaced by a current one.
	function applyDevices(d: CameraDevice[], requestedAt: number = screen.rolesSaves) {
		if (requestedAt < screen.rolesSaves) return;
		screen.devices = d;
		const seeded = seedRotation(screen.rotateDeg, d, rotateTouched);
		const settled = settlePendingRotations(rotatePending, d);
		rotatePending = settled.remaining;
		screen.rotateDeg = { ...seeded.rotation, ...Object.fromEntries(settled.remaining) };
		rotateTouched = seeded.touched;
		// Applied through the single writer so the change counts as touched
		// and is saved against the body now identified at that index.
		for (const [cam, deg] of settled.apply) handleRotateDegChange(cam, deg);
		const key = hardwareKey(d);
		if (key !== screen.lastHardwareKey) {
			screen.lastHardwareKey = key;
			void checkSetup();
		}
	}

	function handleRotateDegChange(cam: number, deg: number) {
		// The testing account saves no orientation: the rotation stays on screen.
		if (!canSaveCameraSetup(screen.userRole)) {
			screen.rotateDeg = { ...screen.rotateDeg, [cam]: deg };
			return;
		}
		markUpsideDown(cam, deg);
		const device = screen.devices.find((d) => d.index === cam);
		if (!canSaveRotation(device)) {
			screen.rotateDeg = { ...screen.rotateDeg, [cam]: deg };
			rotatePending.set(cam, deg);
			return;
		}
		rotatePending.delete(cam);
		rotateTouched.set(cam, device.hardware_id);
		screen.rotateDeg = { ...screen.rotateDeg, [cam]: deg };
		saveOrientation(cam, device.hardware_id, deg);
	}

	return {
		saveOrientation,
		retryOrientation,
		upsideDown,
		markUpsideDown,
		get upsideDownShown() {
			return upsideDownShown;
		},
		orientationCameraName,
		offerAlignmentStep,
		readSetup,
		checkSetup,
		rolesSaved,
		applyDevices,
		handleRotateDegChange
	};
}

export type ScreenOrientation = ReturnType<typeof createScreenOrientation>;
