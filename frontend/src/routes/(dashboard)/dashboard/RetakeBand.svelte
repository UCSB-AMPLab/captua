<script lang="ts">
	// ============================================================================
	// The Resumen's retake notice in "Por resolver", with "Volúmenes con
	// recapturas" inside it (0.2.0, NEH-350), from GET
	// /records/to-retake/summary, which the page loads. Nothing is drawn
	// while no record is pending. The notice counts the page pairs and the
	// volumes, names the volume with most pending, and starts its retakes;
	// the list gives each volume its pending count and a Recapturar that opens
	// the capture screen on its first pending record. The links are for the
	// roles that can capture (`canRetake`). The records that miss a side
	// (0.3.2) are pending with the others; each volume's count reads them
	// through retakeProgress, since the backend's total leaves them out.
	// ============================================================================
	//
	// Version: 0.5.0

	import type { RetakeSummary } from '$lib/api';
	import { m } from '$lib/i18n';
	import { retakeUrl } from '$lib/queue';
	import { retakeProgress } from '$lib/recapture-turn';
	import AttentionNotice from './AttentionNotice.svelte';

	let { summary, canRetake }: { summary: RetakeSummary | null; canRetake: boolean } = $props();

	let shown = $derived(
		summary !== null && summary.pendingRecords > 0 && summary.volumes.length > 0
	);
	let most = $derived(summary?.volumes[0] ?? null);
</script>

{#if shown && summary && most}
	<AttentionNotice tone="retake" icon="retake" labelledby="rb-band-title" class="rb-band">
		<h3 id="rb-band-title" class="notice-title s-routes-dashboard-retake-band">
			{$m.retake_band_title(summary.pendingRecords, summary.volumes.length)}
		</h3>
		<p class="notice-body s-routes-dashboard-retake-band">{$m.retake_band_body}</p>
		<p class="notice-meta s-routes-dashboard-retake-band">
			{$m.retake_band_most(most.name, most.pending)}
		</p>
		{#if canRetake}
			<div class="notice-actions s-routes-dashboard-retake-band">
				<a
					class="btn btn-recapture rb-cta s-routes-dashboard-retake-band"
					href={retakeUrl(most.projectId, most.volumeId, most.firstPendingRecordId)}
				>
					{$m.retake_band_cta}
					<svg
						class="s-routes-dashboard-retake-band"
						width="18"
						height="18"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2.5"
						aria-hidden="true"
						><path class="s-routes-dashboard-retake-band" d="M5 12h14M13 6l6 6-6 6" /></svg
					>
				</a>
			</div>
		{/if}

		<section class="rb-vols s-routes-dashboard-retake-band" aria-labelledby="rb-vols-title">
			<h4 id="rb-vols-title" class="rb-vols-title s-routes-dashboard-retake-band">
				{$m.retake_vols_title}
			</h4>
			<ul class="rb-list s-routes-dashboard-retake-band">
				{#each summary.volumes as v (v.volumeId)}
					{@const progress = retakeProgress(v)}
					<li class="rb-row s-routes-dashboard-retake-band">
						<span class="rb-name s-routes-dashboard-retake-band">{v.name}</span>
						{#if v.filenameStem}<span class="rb-stem s-routes-dashboard-retake-band"
								>{v.filenameStem}</span
							>{/if}
						<span class="rb-bar s-routes-dashboard-retake-band" aria-hidden="true"
							><span
								class="rb-bar-fill s-routes-dashboard-retake-band"
								style="width: {progress.donePercent}%"
							></span></span
						>
						<span class="rb-pending s-routes-dashboard-retake-band"
							>{$m.retake_pending_of(progress.pending, progress.total)}</span
						>
						{#if canRetake}
							<a
								class="btn btn-recapture-outline rb-row-cta s-routes-dashboard-retake-band"
								href={retakeUrl(v.projectId, v.volumeId, v.firstPendingRecordId)}>{$m.retake_cta}</a
							>
						{/if}
					</li>
				{/each}
			</ul>
		</section>
	</AttentionNotice>
{/if}
