<script lang="ts">
	// The Basic section of the camera panel (CameraControls): the selected
	// camera's orientation, in 90° steps (stepRotation, which reports upward),
	// and the shutter speed, ISO, aperture and capture format the camera
	// offers, each a trigger for its dropdown. The dropdowns themselves are
	// rendered by CameraControls outside the scrolling panel, at the position
	// of the trigger buttons bound here; it holds every value shown.
	//
	// Version: 0.5.0

	import type { CameraCapabilities, CameraDevice } from '$lib/api';
	import { m } from '$lib/i18n';
	import CameraControlsTrigger from './CameraControlsTrigger.svelte';

	let {
		open,
		onToggle,
		selectedCameraIndex,
		rotateDeg,
		stepRotation,
		capabilities,
		capabilitiesFailed,
		hasExposurePickers,
		isDSLR,
		hasFormatChoice,
		selectedDevice,
		openDropdown,
		openBasicDropdown,
		cameraShutter,
		cameraIso,
		cameraDslrAperture,
		aperture,
		cameraDslrFormat,
		formatNote,
		shutterBtnEl = $bindable(null),
		isoBtnEl = $bindable(null),
		apertureBtnEl = $bindable(null),
		formatBtnEl = $bindable(null)
	}: {
		open: boolean;
		onToggle: () => void;
		selectedCameraIndex: number;
		rotateDeg: Record<number, number>;
		stepRotation: (delta: number) => void;
		capabilities: CameraCapabilities | null;
		capabilitiesFailed: boolean;
		hasExposurePickers: boolean;
		isDSLR: boolean;
		hasFormatChoice: boolean;
		selectedDevice: CameraDevice | undefined;
		openDropdown: 'shutter' | 'iso' | 'aperture' | 'format' | null;
		openBasicDropdown: (which: 'shutter' | 'iso' | 'aperture' | 'format') => void;
		cameraShutter: Record<number, string>;
		cameraIso: Record<number, string>;
		cameraDslrAperture: Record<number, string>;
		aperture: string;
		cameraDslrFormat: Record<number, string>;
		formatNote: (value: string) => string | null;
		shutterBtnEl?: HTMLElement | null;
		isoBtnEl?: HTMLElement | null;
		apertureBtnEl?: HTMLElement | null;
		formatBtnEl?: HTMLElement | null;
	} = $props();
</script>

<div class="accordion-block s-routes-live-preview-camera-controls">
	<CameraControlsTrigger
		label={$m.cam_section_basic}
		info={$m.cam_section_basic_info}
		{open}
		{onToggle}
	/>

	{#if open}
		<div class="accordion-content s-routes-live-preview-camera-controls">
			<div class="control-row s-routes-live-preview-camera-controls">
				<span class="control-label s-routes-live-preview-camera-controls">{$m.cam_orientation}</span
				>
				<div class="orientation-row s-routes-live-preview-camera-controls">
					<button
						class="rotate-step-btn s-routes-live-preview-camera-controls"
						onclick={() => stepRotation(-90)}
						aria-label={$m.cam_rotate_ccw}
					>
						<svg
							class="s-routes-live-preview-camera-controls"
							width="14"
							height="14"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2.5"
						>
							<path
								class="s-routes-live-preview-camera-controls"
								d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"
							/>
							<path class="s-routes-live-preview-camera-controls" d="M3 3v5h5" />
						</svg>
					</button>
					<span class="orientation-label s-routes-live-preview-camera-controls"
						>{rotateDeg[selectedCameraIndex] ?? 0}°</span
					>
					<button
						class="rotate-step-btn s-routes-live-preview-camera-controls"
						onclick={() => stepRotation(90)}
						aria-label={$m.cam_rotate_cw}
					>
						<svg
							class="s-routes-live-preview-camera-controls"
							width="14"
							height="14"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2.5"
						>
							<path
								class="s-routes-live-preview-camera-controls"
								d="M21 12a9 9 0 1 1-9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"
							/>
							<path class="s-routes-live-preview-camera-controls" d="M21 3v5h-5" />
						</svg>
					</button>
				</div>
			</div>

			{#if capabilitiesFailed}
				<p class="controls-unavailable s-routes-live-preview-camera-controls" role="alert">
					{$m.cam_capabilities_failed}
				</p>
			{:else if capabilities}
				{#if hasExposurePickers}
					<div class="control-row s-routes-live-preview-camera-controls">
						<span class="control-label s-routes-live-preview-camera-controls">{$m.cam_shutter}</span
						>
						<!-- `bind:this` gives `openBasicDropdown` the button's position -->
						<button
							bind:this={shutterBtnEl}
							class="control-btn s-routes-live-preview-camera-controls"
							class:open={openDropdown === 'shutter'}
							onclick={() => openBasicDropdown('shutter')}
						>
							<span class="s-routes-live-preview-camera-controls"
								>{cameraShutter[selectedCameraIndex] ?? '1/125s'}</span
							>
							<svg
								class="s-routes-live-preview-camera-controls"
								width="14"
								height="14"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
								style="transform: rotate({openDropdown === 'shutter'
									? 180
									: 0}deg); transition: transform 0.2s"
							>
								<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
							</svg>
						</button>
					</div>

					<div class="control-row s-routes-live-preview-camera-controls">
						<span class="control-label s-routes-live-preview-camera-controls">ISO</span>
						<button
							bind:this={isoBtnEl}
							class="control-btn s-routes-live-preview-camera-controls"
							class:open={openDropdown === 'iso'}
							onclick={() => openBasicDropdown('iso')}
						>
							<span class="s-routes-live-preview-camera-controls"
								>{cameraIso[selectedCameraIndex] ?? '100'}</span
							>
							<svg
								class="s-routes-live-preview-camera-controls"
								width="14"
								height="14"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
								style="transform: rotate({openDropdown === 'iso'
									? 180
									: 0}deg); transition: transform 0.2s"
							>
								<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
							</svg>
						</button>
					</div>
				{/if}

				{#if selectedDevice?.has_aperture_control}
					<div class="control-row s-routes-live-preview-camera-controls">
						<span class="control-label s-routes-live-preview-camera-controls"
							>{$m.cam_aperture}</span
						>
						<button
							bind:this={apertureBtnEl}
							class="control-btn s-routes-live-preview-camera-controls"
							class:open={openDropdown === 'aperture'}
							onclick={() => openBasicDropdown('aperture')}
						>
							<span class="s-routes-live-preview-camera-controls"
								>{isDSLR ? (cameraDslrAperture[selectedCameraIndex] ?? '5.6') : aperture}</span
							>
							<svg
								class="s-routes-live-preview-camera-controls"
								width="14"
								height="14"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
								style="transform: rotate({openDropdown === 'aperture'
									? 180
									: 0}deg); transition: transform 0.2s"
							>
								<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
							</svg>
						</button>
					</div>
				{/if}

				{#if hasFormatChoice}
					{@const selectedFormat = cameraDslrFormat[selectedCameraIndex] ?? 'JPEG'}
					{@const note = formatNote(selectedFormat)}
					<div class="control-row s-routes-live-preview-camera-controls">
						<span class="control-label s-routes-live-preview-camera-controls">{$m.cam_format}</span>
						<button
							bind:this={formatBtnEl}
							class="control-btn s-routes-live-preview-camera-controls"
							class:open={openDropdown === 'format'}
							onclick={() => openBasicDropdown('format')}
						>
							<span class="s-routes-live-preview-camera-controls">{selectedFormat}</span>
							<svg
								class="s-routes-live-preview-camera-controls"
								width="14"
								height="14"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
								style="transform: rotate({openDropdown === 'format'
									? 180
									: 0}deg); transition: transform 0.2s"
							>
								<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
							</svg>
						</button>
					</div>
					{#if note}
						<p class="dslr-note s-routes-live-preview-camera-controls">{note}</p>
					{/if}
				{/if}
			{/if}
		</div>
	{/if}
</div>
