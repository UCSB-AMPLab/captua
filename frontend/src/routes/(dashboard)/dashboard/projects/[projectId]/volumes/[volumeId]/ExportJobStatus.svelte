<script lang="ts">
	// What the BagIt export dialog of the volume page (+page.svelte) shows
	// inside its card: the job's progress while it runs, then the ZIP's name
	// with its download link, or the error. The page starts and follows the
	// job and owns the dialog; the elements keep the page's scope class.
	//
	// Version: 0.5.0

	import { volumesApi } from '$lib/api';
	import { m, locale } from '$lib/i18n';
	import { formatCount } from '$lib/format-count';

	let {
		volumeId,
		isExporting,
		exportProgress,
		exportResult,
		exportError,
		onClose
	}: {
		volumeId: number;
		isExporting: boolean;
		exportProgress: { done: number; total: number } | null;
		exportResult: { zip_filename: string } | null;
		exportError: string | null;
		onClose: () => void;
	} = $props();
</script>

{#if isExporting}
	<div class="spinner s-routes-dashboard-projects-project-id-volumes-volume-id-page"></div>
	<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{$m.vol_export_generating}
	</h3>
	<p class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{#if exportProgress && exportProgress.total > 0}
			{formatCount(exportProgress.done, $locale)} / {formatCount(exportProgress.total, $locale)}
		{:else}
			{$m.vol_export_copying}
		{/if}
	</p>
{:else if exportResult}
	<span
		class="material-symbols-outlined icon-lg export-success-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		>check_circle</span
	>
	<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{$m.vol_export_done}
	</h3>
	<p class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{exportResult.zip_filename}
	</p>
	<div class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		<a
			href={volumesApi.getExportDownloadUrl(volumeId)}
			download
			class="btn-primary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		>
			<span
				class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>download</span
			>
			{$m.vol_download_zip}
		</a>
		<button
			class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			onclick={onClose}>{$m.common_close}</button
		>
	</div>
{:else if exportError}
	<span
		class="material-symbols-outlined icon-lg export-error-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		>error</span
	>
	<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{$m.vol_err_export}
	</h3>
	<p class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{exportError}
	</p>
	<div class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		<button
			class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			onclick={onClose}>{$m.common_close}</button
		>
	</div>
{/if}
