<script lang="ts">
	// The line under the capture screen's preview (NEH-346): for each pane,
	// the white balance, ISO, shutter speed and aperture read from the camera
	// that pane shows, from its device row ($lib/exposure, readValues), under
	// the left pane's half and the right pane's half. A value that was not
	// read is left out; a camera with nothing read shows nothing. Nothing in
	// it is a setting the screen chose.
	//
	// Version: 0.5.0

	import type { CameraDevice } from '$lib/api';
	import { m } from '$lib/i18n';
	import { readDeviceExposure, readValues } from '$lib/exposure';

	let {
		devices,
		indices,
		short = false
	}: {
		devices: CameraDevice[];
		/** The camera index each pane shows, the left pane's first. */
		indices: number[];
		/** The short names of automatic settings, below the Wide size; the full ones are the hover text. */
		short?: boolean;
	} = $props();

	let panes = $derived(
		indices.map((idx) => {
			const exposure = readDeviceExposure(devices.find((d) => d.index === idx)?.exposure);
			return {
				idx,
				values: readValues($m, exposure, short),
				title: short ? readValues($m, exposure).join(' · ') : undefined
			};
		})
	);
</script>

{#each panes as pane (pane.idx)}
	<div class="exposure-line-pane" data-exposure-line={pane.idx} title={pane.title}>
		{#each pane.values as value (value)}
			<span>{value}</span>
		{/each}
	</div>
{/each}
