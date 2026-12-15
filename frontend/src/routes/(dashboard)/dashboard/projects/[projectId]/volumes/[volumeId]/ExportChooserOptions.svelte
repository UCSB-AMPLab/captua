<script lang="ts">
	// What the volume page's (+page.svelte) download chooser shows inside its
	// card: the BagIt export, the image ZIP and, for a role that may have it,
	// the capture manifest for Fisqua, each with what it needs, and Close.
	// The page owns the dialog and runs the choice; the elements keep the
	// page's scope class.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';

	let {
		canDownloadManifest,
		onChooseBag,
		onChooseImages,
		onChooseManifest,
		onClose
	}: {
		canDownloadManifest: boolean;
		onChooseBag: () => void;
		onChooseImages: () => void;
		onChooseManifest: () => void;
		onClose: () => void;
	} = $props();
</script>

<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
	{$m.vol_download_choose_title}
</h3>
<p class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page">
	{$m.vol_download_choose_desc}
</p>
<div class="chooser-options s-routes-dashboard-projects-project-id-volumes-volume-id-page">
	<button
		class="chooser-option s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		onclick={onChooseBag}
	>
		<span
			class="material-symbols-outlined chooser-icon bagit s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			>inventory_2</span
		>
		<span class="chooser-text s-routes-dashboard-projects-project-id-volumes-volume-id-page">
			<span class="chooser-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>{$m.vol_bagit_option_title}</span
			>
			<span class="chooser-desc s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>{$m.vol_bagit_option_desc}</span
			>
			<span class="chooser-chip amber s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				><span
					class="material-symbols-outlined s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>lock</span
				>{$m.vol_bagit_requires_approval}</span
			>
		</span>
	</button>
	<button
		class="chooser-option s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		onclick={onChooseImages}
	>
		<span
			class="material-symbols-outlined chooser-icon images s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			>image</span
		>
		<span class="chooser-text s-routes-dashboard-projects-project-id-volumes-volume-id-page">
			<span class="chooser-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>{$m.vol_images_option_title}</span
			>
			<span class="chooser-desc s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>{$m.vol_images_option_desc}</span
			>
			<span class="chooser-chip green s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				><span
					class="material-symbols-outlined s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>check</span
				>{$m.vol_images_always}</span
			>
		</span>
	</button>
	{#if canDownloadManifest}
		<button
			class="chooser-option s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			onclick={onChooseManifest}
		>
			<span
				class="material-symbols-outlined chooser-icon bagit s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>view_list</span
			>
			<span class="chooser-text s-routes-dashboard-projects-project-id-volumes-volume-id-page">
				<span class="chooser-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>{$m.vol_manifest_option_title}</span
				>
				<span class="chooser-desc s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>{$m.vol_manifest_option_desc}</span
				>
				<span
					class="chooser-chip amber s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					><span
						class="material-symbols-outlined s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						>lock</span
					>{$m.vol_manifest_requires}</span
				>
			</span>
		</button>
	{/if}
</div>
<div class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page">
	<button
		class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		onclick={onClose}>{$m.common_close}</button
	>
</div>
