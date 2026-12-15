<script lang="ts">
	// The camera details over the camera check (NEH-339, NEH-346): for each
	// camera, by the page it takes, its connection, its model and the exposure
	// it is on (ExposureDetails); "Check alignment with the card" (NEH-462,
	// onAlignment, which needs `alignmentButton` to return focus to), "Change
	// which camera is which" when the capture screen offers it (NEH-343), and
	// Close. CameraCheck holds the devices and what opens from here.
	//
	// Version: 0.5.0

	import type { CameraDevice } from '$lib/api';
	import { m } from '$lib/i18n';
	import { dismissible, trapFocus } from '$lib/dialog';
	import ExposureDetails from './ExposureDetails.svelte';
	import { SIDES, type Side } from './camera-check';

	let {
		deviceOf,
		reach,
		operating,
		alignmentButton = $bindable(null),
		onAlignment,
		onChangeRoles,
		changeRoles,
		onClose
	}: {
		deviceOf: (side: Side) => CameraDevice | null;
		// 'unknown' while the device list has not been read.
		reach: (side: Side) => 'ok' | 'down' | 'unknown';
		// The cameras are working: the actions wait.
		operating: boolean;
		alignmentButton?: HTMLButtonElement | null;
		onAlignment: () => void;
		// Present when the capture screen offers "Which camera is this?".
		onChangeRoles?: () => void;
		changeRoles: () => void;
		onClose: () => void;
	} = $props();
</script>

<div
	class="modal-backdrop s-routes-live-preview-camera-check"
	use:dismissible={{ onDismiss: onClose }}
>
	<div
		class="modal-card cd-card dialog-fit s-routes-live-preview-camera-check"
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		aria-labelledby="cd-title"
		use:trapFocus
	>
		<h3 class="modal-title s-routes-live-preview-camera-check" id="cd-title">
			{$m.camcheck_details_title}
		</h3>
		<div class="cd-grid s-routes-live-preview-camera-check">
			{#each SIDES as side (side)}
				{@const device = deviceOf(side)}
				{@const conn = reach(side)}
				<div class="cd-cam s-routes-live-preview-camera-check" data-details={side}>
					<span class="ck-label s-routes-live-preview-camera-check"
						>{$m.camcheck_details_camera(side)}</span
					>
					<dl class="s-routes-live-preview-camera-check">
						<dt class="s-routes-live-preview-camera-check">{$m.camcheck_connection}</dt>
						<dd class="s-routes-live-preview-camera-check" class:is-error={conn === 'down'}>
							{conn === 'ok'
								? $m.camcheck_connected
								: conn === 'down'
									? $m.camcheck_cannot_reach
									: '—'}
						</dd>
						<dt class="s-routes-live-preview-camera-check">{$m.camcheck_model}</dt>
						<dd class="s-routes-live-preview-camera-check">{device?.model || '—'}</dd>
						<ExposureDetails {device} />
					</dl>
				</div>
			{/each}
		</div>
		<div class="modal-actions s-routes-live-preview-camera-check">
			<button
				class="modal-btn change s-routes-live-preview-camera-check"
				bind:this={alignmentButton}
				onclick={onAlignment}
				disabled={operating}>{$m.align_check_open}</button
			>
			{#if onChangeRoles}
				<button
					class="modal-btn change s-routes-live-preview-camera-check"
					onclick={changeRoles}
					disabled={operating}>{$m.camwhich_open}</button
				>
			{/if}
			<button class="modal-btn cancel s-routes-live-preview-camera-check" onclick={onClose}
				>{$m.common_close}</button
			>
		</div>
	</div>
</div>
