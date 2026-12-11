<script lang="ts">
	// What the capture screen (+page.svelte) shows in place of its capture
	// controls: the note for cameras the testing account cannot set up, the
	// guide's pause after a failed read, the guide's end, or the recapture
	// turn's block panel, in that order of precedence. The screen holds the
	// state and renders this only while one of them applies.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { retakeUrl } from '$lib/queue';
	import type { RetakeSummaryVolume } from '$lib/api';
	import type { preferredRetakeVolume } from '$lib/recapture-turn';

	let {
		setupBlocked,
		guidePaused,
		guideEnd,
		volumeName,
		guideRetrying,
		blockNext,
		isAdmin,
		handleBack,
		retryGuide,
		onOverride
	}: {
		setupBlocked: boolean;
		guidePaused: boolean;
		guideEnd: { turnNew: boolean; other: RetakeSummaryVolume | null } | null;
		volumeName: string;
		guideRetrying: boolean;
		blockNext: ReturnType<typeof preferredRetakeVolume>;
		isAdmin: boolean;
		handleBack: () => void;
		retryGuide: () => void;
		onOverride: () => void;
	} = $props();
</script>

{#if setupBlocked}
	<div class="turn-stage s-routes-live-preview-page">
		<section
			class="turn-block setup-blocked s-routes-live-preview-page"
			aria-labelledby="setup-blocked-title"
		>
			<div class="turn-block-head s-routes-live-preview-page">
				<span
					class="material-symbols-outlined turn-block-icon s-routes-live-preview-page"
					aria-hidden="true">photo_camera</span
				>
				<p id="setup-blocked-title" class="turn-block-body s-routes-live-preview-page">
					{$m.testing_cameras_not_set_up}
				</p>
			</div>
			<div class="turn-block-actions s-routes-live-preview-page">
				<button class="btn btn-ghost s-routes-live-preview-page" onclick={handleBack}
					>{$m.camwhich_leave}</button
				>
			</div>
		</section>
	</div>
{:else if guidePaused}
	<div class="turn-stage s-routes-live-preview-page">
		<section
			class="guide-end guide-paused s-routes-live-preview-page"
			aria-labelledby="guide-paused-title"
		>
			<span
				class="material-symbols-outlined guide-paused-icon s-routes-live-preview-page"
				aria-hidden="true">error</span
			>
			{#if volumeName}<p class="guide-end-volume s-routes-live-preview-page">{volumeName}</p>{/if}
			<p id="guide-paused-title" class="guide-end-title s-routes-live-preview-page" role="alert">
				{$m.retakes_load_error}
			</p>
			<div class="turn-actions s-routes-live-preview-page">
				<button
					class="btn btn-recapture btn-lg s-routes-live-preview-page"
					disabled={guideRetrying}
					onclick={retryGuide}>{$m.common_retry}</button
				>
			</div>
		</section>
	</div>
{:else if guideEnd}
	<div class="turn-stage s-routes-live-preview-page">
		<section class="guide-end s-routes-live-preview-page" aria-labelledby="guide-end-title">
			<span
				class="material-symbols-outlined guide-end-icon s-routes-live-preview-page"
				aria-hidden="true">check_circle</span
			>
			{#if volumeName}<p class="guide-end-volume s-routes-live-preview-page">{volumeName}</p>{/if}
			<h2 id="guide-end-title" class="guide-end-title s-routes-live-preview-page">
				{$m.guide_done(guideEnd.turnNew)}
			</h2>
			<div class="turn-actions s-routes-live-preview-page">
				<a class="btn btn-primary btn-lg s-routes-live-preview-page" href="/dashboard/queue"
					>{$m.guide_done_queue}</a
				>
				{#if guideEnd.other}
					<!-- Another volume on the same route: a full load, so the page reads its new address. -->
					<a
						class="btn btn-recapture btn-lg s-routes-live-preview-page"
						data-sveltekit-reload
						href={retakeUrl(
							guideEnd.other.projectId,
							guideEnd.other.volumeId,
							guideEnd.other.firstPendingRecordId
						)}>{$m.guide_done_more}</a
					>
				{/if}
			</div>
		</section>
	</div>
{:else}
	<div class="turn-stage s-routes-live-preview-page">
		<section class="turn-block s-routes-live-preview-page" aria-labelledby="turn-block-title">
			<div class="turn-block-head s-routes-live-preview-page">
				<span
					class="material-symbols-outlined turn-block-icon s-routes-live-preview-page"
					aria-hidden="true">lock</span
				>
				<h2 id="turn-block-title" class="turn-block-title s-routes-live-preview-page">
					{$m.block_title}
				</h2>
			</div>
			<p class="turn-block-body s-routes-live-preview-page">{$m.block_body}</p>
			{#if blockNext}
				<p class="turn-block-next s-routes-live-preview-page">
					<svg
						class="s-routes-live-preview-page"
						width="28"
						height="28"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
						stroke-linecap="round"
						aria-hidden="true"
						><path class="s-routes-live-preview-page" d="M3 12a9 9 0 1 0 3-6.7" /><path
							class="s-routes-live-preview-page"
							d="M3 4v5h5"
						/></svg
					>
					<span class="s-routes-live-preview-page"
						>{$m.block_next(blockNext.name, blockNext.pending)}</span
					>
				</p>
			{/if}
			<div class="turn-actions s-routes-live-preview-page">
				{#if blockNext}
					<!-- Another volume on the same route: a full load, so the page reads its new address. -->
					<a
						class="btn btn-recapture btn-lg s-routes-live-preview-page"
						data-sveltekit-reload
						href={retakeUrl(
							blockNext.projectId,
							blockNext.volumeId,
							blockNext.firstPendingRecordId
						)}>{$m.block_cta(blockNext.name)}</a
					>
				{/if}
				<a class="btn btn-ghost btn-lg s-routes-live-preview-page" href="/dashboard/queue"
					>{$m.block_back}</a
				>
				{#if isAdmin}
					<button
						class="btn btn-ghost turn-block-admin s-routes-live-preview-page"
						onclick={onOverride}>{$m.block_admin}</button
					>
				{/if}
			</div>
		</section>
	</div>
{/if}
