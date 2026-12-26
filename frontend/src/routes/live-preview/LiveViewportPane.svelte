<script lang="ts">
	// One camera's pane in the capture screen's viewport (LiveViewport): the
	// picture it shows (a live frame, or in last-pair mode the last capture,
	// as PreviewFeed decides), turned by the camera's saved orientation; the
	// white balance sampling overlay; the notices of a camera that is missing,
	// sends no image or is not answering (NEH-229, NEH-349, NEH-418); the
	// label that names the camera, and the page once the roles are confirmed;
	// in last-pair mode, which of the two the pane shows; and the rotation
	// buttons. LiveViewport renders one for the left page and, in double mode,
	// one for the right, and holds the measurements bound here.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import type { CameraDevice } from '$lib/api';
	import { wbSamplingStore } from '$lib/stores/wbSampling';
	import { histogramStore, computeHistogram } from '$lib/stores/histogram';
	import { cameraKind } from '$lib/camera-kind';
	import PageCameraLabel from '$lib/components/PageCameraLabel.svelte';

	let {
		pane,
		idx,
		url,
		showsCapture,
		rotation,
		flexGrow,
		lastPair,
		missing,
		noImage,
		notAnswering,
		cameraMode,
		swapLocked,
		paneRoles,
		devices,
		rotateDeg,
		onRotateDegChange,
		rotateBesideLabel = false,
		onWbSample,
		onRestart,
		feedW = $bindable(),
		feedH = $bindable(),
		naturalW = $bindable(),
		naturalH = $bindable(),
		imgEl = $bindable()
	}: {
		// The page the pane shows, and the camera that takes it.
		pane: 'left' | 'right';
		idx: number;
		// What the pane shows, if anything, and whether it is the last capture.
		url: string | undefined;
		showsCapture: boolean;
		// Clockwise degrees the picture is turned on screen.
		rotation: number;
		// The pane's flex-grow factor in double mode: its frame's shape.
		flexGrow: number;
		lastPair: boolean;
		missing: boolean;
		noImage: boolean;
		notAnswering: boolean;
		cameraMode: 'single' | 'double';
		swapLocked: boolean;
		// A confirmed pair in double mode.
		paneRoles: boolean;
		devices: CameraDevice[];
		rotateDeg: Record<number, number>;
		onRotateDegChange?: (cam: number, deg: number) => void;
		// The rotation pill sits at the top, beside the label: the capture
		// layout of a volume (NEH-377). Elsewhere it sits at the bottom.
		rotateBesideLabel?: boolean;
		// A click on the white balance sampling overlay.
		onWbSample: (event: MouseEvent) => void;
		// "Restart the unit" (PowerControl).
		onRestart: () => void;
		feedW: number;
		feedH: number;
		naturalW: number;
		naturalH: number;
		imgEl: HTMLImageElement | null;
	} = $props();

	// The notice for a connected camera that sends no image: Canon cameras
	// (gphoto2, chdk) have a power switch and a USB cable, so their text asks
	// for both; any other kind, or a kind not yet read, gets the text that
	// fits every camera.
	let noImageText = $derived(
		$cameraKind.status === 'ready' && ['gphoto2', 'chdk'].includes($cameraKind.report.configured)
			? $m.lv_camera_no_image_usb
			: $m.lv_camera_no_image
	);

	// The rotate buttons are shown only with onRotateDegChange: the testing
	// account (NEH-391) saves no orientation, and gets none.
	function stepRotation(camIdx: number, delta: number) {
		const current = (rotateDeg ?? {})[camIdx] ?? 0;
		const next = (((current + delta) % 360) + 360) % 360;
		onRotateDegChange?.(camIdx, next);
	}

	// A plain `transform: rotate()` on a box the size of the panel is clipped
	// at 90°/270°: the panel is a rectangle (landscape) and the rotated image
	// becomes portrait (or the reverse), so the rotated rectangle no longer
	// fits the original one and overflow: hidden cuts off its corners.
	//
	// Before rotating, the image gets the panel's size with width and height
	// swapped, absolutely centered. Rotated 90°/270°, that swapped box fits
	// the panel exactly. 180° keeps the orientation, so it needs no adjustment.
	function feedRotateStyle(rotation: number, containerW: number, containerH: number): string {
		if (rotation === 90 || rotation === 270) {
			if (!containerW || !containerH) return `transform: rotate(${rotation}deg);`;
			return `position: absolute; top: 50%; left: 50%; width: ${containerH}px; height: ${containerW}px; transform: translate(-50%, -50%) rotate(${rotation}deg);`;
		}
		if (rotation === 180) return `transform: rotate(180deg);`;
		return '';
	}

	// What a pane's picture and its "No signal" call the camera. Once the
	// roles are confirmed (`swapLocked`) the left pane is the even/verso page,
	// photographed by the right camera, and the right pane the odd/recto page,
	// by the left camera. Before that the camera step blocks capture, so a
	// pane names only its camera's number; in single-camera mode no side.
	function paneAlt(pane: 'left' | 'right', idx: number): string {
		if (cameraMode !== 'double') return $m.cam_fallback_name;
		if (!swapLocked) return `${$m.cam_fallback_name} ${idx + 1}`;
		return pane === 'left' ? $m.lv_camera_left_alt : $m.lv_camera_right_alt;
	}

	// A pane's camera inside a sentence: by the page it photographs once the
	// roles are confirmed, by its number before that, plainly with one camera.
	function paneInSentence(pane: 'left' | 'right', idx: number): string {
		if (cameraMode !== 'double') return $m.lv_camera_in_sentence({ single: true });
		if (!swapLocked) return $m.lv_camera_in_sentence({ number: idx + 1 });
		return $m.lv_camera_in_sentence({ role: pane });
	}

	function paneNoSignal(pane: 'left' | 'right'): string {
		if (cameraMode !== 'double' || !swapLocked) return $m.lv_no_signal;
		return pane === 'left' ? $m.lv_no_signal_left : $m.lv_no_signal_right;
	}

	// The visible label on a pane's picture. Once the roles are confirmed in
	// double mode it names the camera and the page, as the picture's alt does,
	// in words or in the badge form by the pane's width (PageCameraLabel);
	// before that, the camera's number. In single mode it is the camera's own
	// label or model. The camera's label or model is the element's title.
	function cameraName(idx: number): string | undefined {
		const dev = devices.find((d) => d.index === idx);
		return dev?.label || dev?.model || undefined;
	}

	function paneLabel(pane: 'left' | 'right', idx: number): string {
		if (cameraMode === 'double') return paneAlt(pane, idx);
		return cameraName(idx) ?? $m.cam_fallback_name;
	}

	// Before the roles are confirmed, the title is the camera's own label or
	// model; once they are, PageCameraLabel puts the words before it.
	function paneLabelTitle(idx: number): string | undefined {
		if (cameraMode !== 'double') return undefined;
		return cameraName(idx);
	}
</script>

<div
	class="camera-feed s-routes-live-preview-live-viewport"
	bind:clientWidth={feedW}
	bind:clientHeight={feedH}
	style="flex-grow: {flexGrow}"
>
	{#if url}
		<img
			bind:this={imgEl}
			bind:naturalWidth={naturalW}
			bind:naturalHeight={naturalH}
			src={url}
			alt={paneAlt(pane, idx)}
			class="feed-img s-routes-live-preview-live-viewport"
			style={feedRotateStyle(rotation, feedW, feedH)}
			onload={() => {
				if (imgEl) histogramStore.update((s) => ({ ...s, [idx]: computeHistogram(imgEl!) }));
			}}
		/>
		<!-- WB sampling overlay: visible only when picker is active for this camera -->
		{#if $wbSamplingStore.active && $wbSamplingStore.cameraIndex === idx && !showsCapture}
			<!-- svelte-ignore a11y_click_events_have_key_events -->
			<!-- svelte-ignore a11y_no_static_element_interactions -->
			<div
				class="wb-sample-overlay s-routes-live-preview-live-viewport"
				onclick={onWbSample}
				title={$m.lv_wb_click_hint}
			></div>
		{/if}
	{:else if !missing && !noImage && !notAnswering}
		<!-- No signal yet, or waiting for the first frame. Omitted when
                 the camera is marked missing: the NEH-229 notice says the same
                 with the concrete instruction, and both would sit in the
                 center of the feed. -->
		<div class="no-stream s-routes-live-preview-live-viewport">
			<svg
				class="s-routes-live-preview-live-viewport"
				width="36"
				height="36"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="1.5"
			>
				<path
					class="s-routes-live-preview-live-viewport"
					d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"
				/>
				<circle class="s-routes-live-preview-live-viewport" cx="12" cy="13" r="4" />
			</svg>
			<span class="s-routes-live-preview-live-viewport">{paneNoSignal(pane)}</span>
			<small class="s-routes-live-preview-live-viewport">{$m.lv_check_hw}</small>
		</div>
	{/if}
	<!-- The camera returned 404 on its last fetch (NEH-229). -->
	{#if missing}
		<div class="camera-missing s-routes-live-preview-live-viewport" role="status">
			{$m.lv_camera_missing}
		</div>
	{:else if notAnswering}
		<div
			class="camera-missing camera-not-answering s-routes-live-preview-live-viewport"
			role="status"
		>
			<p class="s-routes-live-preview-live-viewport">
				{$m.lv_camera_not_answering(paneInSentence(pane, idx))}
			</p>
			<button class="btn btn-secondary s-routes-live-preview-live-viewport" onclick={onRestart}
				>{$m.config_reboot_label}</button
			>
		</div>
	{:else if noImage}
		<div class="camera-missing s-routes-live-preview-live-viewport" role="status">
			{noImageText}
		</div>
	{/if}
	{#if paneRoles}
		<!-- Beside the rotation pill, reserve it (138px) and its spacing. -->
		<PageCameraLabel
			role={pane}
			width={onRotateDegChange && rotateBesideLabel ? Math.max(0, feedW - 154) : feedW}
			title={cameraName(idx)}
			class={pane === 'right' ? 'feed-label right' : 'feed-label'}
		/>
	{:else}
		<div
			class="feed-label{pane === 'right' ? ' right' : ''} s-routes-live-preview-live-viewport"
			title={paneLabelTitle(idx)}
		>
			{paneLabel(pane, idx)}
		</div>
	{/if}
	<!-- Last-pair mode (NEH-334): whether the pane shows the last capture
               or a frame fetched on request, which is not saved. -->
	{#if lastPair && url}
		<div class="feed-source{pane === 'right' ? ' right' : ''} s-routes-live-preview-live-viewport">
			{showsCapture ? $m.lv_last_capture : $m.lv_preview_unsaved}
		</div>
	{/if}
	<!-- Floating rotation overlay -->
	{#if onRotateDegChange}
		<div class="feed-rotate-overlay s-routes-live-preview-live-viewport">
			<button
				class="feed-rotate-btn s-routes-live-preview-live-viewport"
				onclick={() => stepRotation(idx, -90)}
				aria-label={$m.lv_rotate_ccw}
				title={$m.lv_rotate_ccw}
			>
				<svg
					class="s-routes-live-preview-live-viewport"
					width="13"
					height="13"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2.5"
				>
					<path
						class="s-routes-live-preview-live-viewport"
						d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"
					/>
					<path class="s-routes-live-preview-live-viewport" d="M3 3v5h5" />
				</svg>
			</button>
			<span class="feed-rotate-deg s-routes-live-preview-live-viewport"
				>{(rotateDeg ?? {})[idx] ?? 0}°</span
			>
			<button
				class="feed-rotate-btn s-routes-live-preview-live-viewport"
				onclick={() => stepRotation(idx, 90)}
				aria-label={$m.lv_rotate_cw}
				title={$m.lv_rotate_cw}
			>
				<svg
					class="s-routes-live-preview-live-viewport"
					width="13"
					height="13"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2.5"
				>
					<path
						class="s-routes-live-preview-live-viewport"
						d="M21 12a9 9 0 1 1-9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"
					/>
					<path class="s-routes-live-preview-live-viewport" d="M21 3v5h-5" />
				</svg>
			</button>
		</div>
	{/if}
</div>
