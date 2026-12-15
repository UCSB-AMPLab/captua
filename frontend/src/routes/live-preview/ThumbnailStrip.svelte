<script lang="ts">
	// Horizontal strip of thumbnails along the bottom of the live preview,
	// showing the records captured in the current volume.
	//
	// The unit is the RECORD, not the image (NEH-236). A folio captured with two
	// cameras has two images and is one thing; showing them apart, with the
	// title repeated under each half, would say otherwise. The halves are
	// grouped by proximity, as in the gallery and the grid, and the selection
	// frame surrounds the whole folio rather than each half. In `single` mode
	// each record shows its first image; in `double` mode both images of the
	// folio sit together, each with a badge naming its camera (a camera symbol
	// and the camera letter) and the page term. Role `right` is the odd/recto
	// page, photographed by the left camera; role `left` the even/verso page,
	// photographed by the right camera.
	//
	// `disabled` (NEH-381): while a capture is in flight or being checked, no
	// thumbnail can be activated, by pointer or keyboard.
	//
	// NEH-388: one line over the thumbnails says that pressing one shows the
	// record and lets the operator retake it, and each thumbnail's accessible
	// name says it too (the record's title, then what pressing does); the
	// pictures keep their alt with the camera and the page.
	//
	// Version: 0.5.0

	import { recordsApi, type Record, type RecordImage } from '$lib/api';
	import { m } from '$lib/i18n';

	let {
		records,
		selectedRecordId,
		cameraMode,
		onSelect,
		disabled = false
	}: {
		records: Record[];
		selectedRecordId: number | null;
		cameraMode: 'single' | 'double';
		onSelect: (record: Record) => void;
		disabled?: boolean;
	} = $props();

	// One image within a strip unit. In `single` mode a record has one item
	// (its first image); in `double` mode, one item per image.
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

	function cameraLetter(role: 'left' | 'right'): string {
		return role === 'right' ? $m.badge_cam_left : $m.badge_cam_right;
	}

	function pageTerm(role: 'left' | 'right'): string {
		return role === 'right' ? $m.page_term_odd : $m.page_term_even;
	}

	function pageLabel(role: 'left' | 'right'): string {
		return role === 'right' ? $m.cam_page_odd : $m.cam_page_even;
	}

	function thumbnailUrl(img: RecordImage | null): string | null {
		if (!img) return null;
		return recordsApi.getImageThumbnailUrl(img.id);
	}

	// The strip does not depend on the order in which the records arrive
	// (NEH-159: the backend guarantees no ORDER BY, so that order can vary). It
	// sorts by the same criterion as the gallery — `sequence` ascending (nulls
	// last), then `id` — in chronological reading order: oldest on the left and
	// the most recent capture at the RIGHT end (agreed convention,
	// NEH-159/NEH-183 — do not invert). When capture assigns `sequence`
	// (NEH-122), this criterion applies unchanged.
	function archivalOrder(a: Record, b: Record): number {
		if (a.sequence == null && b.sequence == null) return a.id - b.id;
		if (a.sequence == null) return 1;
		if (b.sequence == null) return -1;
		return a.sequence - b.sequence;
	}

	let orderedRecords = $derived([...records].sort(archivalOrder));

	interface ThumbGroup {
		record: Record;
		items: ThumbItem[];
	}

	let thumbGroups = $derived(
		orderedRecords.map((record): ThumbGroup => {
			if (cameraMode !== 'double') {
				const img = record.images?.[0] ?? null;
				return {
					record,
					items: [{ record, image: img, role: imageRole(img), thumbnailUrl: thumbnailUrl(img) }]
				};
			}
			if (!record.images || record.images.length === 0) {
				return { record, items: [{ record, image: null, role: null, thumbnailUrl: null }] };
			}
			// Sort: left before right, then by id for stability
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
						thumbnailUrl: thumbnailUrl(img)
					})
				)
			};
		})
	);
</script>

<div class="thumbnail-strip s-routes-live-preview-thumbnail-strip">
	{#if thumbGroups.length > 0}
		<p class="strip-hint s-routes-live-preview-thumbnail-strip">
			{$m.lv_thumb_hint(cameraMode !== 'double')}
		</p>
	{/if}
	<div class="strip-scroll s-routes-live-preview-thumbnail-strip">
		{#if thumbGroups.length === 0}
			<div class="empty-state s-routes-live-preview-thumbnail-strip">
				<svg
					class="s-routes-live-preview-thumbnail-strip"
					width="20"
					height="20"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="1.5"
				>
					<path
						class="s-routes-live-preview-thumbnail-strip"
						d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"
					/>
					<circle class="s-routes-live-preview-thumbnail-strip" cx="12" cy="13" r="4" />
				</svg>
				<span class="s-routes-live-preview-thumbnail-strip">{$m.lv_thumb_empty}</span>
			</div>
		{:else}
			{#each thumbGroups as group, i (group.record.id)}
				{@const isSelected = group.record.id === selectedRecordId}

				<button
					class="thumbnail-item s-routes-live-preview-thumbnail-strip"
					class:selected={isSelected}
					{disabled}
					aria-label={$m.lv_thumb_name(
						group.record.title || `Cap. ${String(i + 1).padStart(3, '0')}`,
						cameraMode !== 'double'
					)}
					onclick={() => onSelect(group.record)}
				>
					<!-- The halves of the folio, together. The selection frame goes here
               and not on each image: the operator selects the folio (NEH-236). -->
					<div class="thumb-pair s-routes-live-preview-thumbnail-strip" class:selected={isSelected}>
						{#each group.items as item, j (j)}
							<div
								class="thumb-image-wrapper s-routes-live-preview-thumbnail-strip"
								class:alt-bg={j % 2 !== 0}
							>
								{#if item.thumbnailUrl}
									<img
										src={item.thumbnailUrl}
										alt={cameraMode === 'double' && item.role
											? `${item.record.title} · ${pageLabel(item.role)}`
											: item.record.title}
										class="thumb-img s-routes-live-preview-thumbnail-strip"
										onerror={(e) => {
											(e.target as HTMLImageElement).style.display = 'none';
										}}
									/>
								{:else}
									<div class="thumb-placeholder s-routes-live-preview-thumbnail-strip">
										<svg
											class="s-routes-live-preview-thumbnail-strip"
											width="20"
											height="20"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="1.5"
										>
											<rect
												class="s-routes-live-preview-thumbnail-strip"
												x="3"
												y="3"
												width="18"
												height="18"
												rx="2"
											/><circle
												class="s-routes-live-preview-thumbnail-strip"
												cx="8.5"
												cy="8.5"
												r="1.5"
											/><polyline
												class="s-routes-live-preview-thumbnail-strip"
												points="21 15 16 10 5 21"
											/>
										</svg>
									</div>
								{/if}

								{#if cameraMode === 'double' && item.role}
									<!-- The picture's alt carries both facts; the badge and the
                       term repeat them for the eye. -->
									<div
										class="thumb-badge s-routes-live-preview-thumbnail-strip"
										class:right={item.role === 'right'}
										title={pageLabel(item.role)}
										aria-hidden="true"
									>
										<span
											class="material-symbols-outlined badge-cam s-routes-live-preview-thumbnail-strip"
											aria-hidden="true">photo_camera</span
										><span class="badge-letter s-routes-live-preview-thumbnail-strip"
											>{cameraLetter(item.role)}</span
										>
									</div>
									<span
										class="page-term s-routes-live-preview-thumbnail-strip"
										class:right={item.role === 'right'}
										aria-hidden="true">{pageTerm(item.role)}</span
									>
								{/if}
							</div>
						{/each}
					</div>

					<!-- The folio name, once for the whole folio -->
					<div class="thumb-info s-routes-live-preview-thumbnail-strip">
						<span
							class="thumb-name s-routes-live-preview-thumbnail-strip"
							title={group.record.title}
						>
							{group.record.title || `Cap. ${String(i + 1).padStart(3, '0')}`}
						</span>
					</div>
				</button>
			{/each}
		{/if}
	</div>
</div>
