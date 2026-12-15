<script lang="ts">
	// The guide's bar in the image window of the capture screen (+page.svelte):
	// "Recapture k of N" for the volume, the progress, "Skip for now", and the
	// folios the next record's rejection names. The screen holds the guide.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';

	let {
		guide,
		retaking,
		guidePosition,
		volumeName,
		guideDone,
		filled,
		anotherBusy,
		leaving,
		guideNextFolios,
		skipGuided
	}: {
		guide: { total: number };
		retaking: boolean;
		guidePosition: number;
		volumeName: string;
		guideDone: number;
		filled: { holeId: number; lastId: number } | null;
		anotherBusy: boolean;
		leaving: boolean;
		guideNextFolios: string | null;
		skipGuided: () => void;
	} = $props();

	let total = $derived(guide.total);
</script>

<div class="lv-guide s-routes-live-preview-page">
	<p class="lv-guide-title s-routes-live-preview-page" id="lv-guide-title">
		{$m.guide_header(guidePosition, total, volumeName)}
	</p>
	<div
		class="lv-guide-progress s-routes-live-preview-page"
		role="progressbar"
		aria-labelledby="lv-guide-title"
		aria-valuemin="0"
		aria-valuemax={total}
		aria-valuenow={guideDone}
	>
		<span
			class="s-routes-live-preview-page"
			style="width: {total > 0 ? (guideDone / total) * 100 : 0}%"
		></span>
	</div>
	<div class="lv-guide-row s-routes-live-preview-page">
		<button
			class="btn btn-ghost s-routes-live-preview-page"
			disabled={retaking || filled !== null || anotherBusy || leaving}
			onclick={skipGuided}>{$m.guide_skip}</button
		>
		{#if guideNextFolios}<span class="lv-guide-next s-routes-live-preview-page"
				>{$m.guide_next(guideNextFolios)}</span
			>{/if}
	</div>
</div>
