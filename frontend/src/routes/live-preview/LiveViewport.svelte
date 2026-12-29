<script lang="ts">
	// The capture page's central area: the live preview of one or two cameras,
	// the framing guides and grid, the capture button and capture key, and the
	// grid settings modal.
	//
	// In single-camera mode one pane shows camera 0, the camera that is
	// previewed and captured; the swap state orders the two cameras of a pair
	// only, and has no effect until dual mode again.
	//
	// In the page's set-up view (`setupView`, no volume chosen, NEH-351) the
	// previews and their controls work, and there is no capture button; the
	// capture key takes no capture (`captureReady` is false without a volume).
	//
	// This file holds the props, the viewport's geometry, the guides, the
	// capture button's row, and every effect and lifecycle hook of the
	// viewport, in the order they run. What the panes show and how they are
	// fed is live-viewport-feed.svelte.ts; the capture, "Retake the last
	// opening", the capture key and their guards are
	// live-viewport-capture.svelte.ts. The markup of a pane is
	// LiveViewportPane, of the banners LiveViewportBanners, of the floating
	// controls LiveViewportControls, and of the grid settings
	// LiveViewportGridDialog.
	//
	// Version: 0.5.2

	import { onMount, onDestroy, untrack } from 'svelte';
	import { m } from '$lib/i18n';
	import { browser } from '$app/environment';
	import type { CameraDevice } from '$lib/api';
	import { wbSamplingStore } from '$lib/stores/wbSampling';
	import {
		viewportAspect as computeViewportAspect,
		fitBox,
		frameAspect,
		panelGrowFactor
	} from '$lib/viewport-aspect';
	import { readChords, type CaptureChord } from '$lib/capture-key';
	import { watchCaptureChords } from '$lib/capture-key-unit';
	import type { CaptureGate, Reconciler } from '$lib/capture-check';
	import type { CaptureAllowance } from '$lib/alignment';
	import { powerControlOpen } from '$lib/stores/power';
	import PowerControl from '$lib/components/PowerControl.svelte';
	import CameraReading from './CameraReading.svelte';
	import ExposureLine from './ExposureLine.svelte';
	import LiveViewportBanners from './LiveViewportBanners.svelte';
	import LiveViewportControls from './LiveViewportControls.svelte';
	import LiveViewportGridDialog from './LiveViewportGridDialog.svelte';
	import LiveViewportPane from './LiveViewportPane.svelte';
	import { createPreviewFeed } from './live-viewport-feed.svelte';
	import { createViewportCapture } from './live-viewport-capture.svelte';

	let {
		layout,
		shortReadings = false,
		focals = {},
		onZoomReady,
		onCameraSettings,
		onCameraCheck,
		cameraMode,
		projectId,
		projectName,
		volumeId,
		onCaptureDone,
		devices = [],
		rotateDeg = {},
		onRotateDegChange,
		otherModalOpen = false,
		needsStem = false,
		stemFormHref = '',
		stemNote = '',
		onStemRefused,
		onCaptureRefused,
		askCaptureAnyway,
		visitNow,
		swapped = $bindable(false),
		pageCaptures = 0,
		pageCapturing = false,
		onRefocus,
		// Write-only: an effect below reports the viewport's capture state to the parent.
		// eslint-disable-next-line no-useless-assignment
		capturing = $bindable(false),
		captureBlocked = false,
		swapLocked = false,
		captureCheck,
		captureGate,
		captureReconciler,
		captureBusy = false,
		setupView = false,
		retakeLast,
		retakeLastId = null
	}: {
		layout?: 'compact' | 'wide';
		/** Short names of automatic settings in the bar shown before a volume is chosen, below the Wide size. */
		shortReadings?: boolean;
		focals?: Record<string, number | null>;
		onZoomReady?: () => void;
		onCameraSettings?: () => void;
		onCameraCheck?: () => void;
		cameraMode: 'single' | 'double';
		projectId: number;
		projectName: string;
		volumeId: number;
		onCaptureDone: () => void;
		devices?: CameraDevice[];
		rotateDeg?: Record<number, number>;
		onRotateDegChange?: (cam: number, deg: number) => void;
		// NEH-228: true while the page's own image-inspection modal is open
		// (Book view's "inspectedRecord"). That modal is rendered by +page.svelte,
		// not by this component, so its openness arrives as a prop instead of
		// local state — the capture key must not fire while it's up.
		otherModalOpen?: boolean;
		// True while the volume has no stem (filename_stem): the backend refuses
		// every capture into it (409), so the button is disabled and a banner
		// links to the volume's form at stemFormHref.
		needsStem?: boolean;
		stemFormHref?: string;
		// Shown in the banner in place of the link, for someone who cannot give
		// the stem (an operator in Fisqua mode, NEH-311).
		stemNote?: string;
		// Called on a 409 from a capture. Reads the volume again and resolves
		// true when it has no stem, in which case the page sets needsStem and the
		// banner replaces the generic capture error.
		onStemRefused?: () => Promise<boolean>;
		// Called with the error of a refused capture that is not the no-stem
		// 409, before the error is reported: the page reads again the state a
		// camera set-up or colour card refusal names (NEH-427, NEH-425).
		onCaptureRefused?: (error: unknown) => void;
		// Asks whether to send a capture refused with 409 lens_on_af again,
		// allowed (NEH-335); `single` is whether it was a single capture.
		// Resolves false for any other error.
		askCaptureAnyway?: (
			error: unknown,
			single: boolean,
			visit: number,
			allowed: CaptureAllowance
		) => Promise<CaptureAllowance | null>;
		// The page's visit of the volume on screen; it changes with the volume.
		visitNow?: () => number;
		// Whether camera 1 takes the left page of a pair. Bindable, so that the
		// page's own dual captures (a placeholder's, NEH-317) send the same
		// left_camera_index as this viewport's. No effect in single-camera mode.
		swapped?: boolean;
		// Counts the captures the page makes outside this viewport (retakes and
		// placeholders, NEH-334). Each increase clears the last capture shown in
		// last-pair mode, which such a capture may have superseded.
		pageCaptures?: number;
		// True while the page's own capture request (a retake, a placeholder)
		// is in flight. The cameras are busy with it, so no preview frame is
		// asked for meanwhile, as during this viewport's own capture.
		pageCapturing?: boolean;
		// NEH-339: opens the page's focus check. Passed only on a unit whose
		// capabilities report DSLR settings; without it there is no button.
		onRefocus?: () => void;
		// True while this viewport's own capture is in flight. Bindable, so the
		// page's automatic focus check waits for it (NEH-339).
		capturing?: boolean;
		// NEH-343: the unit needs to be told which camera is which. The capture
		// button is disabled and the capture key takes no capture until it has.
		captureBlocked?: boolean;
		// NEH-343: the saved camera roles decide left and right (the page sets
		// `swapped` from them), so the swap control is not shown.
		swapLocked?: boolean;
		// NEH-381: where the page learns of a capture the backend stored
		// (`confirmed`), from the request's answer or from the check after a
		// timeout. `imageIds` are in camera order.
		// `reread` reads the volume's records again, when a check ends as
		// unknown and when the background asks find the capture.
		captureCheck?: {
			confirmed: (
				recordId: number | null | undefined,
				imageIds: readonly number[] | null | undefined
			) => void;
			reread?: () => Promise<unknown>;
		};
		// The page's one gate for starting a capture; without it the viewport
		// has a gate of its own.
		captureGate?: CaptureGate;
		// The page's background asks for captures whose outcome is unknown
		// (NEH-401); without it the viewport has its own.
		captureReconciler?: Reconciler;
		// True while the gate is held, by this viewport or by the page: the
		// button and the capture key take no capture.
		captureBusy?: boolean;
		// The page has no volume (NEH-351): no capture button.
		setupView?: boolean;
		// NEH-388: retakes the record captured or retaken last here; absent
		// while there is none the backend would retake. `retakeLastId` names it.
		retakeLast?: () => Promise<void>;
		retakeLastId?: number | null;
	} = $props();

	let zoom = $state(1); // CSS zoom of the viewport (1 = 100%)
	let guideV = $state(50); // Vertical guide (% from the left)
	let guideH = $state(50); // Horizontal guide (% from the top)
	let dragging = $state<'v' | 'h' | null>(null);

	// swapped = true puts camera 1 on the left and camera 0 on the right.
	// The state is the `swapped` prop, bound by the page. It orders a pair
	// only: in single-camera mode the pane, the preview and the capture all
	// use camera 0, so every reader of leftIdx gets 0 there, and `swapped` is
	// kept unchanged for the return to dual mode.
	let leftIdx = $derived(cameraMode === 'double' && swapped ? 1 : 0);
	let rightIdx = $derived(cameraMode === 'double' && swapped ? 0 : 1);

	let gridRows = 3;
	let gridCols = 3;
	let showGrid = $state(false);
	let showGuides = $state(true);
	let showGridModal = $state(false);
	// The grid dialog's backdrop: any open dialog outside it is not this
	// component's (NEH-339).
	let gridBackdrop = $state<HTMLElement | null>(null);

	// ---------------------------------------------------------------------------
	// CAPTURE KEY (NEH-228)
	// A USB digitization pedal behaves as a keyboard that sends a single key,
	// different for each device. The unit stores the key, assigned in
	// Settings > Capture key (NEH-336, src/lib/capture-key-unit.ts). With none
	// stored, the space bar (an ordinary keyboard) and b (the project's foot
	// pedal) both trigger a capture; once a key is stored, only that key does.
	// ---------------------------------------------------------------------------
	// The unit's key (Settings > Capture key), or both defaults: the cached copy
	// first, then the unit's, read again at mount (src/lib/capture-key-unit.ts).
	let chords = $state<readonly CaptureChord[]>(readChords());
	$effect(() => watchCaptureChords((c) => (chords = c)));

	// Any modal takes the keyboard away from capture. The grid settings
	// modal is local; the image-inspection modal lives in the
	// page (+page.svelte) and arrives as a prop; the power confirmation,
	// opened from the top bar's avatar menu, is reported through a store.
	let modalOpen = $derived(showGridModal || otherModalOpen || $powerControlOpen);

	// Measured size of the board (`.mat-board`); the floating controls read
	// its height (LiveViewportControls).
	let boardW = $state(0);
	let boardH = $state(0);

	let destroyed = false;

	// What the panes show, and how they are fed (live-viewport-feed.svelte.ts).
	const feed = createPreviewFeed({
		cameraMode: () => cameraMode,
		camerasBusy: () => camerasBusy,
		destroyed: () => destroyed,
		onHidden: () => capture.clearChordLatch()
	});

	// The capture, the retake and the capture key (live-viewport-capture.svelte.ts).
	const capture = createViewportCapture(
		{
			projectName: () => projectName,
			volumeId: () => volumeId,
			cameraMode: () => cameraMode,
			leftIdx: () => leftIdx,
			rotateDeg: () => rotateDeg,
			swapLocked: () => swapLocked,
			canCapture: () => canCapture,
			modalOpen: () => modalOpen,
			chords: () => chords,
			gridBackdrop: () => gridBackdrop,
			destroyed: () => destroyed,
			visitNow: () => visitNow,
			retakeLast: () => retakeLast,
			captureGate: () => captureGate,
			captureReconciler: () => captureReconciler,
			captureCheck: () => captureCheck,
			onCaptureDone: () => onCaptureDone(),
			onStemRefused: () => onStemRefused,
			onCaptureRefused: () => onCaptureRefused,
			askCaptureAnyway: () => askCaptureAnyway
		},
		feed
	);

	$effect.pre(() => {
		capturing = capture.isCapturing;
	});
	// A capture of this viewport's or of the page's is in flight: the cameras
	// are busy, so "Refresh preview" waits.
	let camerasBusy = $derived(capture.isCapturing || pageCapturing);

	// Ready only once projectId and volumeId have resolved, so no capture
	// starts from an empty or malformed URL.
	const captureReady = $derived(projectId > 0 && volumeId > 0);
	// Ready, with a stem, and nothing blocking capture (NEH-343): the only
	// state that enables the capture button and the capture key.
	const canCapture = $derived(captureReady && !needsStem && !captureBlocked && !captureBusy);

	// NEH-388: the confirmation of "Retake the last opening" goes when the
	// record it names changes or the button goes.
	$effect(() => {
		capture.retakeFor(retakeLast ? retakeLastId : null);
	});
	// Room beside the capture button (60px), its 16px gap, "Refocus" (44px
	// and its 16px gap) when there is one, and 12px to the board's edge.
	let retakeWidth = $derived(
		Math.max(0, Math.min(280, boardW / 2 - 30 - 16 - (onRefocus ? 60 : 0) - 12))
	);

	// Its rect turns pointer positions into guide percentages.
	let viewportEl = $state<HTMLElement | null>(null);

	// A stored capture's thumbnail is already upright (the backend writes the
	// rotation into the file), so only a live frame is rotated on screen.
	function paneRotation(cam: number): number {
		return feed.showsCapture(cam) ? 0 : (rotateDeg[cam] ?? 0);
	}

	// References to the live preview <img> elements for pixel sampling, by
	// pane: imgEl0 is the first pane's image, imgEl1 the second's.
	let imgEl0: HTMLImageElement | null = $state(null);
	let imgEl1: HTMLImageElement | null = $state(null);

	// Measured size of each `.camera-feed` panel (px), so the rotated image is
	// not clipped by the panel's overflow: hidden — see `feedRotateStyle` below.
	let feedW0 = $state(0);
	let feedH0 = $state(0);
	let feedW1 = $state(0);
	let feedH1 = $state(0);

	// The first listing can predate CHDK shooting mode. Ask once per
	// body when a frame arrives, never once per preview poll.
	const queriedZoom = new Set<string>();
	$effect(() => {
		if (!onZoomReady || !layout) return;
		const ready = devices.filter(
			(d) =>
				d.zoom_step == null &&
				!d.not_answering &&
				!queriedZoom.has(d.hardware_id) &&
				feed.shownUrl(d.index)
		);
		if (!ready.length) return;
		for (const d of ready) queriedZoom.add(d.hardware_id);
		untrack(onZoomReady);
	});

	// NEH-222: natural size (px) of the frame shown in each panel (0 = left,
	// 1 = right). The viewport takes its shape from these frames rather than
	// from a fixed 4:3 — see `viewportAspect` and `fitBox` below.
	let naturalW0 = $state(0);
	let naturalH0 = $state(0);
	let naturalW1 = $state(0);
	let naturalH1 = $state(0);

	// Measured size of the board (`.mat-board`): the viewport is sized in
	// pixels within it (a definite width: 100% defeats aspect-ratio
	// when height is the limit, so the viewport gets explicit dimensions
	// instead of relying on CSS to derive them). boardW and boardH are
	// declared above, with the feed.

	// Viewport shape: the frame's in single mode; in double mode, the sum of
	// the two panels' widths at a common height.
	let viewportAspect = $derived(
		computeViewportAspect(
			[
				naturalW0 && naturalH0
					? { w: naturalW0, h: naturalH0, rotation: paneRotation(leftIdx) }
					: null,
				cameraMode === 'double' && naturalW1 && naturalH1
					? { w: naturalW1, h: naturalH1, rotation: paneRotation(rightIdx) }
					: null
			],
			cameraMode
		)
	);

	// Pixel box that gives the viewport that shape within the measured board.
	let rail = $derived(layout === 'wide' ? 204 : layout === 'compact' ? 82 : 0);
	let viewportBox = $derived(fitBox(viewportAspect, Math.max(1, boardW - 2 * rail), boardH));

	// Each panel's flex-grow factor in double mode is its own frame's
	// shape, so no panel is clipped even when only one is rotated. A panel
	// with no frame yet (no signal, or waiting for the first frame) borrows the
	// other panel's shape instead of an even 1:1 — it falls back to 1 only when
	// neither has one.
	let leftFrameAspect = $derived(
		frameAspect({ w: naturalW0, h: naturalH0, rotation: paneRotation(leftIdx) })
	);
	let rightFrameAspect = $derived(
		frameAspect({ w: naturalW1, h: naturalH1, rotation: paneRotation(rightIdx) })
	);
	let leftFeedAspect = $derived(panelGrowFactor(leftFrameAspect, rightFrameAspect));
	let rightFeedAspect = $derived(panelGrowFactor(rightFrameAspect, leftFrameAspect));

	// ---------------------------------------------------------------------------
	// WB SAMPLING — click-to-neutralize
	// Reads a 3×3 pixel block from the blob-URL preview image via an offscreen
	// canvas (same-origin: no CORS issue with blob URLs).
	// ---------------------------------------------------------------------------
	function samplePixel(
		imgEl: HTMLImageElement,
		event: MouseEvent
	): [number, number, number] | null {
		if (!imgEl || !imgEl.naturalWidth) return null;
		const rect = imgEl.getBoundingClientRect();
		const cx = Math.round(((event.clientX - rect.left) / rect.width) * imgEl.naturalWidth);
		const cy = Math.round(((event.clientY - rect.top) / rect.height) * imgEl.naturalHeight);
		const canvas = document.createElement('canvas');
		canvas.width = imgEl.naturalWidth;
		canvas.height = imgEl.naturalHeight;
		const ctx = canvas.getContext('2d');
		if (!ctx) return null;
		ctx.drawImage(imgEl, 0, 0);
		// Average a 3×3 block for robustness against noise
		const x0 = Math.max(0, cx - 1);
		const y0 = Math.max(0, cy - 1);
		const w = Math.min(3, imgEl.naturalWidth - x0);
		const h = Math.min(3, imgEl.naturalHeight - y0);
		const data = ctx.getImageData(x0, y0, w, h).data;
		let r = 0,
			g = 0,
			b = 0;
		const count = w * h;
		for (let i = 0; i < count; i++) {
			r += data[i * 4];
			g += data[i * 4 + 1];
			b += data[i * 4 + 2];
		}
		return [Math.round(r / count), Math.round(g / count), Math.round(b / count)];
	}

	function handleWbSampleClick(cameraIndex: number, event: MouseEvent) {
		const sampling = $wbSamplingStore;
		if (!sampling.active || sampling.cameraIndex !== cameraIndex) return;
		// imgEl0 is the first pane's image and imgEl1 the second's; the first
		// pane shows camera leftIdx, which is 1 when the order is swapped.
		const imgEl = cameraIndex === leftIdx ? imgEl0 : imgEl1;
		if (!imgEl) return;
		const pixel = samplePixel(imgEl, event);
		if (pixel) {
			sampling.onSample?.(pixel[0], pixel[1], pixel[2]);
		}
		// Deactivate regardless so we don't get stuck
		wbSamplingStore.set({ active: false, cameraIndex: 0, onSample: null });
	}

	let power = $state<ReturnType<typeof PowerControl> | undefined>(undefined);

	let seenPageCaptures = untrack(() => pageCaptures);
	$effect(() => {
		const count = pageCaptures;
		if (count === seenPageCaptures) return;
		seenPageCaptures = count;
		untrack(feed.pageCaptured);
	});

	onMount(() => {
		// Only the visibility listener and the capabilities request start here.
		// startPreviewPolling() is called from the `$effect` below once the
		// capabilities have answered; calling it here as well would start two
		// polling cycles.
		if (browser) {
			document.addEventListener('visibilitychange', feed.handleVisibilityChange);
		}
		feed.loadPreviewMode();
	});

	// Once the capabilities have answered, and whenever the camera mode
	// changes: the continuous preview (re)starts polling (e.g. from single to
	// double, so camera 1 is fetched as well); last-pair mode fetches a frame
	// only for a pane that has nothing to show.
	$effect(() => {
		const _mode = cameraMode; // read to subscribe the effect to cameraMode
		if (feed.previewMode === 'continuous') {
			feed.startPreviewPolling();
		} else if (feed.previewMode === 'last-pair') {
			untrack(feed.fillEmptyPanes);
		}
	});

	onDestroy(() => {
		destroyed = true;
		capture.teardown();
		feed.teardown();

		if (browser) {
			document.removeEventListener('visibilitychange', feed.handleVisibilityChange);
		}
	});

	// Zoom is a CSS transform on the feeds wrapper — a visual adjustment of the
	// viewport that does not affect the camera. Camera zoom (ScalerCrop) is the
	// Zoom slider in CameraControls.
	function zoomIn() {
		zoom = Math.min(zoom + 0.2, 3);
	}
	function zoomOut() {
		zoom = Math.max(zoom - 0.2, 0.5);
	}
	function resetZoom() {
		zoom = 1;
	}

	// ---------------------------------------------------------------------------
	// DRAGGABLE GUIDES
	// ---------------------------------------------------------------------------
	// Pointer events, not mouse events: the device is operated by finger, and a
	// finger drag fires no mousedown/mousemove, so mouse handlers cannot move
	// the guides on the hardware they are made for (NEH-156). Pointer events
	// cover finger, stylus and mouse with the same code.
	//
	// The guide captures the pointer when grabbed, so the drag continues even
	// when the finger leaves the 24px strip — which is normal while dragging.
	// That is why the move and release handlers live on the guide itself, not
	// on the viewport.
	function startDrag(guide: 'v' | 'h', e: PointerEvent) {
		dragging = guide;
		(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
	}

	function handleGuideMove(e: PointerEvent) {
		if (!dragging || !viewportEl) return;
		const rect = viewportEl.getBoundingClientRect();
		if (dragging === 'v') {
			guideV = Math.max(0, Math.min(100, ((e.clientX - rect.left) / rect.width) * 100));
		} else {
			guideH = Math.max(0, Math.min(100, ((e.clientY - rect.top) / rect.height) * 100));
		}
	}

	function stopDrag() {
		dragging = null;
	}

	let seenVolumeId = untrack(() => volumeId);
	$effect(() => {
		const id = volumeId;
		if (id === seenVolumeId) return;
		seenVolumeId = id;
		untrack(() => {
			capture.leaveVolume();
			// The last capture shown belongs to the old volume.
			feed.pageCaptured();
		});
	});

	function closeGridModal() {
		showGridModal = false;
	}

	// A confirmed pair in double mode: the left pane shows the role-left
	// camera, the right pane the role-right one.
	let paneRoles = $derived(cameraMode === 'double' && swapLocked);
</script>

<svelte:window
	onkeydown={capture.handleWindowKeydown}
	onkeyup={capture.handleWindowKeyup}
	onblur={capture.clearChordLatch}
/>

{#snippet lastActions()}
	{#if feed.lastPair && feed.framesAvailable}
		<!-- NEH-334: one live frame from each camera, never a capture. -->
		<button
			class="float-btn refresh-preview-btn s-routes-live-preview-live-viewport"
			onclick={feed.refreshPreview}
			disabled={feed.framesInFlight > 0 || camerasBusy}
			aria-label={$m.lv_refresh_preview}
			title={$m.lv_refresh_preview}
		>
			{#if layout === 'wide'}{$m.lv_refresh_preview}{:else}<span
					class="material-symbols-outlined refresh-preview-icon s-routes-live-preview-live-viewport"
					aria-hidden="true">refresh</span
				>{/if}
		</button>
	{/if}
	{#if retakeLast && !setupView}
		{#if capture.retakeConfirming}
			<div
				class="retake-last-confirm s-routes-live-preview-live-viewport"
				style={layout === 'wide'
					? undefined
					: `width: ${retakeWidth}px; max-height: ${Math.max(0, boardH - 32)}px; right: calc(100% + ${onRefocus ? 76 : 16}px);`}
				role="group"
				aria-labelledby="retake-last-q"
			>
				<p id="retake-last-q" class="retake-last-q s-routes-live-preview-live-viewport">
					{$m.lvm_retake_confirm}
				</p>
				<div class="retake-last-btns s-routes-live-preview-live-viewport">
					<button
						class="btn btn-secondary s-routes-live-preview-live-viewport"
						bind:this={capture.retakeCancelBtn}
						onclick={capture.cancelRetakeLast}>{$m.common_cancel}</button
					>
					<button
						class="btn btn-danger s-routes-live-preview-live-viewport"
						onclick={capture.confirmRetakeLast}
						disabled={capture.isCapturing || !canCapture}
					>
						<span
							class="material-symbols-outlined icon-sm s-routes-live-preview-live-viewport"
							aria-hidden="true">check</span
						>
						{$m.common_confirm}
					</button>
				</div>
			</div>
		{:else}
			<button
				class="retake-last-btn s-routes-live-preview-live-viewport"
				bind:this={capture.retakeLastBtn}
				style={layout === 'wide'
					? undefined
					: `max-width: ${retakeWidth}px; right: calc(100% + ${onRefocus ? 76 : 16}px);`}
				onclick={capture.askRetakeLast}
				disabled={capture.isCapturing || !canCapture}
			>
				<span
					class="material-symbols-outlined icon-sm s-routes-live-preview-live-viewport"
					aria-hidden="true">refresh</span
				>
				<span class="s-routes-live-preview-live-viewport"
					>{$m.lv_retake_last(cameraMode !== 'double')}</span
				>
			</button>
		{/if}
	{/if}
{/snippet}
<div class="viewport-outer s-routes-live-preview-live-viewport">
	<div
		class="mat-board s-routes-live-preview-live-viewport"
		bind:clientWidth={boardW}
		bind:clientHeight={boardH}
	>
		<!-- svelte-ignore a11y_no_static_element_interactions -->
		<div
			class="camera-viewport s-routes-live-preview-live-viewport"
			class:flash={capture.captureFlash}
			bind:this={viewportEl}
			style={viewportBox.w && viewportBox.h
				? `width: ${viewportBox.w}px; height: ${viewportBox.h}px`
				: undefined}
		>
			<LiveViewportBanners
				{needsStem}
				{captureReady}
				{stemNote}
				{stemFormHref}
				releasingCameras={capture.releasingCameras}
				onReleaseCameras={capture.releaseCameras}
				lastPair={feed.lastPair}
				previewFailed={feed.previewFailed}
				previewConnectError={feed.previewConnectError}
			/>

			<div
				class="camera-feeds-wrapper s-routes-live-preview-live-viewport"
				data-tour="imagenes-camaras"
				style="transform: scale({zoom})"
			>
				<LiveViewportPane
					pane="left"
					idx={leftIdx}
					url={feed.shownUrl(leftIdx)}
					showsCapture={feed.showsCapture(leftIdx)}
					rotation={paneRotation(leftIdx)}
					flexGrow={leftFeedAspect}
					lastPair={feed.lastPair}
					missing={!!feed.cameraMissing[leftIdx]}
					noImage={!!feed.cameraNoImage[leftIdx]}
					notAnswering={!!feed.cameraNotAnswering[leftIdx]}
					{cameraMode}
					{swapLocked}
					{paneRoles}
					{devices}
					{rotateDeg}
					{onRotateDegChange}
					rotateBesideLabel={layout !== undefined}
					onWbSample={(e) => handleWbSampleClick(leftIdx, e)}
					onRestart={() => power?.ask('reboot')}
					bind:feedW={feedW0}
					bind:feedH={feedH0}
					bind:naturalW={naturalW0}
					bind:naturalH={naturalH0}
					bind:imgEl={imgEl0}
				/>

				{#if cameraMode === 'double'}
					<LiveViewportPane
						pane="right"
						idx={rightIdx}
						url={feed.shownUrl(rightIdx)}
						showsCapture={feed.showsCapture(rightIdx)}
						rotation={paneRotation(rightIdx)}
						flexGrow={rightFeedAspect}
						lastPair={feed.lastPair}
						missing={!!feed.cameraMissing[rightIdx]}
						noImage={!!feed.cameraNoImage[rightIdx]}
						notAnswering={!!feed.cameraNotAnswering[rightIdx]}
						{cameraMode}
						{swapLocked}
						{paneRoles}
						{devices}
						{rotateDeg}
						{onRotateDegChange}
						rotateBesideLabel={layout !== undefined}
						onWbSample={(e) => handleWbSampleClick(rightIdx, e)}
						onRestart={() => power?.ask('reboot')}
						bind:feedW={feedW1}
						bind:feedH={feedH1}
						bind:naturalW={naturalW1}
						bind:naturalH={naturalH1}
						bind:imgEl={imgEl1}
					/>
				{/if}
			</div>

			{#if showGrid}
				{#each Array.from({ length: gridCols - 1 }, (_, i) => i) as i (i)}
					<div
						class="grid-line vertical s-routes-live-preview-live-viewport"
						style="left: {(i + 1) * (100 / gridCols)}%"
					></div>
				{/each}
				{#each Array.from({ length: gridRows - 1 }, (_, i) => i) as i (i)}
					<div
						class="grid-line horizontal s-routes-live-preview-live-viewport"
						style="top: {(i + 1) * (100 / gridRows)}%"
					></div>
				{/each}
			{/if}

			{#if showGuides}
				<!-- svelte-ignore a11y_no_static_element_interactions -->
				<div
					class="guide vertical s-routes-live-preview-live-viewport"
					style="left: {guideV}%"
					onpointerdown={(e) => startDrag('v', e)}
					onpointermove={handleGuideMove}
					onpointerup={stopDrag}
					onpointercancel={stopDrag}
				>
					<div class="guide-line s-routes-live-preview-live-viewport"></div>
				</div>
				<!-- svelte-ignore a11y_no_static_element_interactions -->
				<div
					class="guide horizontal s-routes-live-preview-live-viewport"
					style="top: {guideH}%"
					onpointerdown={(e) => startDrag('h', e)}
					onpointermove={handleGuideMove}
					onpointerup={stopDrag}
					onpointercancel={stopDrag}
				>
					<div class="guide-line s-routes-live-preview-live-viewport"></div>
				</div>
			{/if}

			<!-- What each pane's camera is on, read from it (NEH-346). -->
			{#if !layout}<div class="metadata-bar s-routes-live-preview-live-viewport">
					<ExposureLine
						{devices}
						indices={cameraMode === 'double' ? [leftIdx, rightIdx] : [0]}
						short={shortReadings}
					/>
				</div>{/if}
		</div>
		<!-- /camera-viewport -->
		{#if layout}
			{#each cameraMode === 'double' ? [leftIdx, rightIdx] : [0] as index, side (index)}
				<CameraReading
					{devices}
					{index}
					second={side === 1}
					wide={layout === 'wide'}
					{focals}
					{zoom}
				/>
			{/each}
		{/if}
		{#if layout === 'wide'}
			<div class="capture-last s-routes-live-preview-live-viewport">{@render lastActions()}</div>
			<div class="capture-tools s-routes-live-preview-live-viewport">
				<section class="capture-tools-group s-routes-live-preview-live-viewport">
					<strong class="capture-tools-title s-routes-live-preview-live-viewport"
						>{$m.lv_screen_zoom}</strong
					>
					<div class="magnification s-routes-live-preview-live-viewport">
						<button
							class="capture-tool magnification-step s-routes-live-preview-live-viewport"
							onclick={zoomOut}
							aria-label={$m.lv_zoom_out}
							disabled={zoom <= 0.5}
							><span
								class="material-symbols-outlined s-routes-live-preview-live-viewport"
								aria-hidden="true">remove</span
							></button
						><output class="magnification-value s-routes-live-preview-live-viewport"
							>{Math.round(zoom * 100)}%</output
						><button
							class="capture-tool magnification-step s-routes-live-preview-live-viewport"
							onclick={zoomIn}
							aria-label={$m.lv_zoom_in}
							disabled={zoom >= 3}
							><span
								class="material-symbols-outlined s-routes-live-preview-live-viewport"
								aria-hidden="true">add</span
							></button
						>
					</div>
					<button class="capture-tool s-routes-live-preview-live-viewport" onclick={resetZoom}
						>{$m.vol_fit_screen_aria}</button
					>
					<button
						class="capture-tool s-routes-live-preview-live-viewport"
						aria-pressed={showGrid}
						onclick={() => (showGrid = !showGrid)}
						>{$m.lv_grid}<span class="capture-tool-state s-routes-live-preview-live-viewport"
							>{showGrid ? gridRows + ' × ' + gridCols : '—'}</span
						></button
					>
					<button
						class="capture-tool s-routes-live-preview-live-viewport"
						aria-pressed={showGuides}
						onclick={() => (showGuides = !showGuides)}
						>{$m.lv_guides}{#if showGuides}<span
								class="material-symbols-outlined icon-sm capture-tool-state s-routes-live-preview-live-viewport"
								aria-hidden="true">check</span
							>{:else}<span class="capture-tool-state s-routes-live-preview-live-viewport">—</span
							>{/if}</button
					>
					{#if cameraMode === 'double' && !swapLocked}<button
							class="capture-tool s-routes-live-preview-live-viewport"
							onclick={() => (swapped = !swapped)}
							aria-pressed={swapped}>{$m.lv_swap_orientation}</button
						>{/if}
				</section>
				<section class="capture-tools-group s-routes-live-preview-live-viewport">
					<button
						class="capture-tool s-routes-live-preview-live-viewport"
						data-tour="revisar-camaras"
						onclick={onCameraCheck}
						disabled={camerasBusy}>{$m.camcheck_open}</button
					>
					{#if onRefocus}<button
							class="capture-tool s-routes-live-preview-live-viewport"
							onclick={onRefocus}
							disabled={camerasBusy}>{$m.focus_refocus}</button
						>{/if}
					<button
						class="capture-tool s-routes-live-preview-live-viewport"
						onclick={onCameraSettings}>{$m.cam_panel_expand_aria}</button
					>
				</section>
			</div>
		{:else}
			<LiveViewportControls
				compact={layout === 'compact'}
				{boardH}
				{cameraMode}
				{swapLocked}
				{zoomIn}
				{zoomOut}
				{resetZoom}
				onGridSettings={() => (showGridModal = true)}
				bind:swapped
			/>{/if}

		<div
			class="capture-btn-wrapper s-routes-live-preview-live-viewport"
			class:setup-view={setupView}
		>
			{#if !setupView}
				<button
					class="capture-btn s-routes-live-preview-live-viewport"
					data-tour="boton-captura"
					bind:this={capture.captureBtn}
					class:capturing={capture.isCapturing}
					onclick={capture.handleCapture}
					disabled={capture.isCapturing || !canCapture}
					title={!captureReady ? $m.lv_capture_not_ready : needsStem ? $m.lv_needs_stem : undefined}
					aria-label={$m.lv_capture_btn}
				>
					<div class="capture-ring outer s-routes-live-preview-live-viewport"></div>
					<div class="capture-ring middle s-routes-live-preview-live-viewport"></div>
					<div class="capture-circle s-routes-live-preview-live-viewport"></div>
				</button>
			{/if}
			{#if layout !== 'wide'}{@render lastActions()}{/if}
			{#if onRefocus && layout !== 'wide'}
				<!-- NEH-339: the focus check, on the other side of the capture button,
             in the same panel style. Not while the cameras are capturing. -->
				<button
					class="float-btn refocus-btn s-routes-live-preview-live-viewport"
					onclick={onRefocus}
					disabled={camerasBusy}
					aria-label={$m.focus_refocus}
					title={$m.focus_refocus}
				>
					<svg
						class="s-routes-live-preview-live-viewport"
						width="22"
						height="22"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
						stroke-linecap="round"
						aria-hidden="true"
					>
						<path
							class="s-routes-live-preview-live-viewport"
							d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3"
						/>
						<circle class="s-routes-live-preview-live-viewport" cx="12" cy="12" r="3" />
					</svg>
				</button>
			{/if}
		</div>
	</div>
	<!-- /mat-board -->
</div>
<!-- /viewport-outer -->

{#if showGridModal}
	<LiveViewportGridDialog {closeGridModal} bind:showGrid bind:showGuides bind:gridBackdrop />
{/if}

<!-- "Restart the unit" from a camera that is not answering (NEH-418). -->
<PowerControl bind:this={power} />
