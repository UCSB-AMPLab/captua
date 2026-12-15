<script lang="ts">
	// The Histogram section of the camera panel (CameraControls): the red,
	// green and blue histogram of the selected camera's preview, from the
	// histogram store that LiveViewport fills, or a line saying no frame has
	// arrived yet.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { histogramStore } from '$lib/stores/histogram';
	import CameraControlsTrigger from './CameraControlsTrigger.svelte';

	let {
		open,
		onToggle,
		selectedCameraIndex
	}: {
		open: boolean;
		onToggle: () => void;
		selectedCameraIndex: number;
	} = $props();
</script>

<div class="accordion-block s-routes-live-preview-camera-controls">
	<CameraControlsTrigger label={$m.cam_histogram} info={$m.cam_histogram_info} {open} {onToggle} />

	{#if open}
		{@const hist = $histogramStore[selectedCameraIndex] ?? { r: [], g: [], b: [] }}
		<!-- The store starts with thirty zeros per camera, so the array length
             does not tell "no data" from "measured": the check is whether any
             bar has height. A real image, even a black one, piles its pixels
             into the first bin and normalizes it to 100, so all zeros happen
             only when no frame has arrived. -->
		{@const hasData = hist.r.some((v) => v > 0)}
		<div class="accordion-content s-routes-live-preview-camera-controls">
			{#if hasData}
				<div class="histogram s-routes-live-preview-camera-controls">
					{#each { length: 30 } as _, i (i)}
						<div class="bar-group s-routes-live-preview-camera-controls">
							<div
								class="bar red s-routes-live-preview-camera-controls"
								style="height:{hist.r[i] ?? 0}%"
							></div>
							<div
								class="bar green s-routes-live-preview-camera-controls"
								style="height:{hist.g[i] ?? 0}%"
							></div>
							<div
								class="bar blue s-routes-live-preview-camera-controls"
								style="height:{hist.b[i] ?? 0}%"
							></div>
						</div>
					{/each}
				</div>
				<div class="hist-legend s-routes-live-preview-camera-controls">
					<div class="leg s-routes-live-preview-camera-controls">
						<div class="leg-dot r s-routes-live-preview-camera-controls"></div>
						<span class="s-routes-live-preview-camera-controls">R</span>
					</div>
					<div class="leg s-routes-live-preview-camera-controls">
						<div class="leg-dot g s-routes-live-preview-camera-controls"></div>
						<span class="s-routes-live-preview-camera-controls">G</span>
					</div>
					<div class="leg s-routes-live-preview-camera-controls">
						<div class="leg-dot b s-routes-live-preview-camera-controls"></div>
						<span class="s-routes-live-preview-camera-controls">B</span>
					</div>
				</div>
			{:else}
				<!-- Without this message an empty rectangle reads as something
                 broken rather than as a chart waiting for data. The message has
                 no box, like the one in the Settings section: the box belongs
                 to the chart, and with no chart there is no box. The R/G/B
                 legend is hidden too while there are no bars to explain. -->
				<p class="controls-unavailable s-routes-live-preview-camera-controls">
					{$m.cam_histogram_empty}
				</p>
			{/if}
		</div>
	{/if}
</div>
