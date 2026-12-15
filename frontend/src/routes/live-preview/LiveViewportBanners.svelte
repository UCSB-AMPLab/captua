<script lang="ts">
	// The banners over the capture screen's viewport (LiveViewport): the volume
	// has no stem; a capture is still in flight after 10 s, is being checked
	// after a timeout, or was found by the check (NEH-381); the last capture
	// failed (NEH-72), with "Release the cameras" for an administrator when
	// another person's quick scan holds them (NEH-354); and, below them, the
	// preview's failure in last-pair mode or "Reconnecting". The capture
	// error banner clears on the next good capture (`reportSuccess`).
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { cameraStatus } from '$lib/stores/cameras';
	import { userRole } from '$lib/stores/auth';

	let {
		needsStem,
		captureReady,
		stemNote,
		stemFormHref,
		releasingCameras,
		onReleaseCameras,
		lastPair,
		previewFailed,
		previewConnectError
	}: {
		needsStem: boolean;
		captureReady: boolean;
		stemNote: string;
		stemFormHref: string;
		releasingCameras: boolean;
		onReleaseCameras: () => void;
		lastPair: boolean;
		previewFailed: boolean;
		previewConnectError: boolean;
	} = $props();
</script>

<!-- Banners: the volume has no stem, or the last capture failed
           (NEH-72). The capture-error banner clears on the next good capture
           (`reportSuccess`), so it cannot stay up in the middle of a
           sequence. -->
{#if needsStem && captureReady}
	<div class="needs-stem-banner s-routes-live-preview-live-viewport" role="alert">
		<span
			class="material-symbols-outlined icon-sm s-routes-live-preview-live-viewport"
			aria-hidden="true">warning</span
		>
		<span class="s-routes-live-preview-live-viewport">{$m.lv_needs_stem}</span>
		{#if stemNote}
			<span class="needs-stem-note s-routes-live-preview-live-viewport">{stemNote}</span>
		{:else if stemFormHref}
			<a class="needs-stem-link s-routes-live-preview-live-viewport" href={stemFormHref}
				>{$m.lv_needs_stem_link}</a
			>
		{/if}
	</div>
{:else if $cameraStatus.notice}
	<!-- NEH-381: a capture still in flight after 10 s, one that ended in
             a timeout and is being checked, or one the check found. -->
	<div class="capture-note-banner s-routes-live-preview-live-viewport" role="status">
		{#if $cameraStatus.notice === 'found'}
			<span
				class="material-symbols-outlined icon-sm s-routes-live-preview-live-viewport"
				aria-hidden="true">check_circle</span
			>
		{:else}
			<span
				class="material-symbols-outlined icon-sm s-routes-live-preview-live-viewport"
				aria-hidden="true">sync</span
			>
		{/if}
		{$cameraStatus.notice === 'still_working'
			? $m.lv_capture_still_working
			: $cameraStatus.notice === 'maybe_saved'
				? $m.lv_capture_maybe_saved
				: $m.lv_capture_found}
	</div>
{:else if $cameraStatus.captureError}
	<div class="capture-error-banner s-routes-live-preview-live-viewport" role="alert">
		<span class="material-symbols-outlined icon-sm s-routes-live-preview-live-viewport">error</span>
		<!-- `||`, not `??`: an empty message must also fall back to the
               catalogue, or the banner shows no text. -->
		{$cameraStatus.errorMessage || $m.lv_capture_error}
		{#if $cameraStatus.hold && $userRole === 'admin'}
			<button
				class="btn btn-ghost lv-release-cameras s-routes-live-preview-live-viewport"
				onclick={onReleaseCameras}
				disabled={releasingCameras}
			>
				{$m.qs_release_cameras}
			</button>
		{/if}
	</div>
{/if}

{#if lastPair}
	<!-- NEH-334: nothing retries in last-pair mode, so one failure says
             how to try again instead of "Reconnecting". -->
	{#if previewFailed}
		<div
			class="reconnect-banner preview-failed s-routes-live-preview-live-viewport"
			class:stacked={$cameraStatus.captureError}
			role="status"
		>
			<span
				class="material-symbols-outlined icon-sm s-routes-live-preview-live-viewport"
				aria-hidden="true">error</span
			>
			{$m.lv_preview_failed}
		</div>
	{/if}
{:else if previewConnectError}
	<div
		class="reconnect-banner s-routes-live-preview-live-viewport"
		class:stacked={$cameraStatus.captureError}
	>
		<svg
			class="s-routes-live-preview-live-viewport"
			width="16"
			height="16"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
		>
			<path
				class="s-routes-live-preview-live-viewport"
				d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"
			/>
		</svg>
		{$m.lv_reconnecting}
	</div>
{/if}
