<script lang="ts">
	// The Colour and exposure section of the camera panel (CameraControls),
	// for a camera with live controls: white balance calibration, the
	// click-to-neutralize picker (experimental), and the temperature, tint and
	// exposure sliders, bound to CameraControls' values and sent through its
	// applySettings. A camera without live controls gets a line saying so.
	//
	// Version: 0.5.0

	import type { CameraControlsRequest } from '$lib/api';
	import { m } from '$lib/i18n';
	import CameraControlsTrigger from './CameraControlsTrigger.svelte';

	let {
		open,
		onToggle,
		capabilitiesFailed,
		hasLiveControls,
		isWbCalibrating,
		isWbPickerActive,
		handleWbCalibration,
		handleWbPicker,
		wbResultMsg,
		wbResultOk,
		applySettings,
		computeColourGains,
		temperature = $bindable(),
		tint = $bindable(),
		exposure = $bindable()
	}: {
		open: boolean;
		onToggle: () => void;
		capabilitiesFailed: boolean;
		hasLiveControls: boolean;
		isWbCalibrating: boolean;
		isWbPickerActive: boolean;
		handleWbCalibration: () => void;
		handleWbPicker: () => void;
		wbResultMsg: string | null;
		wbResultOk: boolean;
		applySettings: (controls: CameraControlsRequest, debounceMs?: number) => void;
		computeColourGains: (temp: number, t: number) => [number, number];
		temperature: number;
		tint: number;
		exposure: number;
	} = $props();
</script>

<div class="accordion-block s-routes-live-preview-camera-controls">
	<CameraControlsTrigger
		label={$m.cam_section_settings}
		info={$m.cam_section_settings_info}
		{open}
		{onToggle}
	/>

	{#if open}
		<div class="accordion-content settings-content s-routes-live-preview-camera-controls">
			{#if capabilitiesFailed}
				<p class="controls-unavailable s-routes-live-preview-camera-controls" role="alert">
					{$m.cam_capabilities_failed}
				</p>
			{:else if hasLiveControls}
				<!-- White Balance -->
				<div class="settings-block s-routes-live-preview-camera-controls">
					<span class="settings-label s-routes-live-preview-camera-controls">
						{$m.cam_wb}
					</span>
					<div class="wb-row s-routes-live-preview-camera-controls">
						<!-- wb_auto: auto white balance calibration -->
						<button
							class="wb-pipette s-routes-live-preview-camera-controls"
							onclick={handleWbCalibration}
							disabled={isWbCalibrating}
							aria-label={$m.cam_wb_calibrate_aria}
							title={$m.cam_wb_calibrate_aria}
						>
							{#if isWbCalibrating}
								<span
									class="material-symbols-outlined icon-sm s-routes-live-preview-camera-controls"
									aria-hidden="true">sync</span
								>
							{:else}
								<span
									class="material-symbols-outlined icon-sm s-routes-live-preview-camera-controls"
									aria-hidden="true">wb_auto</span
								>
							{/if}
						</button>
						<!-- colorize: click-to-neutralize (experimental) -->
						<button
							class="wb-pipette wb-picker-btn s-routes-live-preview-camera-controls"
							class:wb-picker-active={isWbPickerActive}
							onclick={handleWbPicker}
							disabled={isWbCalibrating}
							aria-label={isWbPickerActive ? $m.cam_wb_cancel_aria : $m.cam_wb_sample_aria}
							title={isWbPickerActive ? $m.cam_wb_cancel_aria : $m.cam_wb_sample_aria}
							aria-pressed={isWbPickerActive}
						>
							<span
								class="material-symbols-outlined icon-sm s-routes-live-preview-camera-controls"
								aria-hidden="true">colorize</span
							>
							<span class="wb-exp-badge s-routes-live-preview-camera-controls">exp</span>
						</button>
					</div>
					{#if isWbPickerActive}
						<p class="wb-picker-hint s-routes-live-preview-camera-controls">
							{$m.cam_wb_hint}
							<button
								class="wb-picker-cancel s-routes-live-preview-camera-controls"
								onclick={handleWbPicker}>{$m.common_cancel}</button
							>
						</p>
					{/if}
					{#if wbResultMsg}
						<p
							class:text-success={wbResultOk}
							class:text-error={!wbResultOk}
							class="focus-result-msg s-routes-live-preview-camera-controls"
						>
							{wbResultMsg}
						</p>
					{/if}
				</div>

				<div class="settings-block s-routes-live-preview-camera-controls">
					<span class="settings-label s-routes-live-preview-camera-controls"
						>{$m.cam_temperature}</span
					>
					<div class="slider-row s-routes-live-preview-camera-controls">
						<div class="slider-track-wrapper temp s-routes-live-preview-camera-controls">
							<input
								type="range"
								min="-100"
								max="100"
								bind:value={temperature}
								class="styled-range s-routes-live-preview-camera-controls"
								oninput={() =>
									applySettings({
										awb_enable: false,
										colour_gains: computeColourGains(temperature, tint)
									})}
							/>
						</div>
						<div class="slider-val s-routes-live-preview-camera-controls">
							{temperature}
						</div>
					</div>
				</div>

				<div class="settings-block s-routes-live-preview-camera-controls">
					<span class="settings-label s-routes-live-preview-camera-controls">{$m.cam_tint}</span>
					<div class="slider-row s-routes-live-preview-camera-controls">
						<div class="slider-track-wrapper tint s-routes-live-preview-camera-controls">
							<input
								type="range"
								min="-100"
								max="100"
								bind:value={tint}
								class="styled-range s-routes-live-preview-camera-controls"
								oninput={() =>
									applySettings({
										awb_enable: false,
										colour_gains: computeColourGains(temperature, tint)
									})}
							/>
						</div>
						<div class="slider-val s-routes-live-preview-camera-controls">{tint}</div>
					</div>
				</div>

				<div class="settings-block exposure-block s-routes-live-preview-camera-controls">
					<span class="settings-label s-routes-live-preview-camera-controls">{$m.cam_exposure}</span
					>
					<div
						class="exposure-val s-routes-live-preview-camera-controls"
						class:nonzero={exposure !== 0}
					>
						{exposure > 0 ? `+${exposure}` : exposure}
					</div>
					<input
						type="range"
						min="-3"
						max="3"
						step="1"
						bind:value={exposure}
						class="styled-range exposure-range s-routes-live-preview-camera-controls"
						oninput={() => applySettings({ ae_enable: true, exposure_value: exposure })}
					/>
					<div class="exposure-marks s-routes-live-preview-camera-controls">
						{#each [-3, -2, -1, 0, 1, 2, 3] as mark (mark)}
							<div
								class="e-mark s-routes-live-preview-camera-controls"
								class:active={mark === exposure}
							>
								<div class="e-tick s-routes-live-preview-camera-controls"></div>
								{#if Math.abs(mark) === 3 || mark === 0}
									<span class="s-routes-live-preview-camera-controls"
										>{mark > 0 ? `+${mark}` : mark}</span
									>
								{/if}
							</div>
						{/each}
					</div>
				</div>
			{:else}
				<!-- An empty section is what NEH-152 reported. A failed
                 capabilities request has its own message above; this one
                 covers a camera that lacks the controls. -->
				<p class="controls-unavailable s-routes-live-preview-camera-controls">
					{$m.cam_live_controls_unavailable}
				</p>
			{/if}
		</div>
	{/if}
</div>
