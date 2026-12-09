<script lang="ts">
	// What the volume page's (+page.svelte) capture manifest dialog shows
	// inside its card: the wait while the manifest is prepared, the problems
	// for which Fisqua would refuse it, or the error. The page downloads the
	// manifest and owns the dialog; the elements keep the page's scope class.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import type { ManifestRefusalView } from '$lib/capture-manifest';

	let {
		isManifestLoading,
		manifestRefusal,
		manifestError,
		onCloseRefusal,
		onCloseError
	}: {
		isManifestLoading: boolean;
		manifestRefusal: ManifestRefusalView | null;
		manifestError: string | null;
		onCloseRefusal: () => void;
		onCloseError: () => void;
	} = $props();
</script>

{#if isManifestLoading}
	<div class="spinner s-routes-dashboard-projects-project-id-volumes-volume-id-page"></div>
	<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{$m.vol_manifest_preparing}
	</h3>
{:else if manifestRefusal}
	<span
		class="material-symbols-outlined icon-lg export-error-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		>block</span
	>
	<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{$m.vol_manifest_refused_title}
	</h3>
	<p class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{$m.vol_manifest_refused_body}
	</p>
	<ul class="manifest-problems s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{#each manifestRefusal.problems as problem, i (i)}
			<li class="s-routes-dashboard-projects-project-id-volumes-volume-id-page">
				<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>{problem.text}</span
				>
				{#if problem.records}
					<span
						class="manifest-problem-records s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						>{problem.records}</span
					>
				{/if}
			</li>
		{/each}
	</ul>
	<div class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		<button
			class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			onclick={onCloseRefusal}>{$m.common_close}</button
		>
	</div>
{:else if manifestError}
	<span
		class="material-symbols-outlined icon-lg export-error-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		>error</span
	>
	<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{$m.vol_manifest_err_title}
	</h3>
	<p class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{manifestError}
	</p>
	<div class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		<button
			class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			onclick={onCloseError}>{$m.common_close}</button
		>
	</div>
{/if}
