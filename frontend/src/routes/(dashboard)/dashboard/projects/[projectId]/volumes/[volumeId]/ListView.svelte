<script lang="ts">
	// List view of a volume's records: one row per record, with up to two
	// thumbnails (on a two-camera capture, a badge naming each picture's
	// camera and its page term), title, status, image count, and when and by
	// whom the record's current images were captured (NEH-224), in one column,
	// the date and time above the user, so the title keeps the width it had at
	// 800 px. Rows can be dragged into a new order in reorder mode.
	//
	// The title is the names of the files of the current images, in the
	// thumbnails' order and joined by " | ", as they are stored, so that it
	// never differs from the files; a record with no image (a placeholder)
	// gives its own title. Who captured them is the images' uploaded_by, and
	// when, the newest image's created_at, as a date and a time; a placeholder
	// gives its own created_by and created_at.
	//
	// A row click opens the record in book view (onRecordClick, handled by
	// the page), not in a modal.
	//
	// Version: 0.5.0

	import { recordsApi, volumesApi, type Record, type RecordImage } from '$lib/api';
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
		volumeId = 0,
		onRecordClick,
		onRecordsUpdate,
		onReorderNotice
	}: {
		records: Record[];
		volumeId?: number;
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
		if (volumeId && onRecordsUpdate) {
			try {
				await volumesApi.reorderRecords(
					volumeId,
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

<div class="list-view s-routes-dashboard-projects-project-id-volumes-volume-id-list-view">
	{#if records.length === 0}
		<div class="empty-state s-routes-dashboard-projects-project-id-volumes-volume-id-list-view">
			<svg
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
				width="40"
				height="40"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="1.5"
			>
				<rect
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
					x="3"
					y="3"
					width="18"
					height="18"
					rx="2"
				/>
				<circle
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
					cx="8.5"
					cy="8.5"
					r="1.5"
				/>
				<polyline
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
					points="21 15 16 10 5 21"
				/>
			</svg>
			<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
				>{$m.vol_empty_volume}</span
			>
		</div>
	{:else}
		<!-- Reorder toggle and status counts. Unlike GridView there are no
         filters here to clear when reorder mode starts. -->
		<div class="list-toolbar s-routes-dashboard-projects-project-id-volumes-volume-id-list-view">
			<div class="reorder-group s-routes-dashboard-projects-project-id-volumes-volume-id-list-view">
				<svg
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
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
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
						d="M18 11V6a2 2 0 0 0-2-2 2 2 0 0 0-2 2M14 10V4a2 2 0 0 0-2-2 2 2 0 0 0-2 2v2M10 10.5V6a2 2 0 0 0-2-2 2 2 0 0 0-2 2v8"
					/>
					<path
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
						d="M18 11a2 2 0 1 1 4 0v3a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"
					/>
				</svg>
				<button
					class="reorder-btn s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
					class:active={isReorderMode}
					onclick={toggleReorderMode}
				>
					{isReorderMode ? $m.vol_reorder_done : $m.vol_reorder}
				</button>
			</div>

			<RecordStatusBar {records} variant="inline" />
		</div>

		<div class="list-header s-routes-dashboard-projects-project-id-volumes-volume-id-list-view">
			<span class="col-thumb s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
				>{$m.vol_col_images}</span
			>
			<span class="col-title s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
				>{$m.vol_col_title}</span
			>
			<span class="col-status s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
				>{$m.common_status}</span
			>
			<span class="col-count s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
				>{$m.vol_col_captures}</span
			>
			<span class="col-date s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
				>{$m.vol_col_captured_at}</span
			>
		</div>

		<div
			class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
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
					class="list-row s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
					class:alt={i % 2 !== 0}
					onclick={() => onRecordClick(record)}
					role="button"
					tabindex="0"
				>
					<div
						class="col-thumb thumb-group s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
					>
						{#each imgs.slice(0, 2) as img (img.id)}
							{@const role = imageRole(img)}
							<div
								class="thumb-wrap s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
							>
								<img
									src={recordsApi.getImageThumbnailUrl(img.id)}
									alt={role ? `${record.title} · ${pageLabel(role)}` : record.title}
									class="row-thumb s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
									onerror={(e) => {
										(e.target as HTMLImageElement).style.display = 'none';
									}}
								/>
								{#if role}
									<!-- The picture's alt carries both facts; the badge and the
                     term repeat them for the eye. -->
									<span
										class="role-badge s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
										class:right={role === 'right'}
										title={pageLabel(role)}
										aria-hidden="true"
									>
										<span
											class="material-symbols-outlined badge-cam s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
											aria-hidden="true">photo_camera</span
										><span
											class="badge-letter s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
											>{cameraLetter(role)}</span
										>
									</span>
									<span
										class="page-term s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
										class:right={role === 'right'}
										aria-hidden="true">{pageTerm(role)}</span
									>
								{/if}
							</div>
						{/each}
						{#if imgs.length === 0}
							<div
								class="thumb-placeholder s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
							>
								<svg
									class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
									width="18"
									height="18"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="1.5"
								>
									<rect
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
										x="3"
										y="3"
										width="18"
										height="18"
										rx="2"
									/>
									<polyline
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
										points="21 15 16 10 5 21"
									/>
								</svg>
							</div>
						{/if}
					</div>

					<span
						class="col-title row-title-cell s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
					>
						<span
							class="row-title s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
							>{imgs.length > 0
								? imgs.map((img) => img.filename).join(' | ')
								: record.title || $m.record_fallback_title(record.id)}</span
						>
					</span>

					<span
						class="col-status s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
					>
						<StatusBadge status={record.status} />
					</span>

					<span
						class="col-count row-count s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
						>{formatCount(imgs.length, $locale)}</span
					>

					<span
						class="col-date row-captured s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
					>
						<span
							class="row-date s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
							>{formatDate(capturedAt(record, imgs))}</span
						>
						<span
							class="row-user s-routes-dashboard-projects-project-id-volumes-volume-id-list-view"
							>{capturedBy(record, imgs)}</span
						>
					</span>
				</div>
			{/each}
		</div>
	{/if}
</div>
