<script lang="ts">
	// The camera rows at the top of the camera panel (CameraControls): the
	// capture mode, single or double; the camera the panel controls, chosen
	// from a dropdown in double mode; and whether that camera is connected.
	// CameraControls holds the devices and the selection.
	//
	// Version: 0.5.0

	import type { CameraDevice } from '$lib/api';
	import { m } from '$lib/i18n';

	let {
		cameraMode,
		onCameraModeChange,
		devices,
		selectedDevice,
		cameraDisplayName,
		selectedCameraIndex = $bindable(),
		showCameraDropdown = $bindable()
	}: {
		cameraMode: 'single' | 'double';
		onCameraModeChange: (mode: 'single' | 'double') => void;
		devices: CameraDevice[];
		selectedDevice: CameraDevice | undefined;
		cameraDisplayName: string;
		selectedCameraIndex: number;
		showCameraDropdown: boolean;
	} = $props();
</script>

<div class="camera-mode-row s-routes-live-preview-camera-controls">
	<label class="radio-label s-routes-live-preview-camera-controls">
		<div
			class="radio-circle s-routes-live-preview-camera-controls"
			class:active={cameraMode === 'single'}
			style="border-color: {cameraMode === 'single'
				? 'var(--color-light)'
				: 'var(--color-light-grey)'}"
		>
			{#if cameraMode === 'single'}<div
					class="radio-dot s-routes-live-preview-camera-controls"
					style="background: var(--color-light)"
				></div>{/if}
		</div>
		<span
			class="s-routes-live-preview-camera-controls"
			style="color: {cameraMode === 'single'
				? 'var(--color-light)'
				: 'var(--color-light-grey)'}; font-size: 12px;">{$m.cam_mode_single}</span
		>
		<input
			class="s-routes-live-preview-camera-controls"
			type="radio"
			style="display:none"
			checked={cameraMode === 'single'}
			onchange={() => onCameraModeChange('single')}
		/>
	</label>

	<label class="radio-label s-routes-live-preview-camera-controls">
		<div
			class="radio-circle s-routes-live-preview-camera-controls"
			style="border-color: {cameraMode === 'double'
				? 'var(--color-primary)'
				: 'var(--color-light-grey)'}"
		>
			{#if cameraMode === 'double'}<div
					class="radio-dot s-routes-live-preview-camera-controls"
					style="background: var(--color-primary)"
				></div>{/if}
		</div>
		<span
			class="s-routes-live-preview-camera-controls"
			style="color: {cameraMode === 'double'
				? 'var(--color-light)'
				: 'var(--color-light-grey)'}; font-size: 12px;">{$m.cam_mode_double}</span
		>
		<input
			class="s-routes-live-preview-camera-controls"
			type="radio"
			style="display:none"
			checked={cameraMode === 'double'}
			onchange={() => onCameraModeChange('double')}
		/>
	</label>
</div>

<div class="relative s-routes-live-preview-camera-controls">
	<button
		class="camera-selector s-routes-live-preview-camera-controls"
		onclick={() => cameraMode === 'double' && (showCameraDropdown = !showCameraDropdown)}
		style="cursor: {cameraMode === 'double' ? 'pointer' : 'default'}"
	>
		<svg
			class="s-routes-live-preview-camera-controls"
			width="16"
			height="16"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
		>
			<path
				class="s-routes-live-preview-camera-controls"
				d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"
			/>
			<circle class="s-routes-live-preview-camera-controls" cx="12" cy="13" r="4" />
		</svg>
		<span class="camera-name s-routes-live-preview-camera-controls">
			{cameraDisplayName}
		</span>
		{#if selectedDevice?.calibrated}
			<span class="cal-dot s-routes-live-preview-camera-controls" title={$m.cam_calibrated}>✓</span>
		{/if}
		{#if cameraMode === 'double'}
			<svg
				class="s-routes-live-preview-camera-controls"
				width="14"
				height="14"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
			</svg>
		{/if}
	</button>

	{#if showCameraDropdown && cameraMode === 'double'}
		<!-- svelte-ignore a11y_click_events_have_key_events -->
		<!-- svelte-ignore a11y_no_static_element_interactions -->
		<div
			class="fixed-backdrop s-routes-live-preview-camera-controls"
			onclick={() => (showCameraDropdown = false)}
		></div>
		<div class="camera-dropdown s-routes-live-preview-camera-controls">
			{#each devices as device (device.index)}
				<button
					class="camera-option s-routes-live-preview-camera-controls"
					class:selected={selectedCameraIndex === device.index}
					onclick={() => {
						selectedCameraIndex = device.index;
						showCameraDropdown = false;
					}}
				>
					<svg
						class="s-routes-live-preview-camera-controls"
						width="14"
						height="14"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<path
							class="s-routes-live-preview-camera-controls"
							d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"
						/>
						<circle class="s-routes-live-preview-camera-controls" cx="12" cy="13" r="4" />
					</svg>
					{`${device.label || device.model || $m.cam_fallback_name} [${device.index}]`}
					{#if device.calibrated}
						<span class="cal-dot s-routes-live-preview-camera-controls" title={$m.cam_calibrated}
							>✓</span
						>
					{/if}
				</button>
			{/each}
			{#if devices.length === 0}
				<div
					class="camera-option s-routes-live-preview-camera-controls"
					style="opacity:0.5; cursor:default"
				>
					{$m.cam_none_detected}
				</div>
			{/if}
		</div>
	{/if}
</div>

<div class="camera-status-row s-routes-live-preview-camera-controls">
	<span
		class="status-dot s-routes-live-preview-camera-controls"
		class:dot-connected={selectedDevice !== undefined}
		class:dot-disconnected={selectedDevice === undefined}
	></span>
	{#if selectedDevice !== undefined}
		<span class="status-label s-routes-live-preview-camera-controls">{$m.cam_connected}</span>
	{:else}
		<span class="status-label status-warn s-routes-live-preview-camera-controls"
			>{$m.camera_not_detected}</span
		>
	{/if}
</div>
