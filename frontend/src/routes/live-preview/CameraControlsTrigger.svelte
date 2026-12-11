<script lang="ts">
	// The trigger of one section of the camera panel (CameraControls): the
	// section's name, an information mark whose title explains the section,
	// and a chevron turned while the section is open.
	//
	// Version: 0.5.0

	let {
		label,
		info,
		open,
		onToggle
	}: {
		label: string;
		info: string;
		open: boolean;
		onToggle: () => void;
	} = $props();
</script>

<button class="accordion-trigger s-routes-live-preview-camera-controls" onclick={onToggle}>
	<div class="acc-left s-routes-live-preview-camera-controls">
		<span class="s-routes-live-preview-camera-controls">{label}</span>
		<span class="info-wrap s-routes-live-preview-camera-controls" title={info} aria-hidden="true">
			<svg
				width="12"
				height="12"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
				class="info-icon s-routes-live-preview-camera-controls"
			>
				<circle class="s-routes-live-preview-camera-controls" cx="12" cy="12" r="10" /><line
					class="s-routes-live-preview-camera-controls"
					x1="12"
					y1="8"
					x2="12"
					y2="12"
				/><line class="s-routes-live-preview-camera-controls" x1="12" y1="16" x2="12.01" y2="16" />
			</svg>
		</span>
	</div>
	<svg
		width="14"
		height="14"
		viewBox="0 0 24 24"
		fill="none"
		stroke="currentColor"
		stroke-width="2"
		class="chevron s-routes-live-preview-camera-controls"
		class:rotated={open}
	>
		<polyline class="s-routes-live-preview-camera-controls" points="6 9 12 15 18 9" />
	</svg>
</button>
