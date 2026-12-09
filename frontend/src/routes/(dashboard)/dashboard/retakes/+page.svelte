<script lang="ts">
	// ============================================================================
	// Por recapturar (0.2.0): every pending record on the unit, across all
	// volumes, from GET /records/to-retake, the one rejected longest ago
	// first. Each row names the volume, the record, the reason with its gloss
	// (the nine reasons' text in $lib/rejectionReasons), the reviewer's
	// comment, and who rejected it when. A record prepared for retake shows
	// its rejection the same way. A record that misses a side (0.3.2,
	// `pendingReason` missing_side) has no rejection: its row says that a page
	// is missing and asks for the whole opening, in place of the reason.
	//
	// "Volver a capturar" takes the same path as the volume view's retake
	// buttons (NEH-209): the capture screen with the record's project, volume
	// and id, which opens that record's retake directly. A record with no
	// volume or project has no button.
	//
	// A select above the list narrows it to one volume, client-side. The volume
	// is kept in the query (?volumeId=), which the Cola page links to. The
	// select shows whenever the rows span two volumes or a volume is chosen, so
	// a filter can always be cleared.
	//
	// Openings and pages never captured (NEH-317). The backend orders the rows
	// by volume and then by sequence; the page groups them under a heading per
	// volume (name, stem, how many are pending), in that order. A placeholder
	// for a whole opening (missingSide 'both') shows its pill, what it should
	// hold and the note; a record missing one page shows its pill and which
	// page. Both offer "Capture", the same path as Volver a capturar, and a
	// button that opens the close dialog (CloseMissingDialog); a closed record
	// is taken off the list. Rejected rows are as before; one that also
	// misses a page or the opening shows that under its rejection, with no
	// close button, since its rejection stands and it must be retaken.
	//
	// A rejection Fisqua made of one image of a pair, or of both (contract 1.3,
	// `rejectionSide`), names the page to fix under the reason.
	// ============================================================================
	//
	// Version: 0.5.0

	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { recordsApi, AuthError, type RecordToRetake } from '$lib/api';
	import CloseMissingDialog from '$lib/components/CloseMissingDialog.svelte';
	import { m, locale } from '$lib/i18n';
	import { userRole } from '$lib/stores/auth';
	import { formatApiDate } from '$lib/format-date';
	import { parseApiDate } from '$lib/pipeline';
	import { rejectionReasonText } from '$lib/rejectionReasons';
	import { retakeUrl } from '$lib/queue';
	import { volumeIdParam } from '$lib/old-volume-addresses';

	// A retake fires the camera, so only admin and operator may start one, as
	// in the volume view (LeftSidebar.svelte).
	let canOperate = $derived($userRole === 'admin' || $userRole === 'operator');

	let rows = $state<RecordToRetake[] | null>(null);
	let loadError = $state(false);
	onMount(async () => {
		try {
			rows = await recordsApi.toRetake();
		} catch (err) {
			// A 401 is a dead session: apiRequest already sends the user to /login.
			if (err instanceof AuthError && err.status === 401) return;
			console.error('[Retakes] Error loading records to retake:', err);
			loadError = true;
		}
	});

	// The volume to show, from ?volumeId= or the 0.4.x ?collectionId=
	// (volumeIdParam; to be removed in 0.6.0); null shows every volume.
	let volumeId = $derived.by(() => {
		const raw = volumeIdParam($page.url.searchParams);
		return raw && Number.isInteger(Number(raw)) ? Number(raw) : null;
	});

	// One option per volume present in the rows, by name.
	let volumes = $derived.by(() => {
		const seen = new Map<number, RecordToRetake>();
		for (const row of rows ?? []) {
			if (row.volumeId != null && !seen.has(row.volumeId)) seen.set(row.volumeId, row);
		}
		return [...seen.values()].sort((a, b) =>
			(a.name ?? '').localeCompare(b.name ?? '', $locale, { numeric: true })
		);
	});

	let shownRows = $derived(
		volumeId === null ? rows : (rows ?? []).filter((r) => r.volumeId === volumeId)
	);

	// The shown rows by volume, in the order the backend gives (by volume,
	// then sequence); records in no volume form one group.
	let groups = $derived.by(() => {
		const out: { key: string; first: RecordToRetake; rows: RecordToRetake[] }[] = [];
		for (const row of shownRows ?? []) {
			const key = row.volumeId == null ? 'none' : String(row.volumeId);
			const group = out.find((g) => g.key === key);
			if (group) group.rows.push(row);
			else out.push({ key, first: row, rows: [row] });
		}
		return out;
	});

	// The row whose close dialog is open.
	let closing = $state<RecordToRetake | null>(null);

	function handleClosed() {
		const id = closing?.recordId;
		closing = null;
		if (rows && id != null) rows = rows.filter((r) => r.recordId !== id);
	}

	function chooseVolume(event: Event) {
		const value = (event.currentTarget as HTMLSelectElement).value;
		goto(value ? `?volumeId=${value}` : '?', {
			replaceState: true,
			keepFocus: true,
			noScroll: true
		});
	}

	function formatWhen(iso: string): string {
		return formatApiDate(iso, $locale, {
			day: '2-digit',
			month: 'short',
			year: 'numeric',
			hour: '2-digit',
			minute: '2-digit'
		});
	}

	function retake(row: RecordToRetake) {
		if (row.projectId == null || row.volumeId == null) return;
		goto(retakeUrl(row.projectId, row.volumeId, row.recordId));
	}
</script>

<div class="page s-routes-dashboard-retakes-page">
	<div class="page-header s-routes-dashboard-retakes-page">
		<h1 class="page-title s-routes-dashboard-retakes-page">{$m.retakes_title}</h1>
		<p class="page-subtitle s-routes-dashboard-retakes-page">{$m.retakes_subtitle}</p>
	</div>

	{#if loadError}
		<p class="notice is-error s-routes-dashboard-retakes-page" role="status">
			{$m.retakes_load_error}
		</p>
	{:else if rows === null}
		<p class="notice s-routes-dashboard-retakes-page" role="status">{$m.common_loading_ellipsis}</p>
	{:else if rows.length === 0}
		<p class="empty s-routes-dashboard-retakes-page">{$m.retakes_empty}</p>
	{:else}
		{#if volumes.length > 1 || volumeId !== null}
			<label class="filter s-routes-dashboard-retakes-page">
				<span class="filter-label s-routes-dashboard-retakes-page"
					>{$m.retakes_filter_volume_label}</span
				>
				<select
					class="filter-select s-routes-dashboard-retakes-page"
					value={volumeId === null ? '' : String(volumeId)}
					onchange={chooseVolume}
				>
					<option class="s-routes-dashboard-retakes-page" value=""
						>{$m.retakes_filter_all_volumes}</option
					>
					{#each volumes as v (v.volumeId)}
						<option class="s-routes-dashboard-retakes-page" value={String(v.volumeId)}
							>{v.name ?? '—'}{v.filenameStem ? ` ${v.filenameStem}` : ''}</option
						>
					{/each}
				</select>
			</label>
		{/if}
		{#if shownRows && shownRows.length === 0}
			<p class="empty s-routes-dashboard-retakes-page">{$m.retakes_filter_empty}</p>
		{:else}
			{#each groups as group (group.key)}
				<section
					class="rt-group s-routes-dashboard-retakes-page"
					aria-labelledby="rt-group-{group.key}"
				>
					<h2 class="rt-volume s-routes-dashboard-retakes-page" id="rt-group-{group.key}">
						{#if group.first.volumeId != null}
							<span class="rt-volume-name s-routes-dashboard-retakes-page"
								>{group.first.name ?? '—'}</span
							>
							{#if group.first.filenameStem}<span class="rt-stem s-routes-dashboard-retakes-page"
									>{group.first.filenameStem}</span
								>{/if}
							<span class="rt-count s-routes-dashboard-retakes-page"
								>{$m.retakes_volume_pending(group.rows.length)}</span
							>
						{:else}
							<span class="rt-no-volume s-routes-dashboard-retakes-page"
								>{$m.retakes_no_volume}</span
							>
						{/if}
					</h2>
					<ul class="retakes s-routes-dashboard-retakes-page">
						{#each group.rows as row (row.recordId)}
							{@const reason = row.reason ? rejectionReasonText($m, row.reason) : null}
							{@const missing = row.pendingReason === 'missing_side'}
							<li class="rt-row s-routes-dashboard-retakes-page">
								<div class="rt-main s-routes-dashboard-retakes-page">
									<div class="rt-record s-routes-dashboard-retakes-page">
										<span class="rt-title s-routes-dashboard-retakes-page">{row.title}</span>
										{#if row.sequence != null}<span
												class="rt-sequence s-routes-dashboard-retakes-page"
												>{$m.retakes_sequence(row.sequence)}</span
											>{/if}
									</div>

									<div class="rt-reason s-routes-dashboard-retakes-page">
										{#if missing && row.missingSide === 'both'}
											<span class="status-badge rt-pill-missing s-routes-dashboard-retakes-page"
												>{$m.pill_opening_missing}</span
											>
											{#if row.missingExpected}<span
													class="rt-gloss s-routes-dashboard-retakes-page"
													>{row.missingExpected}</span
												>{/if}
											{#if row.missingNote}<p
													class="rt-comment rt-note-missing s-routes-dashboard-retakes-page"
												>
													<span class="visually-hidden s-routes-dashboard-retakes-page"
														>{$m.retakes_comment_label}:</span
													>
													{row.missingNote}
												</p>{/if}
										{:else if missing}
											<span class="status-badge rt-pill-missing s-routes-dashboard-retakes-page"
												>{$m.pill_page_missing}</span
											>
											{#if row.missingSide === 'left' || row.missingSide === 'right'}
												<span class="rt-gloss s-routes-dashboard-retakes-page"
													>{$m.retakes_page_missing_row(row.missingSide)}</span
												>
											{:else}
												<span class="rt-missing s-routes-dashboard-retakes-page"
													>{$m.missing_page_reason}</span
												>
											{/if}
											{#if row.missingNote}<p
													class="rt-comment rt-note-missing s-routes-dashboard-retakes-page"
												>
													<span class="visually-hidden s-routes-dashboard-retakes-page"
														>{$m.retakes_comment_label}:</span
													>
													{row.missingNote}
												</p>{/if}
										{:else if reason}
											<span
												class="status-badge status-rejected rt-reason-label s-routes-dashboard-retakes-page"
												>{reason.label}</span
											>
											{#if reason.gloss}<span class="rt-gloss s-routes-dashboard-retakes-page"
													>{reason.gloss}</span
												>{/if}
										{:else}
											<span class="rt-gloss s-routes-dashboard-retakes-page"
												>{$m.retakes_no_reason}</span
											>
										{/if}
										{#if !missing && row.rejectionSide}<span
												class="rt-side s-routes-dashboard-retakes-page"
												data-rejection-side={row.rejectionSide}
												>{$m.retakes_rejected_side(row.rejectionSide)}</span
											>{/if}
									</div>

									<!-- A missing side is not a rejection: an older rejection of
                 the record, if the backend sends one, is not shown with it. -->
									{#if row.comment && row.pendingReason !== 'missing_side'}
										<p class="rt-comment s-routes-dashboard-retakes-page">
											<span class="visually-hidden s-routes-dashboard-retakes-page"
												>{$m.retakes_comment_label}:</span
											>&#32;{row.comment}
										</p>
									{/if}

									{#if row.rejectedAt && row.pendingReason !== 'missing_side'}
										{@const when = formatWhen(row.rejectedAt)}
										<time
											class="rt-when s-routes-dashboard-retakes-page"
											datetime={parseApiDate(row.rejectedAt).toISOString()}
										>
											{row.rejectedBy
												? $m.retakes_rejected_by(row.rejectedBy, when)
												: $m.retakes_rejected_on(when)}
										</time>
									{/if}

									<!-- Rejected or prepared, and missing a page or the opening too
                 (NEH-317): the rejection stands, so the record is retaken
                 and there is no way to close it from here. -->
									{#if !missing && row.missingSide}
										<div class="rt-reason s-routes-dashboard-retakes-page">
											<span class="status-badge rt-pill-missing s-routes-dashboard-retakes-page"
												>{row.missingSide === 'both'
													? $m.pill_opening_missing
													: $m.pill_page_missing}</span
											>
											{#if row.missingSide === 'left' || row.missingSide === 'right'}
												<span class="rt-gloss s-routes-dashboard-retakes-page"
													>{$m.retakes_page_missing_row(row.missingSide)}</span
												>
											{:else if row.missingExpected}
												<span class="rt-gloss s-routes-dashboard-retakes-page"
													>{row.missingExpected}</span
												>
											{/if}
											{#if row.missingNote}<p
													class="rt-comment rt-note-missing s-routes-dashboard-retakes-page"
												>
													<span class="visually-hidden s-routes-dashboard-retakes-page"
														>{$m.retakes_comment_label}:</span
													>
													{row.missingNote}
												</p>{/if}
										</div>
									{/if}
								</div>

								{#if canOperate && missing}
									<div class="rt-actions s-routes-dashboard-retakes-page">
										<button
											class="btn btn-ghost ip-btn s-routes-dashboard-retakes-page"
											onclick={() => (closing = row)}
										>
											{row.missingSide === 'both' ? $m.retakes_no_opening : $m.retakes_no_page}
										</button>
										{#if row.volumeId != null && row.projectId != null}
											<button
												class="btn ip-btn ip-btn-capture s-routes-dashboard-retakes-page"
												onclick={() => retake(row)}
											>
												<span
													class="material-symbols-outlined s-routes-dashboard-retakes-page"
													style="font-size:18px"
													aria-hidden="true">photo_camera</span
												>
												<span class="s-routes-dashboard-retakes-page">{$m.retakes_capture}</span>
											</button>
										{/if}
									</div>
								{:else if canOperate && row.volumeId != null && row.projectId != null}
									<div class="rt-actions s-routes-dashboard-retakes-page">
										<button
											class="btn ip-btn ip-btn-capture s-routes-dashboard-retakes-page"
											onclick={() => retake(row)}
										>
											<span
												class="material-symbols-outlined s-routes-dashboard-retakes-page"
												style="font-size:18px"
												aria-hidden="true">photo_camera</span
											>
											<span class="s-routes-dashboard-retakes-page">{$m.retakes_retake}</span>
										</button>
									</div>
								{/if}
							</li>
						{/each}
					</ul>
				</section>
			{/each}
		{/if}
	{/if}
</div>

{#if closing}
	<CloseMissingDialog
		record={{ id: closing.recordId, missing_side: closing.missingSide }}
		onCancel={() => (closing = null)}
		onClosed={handleClosed}
	/>
{/if}
