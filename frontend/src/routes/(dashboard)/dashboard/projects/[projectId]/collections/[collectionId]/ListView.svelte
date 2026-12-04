<script lang="ts">
	// List view of a volume's records: one row per record, with up to two
	// thumbnails (on a two-camera capture, a badge naming each picture's
	// camera and its page term), title, status, image count, and when and by
	// whom the record's current images were captured (NEH-224), in one column,
	// the date and time above the user, so the title keeps the width it had at
	// 800 px. Rows can be dragged into a new order in reorder mode.
	//
	// Under the title, the names of the files of the current images, in the
	// thumbnails' order and joined by " | ", as they are stored. Who captured
	// them is the images' uploaded_by, and when, the newest image's created_at,
	// as a date and a time; a record with no image (a placeholder) gives its
	// own created_by and created_at.
	//
	// A row click opens the record in book view (onRecordClick, handled by
	// the page), not in a modal.
	//
	// Version: 0.5.0

	import { recordsApi, collectionsApi, type Record, type RecordImage } from '$lib/api';
	import { m, locale } from '$lib/i18n';
	import { formatApiDate } from '$lib/format-date';
	import { parseApiDate } from '$lib/pipeline';
	import { formatCount } from '$lib/format-count';
	import { reorderErrorText } from '$lib/volume-refusals';
	import StatusBadge from '$lib/components/StatusBadge.svelte';
	import RecordStatusBar from '$lib/components/RecordStatusBar.svelte';
	import { dndzone } from 'svelte-dnd-action';

	// ---------------------------------------------------------------------------
	// PROPS
	// ---------------------------------------------------------------------------
	let {
		records,
		collectionId = 0,
		onRecordClick,
		onRecordsUpdate,
		onReorderNotice
	}: {
		records: Record[];
		collectionId?: number;
		onRecordClick: (record: Record) => void;
		onRecordsUpdate?: () => void;
		// Why the last drag was not saved, or null once one is saved.
		onReorderNotice?: (notice: string | null) => void;
	} = $props();

	// Local copy for DnD
	// Follows the records prop; drag and drop assigns to it until the prop changes.
	let localRecords = $derived<Record[]>([...records]);

	function handleDndConsider(e: CustomEvent) {
		localRecords = e.detail.items;
	}

	async function handleDndFinalize(e: CustomEvent) {
		localRecords = e.detail.items;
		if (collectionId && onRecordsUpdate) {
			try {
				await collectionsApi.reorderRecords(
					collectionId,
					localRecords.map((r) => r.id)
				);
				onReorderNotice?.(null);
				onRecordsUpdate();
			} catch (err) {
				console.error('[ListView] Error reordering:', err);
				// The page holds the notice: the reload below unmounts this view.
				onReorderNotice?.(reorderErrorText(err, $m));
				onRecordsUpdate();
			}
		}
	}

	// Reorder mode (NEH-137). On the touch kiosk the gesture for scrolling the
	// list IS the drag gesture, so with dragging always live an operator
	// scrolling could silently reorder the pages of a volume — and record
	// order is the archival page order. Reordering therefore requires entering
	// an explicit mode, as in GridView.
	let isReorderMode = $state(false);

	function toggleReorderMode() {
		isReorderMode = !isReorderMode;
	}

	// ---------------------------------------------------------------------------
	// HELPERS
	// ---------------------------------------------------------------------------

	function sortedImages(record: Record): RecordImage[] {
		const imgs = record.images ?? [];
		return [...imgs].sort((a, b) => {
			const order = (r?: string | null) => (r === 'left' ? 0 : r === 'right' ? 1 : 2);
			return order(a.role) - order(b.role) || a.id - b.id;
		});
	}

	function imageRole(img: RecordImage): 'left' | 'right' | null {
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

	function formatDate(dateStr: string | undefined): string {
		if (!dateStr) return '—';
		return formatApiDate(dateStr, $locale, {
			day: '2-digit',
			month: '2-digit',
			year: 'numeric',
			hour: '2-digit',
			minute: '2-digit'
		});
	}

	function capturedBy(record: Record, imgs: RecordImage[]): string {
		const users = [...new Set(imgs.map((img) => img.uploaded_by).filter((u): u is string => !!u))];
		if (users.length > 0) return users.join(', ');
		return record.created_by || '—';
	}

	function capturedAt(record: Record, imgs: RecordImage[]): string | undefined {
		const times = imgs.map((img) => img.created_at).filter((t): t is string => !!t);
		if (times.length === 0) return record.created_at;
		return times.reduce((a, b) => (parseApiDate(b) > parseApiDate(a) ? b : a));
	}
</script>

<div class="list-view">
	{#if records.length === 0}
		<div class="empty-state">
			<svg
				width="40"
				height="40"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="1.5"
			>
				<rect x="3" y="3" width="18" height="18" rx="2" />
				<circle cx="8.5" cy="8.5" r="1.5" />
				<polyline points="21 15 16 10 5 21" />
			</svg>
			<span>{$m.col_empty_collection}</span>
		</div>
	{:else}
		<!-- Reorder toggle and status counts. Unlike GridView there are no
         filters here to clear when reorder mode starts. -->
		<div class="list-toolbar">
			<div class="reorder-group">
				<svg
					width="16"
					height="16"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="1.8"
					style="color: {isReorderMode
						? 'var(--color-primary)'
						: 'var(--color-light-grey)'}; flex-shrink:0"
				>
					<path
						d="M18 11V6a2 2 0 0 0-2-2 2 2 0 0 0-2 2M14 10V4a2 2 0 0 0-2-2 2 2 0 0 0-2 2v2M10 10.5V6a2 2 0 0 0-2-2 2 2 0 0 0-2 2v8"
					/>
					<path
						d="M18 11a2 2 0 1 1 4 0v3a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"
					/>
				</svg>
				<button class="reorder-btn" class:active={isReorderMode} onclick={toggleReorderMode}>
					{isReorderMode ? $m.col_reorder_done : $m.col_reorder}
				</button>
			</div>

			<RecordStatusBar {records} variant="inline" />
		</div>

		<div class="list-header">
			<span class="col-thumb">{$m.col_col_images}</span>
			<span class="col-title">{$m.col_col_title}</span>
			<span class="col-status">{$m.common_status}</span>
			<span class="col-count">{$m.col_col_captures}</span>
			<span class="col-date">{$m.col_col_captured_at}</span>
		</div>

		<div
			use:dndzone={{
				items: localRecords,
				dragDisabled: !isReorderMode,
				// Inside reorder mode a plain touch-scroll must still scroll: the drag
				// only starts if the finger is held down first.
				delayTouchStart: 200
			}}
			onconsider={handleDndConsider}
			onfinalize={handleDndFinalize}
		>
			{#each localRecords as record, i (record.id)}
				{@const imgs = sortedImages(record)}

				<!-- svelte-ignore a11y_click_events_have_key_events -->
				<div
					class="list-row"
					class:alt={i % 2 !== 0}
					onclick={() => onRecordClick(record)}
					role="button"
					tabindex="0"
				>
					<div class="col-thumb thumb-group">
						{#each imgs.slice(0, 2) as img (img.id)}
							{@const role = imageRole(img)}
							<div class="thumb-wrap">
								<img
									src={recordsApi.getImageThumbnailUrl(img.id)}
									alt={role ? `${record.title} · ${pageLabel(role)}` : record.title}
									class="row-thumb"
									onerror={(e) => {
										(e.target as HTMLImageElement).style.display = 'none';
									}}
								/>
								{#if role}
									<!-- The picture's alt carries both facts; the badge and the
                     term repeat them for the eye. -->
									<span
										class="role-badge"
										class:right={role === 'right'}
										title={pageLabel(role)}
										aria-hidden="true"
									>
										<span class="material-symbols-outlined badge-cam" aria-hidden="true"
											>photo_camera</span
										><span class="badge-letter">{cameraLetter(role)}</span>
									</span>
									<span class="page-term" class:right={role === 'right'} aria-hidden="true"
										>{pageTerm(role)}</span
									>
								{/if}
							</div>
						{/each}
						{#if imgs.length === 0}
							<div class="thumb-placeholder">
								<svg
									width="18"
									height="18"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="1.5"
								>
									<rect x="3" y="3" width="18" height="18" rx="2" />
									<polyline points="21 15 16 10 5 21" />
								</svg>
							</div>
						{/if}
					</div>

					<span class="col-title row-title-cell">
						<span class="row-title">{record.title || $m.record_fallback_title(record.id)}</span>
						{#if imgs.length > 0}
							<span class="row-files">{imgs.map((img) => img.filename).join(' | ')}</span>
						{/if}
					</span>

					<span class="col-status">
						<StatusBadge status={record.status} />
					</span>

					<span class="col-count row-count">{formatCount(imgs.length, $locale)}</span>

					<span class="col-date row-captured">
						<span class="row-date">{formatDate(capturedAt(record, imgs))}</span>
						<span class="row-user">{capturedBy(record, imgs)}</span>
					</span>
				</div>
			{/each}
		</div>
	{/if}
</div>

<style>
	.list-view {
		flex: 1;
		overflow-y: auto;
		min-height: 0;
		padding: 0 16px 16px;
	}

	.list-view::-webkit-scrollbar {
		width: 4px;
	}
	.list-view::-webkit-scrollbar-thumb {
		background: var(--border-color);
		border-radius: 999px;
	}

	.empty-state {
		flex: 1;
		height: 100%;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 16px;
		color: var(--color-light-grey);
		opacity: 0.4;
		padding: 80px 0;
	}

	/* Reorder mode bar — same styles as in GridView (NEH-137) */
	.list-toolbar {
		display: flex;
		align-items: center;
		gap: 16px;
		justify-content: space-between;
		padding: 8px 12px;
		border-bottom: 1px solid var(--border-color);
	}

	.reorder-group {
		display: flex;
		align-items: center;
		gap: 10px;
	}

	.reorder-btn {
		font-family: var(--font-family);
		font-size: var(--text-sm);
		font-weight: var(--fw-semibold);
		color: var(--color-light-grey);
		background: none;
		border: none;
		cursor: pointer;
		padding: 4px 0;
		transition: color var(--transition-fast);
		white-space: nowrap;
		min-height: 0;
	}

	.reorder-btn:hover {
		color: var(--color-light);
	}
	.reorder-btn.active {
		color: var(--color-primary);
	}

	.list-header {
		display: grid;
		grid-template-columns: 160px minmax(120px, 1fr) 140px 70px 120px;
		padding: 10px 12px;
		border-bottom: 1px solid var(--border-color);
		font-size: var(--text-xs);
		font-weight: var(--fw-bold);
		color: var(--color-light-grey);
		text-transform: uppercase;
		letter-spacing: 0.05em;
		position: sticky;
		top: 0;
		background-color: var(--color-bg);
		z-index: 1;
	}

	.list-row {
		display: grid;
		grid-template-columns: 160px minmax(120px, 1fr) 140px 70px 120px;
		align-items: center;
		padding: 8px 12px;
		border-radius: var(--radius-sm);
		cursor: pointer;
		transition: background-color var(--transition-fast);
		gap: 0;
	}

	.list-row:hover {
		background-color: rgba(255, 255, 255, 0.04);
	}
	.list-row.alt {
		background-color: rgba(255, 255, 255, 0.015);
	}
	.list-row.alt:hover {
		background-color: rgba(255, 255, 255, 0.05);
	}

	.thumb-group {
		display: flex;
		gap: 6px;
		align-items: center;
		padding: 2px 0;
	}

	.thumb-wrap {
		position: relative;
		width: 64px;
		height: 48px;
		flex-shrink: 0;
		border-radius: var(--radius-sm);
		overflow: hidden;
		background-color: var(--color-surface);
		border: 1px solid var(--border-color);
	}

	.row-thumb {
		width: 100%;
		height: 100%;
		object-fit: cover;
		display: block;
	}

	.role-badge {
		position: absolute;
		bottom: 2px;
		left: 3px;
		background: rgba(0, 0, 0, 0.75);
		border-radius: 3px;
		padding: 1px 4px;
		font-size: 9px;
		font-weight: var(--fw-bold);
		color: var(--color-light);
		line-height: 1.4;
	}
	.role-badge.right {
		left: auto;
		right: 3px;
	}

	.badge-cam {
		font-size: 10px;
		vertical-align: -1px;
		margin-right: 1px;
	}

	.page-term {
		position: absolute;
		top: 2px;
		left: 3px;
		background: rgba(19, 17, 16, 0.8);
		border-radius: 3px;
		padding: 0 4px;
		font-size: 8px;
		color: var(--color-light);
		line-height: 1.4;
		pointer-events: none;
		z-index: 2;
	}

	.page-term.right {
		left: auto;
		right: 3px;
	}

	.thumb-placeholder {
		width: 64px;
		height: 48px;
		display: flex;
		align-items: center;
		justify-content: center;
		color: var(--color-light-grey);
		opacity: 0.3;
		border: 1px dashed var(--border-color);
		border-radius: var(--radius-sm);
	}

	.row-title-cell {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
		padding-right: 16px;
	}

	.row-title {
		font-size: var(--text-sm);
		color: var(--color-light);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.row-files {
		font-size: var(--text-xs);
		color: var(--color-light-grey);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.row-captured {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}

	.row-user {
		font-size: var(--text-xs);
		color: var(--color-light-grey);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.row-count {
		font-size: var(--text-sm);
		color: var(--color-light-grey);
		text-align: center;
	}

	.row-date {
		font-size: var(--text-sm);
		color: var(--color-light-grey);
	}
</style>
