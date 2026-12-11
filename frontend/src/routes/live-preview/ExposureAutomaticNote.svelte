<script lang="ts">
	// The colour card step's sentence for a camera on automatic exposure
	// (NEH-412): the camera's name and what it read as automatic when the set
	// opened (the set's `automatic`, $lib/colour-card), and that the exposure
	// can then change between the shot and the pages. The shots are not
	// refused. Nothing when the camera read nothing as automatic, which is
	// the case for a camera that took the unit's chosen exposure.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { EXPOSURE_KEYS, settingNames, type ExposureKey } from '$lib/exposure';

	let { camera, settings }: { camera: string; settings: string[] | undefined } = $props();

	let keys = $derived(EXPOSURE_KEYS.filter((k): k is ExposureKey => (settings ?? []).includes(k)));
</script>

{#if keys.length}
	<p class="cc-exposure-note" data-cc-automatic>
		{$m.cc_exposure_automatic(camera, settingNames($m, keys), keys.length)}
	</p>
{/if}
