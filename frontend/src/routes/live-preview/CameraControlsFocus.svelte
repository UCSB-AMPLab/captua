<script lang="ts">
	// The Focus section of the camera panel (CameraControls). A camera with
	// focus control gets autofocus, the manual focus slider in dioptres and the
	// zoom slider; a Pi camera whose lens the rpicam-still driver sets
	// (NEH-500) gets the calibration button alone; a DSLR gets the note on
	// focusing by hand and, when its lens is on autofocus, a warning.
	// CameraControls holds the state and sends every request.
	//
	// Version: 0.5.0

	import { m, locale } from '$lib/i18n';
	import { formatDecimal } from '$lib/format-number';
	import { describeFocusMode } from '$lib/focus-mode';
	import CameraControlsTrigger from './CameraControlsTrigger.svelte';

	let {
		open,
		onToggle,
		selectedCameraIndex,
		capabilitiesFailed,
		hasFocusControl,
		hasLensCalibration,
		isDSLR,
		isFocusing,
		focusResultMsg,
		focusResultOk,
		handleAutoFocus,
		lensPosition,
		handleFocusSlider,
		cameraZoom,
		handleZoomSlider,
		cameraFocusMode
	}: {
		open: boolean;
		onToggle: () => void;
		selectedCameraIndex: number;
		capabilitiesFailed: boolean;
		hasFocusControl: boolean;
		hasLensCalibration: boolean;
		isDSLR: boolean;
		isFocusing: boolean;
		focusResultMsg: string | null;
		focusResultOk: boolean;
		handleAutoFocus: () => void;
		lensPosition: number;
		handleFocusSlider: (value: number) => void;
		cameraZoom: Record<number, number>;
		handleZoomSlider: (value: number) => void;
		cameraFocusMode: Record<number, string | undefined>;
	} = $props();
</script>

<div class="accordion-block s-routes-live-preview-camera-controls">
	<CameraControlsTrigger
		label={$m.cam_section_focus}
		info={$m.cam_section_focus_info}
		{open}
		{onToggle}
	/>

	{#if open}
		<div class="accordion-content s-routes-live-preview-camera-controls">
			{#snippet calibrationButton(label: string)}
				<!-- Autofocus -->
				<button
					class="btn-autofocus s-routes-live-preview-camera-controls"
					onclick={handleAutoFocus}
					disabled={isFocusing}
				>
					{#if isFocusing}
						<svg
							width="14"
							height="14"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
							class="spin-icon s-routes-live-preview-camera-controls"
						>
							<path class="s-routes-live-preview-camera-controls" d="M21 12a9 9 0 1 1-6.219-8.56" />
						</svg>
						{$m.cam_focusing}
					{:else}
						{label}
					{/if}
				</button>
				{#if focusResultMsg}
					<p
						class:text-success={focusResultOk}
						class:text-error={!focusResultOk}
						class="focus-result-msg s-routes-live-preview-camera-controls"
					>
						{focusResultMsg}
					</p>
				{/if}
			{/snippet}
			{#if capabilitiesFailed}
				<p class="controls-unavailable s-routes-live-preview-camera-controls" role="alert">
					{$m.cam_capabilities_failed}
				</p>
			{:else if hasFocusControl}
				{@render calibrationButton($m.cam_autofocus)}

				<div class="zoom-row s-routes-live-preview-camera-controls">
					<div class="zoom-header s-routes-live-preview-camera-controls">
						<span class="zoom-row-label s-routes-live-preview-camera-controls"
							>{$m.cam_manual_focus}</span
						>
						<span class="zoom-value s-routes-live-preview-camera-controls"
							>{formatDecimal(lensPosition ?? 0, $locale, 1, 1)} dpt</span
						>
					</div>
					<input
						type="range"
						class="zoom-slider s-routes-live-preview-camera-controls"
						min="0"
						max="10"
						step="0.1"
						value={lensPosition}
						oninput={(e) => handleFocusSlider(Number((e.target as HTMLInputElement).value))}
						aria-label={$m.cam_focus_slider_aria}
					/>
					<div class="zoom-ticks s-routes-live-preview-camera-controls">
						<span class="s-routes-live-preview-camera-controls" title={$m.cam_focus_infinity}
							>∞</span
						>
						<span class="s-routes-live-preview-camera-controls">5 dpt</span>
						<span class="s-routes-live-preview-camera-controls" title={$m.cam_focus_macro}
							>10cm</span
						>
					</div>
				</div>

				<div class="zoom-row s-routes-live-preview-camera-controls">
					<div class="zoom-header s-routes-live-preview-camera-controls">
						<span class="zoom-row-label s-routes-live-preview-camera-controls">Zoom</span>
						<span class="zoom-value s-routes-live-preview-camera-controls">
							{formatDecimal(cameraZoom[selectedCameraIndex] ?? 1, $locale, 1, 1)}×
							{#if (cameraZoom[selectedCameraIndex] ?? 1) > 1}
								<button
									class="zoom-reset-btn s-routes-live-preview-camera-controls"
									onclick={() => handleZoomSlider(1)}
									aria-label={$m.cam_zoom_reset_aria}>{$m.cam_zoom_reset}</button
								>
							{/if}
						</span>
					</div>
					<input
						type="range"
						class="zoom-slider s-routes-live-preview-camera-controls"
						min="1"
						max="4"
						step="0.5"
						value={cameraZoom[selectedCameraIndex] ?? 1}
						oninput={(e) => handleZoomSlider(Number((e.target as HTMLInputElement).value))}
						aria-label={$m.cam_zoom_slider_aria}
					/>
					<div class="zoom-ticks s-routes-live-preview-camera-controls">
						<span class="s-routes-live-preview-camera-controls">1×</span>
						<span class="s-routes-live-preview-camera-controls">2×</span>
						<span class="s-routes-live-preview-camera-controls">3×</span>
						<span class="s-routes-live-preview-camera-controls">4×</span>
					</div>
				</div>
			{:else if hasLensCalibration}
				{@render calibrationButton($m.cam_calibrate_focus)}
			{:else if isDSLR}
				<p class="dslr-note s-routes-live-preview-camera-controls">
					{$m.cam_dslr_note_p1}<strong class="s-routes-live-preview-camera-controls">MF</strong
					>{$m.cam_dslr_note_p2}
					{$m.cam_dslr_note_p3}
				</p>
				{#if describeFocusMode(cameraFocusMode[selectedCameraIndex]) === 'auto'}
					<p class="dslr-note is-warning s-routes-live-preview-camera-controls" role="status">
						{$m.cam_dslr_af_warning(cameraFocusMode[selectedCameraIndex] ?? '')}
					</p>
				{/if}
			{/if}
		</div>
	{/if}
</div>
