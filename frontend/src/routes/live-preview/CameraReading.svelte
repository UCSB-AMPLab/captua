<script lang="ts">
	import type { CameraDevice } from '$lib/api';
	import { m } from '$lib/i18n';
	import ExposureLine from './ExposureLine.svelte';
	let {
		devices,
		index,
		second,
		wide,
		focals,
		zoom
	}: {
		devices: CameraDevice[];
		index: number;
		second: boolean;
		wide: boolean;
		focals: Record<string, number | null>;
		zoom: number;
	} = $props();
	// Stepped zoom belongs to a device listing. A manual lens can only
	// report its focal length via a test image, so identify that reading.
	let device = $derived(devices.find((d) => d.index === index));
	let focal = $derived(device && !device.not_answering ? focals[device.hardware_id] : null);
	let step = $derived(device && !device.not_answering ? device.zoom_step : null);
</script>

<div
	class="camera-reading s-routes-live-preview-camera-reading"
	class:second
	class:wide
	data-reading={index}
>
	{#if wide && device?.model}<strong
			class="camera-reading-model s-routes-live-preview-camera-reading">{device.model}</strong
		>{/if}
	<ExposureLine
		devices={device && !device.not_answering ? [device] : []}
		indices={[index]}
		short={!wide}
	/>
	<b class="camera-reading-zoom s-routes-live-preview-camera-reading"
		>{$m.lv_optical}
		{#if step != null}{step}
			{device?.zoom_steps
				? $m.camcheck_zoom_of(device.zoom_steps - 1)
				: ''}{:else if focal != null}{$m.camcheck_focal_value(focal)}
			{$m.camcheck_mm}{:else}—{/if}</b
	>
	{#if focal != null && step == null}<small
			class="camera-reading-note s-routes-live-preview-camera-reading">{$m.lv_test_focal}</small
		>{/if}
	{#if wide}<small class="camera-reading-note s-routes-live-preview-camera-reading"
			>{$m.lv_screen_zoom} · {Math.round(zoom * 100)}%</small
		>
	{/if}
</div>
