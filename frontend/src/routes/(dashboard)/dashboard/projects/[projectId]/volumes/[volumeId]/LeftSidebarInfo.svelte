<script lang="ts">
	// The left sidebar's Info panel (LeftSidebar.svelte): the current record's
	// title and position, and for each of its pictures the page and camera it
	// belongs to, its format, size in pixels and bytes, sequence, file name
	// and capture time. The elements keep LeftSidebar's scope class.
	//
	// Version: 0.5.0

	import type { Record, RecordImage } from '$lib/api';
	import { m, locale } from '$lib/i18n';
	import { formatApiDate } from '$lib/format-date';
	import { formatCount } from '$lib/format-count';
	import { formatBytes } from '$lib/format-bytes';

	let {
		currentRecord,
		currentIndex,
		totalRecords
	}: {
		currentRecord: Record | null;
		currentIndex: number;
		totalRecords: number;
	} = $props();

	function formatDateTime(dateStr: string): string {
		return formatApiDate(dateStr, $locale, {
			day: '2-digit',
			month: '2-digit',
			year: 'numeric',
			hour: '2-digit',
			minute: '2-digit'
		});
	}

	let sortedImages = $derived(
		[...(currentRecord?.images ?? [])].sort((a, b) => {
			const order = (r?: string | null) => (r === 'left' ? 0 : r === 'right' ? 1 : 2);
			return order(a.role) - order(b.role) || a.id - b.id;
		})
	);

	// The camera letter of a picture of a page: role `right`, the odd/recto
	// page, is the left camera's; role `left`, the even/verso page, the right
	// camera's.
	function cameraLetter(img: RecordImage): string | null {
		if (img.role === 'left') return $m.badge_cam_right;
		if (img.role === 'right') return $m.badge_cam_left;
		return null;
	}

	function pageLabel(img: RecordImage): string | undefined {
		if (img.role === 'left') return $m.cam_page_even;
		if (img.role === 'right') return $m.cam_page_odd;
		return undefined;
	}

	function roleName(img: RecordImage, i: number): string {
		if (img.role === 'left') return $m.vol_role_left;
		if (img.role === 'right') return $m.vol_role_right;
		if (img.role === 'overview') return $m.vol_role_overview;
		return $m.vol_image_n(i + 1);
	}
</script>

<div class="panel-section s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
	<h3 class="panel-title s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
		{$m.vol_tab_info}
	</h3>

	{#if currentRecord}
		<div
			class="record-overview s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
		>
			<span
				class="overview-name s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				>{currentRecord.title || '—'}</span
			>
			<span
				class="overview-pos s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				>{formatCount(currentIndex, $locale)} / {formatCount(totalRecords, $locale)}</span
			>
		</div>

		{#if sortedImages.length === 0}
			<p class="empty-text s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
				{$m.vol_no_images}
			</p>
		{:else}
			{#each sortedImages as img, i (img.id)}
				{@const letter = cameraLetter(img)}
				<div
					class="img-section s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					class:first={i === 0}
				>
					<div
						class="img-section-header s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					>
						<span
							class="role-pill s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							class:role-right={img.role === 'right'}
							class:role-single={letter === null}
							title={pageLabel(img)}
							role={letter ? 'img' : undefined}
							aria-label={letter ? pageLabel(img) : undefined}
						>
							{#if letter}<span
									class="material-symbols-outlined badge-cam s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									aria-hidden="true">photo_camera</span
								><span
									class="badge-letter s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									aria-hidden="true">{letter}</span
								>{:else}·{/if}
						</span>
						<span
							class="img-section-title s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							aria-hidden={letter ? 'true' : undefined}>{roleName(img, i)}</span
						>
					</div>

					<div
						class="info-rows s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					>
						{#if img.format}
							<div
								class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<span
									class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{$m.vol_info_format}</span
								>
								<span
									class="info-value s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{img.format.toUpperCase()}</span
								>
							</div>
						{/if}

						{#if img.resolution_width && img.resolution_height}
							<div
								class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<span
									class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{$m.vol_info_dimensions}</span
								>
								<span
									class="info-value s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{img.resolution_width} × {img.resolution_height}</span
								>
							</div>
						{/if}

						{#if img.file_size}
							<div
								class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<span
									class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{$m.vol_info_size}</span
								>
								<span
									class="info-value s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{formatBytes(img.file_size, $locale)}</span
								>
							</div>
						{/if}

						{#if img.sequence != null}
							<div
								class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<span
									class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{$m.vol_info_sequence}</span
								>
								<span
									class="info-value s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{img.sequence}</span
								>
							</div>
						{/if}

						{#if img.filename}
							<div
								class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<span
									class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{$m.vol_info_file}</span
								>
								<span
									class="info-value filename-val s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									title={img.filename}>{img.filename}</span
								>
							</div>
						{/if}

						{#if img.created_at}
							<div
								class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<span
									class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{$m.vol_info_captured}</span
								>
								<span
									class="info-value s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>{formatDateTime(img.created_at)}</span
								>
							</div>
						{/if}
					</div>
				</div>
			{/each}
		{/if}
	{:else}
		<p class="empty-text s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
			{$m.vol_select_record}
		</p>
	{/if}
</div>
