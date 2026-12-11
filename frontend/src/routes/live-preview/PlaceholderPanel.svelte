<script lang="ts">
	// The panel of a placeholder in the image window of the capture screen
	// (+page.svelte, NEH-317): where the missing opening goes between its
	// neighbours, the note and what it should hold, and once filled the
	// question whether another opening is missing there, with "Capture another
	// here" and "That was the last one"; then the line on order and file names
	// and the link to the close dialog. The screen holds the state and sends
	// the captures.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { recordsApi, type Record as ApiRecord } from '$lib/api';
	import MissingPage from '$lib/components/MissingPage.svelte';

	let {
		hole,
		retaking,
		refreshFailed,
		afterSequence,
		neighbours,
		filled,
		anotherError,
		refreshing,
		leaving,
		anotherBusy,
		captureLocked,
		retryRefresh,
		captureAnother,
		continueAfterCapture,
		onCloseHole
	}: {
		hole: ApiRecord;
		retaking: boolean;
		refreshFailed: boolean;
		afterSequence: number;
		neighbours: { prev: ApiRecord | null; next: ApiRecord | null };
		filled: { holeId: number; lastId: number } | null;
		anotherError: string | null;
		refreshing: boolean;
		leaving: boolean;
		anotherBusy: boolean;
		captureLocked: boolean;
		retryRefresh: () => void;
		captureAnother: () => void;
		continueAfterCapture: () => void;
		onCloseHole: () => void;
	} = $props();

	// Left, right, then images without a role.
	function sideOrder(role?: string | null): number {
		return role === 'left' ? 0 : role === 'right' ? 1 : 2;
	}
</script>

{#snippet neighbourSpread(record: ApiRecord)}
	<div class="ph-spread s-routes-live-preview-page">
		<div class="ph-pages s-routes-live-preview-page">
			<!-- Left before right, then images without a role, as the grid and the strip. -->
			{#each [...(record.images ?? [])].sort((a, b) => sideOrder(a.role) - sideOrder(b.role) || a.id - b.id) as img (img.id)}
				<img
					class="ph-thumb s-routes-live-preview-page"
					src={recordsApi.getImageThumbnailUrl(img.id)}
					alt=""
					draggable="false"
				/>
			{/each}
		</div>
		{#if record.sequence != null}<span class="ph-caption s-routes-live-preview-page"
				>{$m.retakes_sequence(record.sequence)}</span
			>{/if}
	</div>
{/snippet}

<div class="ph-panel s-routes-live-preview-page">
	{#if !refreshFailed}
		<h2 class="ph-title s-routes-live-preview-page">{$m.cap_title(afterSequence)}</h2>

		<div class="ph-where s-routes-live-preview-page" role="group" aria-labelledby="ph-where-label">
			<span class="ph-label s-routes-live-preview-page" id="ph-where-label">{$m.cap_where}</span>
			<div class="ph-row s-routes-live-preview-page">
				{#if neighbours.prev}{@render neighbourSpread(neighbours.prev)}{/if}
				<div class="ph-spread ph-this s-routes-live-preview-page">
					<div class="ph-pages s-routes-live-preview-page">
						<div class="ph-empty s-routes-live-preview-page"><MissingPage side="left" /></div>
						<div class="ph-empty s-routes-live-preview-page"><MissingPage side="right" /></div>
					</div>
					{#if !filled && hole.sequence != null}<span class="ph-caption s-routes-live-preview-page"
							>{$m.retakes_sequence(hole.sequence)}</span
						>{/if}
				</div>
				{#if neighbours.next}{@render neighbourSpread(neighbours.next)}{/if}
			</div>
		</div>
	{/if}

	{#if hole.missing_note || hole.missing_expected}
		<div class="ph-note s-routes-live-preview-page">
			{#if hole.missing_request_id}<span class="ph-label s-routes-live-preview-page"
					>{$m.cap_from_review}</span
				>{/if}
			{#if hole.missing_note}<p class="ph-note-text s-routes-live-preview-page">
					{hole.missing_note}
				</p>{/if}
			{#if hole.missing_expected}<p class="ph-expected s-routes-live-preview-page">
					{hole.missing_expected}
				</p>{/if}
		</div>
	{/if}

	{#if filled}
		<section class="ph-after s-routes-live-preview-page" aria-labelledby="ph-after-label">
			<span class="ph-label s-routes-live-preview-page" id="ph-after-label">{$m.cap_after}</span>
			<p class="ph-after-q s-routes-live-preview-page" role="status">{$m.cap_another_q}</p>
			{#if anotherError}<p class="ph-error s-routes-live-preview-page" role="alert">
					{$m.lvm_retake_error(anotherError)}
				</p>{/if}
			{#if refreshFailed}
				<p class="ph-error s-routes-live-preview-page" role="alert">{$m.cap_refresh_error}</p>
			{/if}
			<div class="ph-actions s-routes-live-preview-page">
				{#if refreshFailed}
					<button
						class="btn btn-secondary s-routes-live-preview-page"
						disabled={refreshing || leaving}
						onclick={retryRefresh}>{$m.common_retry}</button
					>
				{/if}
				<button
					class="btn btn-recapture s-routes-live-preview-page"
					disabled={anotherBusy || leaving || refreshFailed || refreshing || captureLocked}
					onclick={captureAnother}>{$m.cap_another}</button
				>
				<button
					class="btn btn-secondary s-routes-live-preview-page"
					disabled={anotherBusy || leaving}
					onclick={continueAfterCapture}>{$m.cap_last}</button
				>
			</div>
		</section>
	{/if}

	{#if !refreshFailed}<p class="ph-order s-routes-live-preview-page">
			{$m.cap_order_note(afterSequence, null)}
		</p>{/if}

	{#if !filled}
		<button
			class="ph-nothing s-routes-live-preview-page"
			disabled={retaking || leaving}
			onclick={onCloseHole}>{$m.cap_nothing_link}</button
		>
	{/if}
</div>
