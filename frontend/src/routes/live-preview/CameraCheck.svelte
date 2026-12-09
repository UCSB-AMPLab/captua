<script lang="ts">
	// The camera check (NEH-339): one screen, over the capture screen, where
	// the operator takes a pair of test captures and checks the cameras before
	// going on capturing. The capture screen opens it with "Check cameras" in
	// its top bar; "Back to capturing" and Escape close it, except when Escape
	// is the assigned capture key, which takes the test captures instead.
	// Nothing opens it by itself.
	//
	// - Captures: "Take test captures", the capture key or the pedal take one
	//   test capture from each camera at once (POST /cameras/test-capture/{n},
	//   the ordinary mode, not the focus check's). The backend never stores
	//   them; here they live as object URLs, revoked when replaced and when the
	//   check closes. A camera that fails shows the catalogued reason on its
	//   side (src/lib/capture-outcome.ts), never the backend's English. The
	//   device list is read on opening and again after each pair.
	// - Zoom, by capability. A CHDK camera (capabilities.zoom_steps) is zoomed
	//   from here in steps, 0..zoom_steps - 1 (POST /cameras/settings/{n} with
	//   zoom_step): one linked control that sends the new step to both cameras,
	//   the left page's first, one request at a time; or, after "Adjust
	//   separately", one control per camera, with "Match" (the right page
	//   camera takes the left page camera's step) while they differ. The check
	//   opens separate when the two steps differ. A step is null until the
	//   camera has entered shooting mode, so the control waits for the first
	//   pair, and waits for the device listing that follows each pair; a
	//   listing requested before a zoom write never overwrites the steps the
	//   cameras confirmed since. A refused step shows the backend's detail and
	//   re-reads the devices. Any zoom change marks the captures on screen out
	//   of date. A
	//   DSLR's zoom ring is on the lens: the check shows the focal length the
	//   backend reads from each capture, and says when the two differ
	//   (focalMismatch, shared with the Refocus dialog).
	// - Focus: 1:1 on a capture opens the pair at full size
	//   (CameraCheckViewer); a DSLR unit (capabilities.dslr_settings) also has
	//   "Refocus", which opens RefocusModal over the check and reports its
	//   closing through onRefocusClosed, as a focus check done.
	// - Orientation: each capture is shown turned by its camera's saved
	//   orientation (`rotateDeg`, the capture screen's state, seeded from the
	//   device rows), so the operator sees the page as Captua will save it.
	//   "Turn" on a pane turns that camera by 90° clockwise through
	//   `onRotateDegChange`, the capture screen's only writer, which saves it
	//   (PUT /cameras/{n}/orientation, one at a time per camera). It needs no
	//   capture, and waits while the cameras work and while that camera's save
	//   is in flight (`savingOrientation`).
	// - The cameras: a chip for each in the top bar, by the page it takes,
	//   connected or not; pressing one shows the model and the connection of
	//   both, and the white balance, ISO, shutter speed and aperture each is
	//   on (NEH-346, ExposureDetails). A camera missing from the device list
	//   is one Captua cannot reach.
	//
	// - Which camera is which (NEH-343): the camera details, and the foot of
	//   the main view (NEH-389), offer "Change which camera is which" when the
	//   capture screen passes onChangeRoles; the capture screen then opens
	//   that step over the check. Above the check column a line says what a
	//   correct pair looks like: the image labelled odd/recto is the
	//   right-hand page of the open volume. While any
	//   dialog is open over the check (the step, the camera details, the
	//   viewer, the Refocus dialog), the capture key takes no test captures
	//   here (dialogsAbove, src/lib/dialog.ts).
	//
	// - A camera that is not answering (NEH-418: its start has not returned),
	//   by its device row or its test capture's 503 camera_not_answering: its
	//   chip says so, and a notice names it, tells the operator to switch it
	//   off and on and then to restart the unit, and offers PowerControl's
	//   "Restart the unit", which any signed-in role may use.
	//
	// - The alignment card (NEH-462): "Check alignment with the card" in the
	//   camera details (the foot has no room for it on the unit's 800x480
	//   screen) opens AlignmentCardDialog over them, which photographs the
	//   card with each camera and records nothing. For an administrator
	//   (`canRecordAlignment`) the dialog also offers the recorded alignment
	//   step. Its reads take this check's gate, as test captures.
	//
	// Nothing closes the check while the cameras are working. The layout
	// section of the mock-up is not part of it.
	//
	// The test captures take the capture screen's one gate (`captureGate`,
	// src/lib/capture-check.ts) for their requests, and send nothing while
	// anything else holds it (NEH-381); the Refocus dialog opened from here
	// gets the same gate.
	//
	// A test capture or a zoom step refused because another person's quick
	// scan holds the cameras (NEH-354) names that person.
	//
	// Version: 0.5.0

	import { onDestroy, onMount, untrack } from 'svelte';
	import {
		camerasApi,
		isCameraNotAnswering,
		type CameraCapabilities,
		type CameraDevice
	} from '$lib/api';
	import { m } from '$lib/i18n';
	import { describeCaptureFailure } from '$lib/capture-outcome';
	import { cameraHoldText } from '$lib/quick-scan';
	import { ownsEvent, readChords, type CaptureChord } from '$lib/capture-key';
	import { watchCaptureChords } from '$lib/capture-key-unit';
	import { focalMismatch } from '$lib/focus-check';
	import ExposureDetails from './ExposureDetails.svelte';
	import {
		clampStep,
		deviceSteps,
		stepRange,
		reportsDifferentSteps,
		zoomFailureDetail
	} from '$lib/zoom-steps';
	import { dialogsAbove, dismissible, toBody, trapFocus } from '$lib/dialog';
	import { PairPanZoom } from '$lib/pair-pan-zoom.svelte';
	import { createCaptureGate, type CaptureGate } from '$lib/capture-check';
	import RefocusModal from './RefocusModal.svelte';
	import AlignmentCardDialog from './AlignmentCardDialog.svelte';
	import CameraCheckViewer from './CameraCheckViewer.svelte';
	import PageCameraLabel from '$lib/components/PageCameraLabel.svelte';
	import PowerControl from '$lib/components/PowerControl.svelte';

	let {
		leftIndex = 0,
		projectName = '',
		volumeName = '',
		rotateDeg = {},
		onRotateDegChange,
		savingOrientation = {},
		onClose,
		onRefocusClosed,
		onChangeRoles,
		zoomControls = true,
		captureGate,
		onSettingsWritten,
		canRecordAlignment = false
	}: {
		// The camera that takes the left page: 1 when the viewport is swapped.
		leftIndex?: number;
		projectName?: string;
		volumeName?: string;
		// Clockwise degrees by camera index, and the capture screen's writer.
		rotateDeg?: Record<number, number>;
		onRotateDegChange?: (cam: number, deg: number) => void;
		// A camera whose orientation save is in flight.
		savingOrientation?: Record<number, boolean>;
		onClose: () => void;
		// The Refocus dialog opened from here has closed, completed or skipped.
		onRefocusClosed?: () => void;
		// Opens "Which camera is this?" by hand (NEH-343).
		onChangeRoles?: () => void;
		// The zoom steps, which the unit saves: false for the testing account (NEH-391).
		zoomControls?: boolean;
		// The capture screen's one gate; without it the check has one of its own.
		captureGate?: CaptureGate;
		// A zoom step write has settled, confirmed or refused (NEH-340: the
		// capture screen asks again whether colour card shots are needed).
		onSettingsWritten?: () => void;
		// An administrator: the alignment card dialog offers the recorded step (NEH-462).
		canRecordAlignment?: boolean;
	} = $props();

	// "Check alignment with the card" (NEH-462), and the button that opened it.
	let alignmentOpen = $state(false);
	let alignmentButton = $state<HTMLButtonElement | null>(null);

	const gate: CaptureGate = untrack(() => captureGate) ?? createCaptureGate();

	type Side = 'left' | 'right';
	const SIDES: Side[] = ['left', 'right'];

	function cameraOf(side: Side): number {
		return side === 'left' ? leftIndex : 1 - leftIndex;
	}

	let destroyed = false;

	// ---------------------------------------------------------------------------
	// Capabilities and devices
	// ---------------------------------------------------------------------------
	let caps = $state<CameraCapabilities | null>(null);
	let stepped = $derived(caps?.zoom_steps === true);
	let dslr = $derived(caps?.dslr_settings === true);

	// Null until the first answer.
	let devices = $state<CameraDevice[] | null>(null);
	let devicesFailed = $state(false);
	let deviceSeq = 0;
	// One operation runs at a time on this screen: a pair of test captures with
	// the listing that follows it, a zoom write with any re-read it triggers, an
	// orientation save. `running` counts the first two (always 0 or 1); every
	// control that could start another reads `operating`.
	let running = $state(0);
	let saving = $derived(Object.values(savingOrientation).some(Boolean));
	let operating = $derived(running > 0 || saving);

	async function operate<T>(run: () => Promise<T>): Promise<T> {
		running += 1;
		try {
			return await run();
		} finally {
			running -= 1;
		}
	}

	function deviceOf(side: Side): CameraDevice | null {
		return devices?.find((d) => d.index === cameraOf(side)) ?? null;
	}

	// 'unknown' while the list has not been read.
	function reach(side: Side): 'ok' | 'down' | 'unknown' {
		if (devices === null) return 'unknown';
		return deviceOf(side) ? 'ok' : 'down';
	}

	let unreachable = $derived(
		devices === null
			? []
			: SIDES.filter((side) => !devices!.some((d) => d.index === cameraOf(side)))
	);

	// A camera the backend reports as not answering (NEH-418), in its device
	// row or in the answer to its test capture.
	function notAnswering(side: Side): boolean {
		return deviceOf(side)?.not_answering === true || shotOf(side).notAnswering === true;
	}

	let silent = $derived(SIDES.filter((side) => notAnswering(side)));
	let power = $state<ReturnType<typeof PowerControl> | undefined>(undefined);

	async function readDevices() {
		const seq = ++deviceSeq;
		try {
			const list = await camerasApi.listDevices();
			if (destroyed || seq !== deviceSeq) return;
			devices = list;
			devicesFailed = false;
			takeSteps(list);
		} catch (err) {
			if (destroyed || seq !== deviceSeq) return;
			console.error('[CameraCheck] Could not read the devices:', err);
			devicesFailed = true;
		}
	}

	// ---------------------------------------------------------------------------
	// Test captures, by camera index
	// ---------------------------------------------------------------------------
	type Shot = {
		status: 'idle' | 'busy' | 'ok' | 'error';
		url?: string;
		focal?: number | null;
		detail?: string;
		notAnswering?: boolean;
	};
	let shots = $state<Record<number, Shot>>({ 0: { status: 'idle' }, 1: { status: 'idle' } });
	let capturing = $derived(shots[0].status === 'busy' || shots[1].status === 'busy');
	let hasPicture = $derived(shots[0].status === 'ok' || shots[1].status === 'ok');
	// A zoom change since the captures on screen were taken.
	let stale = $state(false);

	function shotOf(side: Side): Shot {
		return shots[cameraOf(side)];
	}

	function revokeShots() {
		for (const cam of [0, 1]) {
			const url = shots[cam].url;
			if (url) URL.revokeObjectURL(url);
		}
	}

	async function takePictures() {
		if (operating) return;
		await operate(captureAndList);
	}

	async function captureAndList() {
		const release = gate.acquire('test');
		if (!release) return;
		try {
			await testCaptures();
		} finally {
			release();
		}
		if (destroyed) return;
		// A capture puts a CHDK camera in shooting mode, which gives it a step.
		await readDevices();
	}

	async function testCaptures() {
		revokeShots();
		shots = { 0: { status: 'busy' }, 1: { status: 'busy' } };
		stale = false;
		// Both requests go out before either is awaited.
		await Promise.all(
			[0, 1].map(async (cam) => {
				try {
					const result = await camerasApi.testCapture(cam);
					if (destroyed) return;
					shots = {
						...shots,
						[cam]: {
							status: 'ok',
							url: URL.createObjectURL(result.blob),
							focal: result.focalLength ?? null
						}
					};
				} catch (err) {
					if (destroyed) return;
					// The backend's English goes to the console only.
					console.error('[CameraCheck] Test capture failed:', cam, err);
					const outcome = describeCaptureFailure(err, $m);
					shots = {
						...shots,
						[cam]: {
							status: 'error',
							detail: outcome.kind === 'error' ? outcome.detail : undefined,
							notAnswering: isCameraNotAnswering(err)
						}
					};
				}
			})
		);
	}

	// ---------------------------------------------------------------------------
	// Stepped zoom (CHDK), by camera index
	// ---------------------------------------------------------------------------
	let steps = $state<Record<number, number | null>>({ 0: null, 1: null });
	let counts = $state<Record<number, number | null>>({ 0: null, 1: null });
	let lastStep = $derived(stepRange(counts[0], counts[1]));
	let stepsKnown = $derived(lastStep !== null && steps[0] != null && steps[1] != null);
	let stepsDiffer = $derived(stepsKnown && steps[0] !== steps[1]);
	let linked = $state(true);
	let zoomError = $state<string | null>(null);
	let zoomDisabled = $derived(!stepsKnown || operating);

	// The steps the device list reports; two different ones unlink the control.
	function takeSteps(list: CameraDevice[]) {
		({ steps, counts } = deviceSteps(list));
		if (reportsDifferentSteps(steps)) linked = false;
	}

	// One request to one camera; true when the camera confirmed a step.
	async function sendStep(side: Side, step: number): Promise<boolean> {
		const cam = cameraOf(side);
		try {
			const answer = await camerasApi.setZoomStep(cam, step);
			if (destroyed) return false;
			steps = { ...steps, [cam]: typeof answer?.zoom_step === 'number' ? answer.zoom_step : step };
			if (hasPicture) stale = true;
			return true;
		} catch (err) {
			if (destroyed) return false;
			console.error('[CameraCheck] Zoom step refused:', cam, err);
			zoomError = cameraHoldText(err, $m) ?? $m.camcheck_zoom_failed(side, zoomFailureDetail(err));
			return false;
		} finally {
			onSettingsWritten?.();
		}
	}

	// Sends `step` to each side in turn, never two requests at once; stops at
	// the first refusal and reads the devices again.
	async function zoomTo(targets: [Side, number][]) {
		if (zoomDisabled) return false;
		return operate(() => writeSteps(targets));
	}

	async function writeSteps(targets: [Side, number][]) {
		zoomError = null;
		let ok = true;
		for (const [side, step] of targets) {
			if (!(await sendStep(side, step))) {
				ok = false;
				break;
			}
		}
		if (destroyed) return false;
		if (steps[0] !== steps[1]) linked = false;
		if (!ok) await readDevices();
		return ok;
	}

	function stepOf(side: Side): number | null {
		return steps[cameraOf(side)];
	}

	function zoomBoth(delta: 1 | -1) {
		const from = stepOf('left');
		if (from == null || lastStep === null) return;
		const target = clampStep(from + delta, lastStep);
		void zoomTo([
			['left', target],
			['right', target]
		]);
	}

	function zoomOne(side: Side, delta: 1 | -1) {
		const from = stepOf(side);
		if (from == null || lastStep === null) return;
		void zoomTo([[side, clampStep(from + delta, lastStep)]]);
	}

	async function match() {
		const target = stepOf('left');
		if (target == null) return;
		if (await zoomTo([['right', target]])) {
			if (stepOf('left') === stepOf('right')) linked = true;
		}
	}

	function together() {
		if (!stepsDiffer) linked = true;
	}

	// ---------------------------------------------------------------------------
	// Focal lengths (DSLR), read from the captures
	// ---------------------------------------------------------------------------
	let focals = $derived.by(() => {
		const l = shotOf('left');
		const r = shotOf('right');
		if (l.status !== 'ok' || r.status !== 'ok' || l.focal == null || r.focal == null) return null;
		return { left: l.focal, right: r.focal, mismatch: focalMismatch(l.focal, r.focal) };
	});

	// ---------------------------------------------------------------------------
	// Orientation, by side
	// ---------------------------------------------------------------------------
	function rotationOf(side: Side): number {
		return rotateDeg[cameraOf(side)] ?? 0;
	}

	// The panes, at fit: the shared geometry turns each capture inside its frame.
	const panes = new PairPanZoom(
		() => false,
		(i) => rotationOf(SIDES[i])
	);

	function turnDisabled(side: Side): boolean {
		return running > 0 || reach(side) !== 'ok' || savingOrientation[cameraOf(side)] === true;
	}

	function turn(side: Side) {
		if (turnDisabled(side)) return;
		onRotateDegChange?.(cameraOf(side), (rotationOf(side) + 90) % 360);
	}

	// ---------------------------------------------------------------------------
	// What opens over the check
	// ---------------------------------------------------------------------------
	let viewerOpen = $state(false);
	let detailsOpen = $state(false);
	let refocusOpen = $state(false);

	function closeRefocus() {
		refocusOpen = false;
		onRefocusClosed?.();
	}

	function close() {
		if (operating) return;
		onClose();
	}

	function changeRoles() {
		if (operating) return;
		detailsOpen = false;
		onChangeRoles?.();
	}

	// The capture key and the pedal take the test captures. While something is
	// open over the check, they are that dialog's. LiveViewport ignores them
	// while the check is open (its otherModalOpen).
	// The unit's key (Settings > Capture key), or both defaults: the cached copy
	// first, then the unit's, read again at mount (src/lib/capture-key-unit.ts).
	let chords = $state<readonly CaptureChord[]>(readChords());
	$effect(() => watchCaptureChords((c) => (chords = c)));
	// The whole assigned chord, modifiers included, as in the Refocus dialog.
	const isCaptureKey = (event: KeyboardEvent) =>
		ownsEvent(event, { chords, modalOpen: false, activeElement: document.activeElement });
	// Escape closes the check unless that press is the capture key: a pedal on
	// Escape takes the test captures and never closes it; with the pedal on
	// Ctrl+Escape, plain Escape still closes it. Nothing closes it while the
	// cameras work.
	const closesOnEscape = (event: KeyboardEvent) => !operating && !isCaptureKey(event);

	let viewEl = $state<HTMLElement | null>(null);

	function handleKeydown(event: KeyboardEvent) {
		// A press a nested dialog already consumed (Escape closing it) takes nothing.
		if (event.defaultPrevented) return;
		// Whatever is opened over the check has the keyboard: one rule for its
		// own dialogs and for the capture screen's.
		if (!viewEl || dialogsAbove(viewEl) > 0) return;
		if (!isCaptureKey(event)) return;
		event.preventDefault();
		if (!event.repeat && !operating) void takePictures();
	}

	onMount(() => {
		camerasApi
			.getCapabilities()
			.then((c) => {
				if (!destroyed) caps = c;
			})
			.catch((err) => console.error('[CameraCheck] Could not read the capabilities:', err));
		void readDevices();
	});

	onDestroy(() => {
		destroyed = true;
		revokeShots();
	});

	// The chips are a tight place: the camera symbol, its letter and the page
	// term; the full label rides in the title and the accessible name.
	function chipCamera(side: Side): string {
		return side === 'left' ? $m.badge_cam_right : $m.badge_cam_left;
	}
	function chipTerm(side: Side): string {
		return side === 'left' ? $m.page_term_even : $m.page_term_odd;
	}

	function sideLabel(side: Side): string {
		return side === 'left' ? $m.camcheck_left_page : $m.camcheck_right_page;
	}
</script>

<svelte:window onkeydown={handleKeydown} />

{#snippet zoomControl(which: 'both' | Side, value: number | null)}
	<div class="zc s-routes-live-preview-camera-check" data-zoom={which}>
		<button
			class="btn btn-secondary ck-icon-btn s-routes-live-preview-camera-check"
			data-dir="out"
			aria-label={$m.camcheck_zoom_out(which)}
			title={$m.camcheck_zoom_out(which)}
			disabled={zoomDisabled || value == null || value <= 0}
			onclick={() => (which === 'both' ? zoomBoth(-1) : zoomOne(which, -1))}>−</button
		>
		<span class="zc-num s-routes-live-preview-camera-check">
			<span
				class="zc-val s-routes-live-preview-camera-check"
				class:is-off={which === 'right' && stepsDiffer}
				aria-live="polite">{value ?? '—'}</span
			>
			{#if lastStep !== null}<span class="zc-of s-routes-live-preview-camera-check"
					>{$m.camcheck_zoom_of(lastStep)}</span
				>{/if}
		</span>
		<button
			class="btn btn-secondary ck-icon-btn s-routes-live-preview-camera-check"
			data-dir="in"
			aria-label={$m.camcheck_zoom_in(which)}
			title={$m.camcheck_zoom_in(which)}
			disabled={zoomDisabled || value == null || lastStep === null || value >= lastStep}
			onclick={() => (which === 'both' ? zoomBoth(1) : zoomOne(which, 1))}>+</button
		>
	</div>
{/snippet}

<div
	class="ck-view s-routes-live-preview-camera-check"
	bind:this={viewEl}
	data-camera-check
	role="dialog"
	aria-modal="true"
	aria-labelledby="ck-title"
	tabindex="-1"
	use:toBody
	use:trapFocus
	use:dismissible={{ onDismiss: close, escape: closesOnEscape, backdrop: false }}
>
	<div class="topbar s-routes-live-preview-camera-check">
		<div class="topbar-left s-routes-live-preview-camera-check">
			<div class="topbar-title s-routes-live-preview-camera-check">
				<span class="ck-name s-routes-live-preview-camera-check" id="ck-title"
					>{$m.camcheck_title}</span
				>
				{#if projectName || volumeName}
					<nav
						class="breadcrumb s-routes-live-preview-camera-check"
						aria-label={$m.tb_breadcrumb_nav}
					>
						{#if projectName}<span class="bc-item s-routes-live-preview-camera-check"
								>{projectName}</span
							>{/if}
						{#if projectName && volumeName}<span
								class="bc-item bc-sep s-routes-live-preview-camera-check"
								aria-hidden="true">/</span
							>{/if}
						{#if volumeName}<span class="bc-item bc-volume s-routes-live-preview-camera-check"
								>{volumeName}</span
							>{/if}
					</nav>
				{/if}
			</div>
		</div>

		<div
			class="ck-status s-routes-live-preview-camera-check"
			role="group"
			aria-label={$m.camcheck_details_title}
		>
			{#each SIDES as side (side)}
				{@const conn = reach(side)}
				<button
					class="cs-btn s-routes-live-preview-camera-check"
					data-chip={side}
					aria-label={$m.camcheck_chip_aria(side)}
					title={sideLabel(side)}
					onclick={() => (detailsOpen = true)}
				>
					<span
						class="cam-badge s-routes-live-preview-camera-check"
						class:ok={conn === 'ok' && !notAnswering(side)}
						class:err={conn === 'down' || notAnswering(side)}
					>
						{#if conn === 'ok' && !notAnswering(side)}
							<span
								class="material-symbols-outlined s-routes-live-preview-camera-check"
								aria-hidden="true">check_circle</span
							>
						{:else if conn === 'down' || notAnswering(side)}
							<span
								class="material-symbols-outlined s-routes-live-preview-camera-check"
								aria-hidden="true">error</span
							>
						{/if}
						<span class="s-routes-live-preview-camera-check"
							><span
								class="material-symbols-outlined cs-cam s-routes-live-preview-camera-check"
								aria-hidden="true">photo_camera</span
							>{chipCamera(side)} · {chipTerm(side)}</span
						>
						{#if conn === 'ok' && notAnswering(side)}
							<span class="s-routes-live-preview-camera-check">· {$m.camcheck_not_answering}</span>
						{:else if conn === 'ok' && deviceOf(side)?.model}
							<span class="cs-model s-routes-live-preview-camera-check"
								>· {deviceOf(side)?.model}</span
							>
						{:else if conn === 'down'}
							<span class="s-routes-live-preview-camera-check">· {$m.camcheck_not_reachable}</span>
						{/if}
						<span
							class="material-symbols-outlined cs-more s-routes-live-preview-camera-check"
							aria-hidden="true">expand_more</span
						>
					</span>
				</button>
			{/each}
		</div>

		<div class="topbar-right s-routes-live-preview-camera-check">
			<button
				class="btn-review s-routes-live-preview-camera-check"
				onclick={close}
				disabled={operating}
			>
				<span
					class="material-symbols-outlined s-routes-live-preview-camera-check"
					aria-hidden="true">arrow_back</span
				>
				<span class="s-routes-live-preview-camera-check">{$m.camcheck_back}</span>
			</button>
		</div>
	</div>

	<div class="sf s-routes-live-preview-camera-check">
		<div class="sf-body s-routes-live-preview-camera-check">
			<div class="sf-board s-routes-live-preview-camera-check">
				{#each SIDES as side, i (side)}
					{@const shot = shotOf(side)}
					<div
						class="sf-frame s-routes-live-preview-camera-check"
						class:empty={shot.status !== 'ok'}
						data-frame={side}
						data-stale={stale && shot.status === 'ok' ? '' : undefined}
						bind:clientWidth={panes.frameW[i]}
						bind:clientHeight={panes.frameH[i]}
					>
						{#if shot.status === 'ok' && shot.url}
							<img
								class="ck-img s-routes-live-preview-camera-check"
								src={shot.url}
								alt={sideLabel(side)}
								draggable="false"
								bind:naturalWidth={panes.naturalW[i]}
								bind:naturalHeight={panes.naturalH[i]}
								style={panes.imageStyle(i)}
							/>
						{:else if shot.status === 'busy'}
							<p class="empty-msg s-routes-live-preview-camera-check" role="status">
								<span
									class="img-viewer-spinner s-routes-live-preview-camera-check"
									aria-hidden="true"
								></span>{$m.camcheck_taking}
							</p>
						{:else if reach(side) === 'down'}
							<p class="empty-msg is-error s-routes-live-preview-camera-check">
								<span
									class="material-symbols-outlined s-routes-live-preview-camera-check"
									aria-hidden="true">error</span
								>{$m.camcheck_frame_unreachable}
							</p>
						{:else if shot.status === 'error'}
							<p class="empty-msg is-error s-routes-live-preview-camera-check" role="alert">
								<span
									class="material-symbols-outlined s-routes-live-preview-camera-check"
									aria-hidden="true">error</span
								>{$m.camcheck_test_failed(shot.detail)}
							</p>
						{:else}
							<p class="empty-msg s-routes-live-preview-camera-check">{$m.camcheck_no_capture}</p>
						{/if}
						<PageCameraLabel
							role={side}
							width={panes.frameW[i]}
							class={side === 'right' ? 'feed-label right' : 'feed-label'}
						/>
						{#if onRotateDegChange}
							<button
								class="float-btn ck-turn s-routes-live-preview-camera-check"
								data-turn
								aria-label={$m.camcheck_turn_aria(side)}
								title={$m.camcheck_turn_title}
								disabled={turnDisabled(side)}
								onclick={() => turn(side)}
							>
								<!-- The mock-up's "turn" icon: the app's icon font has none. -->
								<svg
									class="s-routes-live-preview-camera-check"
									width="22"
									height="22"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2"
									stroke-linecap="round"
									stroke-linejoin="round"
									aria-hidden="true"
								>
									<path class="s-routes-live-preview-camera-check" d="M4 12a8 8 0 1 0 2.3-5.6" />
									<path class="s-routes-live-preview-camera-check" d="M4 4v4h4" />
								</svg>
							</button>
						{/if}
						{#if shot.status === 'ok'}
							<button
								class="float-btn ck-full s-routes-live-preview-camera-check"
								aria-label={$m.camcheck_full_size_aria(side)}
								title={$m.vol_zoom_actual}
								onclick={() => (viewerOpen = true)}
								><span class="ck-glyph s-routes-live-preview-camera-check" aria-hidden="true"
									>1:1</span
								></button
							>
						{/if}
					</div>
				{/each}
			</div>

			<div class="ck-col s-routes-live-preview-camera-check">
				<p class="sf-small ck-correct s-routes-live-preview-camera-check">
					{$m.camcheck_right_page_hint}
				</p>
				{#if devicesFailed}
					<div class="action-notice is-error s-routes-live-preview-camera-check" role="alert">
						<span
							class="material-symbols-outlined s-routes-live-preview-camera-check"
							aria-hidden="true">error</span
						>
						<span class="action-notice-text s-routes-live-preview-camera-check"
							>{$m.camcheck_devices_failed}</span
						>
					</div>
				{/if}
				{#each unreachable as side (side)}
					<div class="action-notice is-error s-routes-live-preview-camera-check" role="alert">
						<span
							class="material-symbols-outlined s-routes-live-preview-camera-check"
							aria-hidden="true">error</span
						>
						<span class="action-notice-text s-routes-live-preview-camera-check"
							><strong class="s-routes-live-preview-camera-check"
								>{$m.camcheck_unreachable_title(side)}</strong
							>
							{$m.camcheck_unreachable_body}</span
						>
					</div>
				{/each}
				{#each silent as side (side)}
					<div
						class="action-notice is-error ck-silent s-routes-live-preview-camera-check"
						role="alert"
					>
						<span
							class="material-symbols-outlined s-routes-live-preview-camera-check"
							aria-hidden="true">error</span
						>
						<span class="action-notice-text s-routes-live-preview-camera-check"
							>{$m.lv_camera_not_answering($m.lv_camera_in_sentence({ role: side }))}</span
						>
						<button
							class="btn btn-secondary s-routes-live-preview-camera-check"
							onclick={() => power?.ask('reboot')}>{$m.config_reboot_label}</button
						>
					</div>
				{/each}
				{#if !hasPicture && !capturing && unreachable.length === 0}
					<div class="ck-result s-routes-live-preview-camera-check">
						<span
							class="material-symbols-outlined s-routes-live-preview-camera-check"
							aria-hidden="true">photo_camera</span
						>
						<span class="s-routes-live-preview-camera-check">{$m.camcheck_idle}</span>
					</div>
				{/if}

				{#if stepped && zoomControls}
					<section class="ck-sec s-routes-live-preview-camera-check">
						<span class="ck-label s-routes-live-preview-camera-check"
							>{linked ? $m.camcheck_zoom_both : $m.camcheck_zoom_each}</span
						>
						{#if linked}
							<div class="ck-row s-routes-live-preview-camera-check">
								{@render zoomControl('both', stepOf('left'))}
								<span class="ck-spacer s-routes-live-preview-camera-check"></span>
								<button
									class="btn btn-ghost s-routes-live-preview-camera-check"
									onclick={() => (linked = false)}
									disabled={operating}>{$m.camcheck_adjust_separately}</button
								>
							</div>
						{:else}
							<div class="zc-pair s-routes-live-preview-camera-check">
								{#each SIDES as side (side)}
									<div class="zc-cam s-routes-live-preview-camera-check">
										<span class="sf-small s-routes-live-preview-camera-check"
											>{sideLabel(side)}</span
										>
										{@render zoomControl(side, stepOf(side))}
									</div>
								{/each}
							</div>
							<div class="ck-row s-routes-live-preview-camera-check">
								{#if stepsDiffer}
									<button
										class="btn btn-secondary s-routes-live-preview-camera-check"
										onclick={match}
										disabled={zoomDisabled}>{$m.camcheck_match}</button
									>
								{/if}
								<button
									class="btn btn-ghost s-routes-live-preview-camera-check"
									onclick={together}
									disabled={stepsDiffer || operating}>{$m.camcheck_adjust_together}</button
								>
							</div>
						{/if}
						{#if !stepsKnown}
							<p class="sf-small s-routes-live-preview-camera-check">{$m.camcheck_zoom_first}</p>
						{/if}
						{#if zoomError}
							<p class="ck-error s-routes-live-preview-camera-check" role="alert">{zoomError}</p>
						{/if}
						{#if stale}
							<p class="ck-stale s-routes-live-preview-camera-check">
								<span
									class="material-symbols-outlined s-routes-live-preview-camera-check"
									aria-hidden="true">refresh</span
								>
								<span class="s-routes-live-preview-camera-check">{$m.camcheck_stale}</span>
							</p>
						{/if}
					</section>
				{:else if dslr}
					<section class="ck-sec s-routes-live-preview-camera-check">
						<span class="ck-label s-routes-live-preview-camera-check">{$m.camcheck_zoom}</span>
						{#if focals}
							<div class="fl-pair s-routes-live-preview-camera-check">
								{#each SIDES as side (side)}
									<div class="fl-cam s-routes-live-preview-camera-check">
										<span class="sf-small s-routes-live-preview-camera-check"
											>{sideLabel(side)}</span
										>
										<span
											class="fl-val s-routes-live-preview-camera-check"
											class:is-off={side === 'right' && focals.mismatch !== null}
											data-focal={side}
											>{$m.camcheck_focal_value(focals[side])}<span
												class="fl-unit s-routes-live-preview-camera-check">{$m.camcheck_mm}</span
											></span
										>
									</div>
								{/each}
							</div>
							{#if focals.mismatch}
								<div class="action-notice s-routes-live-preview-camera-check" role="status">
									<span
										class="material-symbols-outlined s-routes-live-preview-camera-check"
										aria-hidden="true">warning</span
									>
									<span class="action-notice-text s-routes-live-preview-camera-check"
										><strong class="s-routes-live-preview-camera-check"
											>{$m.camcheck_focal_differ_title}</strong
										>
										{$m.camcheck_focal_differ_body}</span
									>
								</div>
							{:else}
								<p class="sf-small s-routes-live-preview-camera-check">{$m.camcheck_focal_read}</p>
							{/if}
						{:else}
							<p class="sf-small s-routes-live-preview-camera-check">{$m.camcheck_focal_hint}</p>
						{/if}
					</section>
				{/if}

				<section class="ck-sec s-routes-live-preview-camera-check">
					<span class="ck-label s-routes-live-preview-camera-check">{$m.camcheck_focus}</span>
					<div class="ck-row ck-focus s-routes-live-preview-camera-check">
						<p class="sf-small s-routes-live-preview-camera-check">{$m.camcheck_focus_hint}</p>
						{#if dslr}
							<button
								class="btn btn-secondary s-routes-live-preview-camera-check"
								onclick={() => (refocusOpen = true)}
								disabled={operating}
							>
								<svg
									class="s-routes-live-preview-camera-check"
									width="18"
									height="18"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2"
									stroke-linecap="round"
									aria-hidden="true"
								>
									<path
										class="s-routes-live-preview-camera-check"
										d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3"
									/>
									<circle class="s-routes-live-preview-camera-check" cx="12" cy="12" r="3" />
								</svg>
								<span class="s-routes-live-preview-camera-check">{$m.focus_refocus}</span>
							</button>
						{/if}
					</div>
				</section>
			</div>
		</div>

		<div class="sf-foot s-routes-live-preview-camera-check">
			<span class="sf-small s-routes-live-preview-camera-check">{$m.camcheck_discarded}</span>
			<span class="ck-spacer s-routes-live-preview-camera-check"></span>
			{#if onChangeRoles}
				<button
					class="btn btn-ghost s-routes-live-preview-camera-check"
					onclick={changeRoles}
					disabled={operating}>{$m.camwhich_open}</button
				>
			{/if}
			<button
				class="btn btn-primary s-routes-live-preview-camera-check"
				onclick={takePictures}
				disabled={operating}
			>
				<span
					class="material-symbols-outlined s-routes-live-preview-camera-check"
					aria-hidden="true">photo_camera</span
				>
				<span class="s-routes-live-preview-camera-check">{$m.camcheck_take}</span>
			</button>
		</div>
	</div>

	{#if alignmentOpen}
		<AlignmentCardDialog
			mode="check"
			canRecord={canRecordAlignment}
			{leftIndex}
			captureGate={gate}
			returnTo={() => alignmentButton}
			onClose={() => (alignmentOpen = false)}
		/>
	{/if}

	{#if viewerOpen}
		<CameraCheckViewer
			left={shotOf('left').status === 'ok' ? (shotOf('left').url ?? null) : null}
			right={shotOf('right').status === 'ok' ? (shotOf('right').url ?? null) : null}
			leftRotation={rotationOf('left')}
			rightRotation={rotationOf('right')}
			onClose={() => (viewerOpen = false)}
		/>
	{/if}

	{#if detailsOpen}
		<div
			class="modal-backdrop s-routes-live-preview-camera-check"
			use:dismissible={{ onDismiss: () => (detailsOpen = false) }}
		>
			<div
				class="modal-card cd-card dialog-fit s-routes-live-preview-camera-check"
				role="dialog"
				aria-modal="true"
				tabindex="-1"
				aria-labelledby="cd-title"
				use:trapFocus
			>
				<h3 class="modal-title s-routes-live-preview-camera-check" id="cd-title">
					{$m.camcheck_details_title}
				</h3>
				<div class="cd-grid s-routes-live-preview-camera-check">
					{#each SIDES as side (side)}
						{@const device = deviceOf(side)}
						{@const conn = reach(side)}
						<div class="cd-cam s-routes-live-preview-camera-check" data-details={side}>
							<span class="ck-label s-routes-live-preview-camera-check"
								>{$m.camcheck_details_camera(side)}</span
							>
							<dl class="s-routes-live-preview-camera-check">
								<dt class="s-routes-live-preview-camera-check">{$m.camcheck_connection}</dt>
								<dd class="s-routes-live-preview-camera-check" class:is-error={conn === 'down'}>
									{conn === 'ok'
										? $m.camcheck_connected
										: conn === 'down'
											? $m.camcheck_cannot_reach
											: '—'}
								</dd>
								<dt class="s-routes-live-preview-camera-check">{$m.camcheck_model}</dt>
								<dd class="s-routes-live-preview-camera-check">{device?.model || '—'}</dd>
								<ExposureDetails {device} />
							</dl>
						</div>
					{/each}
				</div>
				<div class="modal-actions s-routes-live-preview-camera-check">
					<button
						class="modal-btn change s-routes-live-preview-camera-check"
						bind:this={alignmentButton}
						onclick={() => (alignmentOpen = true)}
						disabled={operating}>{$m.align_check_open}</button
					>
					{#if onChangeRoles}
						<button
							class="modal-btn change s-routes-live-preview-camera-check"
							onclick={changeRoles}
							disabled={operating}>{$m.camwhich_open}</button
						>
					{/if}
					<button
						class="modal-btn cancel s-routes-live-preview-camera-check"
						onclick={() => (detailsOpen = false)}>{$m.common_close}</button
					>
				</div>
			</div>
		</div>
	{/if}
</div>

{#if refocusOpen}
	<RefocusModal {leftIndex} onClose={closeRefocus} captureGate={gate} />
{/if}

<!-- "Restart the unit" for a camera that is not answering (NEH-418). -->
<PowerControl bind:this={power} />
