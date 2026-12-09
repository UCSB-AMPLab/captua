<script lang="ts">
	// What the volume page's (+page.svelte) dialog of the records that block
	// the export shows inside its card: each record, which opens it in the
	// inspection modal, and Close. The page owns the dialog; the elements
	// keep the page's scope class.
	//
	// Version: 0.5.0

	import type { Record } from '$lib/api';
	import { m } from '$lib/i18n';

	let {
		blockingRecords,
		onInspect,
		onClose
	}: {
		blockingRecords: Record[];
		onInspect: (record: Record) => void;
		onClose: () => void;
	} = $props();
</script>

<span
	class="material-symbols-outlined icon-lg export-error-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
	>block</span
>
<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
	{$m.vol_export_blocked_title}
</h3>
<p class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page">
	{$m.vol_export_blocked_desc}
</p>
<ul class="blockers-list s-routes-dashboard-projects-project-id-volumes-volume-id-page">
	{#each blockingRecords as r (r.id)}
		<li class="s-routes-dashboard-projects-project-id-volumes-volume-id-page">
			<button
				class="blocker-item s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				onclick={() => onInspect(r)}
			>
				<span
					class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>image</span
				>
				{r.title || $m.record_fallback_title(r.id)}
			</button>
		</li>
	{/each}
</ul>
<div class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page">
	<button
		class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		onclick={onClose}>{$m.common_close}</button
	>
</div>
