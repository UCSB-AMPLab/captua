<script lang="ts">
	// ============================================================================
	// Cola (0.2.0): the digitisation lists imported on this unit, each item in
	// list order with its action, its notes in full, its volume's stage and a
	// button that opens the volume for capture.
	//
	// The lists come from GET /imports/digitisation-lists, newest import first;
	// the page shows one at a time, with a picker when there are several. The
	// next item and the done ones are decided in $lib/queue; an admin or a
	// reviewer can also mark an item done by hand, or take the mark off
	// (PUT .../items/{position}/done), and the mark the backend returns goes
	// straight into the item. Importing a list
	// posts the picked file to POST /imports/digitisation-list and shows the
	// report: what was created, and each skipped item with its reason, an item
	// already on the unit apart from the errors.
	//
	// The items not done are shown in three sections (0.3.1), decided in
	// $lib/queue: first what is in progress, then recaptures and rescans, then
	// new material, each numbered among the sections shown; the done items
	// follow, below them, except one whose volume still owes retakes, which
	// stays in the second section. While recaptures are pending on the unit (0.2.0, GET
	// /records/to-retake/summary), the page says whose turn it is, and each
	// item whose volume has retakes, in the second section, shows "N de M
	// pendientes" and a Recapturar that opens its first pending record; during
	// the retake turn only new material carries the line that says a new
	// volume must wait. Siguiente is the first item of the first section that
	// has one to capture.
	//
	// The digitisation queue synced with Fisqua (contract 1.7) is one more list
	// in the answer, with `source` `queue`; the page shows it first, labelled
	// as Fisqua's, and the file lists stay in the picker. An operator sees the
	// queue items assigned to them and the unassigned ones; an admin sees every
	// item, with a Mine / Unassigned / Everyone filter. Each queue item names
	// its assignee. Withdrawn items, and items whose volume a withdrawn entry
	// hid, are not shown, on any list. A spot recapture with retakes shows how
	// many page pairs it asks for and lists each by its sequence, or its record
	// when the unit does not list it, with the page when Fisqua names one. A queue item's done mark sends its itemId; a 409 means the
	// queue moved, so the page reads it again and says so.
	//
	// The unit's mode (NEH-311) is shown beside the title, in every mode and
	// for every role. In Fisqua mode a line says volumes come from Fisqua's
	// queue, and an operator has no list import; an admin keeps it, as the
	// fallback when the link is down. A 403 volumes_from_fisqua on an import
	// has its own message, and the mode is read again.
	// ============================================================================
	//
	// Version: 0.5.0

	import { onMount, tick } from 'svelte';
	import { goto } from '$app/navigation';
	import {
		importsApi,
		recordsApi,
		ApiError,
		AuthError,
		type ImportReport,
		type QueueItem,
		type QueueList,
		type RecordToRetake,
		type RetakeSummary
	} from '$lib/api';
	import { m, locale } from '$lib/i18n';
	import { authStore, userRole } from '$lib/stores/auth';
	import { formatApiDate } from '$lib/format-date';
	import { formatCount } from '$lib/format-count';
	import { barSegments, placeVolume, type BarStatus, type PipelineStage } from '$lib/pipeline';
	import {
		actionsPresent,
		captureUrl,
		defaultListId,
		filterByAction,
		filterByAssignee,
		isItemDone,
		isItemShown,
		isLockedForTurn,
		isOnUnitReject,
		isQueueList,
		itemsForUser,
		nextItemPosition,
		queueSections,
		retakePairs,
		retakeUrl,
		type AssigneeFilter,
		type QueueSectionKey
	} from '$lib/queue';
	import { readRetakeSummary, retakeProgress, retakeVolumeMap } from '$lib/recapture-turn';
	import { actionLabel, importErrorText, importReasonText } from '$lib/queue-labels';
	import { canImportList, ensureUnit, modeLabel, reloadUnit, unitState } from '$lib/unit-mode';

	// Capture and import are admin and operator only, as the capture screen
	// and the import route are.
	let canOperate = $derived($userRole === 'admin' || $userRole === 'operator');
	// The list import, by role and the unit's mode (NEH-311).
	let canImport = $derived(canImportList($userRole, $unitState));
	// Marking an item done is a review decision: admin and reviewer, as the
	// backend allows.
	let canMarkDone = $derived($userRole === 'admin' || $userRole === 'reviewer');
	// The signed-in user's username, for the queue's assignees (contract 1.7).
	let username = $derived($authStore.user?.username ?? null);

	// ---------------------------------------------------------------------------
	// Lists
	// ---------------------------------------------------------------------------
	let lists = $state<QueueList[] | null>(null);
	// The first load failed: nothing to show.
	let loadError = $state(false);
	// A later reload failed: the lists already on screen stay, with a notice.
	let refreshError = $state(false);
	// Each load takes a number; only the latest one's answer is kept, so an
	// older answer arriving late cannot overwrite a newer one.
	let loadSequence = 0;
	let selectedListId = $state<string | null>(null);

	async function loadLists(select?: string) {
		const sequence = ++loadSequence;
		try {
			const data = await importsApi.lists();
			if (sequence !== loadSequence) return;
			lists = data;
			loadError = false;
			refreshError = false;
			if (select && data.some((l) => l.listId === select)) selectedListId = select;
			// The Fisqua queue is shown first when there is one (contract 1.7).
			else if (!data.some((l) => l.listId === selectedListId)) selectedListId = defaultListId(data);
		} catch (err) {
			// A 401 is a dead session: apiRequest already sends the user to /login.
			if (sequence !== loadSequence) return;
			if (err instanceof AuthError && err.status === 401) return;
			console.error('[Queue] Error loading lists:', err);
			if (lists === null) loadError = true;
			else refreshError = true;
		}
	}

	// Records waiting for recapture, counted per volume from
	// GET /records/to-retake. Without them the page shows no counts. The rows
	// also name a spot recapture's pairs (contract 1.7).
	let retakeCounts = $state<Map<number, number>>(new Map());
	let retakeRows = $state<RecordToRetake[]>([]);

	async function loadRetakeCounts() {
		try {
			const rows = await recordsApi.toRetake();
			const counts = new Map<number, number>();
			for (const row of rows) {
				if (row.volumeId != null) counts.set(row.volumeId, (counts.get(row.volumeId) ?? 0) + 1);
			}
			retakeCounts = counts;
			retakeRows = rows;
		} catch (err) {
			console.error('[Queue] Error loading records to retake:', err);
		}
	}

	// The recapture summary; null until it arrives, and when it cannot be
	// loaded, which shows the list as one, with no turn.
	let retakeSummary = $state<RetakeSummary | null>(null);

	async function loadRetakeSummary() {
		try {
			retakeSummary = readRetakeSummary(await recordsApi.toRetakeSummary());
		} catch (err) {
			if (err instanceof AuthError && err.status === 401) return;
			console.error('[Queue] Error loading the recapture summary:', err);
		}
	}

	onMount(() => {
		loadLists();
		loadRetakeCounts();
		loadRetakeSummary();
		ensureUnit();
	});

	let retakeVolumes = $derived(retakeVolumeMap(retakeSummary));
	let turn = $derived(
		retakeSummary && retakeSummary.pendingRecords > 0 ? retakeSummary.turn : null
	);
	// A new volume waits for the retakes of one volume.
	let newVolumeLocked = $derived(turn?.state === 'recaptures');
	// The volumes with retakes, while something is pending and the turn says
	// so; empty otherwise, and the second section then holds only rescans.
	let retakeSet = $derived<ReadonlySet<number>>(
		turn !== null && turn.state !== 'free' ? new Set(retakeVolumes.keys()) : new Set()
	);
	let splitByRetakes = $derived(retakeSet.size > 0);

	let list = $derived(lists?.find((l) => l.listId === selectedListId) ?? null);
	let isQueue = $derived(isQueueList(list));
	// The items this user works from: withdrawn and hidden ones left out, and
	// for an operator only their own and the unassigned ones. Siguiente and
	// the action filter count only these.
	let items = $derived(itemsForUser((list?.items ?? []).filter(isItemShown), $userRole, username));
	let nextPosition = $derived(nextItemPosition(items, retakeSet));
	let actions = $derived(actionsPresent(items));

	// null shows every item. A filter whose action the chosen list does not
	// have falls back to every item.
	let actionFilter = $state<string | null>(null);
	// The admin's assignee filter on the queue (contract 1.7); Everyone
	// elsewhere.
	let showAssigneeFilter = $derived(isQueue && $userRole === 'admin');
	let assigneeFilter = $state<AssigneeFilter>('everyone');
	let assigneeItems = $derived(
		filterByAssignee(items, showAssigneeFilter ? assigneeFilter : 'everyone', username)
	);
	let shownItems = $derived(
		filterByAction(assigneeItems, actions.includes(actionFilter ?? '') ? actionFilter : null)
	);
	let assigneeOptions = $derived<{ value: AssigneeFilter; label: string }[]>([
		{ value: 'mine', label: $m.queue_assignee_mine },
		{ value: 'unassigned', label: $m.queue_unassigned },
		{ value: 'everyone', label: $m.queue_assignee_everyone }
	]);
	// What the queue says when nothing is left to show.
	let queueEmptyText = $derived(
		!isQueue || shownItems.length > 0
			? null
			: showAssigneeFilter && assigneeFilter !== 'everyone'
				? $m.queue_assignee_empty
				: $userRole === 'operator'
					? $m.queue_operator_empty
					: $m.queue_items_empty
	);
	let sectioned = $derived(queueSections(shownItems, retakeSet));
	let sectionText = $derived<{
		[K in QueueSectionKey]: { title: (n: number) => string; sub: string };
	}>({
		progress: { title: $m.section_progress_title, sub: $m.section_progress_sub },
		rework: { title: $m.section_rework_title, sub: $m.section_rework_sub },
		new: { title: $m.section_new_title, sub: $m.section_new_sub }
	});

	// The filter hides the next item: say so, since its mark is not on screen.
	let nextHidden = $derived(
		nextPosition !== null && !shownItems.some((i) => i.position === nextPosition)
	);

	function formatDate(iso: string): string {
		return formatApiDate(iso, $locale, { day: '2-digit', month: 'short', year: 'numeric' });
	}

	// A list's name in the picker; the queue is labelled as Fisqua's.
	function listOption(l: QueueList): string {
		if (isQueueList(l))
			return l.importedAt
				? $m.queue_fisqua_option(l.listName, formatDate(l.importedAt))
				: $m.queue_fisqua_name(l.listName);
		return l.importedAt ? $m.queue_list_option(l.listName, formatDate(l.importedAt)) : l.listName;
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

	// Who marked the item done and when, with whatever the mark records.
	function markText(item: QueueItem): string {
		const mark = item.doneMark;
		if (!mark) return '';
		if (mark.by && mark.at) return $m.queue_done_by(mark.by, formatWhen(mark.at));
		if (mark.by) return $m.queue_done_by_who(mark.by);
		if (mark.at) return $m.queue_done_on(formatWhen(mark.at));
		return $m.queue_done_marked;
	}

	// ---------------------------------------------------------------------------
	// Manual done marks
	// ---------------------------------------------------------------------------
	let markingPosition = $state<number | null>(null);
	let markError = $state<string | null>(null);

	async function setDone(item: QueueItem, done: boolean) {
		if (!list) return;
		const listId = list.listId;
		markingPosition = item.position;
		markError = null;
		// A queue item's mark goes by its itemId (contract 1.7); a file's item
		// has none, and its request is as before.
		const itemId = item.itemId ?? null;
		try {
			const doneMark = itemId
				? await importsApi.setDone(listId, item.position, done, itemId)
				: await importsApi.setDone(listId, item.position, done);
			const target = lists
				?.find((l) => l.listId === listId)
				?.items.find(
					(i) => i.position === item.position && (itemId === null || i.itemId === itemId)
				);
			if (target) target.doneMark = doneMark;
		} catch (err) {
			await markFailed(err);
		} finally {
			markingPosition = null;
		}
	}

	// A done mark that was not changed. A dead session is left to the redirect.
	async function markFailed(err: unknown) {
		if (err instanceof AuthError && err.status === 401) return;
		console.error('[Queue] Error changing the done mark:', err);
		const status = err instanceof ApiError ? err.status : undefined;
		if (status === 409) {
			// The item at this position is another queue entry now: read the
			// queue again, so that what is on screen is what Fisqua sent.
			markError = $m.queue_mark_conflict;
			await loadLists();
			return;
		}
		markError = status === 503 ? $m.queue_mark_error_busy : $m.queue_mark_error;
	}

	// The order number: the list's sequence, or the item's place in the file
	// when it has none.
	function orderOf(item: QueueItem): number {
		return item.sequence ?? item.position;
	}

	let stageTitle = $derived<{ [K in PipelineStage]: string }>({
		capture: $m.dash_stage_capture,
		recapture: $m.dash_stage_recapture,
		review: $m.dash_stage_review,
		approved: $m.dash_stage_approved
	});

	let statusLabel = $derived<{ [K in BarStatus]: string }>({
		captured: $m.status_captured_plural,
		rejected: $m.status_rejected_plural,
		in_review: $m.status_in_review,
		approved: $m.status_approved_plural
	});

	function recordTotal(item: QueueItem): number {
		const s = item.status;
		// Excluded records (Fisqua contract 1.6) count, as in record_count.
		return s ? s.captured + s.in_review + s.rejected + s.approved + s.excluded : 0;
	}

	// ---------------------------------------------------------------------------
	// Import
	// ---------------------------------------------------------------------------
	let fileInput = $state<HTMLInputElement | null>(null);
	let importButton = $state<HTMLButtonElement | null>(null);
	let reportHeading = $state<HTMLHeadingElement | null>(null);
	let importing = $state(false);
	let report = $state<ImportReport | null>(null);
	let importError = $state<string | null>(null);

	async function handleFile(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		// Cleared, so that picking the same file again fires `change` again.
		input.value = '';
		if (!file) return;
		importing = true;
		importError = null;
		report = null;
		try {
			report = await importsApi.importList(file);
			// The import may add volumes with retakes: the turn and the sections
			// follow it (0.2.0).
			await Promise.all([loadLists(report.listId), loadRetakeSummary()]);
		} catch (err) {
			importing = false;
			await importRefused(err);
			return;
		}
		importing = false;
		// The report replaces what the button did: focus goes to its heading,
		// and the live region around it announces it.
		await tick();
		reportHeading?.focus();
	}

	// The status and detail of an error the API module threw; none for any other.
	function answerOf(err: unknown): { status?: number; detail?: unknown } {
		return err instanceof ApiError || err instanceof AuthError
			? { status: err.status, detail: err.detail }
			: {};
	}

	// An import refused or failed. A dead session is left to the redirect.
	async function importRefused(err: unknown) {
		if (err instanceof AuthError && err.status === 401) return;
		// The backend's text is English; the console keeps it.
		console.error('[Queue] Import refused:', err);
		const { status, detail } = answerOf(err);
		importError = importErrorText($m, status, detail);
		// Refused because the unit is in Fisqua mode: the page follows it.
		if (
			status === 403 &&
			(detail as { code?: unknown } | undefined)?.code === 'volumes_from_fisqua'
		)
			reloadUnit();
		// The button was disabled during the import, which drops its focus.
		await tick();
		importButton?.focus();
	}
</script>

<!-- Stacked status bar, as in "Digitalizaciones en curso": decorative, with
     the counts in visually hidden text beside it. -->
{#snippet statusBar(item: QueueItem)}
	{@const segs = item.status ? barSegments(item.status) : []}
	<div class="pl-bar s-routes-dashboard-queue-page" aria-hidden="true">
		{#each segs as seg (seg.status)}
			<span
				class="pl-seg seg-{seg.status} s-routes-dashboard-queue-page"
				style="width: {seg.percent}%"
			></span>
		{/each}
	</div>
	{#if segs.length > 0}
		<span class="visually-hidden s-routes-dashboard-queue-page">
			{#each segs as seg, i (seg.status)}{statusLabel[seg.status]}: {formatCount(
					seg.count,
					$locale
				)}{i < segs.length - 1 ? ', ' : ''}{/each}
		</span>
	{/if}
{/snippet}

{#snippet queueRow(item: QueueItem)}
	{@const done = isItemDone(item)}
	{@const isNext = item.position === nextPosition}
	{@const projectId = item.projectId}
	{@const retake = item.volumeId != null ? retakeVolumes.get(item.volumeId) : undefined}
	<li class="q-row s-routes-dashboard-queue-page" class:is-next={isNext} class:is-done={done}>
		<span class="q-order s-routes-dashboard-queue-page"
			><span class="s-routes-dashboard-queue-page" aria-hidden="true">{orderOf(item)}</span><span
				class="visually-hidden s-routes-dashboard-queue-page"
				>{$m.queue_order_label(orderOf(item))}</span
			></span
		>

		<div class="q-main s-routes-dashboard-queue-page">
			<div class="q-head s-routes-dashboard-queue-page">
				<span class="q-title s-routes-dashboard-queue-page"
					>{item.title ?? item.referenceCode ?? '—'}</span
				>
				{#if isNext}
					<span class="q-mark q-mark-next s-routes-dashboard-queue-page">{$m.queue_next}</span>
				{:else if done}
					<span class="q-mark q-mark-done s-routes-dashboard-queue-page">
						<span class="material-symbols-outlined s-routes-dashboard-queue-page" aria-hidden="true"
							>check_circle</span
						>
						<span class="s-routes-dashboard-queue-page">{$m.queue_done}</span>
					</span>
				{/if}
			</div>
			<div class="q-meta s-routes-dashboard-queue-page">
				{#if item.referenceCode}<span class="q-code s-routes-dashboard-queue-page"
						>{item.referenceCode}</span
					>{/if}
				{#if item.action}<span class="q-action s-routes-dashboard-queue-page"
						>{actionLabel($m, item.action)}</span
					>{/if}
				{#if isQueue}
					<span class="q-assignee s-routes-dashboard-queue-page"
						>{item.assignee ? $m.queue_assignee(item.assignee) : $m.queue_unassigned}</span
					>
				{/if}
			</div>
			{#if typeof item.notes === 'string' && item.notes.trim()}
				<p class="q-notes s-routes-dashboard-queue-page">{item.notes}</p>
			{/if}
			{#if item.action === 'spot-recapture' && item.retakes && item.retakes.length > 0}
				{@const pairs = retakePairs(item.retakes, retakeRows)}
				<div class="q-pairs s-routes-dashboard-queue-page">
					<span class="q-pairs-count s-routes-dashboard-queue-page"
						>{$m.vol_band_title(pairs.length)}</span
					>
					<ul class="q-pair-list s-routes-dashboard-queue-page">
						{#each pairs as pair, i (i)}
							<!-- The sequence, or the record when the unit does not list it, and the
                   page when Fisqua names one. The record title is the same on every
                   row of a volume, so it is not repeated (NEH-312). -->
							<li class="q-pair s-routes-dashboard-queue-page">
								<span class="q-pair-title s-routes-dashboard-queue-page"
									>{pair.sequence !== null
										? $m.retakes_sequence(pair.sequence)
										: $m.queue_retake_record(pair.recordId)}</span
								>
								{#if pair.side === 'left'}<span
										class="q-pair-sequence s-routes-dashboard-queue-page">· {$m.vol_left_page}</span
									>
								{:else if pair.side === 'right'}<span
										class="q-pair-sequence s-routes-dashboard-queue-page"
										>· {$m.vol_right_page}</span
									>{/if}
							</li>
						{/each}
					</ul>
				</div>
			{/if}
			{#if item.doneMark}
				<span class="q-done-note s-routes-dashboard-queue-page">{markText(item)}</span>
			{:else if done}
				<span class="q-done-note s-routes-dashboard-queue-page">{$m.queue_done_approved}</span>
			{/if}
		</div>

		<div class="q-progress s-routes-dashboard-queue-page">
			{#if splitByRetakes && retake}
				{@const progress = retakeProgress(retake)}
				<!-- The records that miss a side (0.3.2) are pending with the
             others; retakeProgress adds them to the total. -->
				<span class="q-pending s-routes-dashboard-queue-page"
					>{$m.retake_pending_of(progress.pending, progress.total)}</span
				>
				<div class="q-retake-bar s-routes-dashboard-queue-page" aria-hidden="true">
					<span class="s-routes-dashboard-queue-page" style="width: {progress.donePercent}%"></span>
				</div>
			{:else if item.volumeId == null || item.status == null}
				<span class="q-no-volume s-routes-dashboard-queue-page">{$m.queue_no_volume}</span>
			{:else}
				<span class="q-stage s-routes-dashboard-queue-page"
					>{stageTitle[placeVolume(item.status)]}</span
				>
				{@render statusBar(item)}
				<span class="pl-count s-routes-dashboard-queue-page"
					>{$m.dash_records_count(recordTotal(item))}</span
				>
				{@const toRetake = retakeCounts.get(item.volumeId) ?? 0}
				{#if toRetake > 0}
					<a
						class="q-retake s-routes-dashboard-queue-page"
						href="/dashboard/retakes?volumeId={item.volumeId}">{$m.q_to_retake(toRetake)}</a
					>
				{/if}
			{/if}
		</div>

		<div class="q-actions s-routes-dashboard-queue-page">
			{#if splitByRetakes && retake}
				{#if canOperate}
					<a
						class="btn btn-recapture q-recapture s-routes-dashboard-queue-page"
						href={retakeUrl(retake.projectId, retake.volumeId, retake.firstPendingRecordId)}
						>{$m.retake_cta}</a
					>
				{/if}
			{:else if canOperate && item.volumeId != null && projectId != null}
				<button
					class="btn ip-btn ip-btn-capture s-routes-dashboard-queue-page"
					onclick={() => goto(captureUrl(projectId, item.volumeId as number))}
				>
					<!-- New material waits for its turn (0.2.0, 0.3.1): the capture screen says why. -->
					<span
						class="material-symbols-outlined s-routes-dashboard-queue-page"
						style="font-size:18px"
						aria-hidden="true"
						>{isLockedForTurn(item, retakeSet, turn?.state) ? 'lock' : 'photo_camera'}</span
					>
					<span class="s-routes-dashboard-queue-page">{$m.vol_live_preview}</span>
				</button>
			{/if}
			{#if canMarkDone && !done}
				<button
					class="btn ip-btn ip-btn-mark s-routes-dashboard-queue-page"
					disabled={markingPosition !== null}
					onclick={() => setDone(item, true)}
				>
					<span
						class="material-symbols-outlined s-routes-dashboard-queue-page"
						style="font-size:18px"
						aria-hidden="true">check</span
					>
					<span class="s-routes-dashboard-queue-page">{$m.queue_mark_done}</span>
				</button>
			{:else if canMarkDone && item.doneMark}
				<button
					class="btn ip-btn ip-btn-unmark s-routes-dashboard-queue-page"
					disabled={markingPosition !== null}
					onclick={() => setDone(item, false)}
				>
					{$m.queue_unmark_done}
				</button>
			{/if}
		</div>
	</li>
{/snippet}

<div class="page s-routes-dashboard-queue-page">
	<div class="page-header s-routes-dashboard-queue-page">
		<div class="s-routes-dashboard-queue-page">
			<div class="title-row s-routes-dashboard-queue-page">
				<h1 class="page-title s-routes-dashboard-queue-page">{$m.queue_title}</h1>
				{#if $unitState}
					<span
						class="unit-mode-pill s-routes-dashboard-queue-page"
						class:is-fisqua={$unitState.mode === 'fisqua'}
					>
						<span class="unit-mode-dot s-routes-dashboard-queue-page" aria-hidden="true"></span>
						{$m.queue_unit_mode(modeLabel($unitState.mode, $m))}
					</span>
				{/if}
			</div>
			<p class="page-subtitle s-routes-dashboard-queue-page">{$m.queue_subtitle}</p>
			{#if $unitState?.mode === 'fisqua'}
				<p class="unit-fisqua-line s-routes-dashboard-queue-page">{$m.queue_fisqua_volumes_line}</p>
			{/if}
		</div>
		{#if canImport}
			<input
				bind:this={fileInput}
				class="visually-hidden s-routes-dashboard-queue-page"
				type="file"
				accept="application/json,.json"
				aria-label={$m.queue_import_file_label}
				tabindex="-1"
				onchange={handleFile}
			/>
			<button
				bind:this={importButton}
				class="btn btn-primary s-routes-dashboard-queue-page"
				disabled={importing}
				onclick={() => fileInput?.click()}
			>
				<svg
					class="s-routes-dashboard-queue-page"
					width="16"
					height="16"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2.5"
					aria-hidden="true"
				>
					<path
						class="s-routes-dashboard-queue-page"
						d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"
					/><polyline class="s-routes-dashboard-queue-page" points="17 8 12 3 7 8" /><line
						class="s-routes-dashboard-queue-page"
						x1="12"
						y1="3"
						x2="12"
						y2="15"
					/>
				</svg>
				{importing ? $m.queue_importing : $m.queue_import}
			</button>
		{/if}
	</div>

	{#if turn?.state === 'recaptures'}
		<p class="turn-pill is-recaptures s-routes-dashboard-queue-page" role="status">
			<svg
				class="s-routes-dashboard-queue-page"
				width="20"
				height="20"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2.5"
				stroke-linecap="round"
				aria-hidden="true"
				><path class="s-routes-dashboard-queue-page" d="M3 12a9 9 0 1 0 3-6.7" /><path
					class="s-routes-dashboard-queue-page"
					d="M3 4v5h5"
				/></svg
			>
			<strong class="s-routes-dashboard-queue-page">{$m.turn_recap_title}</strong>
			<span class="s-routes-dashboard-queue-page">{$m.turn_recap_body}</span>
		</p>
	{:else if turn?.state === 'new'}
		<p class="turn-pill is-new s-routes-dashboard-queue-page" role="status">
			<span class="material-symbols-outlined s-routes-dashboard-queue-page" aria-hidden="true"
				>check_circle</span
			>
			<strong class="s-routes-dashboard-queue-page">{$m.turn_new_title}</strong>
			{#if turn.unlockedBy}<span class="s-routes-dashboard-queue-page"
					>{$m.turn_new_body(turn.unlockedBy.name)}</span
				>{/if}
		</p>
	{/if}

	{#if importError}
		<p class="notice is-error s-routes-dashboard-queue-page" role="alert">{importError}</p>
	{/if}

	<!-- Always present, so that a screen reader announces the report when it
       appears inside. -->
	<div class="s-routes-dashboard-queue-page" aria-live="polite">
		{#if report}
			<section class="report s-routes-dashboard-queue-page" aria-labelledby="import-report-title">
				<div class="report-head s-routes-dashboard-queue-page">
					<h2
						bind:this={reportHeading}
						id="import-report-title"
						class="report-title s-routes-dashboard-queue-page"
						tabindex="-1"
					>
						{$m.queue_report_title(report.listName)}
					</h2>
					<button
						class="btn btn-ghost report-close s-routes-dashboard-queue-page"
						onclick={() => (report = null)}>{$m.common_close}</button
					>
				</div>
				{#if report.projectCreated}
					<p class="report-line s-routes-dashboard-queue-page">
						{$m.queue_report_project_created(report.projectName)}
					</p>
				{/if}
				<p class="report-line s-routes-dashboard-queue-page">
					{$m.queue_report_created(report.created)}
				</p>
				<p class="report-line s-routes-dashboard-queue-page">
					{$m.queue_report_skipped(report.skipped)}
				</p>
				{#if report.listStored === false}
					<p class="report-line is-warning s-routes-dashboard-queue-page">
						{$m.queue_report_list_not_stored}
					</p>
				{/if}
				{#if report.rejects.length > 0}
					<ul class="skips s-routes-dashboard-queue-page">
						{#each report.rejects as reject (reject.position)}
							<li
								class="skip s-routes-dashboard-queue-page"
								class:is-error={!isOnUnitReject(reject)}
							>
								<span class="skip-item s-routes-dashboard-queue-page"
									>{$m.queue_report_item(reject.position, reject.referenceCode)}</span
								>
								<span class="skip-reason s-routes-dashboard-queue-page"
									>{importReasonText($m, reject.reason)}</span
								>
							</li>
						{/each}
					</ul>
				{/if}
			</section>
		{/if}
	</div>

	{#if markError}
		<p class="notice is-error s-routes-dashboard-queue-page" role="alert">{markError}</p>
	{/if}
	{#if refreshError}
		<p class="notice is-error s-routes-dashboard-queue-page" role="status">
			{$m.queue_refresh_error}
		</p>
	{/if}

	{#if loadError}
		<p class="notice is-error s-routes-dashboard-queue-page" role="status">{$m.queue_load_error}</p>
	{:else if lists === null}
		<p class="notice s-routes-dashboard-queue-page" role="status">{$m.common_loading_ellipsis}</p>
	{:else if lists.length === 0}
		<p class="empty s-routes-dashboard-queue-page">{$m.queue_empty}</p>
	{:else if list}
		<div class="toolbar s-routes-dashboard-queue-page">
			{#if lists.length > 1}
				<label class="picker s-routes-dashboard-queue-page">
					<span class="picker-label s-routes-dashboard-queue-page">{$m.queue_list_label}</span>
					<select class="picker-select s-routes-dashboard-queue-page" bind:value={selectedListId}>
						{#each lists as l (l.listId)}
							<option class="s-routes-dashboard-queue-page" value={l.listId}>{listOption(l)}</option
							>
						{/each}
					</select>
				</label>
			{:else}
				<p class="list-name s-routes-dashboard-queue-page">
					<strong class="s-routes-dashboard-queue-page"
						>{isQueue ? $m.queue_fisqua_name(list.listName) : list.listName}</strong
					>
					{#if list.importedAt}<span class="s-routes-dashboard-queue-page"
							>{isQueue
								? $m.queue_updated_at(formatDate(list.importedAt))
								: $m.queue_imported_at(formatDate(list.importedAt))}</span
						>{/if}
				</p>
			{/if}

			{#if showAssigneeFilter}
				<div
					class="view-switch s-routes-dashboard-queue-page"
					role="group"
					aria-label={$m.queue_assignee_filter_label}
				>
					{#each assigneeOptions as option (option.value)}
						<button
							type="button"
							class="view-btn s-routes-dashboard-queue-page"
							aria-pressed={assigneeFilter === option.value}
							onclick={() => (assigneeFilter = option.value)}
						>
							{option.label}
						</button>
					{/each}
				</div>
			{/if}

			{#if actions.length > 0}
				<div
					class="view-switch s-routes-dashboard-queue-page"
					role="group"
					aria-label={$m.queue_filter_label}
				>
					<button
						type="button"
						class="view-btn s-routes-dashboard-queue-page"
						aria-pressed={!actions.includes(actionFilter ?? '')}
						onclick={() => (actionFilter = null)}
					>
						{$m.queue_filter_all}
					</button>
					{#each actions as action (action)}
						<button
							type="button"
							class="view-btn s-routes-dashboard-queue-page"
							aria-pressed={actionFilter === action}
							onclick={() => (actionFilter = action)}
						>
							{actionLabel($m, action)}
						</button>
					{/each}
				</div>
			{/if}
		</div>

		{#if list.listFileMissing}
			<p class="empty s-routes-dashboard-queue-page">{$m.queue_list_file_missing}</p>
		{:else}
			{#if nextHidden}
				<p class="notice s-routes-dashboard-queue-page" role="status">{$m.queue_next_hidden}</p>
			{/if}
			{#if queueEmptyText}
				<p class="empty s-routes-dashboard-queue-page">{queueEmptyText}</p>
			{:else}
				{#each sectioned.sections as section (section.key)}
					{@const locked = section.key === 'new' && newVolumeLocked}
					<section
						class="q-section q-{section.key} s-routes-dashboard-queue-page"
						class:q-first={section.ordinal === 1}
						class:is-locked={locked}
						aria-labelledby="q-{section.key}-title"
					>
						<div class="q-section-head s-routes-dashboard-queue-page">
							<h2 id="q-{section.key}-title" class="q-section-title s-routes-dashboard-queue-page">
								{sectionText[section.key].title(section.ordinal)}
							</h2>
							{#if locked}
								<span class="q-locked s-routes-dashboard-queue-page">
									<span
										class="material-symbols-outlined s-routes-dashboard-queue-page"
										aria-hidden="true">lock</span
									>
									<span class="s-routes-dashboard-queue-page">{$m.q_new_locked}</span>
								</span>
							{/if}
						</div>
						<p class="q-section-sub s-routes-dashboard-queue-page">
							{sectionText[section.key].sub}
						</p>
						<ol class="queue s-routes-dashboard-queue-page">
							{#each section.items as item (item.position)}
								{@render queueRow(item)}
							{/each}
						</ol>
					</section>
				{/each}
				{#if sectioned.done.length > 0}
					<!-- The done items, below the sections and in none. -->
					<ol class="queue q-done-list s-routes-dashboard-queue-page">
						{#each sectioned.done as item (item.position)}
							{@render queueRow(item)}
						{/each}
					</ol>
				{/if}
			{/if}
		{/if}
	{/if}
</div>
