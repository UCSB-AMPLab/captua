<script lang="ts">
	// Horizontal thumbnail strip at the bottom of the gallery's spread view.
	//
	// One unit per RECORD, not per image (NEH-236). A folio captured with two
	// cameras has two images, and the list view treats it as one thing
	// (NEH-211); the strip must agree, so the title appears once per record.
	//
	// It groups by proximity and not with a frame, as the grid does: the two
	// halves almost touch and neighbouring folios sit far apart. The light
	// frame is kept for what needs marking — the active folio — and surrounds
	// the whole group, not each half.
	//
	// Version: 0.5.0

	import { recordsApi, type Record, type RecordImage } from '$lib/api';
	import { m } from '$lib/i18n';

	let {
		records,
		selectedRecordId,
		viewMode: _viewMode,
		onSelect
	}: {
		records: Record[];
		selectedRecordId: number | null;
		viewMode: 'list' | 'spread' | 'grid';
		onSelect: (id: number) => void;
	} = $props();

	interface ThumbItem {
		record: Record;
		image: RecordImage | null;
		role: 'left' | 'right' | null;
		thumbnailUrl: string | null;
	}

	function imageRole(img: RecordImage | null): 'left' | 'right' | null {
		if (!img) return null;
		if (img.role === 'left' || img.role === 'right') return img.role;
		return null;
	}

	// A picture of a page names its camera and its page. Role `right` is the
	// odd/recto page, photographed by the left camera; role `left` the
	// even/verso page, photographed by the right camera.
	function cameraLetter(role: 'left' | 'right'): string {
		return role === 'right' ? $m.badge_cam_left : $m.badge_cam_right;
	}

	function pageTerm(role: 'left' | 'right'): string {
		return role === 'right' ? $m.page_term_odd : $m.page_term_even;
	}

	function pageLabel(role: 'left' | 'right'): string {
		return role === 'right' ? $m.cam_page_odd : $m.cam_page_even;
	}

	function imageThumbnailUrl(img: RecordImage | null): string | null {
		if (!img) return null;
		return recordsApi.getImageThumbnailUrl(img.id);
	}

	// One group per record, holding its images.
	interface ThumbGroup {
		record: Record;
		items: ThumbItem[];
	}

	let thumbGroups = $derived(
		records.map((record): ThumbGroup => {
			if (!record.images || record.images.length === 0) {
				return { record, items: [{ record, image: null, role: null, thumbnailUrl: null }] };
			}
			// Left first, then right, then images without a role; id breaks ties.
			const sorted = [...record.images].sort((a, b) => {
				const order = (r?: string) => (r === 'left' ? 0 : r === 'right' ? 1 : 2);
				return order(a.role) - order(b.role) || a.id - b.id;
			});
			return {
				record,
				items: sorted.map(
					(img): ThumbItem => ({
						record,
						image: img,
						role: imageRole(img),
						thumbnailUrl: imageThumbnailUrl(img)
					})
				)
			};
		})
	);
</script>

<div
	class="thumbnail-strip s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
>
	<div
		class="strip-scroll s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
	>
		{#if thumbGroups.length === 0}
			<div
				class="empty-state s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
			>
				<svg
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
					width="18"
					height="18"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="1.5"
				>
					<rect
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
						x="3"
						y="3"
						width="18"
						height="18"
						rx="2"
					/>
					<circle
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
						cx="8.5"
						cy="8.5"
						r="1.5"
					/>
					<polyline
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
						points="21 15 16 10 5 21"
					/>
				</svg>
				<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
					>{$m.vol_empty_volume}</span
				>
			</div>
		{:else}
			{#each thumbGroups as group, i (group.record.id)}
				{@const selected = group.record.id === selectedRecordId}

				<button
					class="thumb-item s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
					class:selected
					onclick={() => onSelect(group.record.id)}
				>
					<!-- The folio's halves, together. The selection frame goes here and
               not on each image: what is selected is the folio. -->
					<div
						class="thumb-pair s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
						class:selected
					>
						{#each group.items as item, j (j)}
							<div
								class="thumb-img-wrapper s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
								class:alt={j % 2 !== 0}
							>
								{#if item.thumbnailUrl}
									<img
										src={item.thumbnailUrl}
										alt={item.role
											? `${item.record.title} · ${pageLabel(item.role)}`
											: item.record.title}
										class="thumb-img s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
									/>
								{:else}
									<div
										class="thumb-placeholder s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
									>
										<svg
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
											width="18"
											height="18"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="1.5"
										>
											<rect
												class="s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
												x="3"
												y="3"
												width="18"
												height="18"
												rx="2"
											/>
											<polyline
												class="s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
												points="21 15 16 10 5 21"
											/>
										</svg>
									</div>
								{/if}

								{#if item.role}
									<!-- The picture's alt carries both facts; the badge and the
                       term repeat them for the eye. -->
									<div
										class="role-badge s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
										class:right={item.role === 'right'}
										title={pageLabel(item.role)}
										aria-hidden="true"
									>
										<span
											class="material-symbols-outlined badge-cam s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
											aria-hidden="true">photo_camera</span
										><span
											class="badge-letter s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
											>{cameraLetter(item.role)}</span
										>
									</div>
									<span
										class="page-term s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
										class:right={item.role === 'right'}
										aria-hidden="true">{pageTerm(item.role)}</span
									>
								{/if}
							</div>
						{/each}
					</div>

					<!-- Name: once per folio, not under each half -->
					<div
						class="thumb-info s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
					>
						<span
							class="thumb-name s-routes-dashboard-projects-project-id-volumes-volume-id-thumbnail-strip"
							title={group.record.title}>{group.record.title || `Img ${i + 1}`}</span
						>
					</div>
				</button>
			{/each}
		{/if}
	</div>
</div>
