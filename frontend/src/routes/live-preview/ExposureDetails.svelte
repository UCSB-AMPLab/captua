<script lang="ts">
	// One camera's exposure in the camera details of the camera check
	// (NEH-346): rows of the details' list, read from its device row
	// ($lib/exposure, readDeviceExposure). Each setting read from the camera
	// is shown as the camera names it, or as automatic in the interface's
	// language when the camera chooses it (NEH-519); one that is not the unit's choice, or
	// that Captua could not set, is marked. A camera on which Captua sets no
	// exposure (the Pi cameras, a CHDK body until its Lua is known) gets one
	// row saying so. Nothing for a device row without `exposure`.
	//
	// Version: 0.5.2

	import type { CameraDevice } from '$lib/api';
	import { m } from '$lib/i18n';
	import { EXPOSURE_KEYS, readDeviceExposure, readValue, settingName } from '$lib/exposure';

	let { device }: { device: CameraDevice | null | undefined } = $props();

	let exposure = $derived(readDeviceExposure(device?.exposure));
	let shown = $derived(
		exposure ? EXPOSURE_KEYS.filter((k) => typeof exposure?.read[k] === 'string') : []
	);
</script>

{#if exposure && exposure.settable.length === 0}
	<dt>{$m.exposure_setting_title}</dt>
	<dd data-exposure-not-set>{$m.camcheck_exposure_not_set}</dd>
{:else if exposure}
	{#each shown as key (key)}
		{@const differs = exposure.differs.includes(key)}
		{@const unconfirmed = exposure.unconfirmed.includes(key)}
		<dt>{settingName($m, key)}</dt>
		<dd class:exposure-off={differs || unconfirmed} data-exposure={key}>
			{readValue($m, key, exposure.read[key] ?? '')}{#if unconfirmed}
				<span class="exposure-dd-mark"> · {$m.camcheck_exposure_unconfirmed}</span>
			{:else if differs}
				<span class="exposure-dd-mark"> · {$m.camcheck_exposure_differs}</span>
			{/if}
		</dd>
	{/each}
{/if}
