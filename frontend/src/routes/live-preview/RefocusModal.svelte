<script lang="ts">
	// The focus check of a two-DSLR unit (NEH-339), in three stages of one
	// dialog. The capture screen opens it with "Refocus", and by itself when a
	// session starts or resumes after a break (src/lib/focus-check.ts).
	//
	// 1. Autofocus: the operator switches the light on, puts a page with text
	//    under the cameras and slides both lens switches to AF. Each camera's
	//    focus mode, from GET /cameras/dslr/{n}/settings, is read again every
	//    FOCUS_POLL_MS, with a tick for each camera that reads AF. "Next"
	//    never waits for it.
	// 2. Test pictures: POST /cameras/test-capture/{n}?focus_check=true for
	//    both cameras at once, from the button or from the capture key and the
	//    pedal (the chords LiveViewport uses, src/lib/capture-key.ts). The
	//    backend answers within about 20 s; a 504 means the camera did not
	//    fire, which on AF means it found no focus. The backend never stores
	//    these pictures; here they live as object URLs, revoked when replaced
	//    and when the dialog closes. The pair opens at 1:1 on the centre,
	//    under one shared zoom and pan (src/lib/pair-pan-zoom.svelte.ts, as in
	//    ImageViewerModal). Each picture shows its focal length when the
	//    backend sends one, and two different ones get a line saying so
	//    (focalMismatch, shared with the camera check).
	// 3. Manual focus: both switches back to MF, the focus ring untouched.
	//    "Continue" waits until both cameras read MF (REQUIRE_MF_READING); a
	//    camera whose reading has failed CONTINUE_ANYWAY_AFTER times in a row
	//    gets "Continue anyway", so a failed read never holds the unit.
	//
	// On the first and last stages the capture key and the pedal do nothing:
	// the key is taken from the focused button too. No reading is taken on
	// the test-pictures stage, so none while a test capture runs. Nothing
	// closes the dialog while one runs; otherwise "Skip" and Escape close it,
	// as dismissed.
	//
	// At the unit's 800x480 screen the test-pictures stage fills the dialog's
	// height without scrolling: the panes take what the rest leaves, the
	// status row keeps its height whether it shows anything, and the steps
	// fold behind "Show steps" once a pair has answered
	// (RefocusModal.fit.svelte.test.ts).
	//
	// The test captures take the capture screen's one gate (`captureGate`,
	// src/lib/capture-check.ts) for their requests, and send nothing while
	// anything else holds it (NEH-381).
	//
	// Version: 0.5.0

	import { onDestroy, untrack } from 'svelte';
	import { camerasApi } from '$lib/api';
	import { m } from '$lib/i18n';
	import { describeFocusMode, type FocusModeKind } from '$lib/focus-mode';
	import { describeCaptureFailure } from '$lib/capture-outcome';
	import { ownsEvent, readChords, type CaptureChord } from '$lib/capture-key';
	import { watchCaptureChords } from '$lib/capture-key-unit';
	import {
		CONTINUE_ANYWAY_AFTER,
		FOCUS_POLL_MS,
		REQUIRE_MF_READING,
		canContinue,
		focalMismatch as mismatchOf,
		mfWarning,
		nextFailedReadings
	} from '$lib/focus-check';
	import { dialogsAbove, dismissible, toBody, trapFocus } from '$lib/dialog';
	import { PairPanZoom } from '$lib/pair-pan-zoom.svelte';
	import { createCaptureGate, type CaptureGate } from '$lib/capture-check';

	let {
		leftIndex = 0,
		onClose,
		onFocal,
		requireMfReading = REQUIRE_MF_READING,
		captureGate
	}: {
		// The camera that takes the left page: 1 when the viewport is swapped.
		leftIndex?: number;
		// A camera test starts on `cam`: the screen clears that body's focal
		// length and returns what records the test's reading for it (NEH-514).
		onFocal?: (cam: number) => (mm: number | null) => void;
		onClose: (outcome: 'completed' | 'dismissed') => void;
		requireMfReading?: boolean;
		// The capture screen's one gate; without it the dialog has one of its own.
		captureGate?: CaptureGate;
	} = $props();

	const gate: CaptureGate = untrack(() => captureGate) ?? createCaptureGate();

	type Side = 'left' | 'right';
	const SIDES: Side[] = ['left', 'right'];
	const STAGES = 3;

	function cameraOf(side: Side): number {
		return side === 'left' ? leftIndex : 1 - leftIndex;
	}

	let stage = $state<0 | 1 | 2>(0);
	let destroyed = false;

	// ---------------------------------------------------------------------------
	// Focus-mode readings, by camera index
	// ---------------------------------------------------------------------------
	let modes = $state<Record<number, FocusModeKind>>({ 0: 'unknown', 1: 'unknown' });
	// Failed readings in a row (no answer, or an answer without a mode).
	let failures = $state<Record<number, number>>({ 0: 0, 1: 0 });
	let readings = $derived({ left: modes[cameraOf('left')], right: modes[cameraOf('right')] });
	let warning = $derived(stage === 2 ? mfWarning(readings) : null);
	let continueAllowed = $derived(canContinue(readings, requireMfReading));
	let continueAnyway = $derived(
		stage === 2 &&
			!continueAllowed &&
			(failures[0] >= CONTINUE_ANYWAY_AFTER || failures[1] >= CONTINUE_ANYWAY_AFTER)
	);
	// The mode each stage asks for: a tick for each camera that reads it.
	let wanted = $derived<FocusModeKind | null>(stage === 0 ? 'auto' : stage === 2 ? 'manual' : null);

	// At most one settings request per camera is in flight; a poll tick for a
	// camera that is still waiting starts nothing. The token names the request
	// whose answer may be recorded: invalidating a camera clears it, so that
	// an answer sent before then is dropped.
	const inFlight: Record<number, number | null> = { 0: null, 1: null };
	let requestToken = 0;

	function setReading(cam: number, kind: FocusModeKind) {
		modes = { ...modes, [cam]: kind };
		failures = { ...failures, [cam]: nextFailedReadings(failures[cam], kind) };
	}

	function readModes() {
		for (const cam of [0, 1]) {
			if (inFlight[cam] !== null) continue;
			const token = ++requestToken;
			inFlight[cam] = token;
			const settled = () => {
				if (destroyed || inFlight[cam] !== token) return false;
				inFlight[cam] = null;
				return true;
			};
			camerasApi
				.getDSLRSettings(cam)
				.then((s) => {
					if (settled()) setReading(cam, describeFocusMode(s.focus_mode));
				})
				.catch(() => {
					// A camera that does not answer has no reading.
					if (settled()) setReading(cam, 'unknown');
				});
		}
	}

	// Entering the MF stage: what was read before may predate a lens switch, so
	// no reading carries over and no answer already on its way is recorded.
	function forgetReadings() {
		modes = { 0: 'unknown', 1: 'unknown' };
		failures = { 0: 0, 1: 0 };
		inFlight[0] = null;
		inFlight[1] = null;
	}

	// ---------------------------------------------------------------------------
	// Test pictures, by camera index
	// ---------------------------------------------------------------------------
	type Shot = {
		status: 'idle' | 'busy' | 'ok' | 'error';
		url?: string;
		focal?: number | null;
		// 'no-focus' for a 504; otherwise the catalogue's detail, when there is one.
		failure?: 'no-focus' | { detail?: string };
	};
	let shots = $state<Record<number, Shot>>({ 0: { status: 'idle' }, 1: { status: 'idle' } });
	let capturing = $derived(shots[0].status === 'busy' || shots[1].status === 'busy');
	// A picture has actually arrived, from either camera.
	let hasPicture = $derived(shots[0].status === 'ok' || shots[1].status === 'ok');
	let elapsed = $state(0);
	let elapsedTimer: ReturnType<typeof setInterval> | null = null;

	// Both focal lengths known and different: the two lenses are zoomed apart.
	let focalMismatch = $derived.by(() => {
		const left = shots[cameraOf('left')];
		const right = shots[cameraOf('right')];
		if (left.status !== 'ok' || right.status !== 'ok') return null;
		return mismatchOf(left.focal, right.focal);
	});

	// A pair has answered, with a picture or a failure from each camera.
	let answered = $derived(!capturing && (shots[0].status !== 'idle' || shots[1].status !== 'idle'));
	// Once a pair has answered, the steps fold behind "Show steps", so that a
	// picture or a failure message gets the room.
	let stepsExpanded = $state(false);
	let stepsShown = $derived(stage !== 1 || !answered || stepsExpanded);

	// The "could not focus" list never gets cut off. With the steps shown over
	// it, the panes keep the height the list needs and the body scrolls: the
	// only state of this stage in which it does.
	let listH = $state<number[]>([0, 0]);
	let holdForList = $derived(
		stage === 1 && stepsShown && [0, 1].some((i) => shotOf(i).failure === 'no-focus')
	);
	// The focal-length row under each frame: .rf-focal-row, 18px and a 2px margin.
	const FOCAL_ROW = 20;
	// 8px above and below the list, inside the frame.
	let holdHeight = $derived(Math.ceil(Math.max(listH[0], listH[1])) + 16);

	// The readings run on the AF and MF stages only, so never during a capture.
	$effect(() => {
		if (stage === 1 || capturing) return;
		untrack(readModes);
		const timer = setInterval(readModes, FOCUS_POLL_MS);
		return () => clearInterval(timer);
	});

	function stopElapsed() {
		if (elapsedTimer) clearInterval(elapsedTimer);
		elapsedTimer = null;
	}

	function revokeShots() {
		for (const cam of [0, 1]) {
			const url = shots[cam].url;
			if (url) URL.revokeObjectURL(url);
		}
	}

	function failureOf(err: unknown): Shot['failure'] {
		const status =
			typeof err === 'object' && err !== null ? (err as { status?: unknown }).status : undefined;
		if (status === 504) return 'no-focus';
		const outcome = describeCaptureFailure(err, $m);
		return { detail: outcome.kind === 'error' ? outcome.detail : undefined };
	}

	async function takePictures() {
		if (capturing) return;
		const release = gate.acquire('test');
		if (!release) return;
		try {
			await testCaptures();
		} finally {
			release();
		}
	}

	async function testCaptures() {
		const focal = [onFocal?.(0), onFocal?.(1)];
		revokeShots();
		shots = { 0: { status: 'busy' }, 1: { status: 'busy' } };
		pz.reset();
		wantOneToOne = true;
		stepsExpanded = false;
		elapsed = 0;
		stopElapsed();
		elapsedTimer = setInterval(() => (elapsed += 1), 1000);
		// Both requests go out before either is awaited.
		await Promise.all(
			[0, 1].map(async (cam) => {
				try {
					const result = await camerasApi.testCapture(cam, { focusCheck: true });
					if (destroyed) return;
					focal[cam]?.(result.focalLength ?? null);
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
					console.error('[RefocusModal] Test capture failed:', cam, err);
					shots = { ...shots, [cam]: { status: 'error', failure: failureOf(err) } };
				}
			})
		);
		stopElapsed();
	}

	// The capture key and the pedal: on the test-pictures stage they take the
	// pair; on the others they do nothing. Either way the key is taken from
	// the focused button. LiveViewport ignores it while this dialog is open
	// (its otherModalOpen), so it never starts a real capture. Under a dialog
	// opened over this one (the set-up step, NEH-343) they do nothing here and
	// the key is left to that dialog (dialogsAbove, src/lib/dialog.ts).
	// The unit's key (Settings > Capture key), or both defaults: the cached copy
	// first, then the unit's, read again at mount (src/lib/capture-key-unit.ts).
	let chords = $state<readonly CaptureChord[]>(readChords());
	$effect(() => watchCaptureChords((c) => (chords = c)));
	let backdropEl = $state<HTMLElement | null>(null);
	const isCaptureKey = (event: KeyboardEvent) =>
		ownsEvent(event, { chords, modalOpen: false, activeElement: document.activeElement });
	// Escape closes the dialog unless that press is the capture key, the whole
	// chord with its modifiers: a pedal on Escape takes the test pair where
	// that is the stage's action and never closes the dialog; with the pedal on
	// Ctrl+Escape, plain Escape still closes it.
	const closesOnEscape = (event: KeyboardEvent) => !capturing && !isCaptureKey(event);

	function handleKeydown(event: KeyboardEvent) {
		if (!backdropEl || dialogsAbove(backdropEl) > 0) return;
		if (!isCaptureKey(event)) return;
		event.preventDefault();
		if (stage === 1 && !event.repeat && !capturing) void takePictures();
	}

	// ---------------------------------------------------------------------------
	// Shared pan and zoom over the pair, by pane (0 left, 1 right)
	// ---------------------------------------------------------------------------
	const pz = new PairPanZoom((i) => shotOf(i).status === 'ok');
	// Set by each new pair: once every picture of it is measured, the zoom goes
	// to 1:1 on the centre.
	let wantOneToOne = $state(false);

	function shotOf(pane: number): Shot {
		return shots[cameraOf(SIDES[pane])];
	}

	$effect(() => {
		if (!wantOneToOne || capturing) return;
		const shown = [0, 1].filter((i) => shotOf(i).status === 'ok');
		if (shown.length === 0) {
			wantOneToOne = false;
			return;
		}
		if (!pz.measured(shown)) return;
		pz.centreOneToOne();
		wantOneToOne = false;
	});

	// ---------------------------------------------------------------------------
	// Stages and closing
	// ---------------------------------------------------------------------------
	function next() {
		if (capturing || stage === 2) return;
		if (stage === 1) forgetReadings();
		stage = (stage + 1) as 0 | 1 | 2;
	}

	function back() {
		if (capturing || stage === 0) return;
		stage = (stage - 1) as 0 | 1 | 2;
	}

	function dismiss() {
		if (capturing) return;
		onClose('dismissed');
	}

	function complete(anyway = false) {
		if (capturing || (!continueAllowed && !(anyway && continueAnyway))) return;
		onClose('completed');
	}

	function modeLabel(kind: FocusModeKind): string {
		return kind === 'manual'
			? $m.focus_mode_manual
			: kind === 'auto'
				? $m.focus_mode_auto
				: $m.focus_mode_unknown;
	}

	onDestroy(() => {
		destroyed = true;
		stopElapsed();
		revokeShots();
	});
</script>

<svelte:window onkeydown={handleKeydown} />

<!-- A lens barrel from the side, with the AF / MF switch; the knob sits at
     the position the stage asks for. The step's own text says the same. -->
{#snippet lensDrawing(position: 'af' | 'mf')}
	<svg
		class="rf-lens s-routes-live-preview-refocus-modal"
		width="150"
		height="80"
		viewBox="0 0 120 64"
		fill="none"
		stroke="currentColor"
		stroke-width="1.5"
		aria-hidden="true"
	>
		<rect
			class="s-routes-live-preview-refocus-modal"
			x="2"
			y="24"
			width="10"
			height="24"
			rx="1.5"
		/>
		<rect
			class="s-routes-live-preview-refocus-modal"
			x="12"
			y="20"
			width="104"
			height="32"
			rx="4"
		/>
		<line class="s-routes-live-preview-refocus-modal" x1="34" y1="20" x2="34" y2="52" />
		<line class="s-routes-live-preview-refocus-modal" x1="58" y1="20" x2="58" y2="52" />
		{#each [38, 42, 46, 50, 54] as x (x)}<line
				class="s-routes-live-preview-refocus-modal"
				x1={x}
				y1="22"
				x2={x}
				y2="50"
				stroke-width="0.75"
			/>{/each}
		<rect class="s-routes-live-preview-refocus-modal" x="70" y="4" width="40" height="14" rx="3" />
		<rect
			class="rf-lens-knob s-routes-live-preview-refocus-modal"
			x={position === 'af' ? 72 : 91}
			y="6"
			width="17"
			height="10"
			rx="2"
			fill="currentColor"
			stroke="none"
		/>
		<text
			class="s-routes-live-preview-refocus-modal"
			x="80.5"
			y="30"
			text-anchor="middle"
			font-size="9"
			fill="currentColor"
			stroke="none"
			class:rf-lens-on={position === 'af'}>AF</text
		>
		<text
			class="s-routes-live-preview-refocus-modal"
			x="99.5"
			y="30"
			text-anchor="middle"
			font-size="9"
			fill="currentColor"
			stroke="none"
			class:rf-lens-on={position === 'mf'}>MF</text
		>
	</svg>
{/snippet}

{#snippet readingList()}
	<dl class="rf-readings s-routes-live-preview-refocus-modal">
		{#each SIDES as side (side)}
			<div class="rf-reading s-routes-live-preview-refocus-modal" data-reading={side}>
				<dt class="s-routes-live-preview-refocus-modal">
					{side === 'left' ? $m.focus_camera_left : $m.focus_camera_right}
				</dt>
				<dd
					class="rf-reading-value s-routes-live-preview-refocus-modal"
					class:rf-reading-warn={stage === 2 && readings[side] === 'auto'}
				>
					{modeLabel(readings[side])}
				</dd>
				{#if wanted && readings[side] === wanted}
					<span
						class="material-symbols-outlined icon-sm rf-tick s-routes-live-preview-refocus-modal"
						aria-hidden="true">check_circle</span
					>
				{/if}
			</div>
		{/each}
	</dl>
{/snippet}

{#snippet stepList(items: string[])}
	<ol class="rf-steps s-routes-live-preview-refocus-modal">
		{#each items as item (item)}<li class="s-routes-live-preview-refocus-modal">{item}</li>{/each}
	</ol>
{/snippet}

<div
	class="img-viewer-backdrop s-routes-live-preview-refocus-modal"
	bind:this={backdropEl}
	use:toBody
	use:dismissible={{ onDismiss: dismiss, escape: closesOnEscape, backdrop: false }}
>
	<div
		class="img-viewer-content rf-card s-routes-live-preview-refocus-modal"
		class:rf-card-pictures={stage === 1}
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		aria-labelledby="rf-title"
		use:trapFocus
	>
		<div class="img-viewer-header s-routes-live-preview-refocus-modal">
			<span class="img-viewer-title s-routes-live-preview-refocus-modal" id="rf-title"
				>{$m.focus_title}</span
			>
			<span class="rf-step s-routes-live-preview-refocus-modal"
				>{$m.focus_step(stage + 1, STAGES)}</span
			>
		</div>

		<div class="rf-body s-routes-live-preview-refocus-modal">
			{#if stage === 0 || stage === 2}
				<h2 class="rf-stage-title s-routes-live-preview-refocus-modal">
					{stage === 0 ? $m.focus_af_title : $m.focus_mf_title}
				</h2>
				<div class="rf-instructions s-routes-live-preview-refocus-modal">
					{@render stepList(
						stage === 0
							? [$m.focus_af_step_light, $m.focus_af_step_switch, $m.focus_af_step_tick]
							: [$m.focus_mf_step_switch, $m.focus_mf_step_ring, $m.focus_mf_step_tick]
					)}
					{@render lensDrawing(stage === 0 ? 'af' : 'mf')}
				</div>
				{@render readingList()}
				{#if warning}
					<p class="rf-warning s-routes-live-preview-refocus-modal" role="alert">
						<span
							class="material-symbols-outlined icon-sm s-routes-live-preview-refocus-modal"
							aria-hidden="true">warning</span
						>
						<span class="s-routes-live-preview-refocus-modal">{$m.focus_mf_warning(warning)}</span>
					</p>
				{/if}
				{#if stage === 2 && !continueAllowed}
					<p class="rf-note s-routes-live-preview-refocus-modal">{$m.focus_mf_required}</p>
				{/if}
			{:else}
				<div class="rf-title-row s-routes-live-preview-refocus-modal">
					<h2 class="rf-stage-title s-routes-live-preview-refocus-modal">{$m.focus_test_title}</h2>
					<span class="rf-spacer s-routes-live-preview-refocus-modal"></span>
					{#if answered}
						<button
							class="btn btn-ghost rf-steps-toggle s-routes-live-preview-refocus-modal"
							onclick={() => (stepsExpanded = !stepsExpanded)}
							aria-expanded={stepsExpanded}
						>
							{stepsExpanded ? $m.focus_steps_hide : $m.focus_steps_show}
						</button>
					{/if}
					{#if hasPicture}
						<button
							class="btn btn-secondary rf-icon-btn s-routes-live-preview-refocus-modal"
							onclick={() => pz.fit()}
							title={$m.vol_fit_screen}
							aria-label={$m.vol_fit_screen_aria}
						>
							<span
								class="material-symbols-outlined icon-sm s-routes-live-preview-refocus-modal"
								aria-hidden="true">fit_screen</span
							>
						</button>
						<button
							class="btn btn-secondary rf-icon-btn s-routes-live-preview-refocus-modal"
							onclick={() => pz.oneToOne()}
							title={$m.vol_zoom_actual}
							aria-label={$m.vol_zoom_actual_aria}
						>
							<span class="rf-glyph s-routes-live-preview-refocus-modal" aria-hidden="true"
								>1:1</span
							>
						</button>
						<button
							class="btn btn-secondary rf-icon-btn s-routes-live-preview-refocus-modal"
							onclick={() => pz.step(-1)}
							title={$m.lv_zoom_out}
							aria-label={$m.lv_zoom_out}
						>
							<span class="rf-glyph s-routes-live-preview-refocus-modal" aria-hidden="true">−</span>
						</button>
						<button
							class="btn btn-secondary rf-icon-btn s-routes-live-preview-refocus-modal"
							onclick={() => pz.step(1)}
							title={$m.lv_zoom_in}
							aria-label={$m.lv_zoom_in}
						>
							<span class="rf-glyph s-routes-live-preview-refocus-modal" aria-hidden="true">+</span>
						</button>
					{/if}
				</div>
				{#if stepsShown}
					<div class="rf-instructions s-routes-live-preview-refocus-modal">
						{@render stepList([
							$m.focus_test_step_hold,
							$m.focus_test_step_take,
							$m.focus_test_step_zoom,
							$m.focus_test_step_again
						])}
					</div>
					<p class="rf-note s-routes-live-preview-refocus-modal">{$m.focus_test_not_saved}</p>
				{/if}
				<!-- One row whose height never changes: the elapsed time while the
             cameras work, the zoom mismatch afterwards, or nothing. -->
				<div class="rf-status-row s-routes-live-preview-refocus-modal">
					{#if capturing}
						<p class="rf-status s-routes-live-preview-refocus-modal" role="status">
							<span class="img-viewer-spinner s-routes-live-preview-refocus-modal"
							></span>{$m.focus_taking(elapsed)}
						</p>
					{:else if focalMismatch}
						<p class="rf-focal-mismatch s-routes-live-preview-refocus-modal" role="status">
							{$m.focus_focal_mismatch(focalMismatch.left, focalMismatch.right)}
						</p>
					{/if}
				</div>
				<div
					class="rf-panes s-routes-live-preview-refocus-modal"
					class:rf-panes-hold={holdForList}
					style={holdForList ? `height: ${holdHeight + FOCAL_ROW}px` : undefined}
				>
					{#each SIDES as side, i (side)}
						{@const shot = shotOf(i)}
						<div class="rf-pane s-routes-live-preview-refocus-modal" data-pane={side}>
							<!-- svelte-ignore a11y_no_static_element_interactions -->
							<div
								class="img-viewer-frame rf-frame s-routes-live-preview-refocus-modal"
								class:rf-pannable={shot.status === 'ok'}
								class:dragging={pz.dragIndex === i}
								bind:clientWidth={pz.frameW[i]}
								bind:clientHeight={pz.frameH[i]}
								onpointerdown={(e) => pz.pointerDown(e, i)}
								onpointermove={(e) => pz.pointerMove(e, i)}
								onpointerup={(e) => pz.endDrag(e)}
								onpointercancel={(e) => pz.endDrag(e)}
								onlostpointercapture={(e) => pz.endDrag(e)}
							>
								<!-- `side` is the role: `left` is the right camera's even/verso page. -->
								<span
									class="img-viewer-badge rf-badge s-routes-live-preview-refocus-modal"
									aria-hidden="true"
									title={side === 'left' ? $m.cam_page_even : $m.cam_page_odd}
								>
									<span
										class="material-symbols-outlined badge-cam s-routes-live-preview-refocus-modal"
										aria-hidden="true">photo_camera</span
									><span class="badge-letter s-routes-live-preview-refocus-modal"
										>{side === 'left' ? $m.badge_cam_right : $m.badge_cam_left}</span
									><span class="page-term badge-term s-routes-live-preview-refocus-modal"
										>{side === 'left' ? $m.page_term_even : $m.page_term_odd}</span
									>
								</span>
								{#if shot.status === 'ok' && shot.url}
									<img
										src={shot.url}
										alt={side === 'left' ? $m.focus_camera_left : $m.focus_camera_right}
										class="img-viewer-img s-routes-live-preview-refocus-modal"
										draggable="false"
										bind:naturalWidth={pz.naturalW[i]}
										bind:naturalHeight={pz.naturalH[i]}
										style={pz.imageStyle(i)}
									/>
								{:else if shot.status === 'busy'}
									<span
										class="img-viewer-spinner s-routes-live-preview-refocus-modal"
										aria-hidden="true"
									></span>
								{:else if shot.status === 'error'}
									{#if shot.failure === 'no-focus'}
										<!-- The checks as a list, in the pane: at 800x480 the pane
                         has room for it once the steps have folded. -->
										<div
											class="rf-pane-error rf-no-focus s-routes-live-preview-refocus-modal"
											role="alert"
											bind:offsetHeight={listH[i]}
										>
											<p class="s-routes-live-preview-refocus-modal">{$m.focus_no_focus_lead}</p>
											<ul class="s-routes-live-preview-refocus-modal">
												<li class="s-routes-live-preview-refocus-modal">{$m.focus_no_focus_cap}</li>
												<li class="s-routes-live-preview-refocus-modal">
													{$m.focus_no_focus_light}
												</li>
												<li class="s-routes-live-preview-refocus-modal">
													{$m.focus_no_focus_glass}
												</li>
												<li class="s-routes-live-preview-refocus-modal">
													{$m.focus_no_focus_page}
												</li>
											</ul>
											<p class="s-routes-live-preview-refocus-modal">{$m.focus_no_focus_again}</p>
										</div>
									{:else}
										<p class="rf-pane-error s-routes-live-preview-refocus-modal" role="alert">
											{$m.focus_test_failed(shot.failure?.detail)}
										</p>
									{/if}
								{:else}
									<p class="rf-pane-empty s-routes-live-preview-refocus-modal">
										{$m.focus_test_empty}
									</p>
								{/if}
							</div>
							<p class="rf-focal-row s-routes-live-preview-refocus-modal">
								{#if shot.status === 'ok' && shot.focal != null}<span
										class="rf-focal s-routes-live-preview-refocus-modal"
										>{$m.focus_focal(shot.focal)}</span
									>{/if}
							</p>
						</div>
					{/each}
				</div>
			{/if}
		</div>

		<div class="img-viewer-footer s-routes-live-preview-refocus-modal">
			<button
				class="btn btn-ghost s-routes-live-preview-refocus-modal"
				onclick={dismiss}
				disabled={capturing}>{$m.focus_skip}</button
			>
			<span class="rf-spacer s-routes-live-preview-refocus-modal"></span>
			{#if stage > 0}
				<button
					class="btn btn-secondary s-routes-live-preview-refocus-modal"
					onclick={back}
					disabled={capturing}>{$m.focus_back}</button
				>
			{/if}
			{#if stage === 1}
				<button
					class={[
						hasPicture ? 'btn btn-secondary' : 'btn btn-primary',
						's-routes-live-preview-refocus-modal'
					]}
					onclick={takePictures}
					disabled={capturing}
				>
					{hasPicture ? $m.focus_take_again : $m.focus_take}
				</button>
			{/if}
			{#if stage < 2}
				<button
					class={[
						stage === 1 && !hasPicture ? 'btn btn-secondary' : 'btn btn-primary',
						's-routes-live-preview-refocus-modal'
					]}
					onclick={next}
					disabled={capturing}>{$m.focus_next}</button
				>
			{:else}
				{#if continueAnyway}
					<button
						class="btn btn-secondary s-routes-live-preview-refocus-modal"
						onclick={() => complete(true)}>{$m.focus_continue_anyway}</button
					>
				{/if}
				<button
					class="btn btn-primary s-routes-live-preview-refocus-modal"
					onclick={() => complete()}
					disabled={!continueAllowed}>{$m.focus_continue}</button
				>
			{/if}
		</div>
	</div>
</div>
