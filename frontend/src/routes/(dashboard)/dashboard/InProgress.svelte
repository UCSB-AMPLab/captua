<script lang="ts">
	// ============================================================================
	// Digitalizaciones en curso (NEH-233), with a board view.
	//
	// Tabla: the five most recently worked volumes, with direct access to
	// capture or review, plus an Avance column with each volume's status mix.
	// Tablero: every volume, in the column of its first unfinished stage
	// (placeVolume in $lib/pipeline).
	//
	// The page passes in the volumes and projects it already loads for the
	// KPIs; this component loads the per-volume status counts itself from
	// GET /activity/volumes, once on mount and again when the page calls
	// `reload` (after a send from "Needs attention", which changes the
	// counts). Of two reads in flight, only the newer one's answer is
	// applied ($lib/newest-read).
	//
	// While the unit hides projects (NEH-313) neither view names a project:
	// the table drops its Proyecto column and the board its project line.
	//
	// The table flags a volume without its colour card shots (ColourCardFlag),
	// on a line of its own under the name; the board does not. Capture
	// buttons are for the roles that can capture (`canCapture`); Review is
	// for every role.
	// ============================================================================
	//
	// Version: 0.5.0

	import { onMount } from 'svelte';
	import { browser } from '$app/environment';
	import { goto } from '$app/navigation';
	import { activityApi, AuthError, type Volume, type VolumeActivity, type Project } from '$lib/api';
	import { m, locale } from '$lib/i18n';
	import { STORAGE_KEYS, readStored, writeStored } from '$lib/storage-keys';
	import { formatCount } from '$lib/format-count';
	import {
		PIPELINE_STAGES,
		barSegments,
		groupByStage,
		parseApiDate,
		type BarStatus,
		type PipelineStage
	} from '$lib/pipeline';
	import { projectsShownIn, unitState } from '$lib/unit-mode';
	import ColourCardFlag from '$lib/components/ColourCardFlag.svelte';
	import { newestRead } from '$lib/newest-read';

	let {
		volumes,
		projects,
		canCapture = true
	}: { volumes: Volume[]; projects: Project[]; canCapture?: boolean } = $props();

	let showProjects = $derived(projectsShownIn($unitState));

	// ---------------------------------------------------------------------------
	// View switch, remembered per browser. Tabla is the default.
	// ---------------------------------------------------------------------------
	type View = 'board' | 'table';
	const VIEW_STORAGE_KEY = STORAGE_KEYS.inProgressView;

	function readView(): View {
		if (!browser) return 'table';
		return readStored(VIEW_STORAGE_KEY) === 'board' ? 'board' : 'table';
	}

	let view = $state<View>(readView());

	function setView(next: View) {
		view = next;
		if (!browser) return;
		// Storage unavailable (private mode, quota): the choice lasts for this
		// page only.
		writeStored(VIEW_STORAGE_KEY, next);
	}

	// ---------------------------------------------------------------------------
	// Status counts per volume
	// ---------------------------------------------------------------------------
	let activity = $state<VolumeActivity[] | null>(null);
	let activityError = $state<string | null>(null);

	const activityReads = newestRead();

	/** Read the status counts again; resolves false when they could not be read. */
	export async function reload(): Promise<boolean> {
		const newest = activityReads.ticket();
		try {
			const answer = await activityApi.volumes();
			if (!newest()) return true;
			activity = answer;
			activityError = null;
			return true;
		} catch (err) {
			// A newer read decides what is shown.
			if (!newest()) return true;
			// A 401 is a dead session, not a failed load: apiRequest already
			// redirects to /login (NEH-64).
			if (err instanceof AuthError && err.status === 401) return false;
			activityError = err instanceof Error ? err.message : String(err);
			return false;
		}
	}

	onMount(reload);

	let activityById = $derived(new Map((activity ?? []).map((a) => [a.volume_id, a])));
	let projectNameById = $derived(new Map(projects.map((p) => [p.id, p.name])));

	// ---------------------------------------------------------------------------
	// Tabla rows
	// ---------------------------------------------------------------------------
	const IN_PROGRESS_LIMIT = 5;

	type InProgressRow = {
		volumeId: number;
		projectId: number;
		volumeName: string;
		signatura: string;
		projectName: string;
		lastActivity: string;
		colourCard: Volume['colour_card'];
	};

	// A volume is "in progress" when it has records: last_activity_at is null
	// exactly when nothing was ever captured in it (NEH-247). The model has no
	// volume status, so this is the signal there is.
	let inProgress = $derived<InProgressRow[]>(
		volumes
			.filter((c) => c.last_activity_at && c.project_id != null)
			.sort((a, b) => (b.last_activity_at ?? '').localeCompare(a.last_activity_at ?? ''))
			.slice(0, IN_PROGRESS_LIMIT)
			.map((c) => ({
				volumeId: c.id,
				projectId: c.project_id as number,
				volumeName: c.name,
				// Only when the volume has one: inventing a signatura would be
				// exactly the problem in NEH-138.
				signatura: (c.archival_metadata?.signatura as string | undefined) ?? '',
				projectName: projectNameById.get(c.project_id as number) ?? '',
				lastActivity: c.last_activity_at as string,
				colourCard: c.colour_card
			}))
	);

	// ---------------------------------------------------------------------------
	// Tablero cards: every volume the activity endpoint reports and the
	// volumes list knows, empty volumes included. Volumes are top-level
	// volumes; a nested one has project_id null and is left out on both
	// views, without walking up to its parent.
	// ---------------------------------------------------------------------------
	type BoardCard = VolumeActivity & {
		projectId: number;
		volumeName: string;
		projectName: string;
	};

	let board = $derived.by(() => {
		const byId = new Map(volumes.map((c) => [c.id, c]));
		const cards: BoardCard[] = [];
		for (const a of activity ?? []) {
			const c = byId.get(a.volume_id);
			if (!c || c.project_id == null) continue;
			cards.push({
				...a,
				projectId: c.project_id,
				volumeName: c.name,
				projectName: projectNameById.get(c.project_id) ?? ''
			});
		}
		return groupByStage(cards);
	});

	let stageText = $derived<{ [K in PipelineStage]: { title: string; desc: string } }>({
		capture: { title: $m.dash_stage_capture, desc: $m.dash_stage_capture_desc },
		recapture: { title: $m.dash_stage_recapture, desc: $m.dash_stage_recapture_desc },
		review: { title: $m.dash_stage_review, desc: $m.dash_stage_review_desc },
		approved: { title: $m.dash_stage_approved, desc: $m.dash_stage_approved_desc }
	});

	// Dot colour of each column: the status that keeps a volume there.
	const stageStatus: { [K in PipelineStage]: BarStatus } = {
		capture: 'captured',
		recapture: 'rejected',
		review: 'in_review',
		approved: 'approved'
	};

	let statusLabel = $derived<{ [K in BarStatus]: string }>({
		captured: $m.status_captured_plural,
		rejected: $m.status_rejected_plural,
		in_review: $m.status_in_review,
		approved: $m.status_approved_plural
	});

	// Both dates on the block, Tabla's last_activity_at (MAX(records.modified_at))
	// and the cards' last_status_change_at, arrive as naive UTC (see
	// parseApiDate), so they are read the same way and agree on the day.
	function formatDate(iso: string): string {
		return parseApiDate(iso).toLocaleDateString($locale, {
			day: '2-digit',
			month: 'short',
			year: 'numeric'
		});
	}

	function captureUrl(projectId: number, volumeId: number) {
		return `/live-preview?projectId=${projectId}&volumeId=${volumeId}`;
	}
	function volumeUrl(projectId: number, volumeId: number) {
		return `/dashboard/projects/${projectId}/volumes/${volumeId}`;
	}
</script>

<!-- Stacked status bar. The bar is decorative; the counts are in the
     visually hidden text next to it. -->
{#snippet statusBar(a: VolumeActivity)}
	{@const segs = barSegments(a.status_counts)}
	<div class="pl-bar s-routes-dashboard-in-progress" aria-hidden="true">
		{#each segs as seg (seg.status)}
			<span
				class="pl-seg seg-{seg.status} s-routes-dashboard-in-progress"
				style="width: {seg.percent}%"
			></span>
		{/each}
	</div>
	{#if segs.length > 0}
		<span class="visually-hidden s-routes-dashboard-in-progress">
			{#each segs as seg, i (seg.status)}{statusLabel[seg.status]}: {formatCount(
					seg.count,
					$locale
				)}{i < segs.length - 1 ? ', ' : ''}{/each}
		</span>
	{/if}
{/snippet}

<!-- If no volume has records the block is not drawn: on a freshly installed
     unit there is nothing to list, and an empty table with headers tells
     nobody anything. -->
{#if inProgress.length > 0}
	<div class="section s-routes-dashboard-in-progress">
		<div class="ip-header s-routes-dashboard-in-progress">
			<h2 class="section-title s-routes-dashboard-in-progress">{$m.dash_in_progress}</h2>

			<div
				class="view-switch s-routes-dashboard-in-progress"
				role="group"
				aria-label={$m.dash_view_label}
			>
				<button
					type="button"
					class="view-btn s-routes-dashboard-in-progress"
					aria-pressed={view === 'board'}
					onclick={() => setView('board')}
				>
					{$m.dash_view_board}
				</button>
				<button
					type="button"
					class="view-btn s-routes-dashboard-in-progress"
					aria-pressed={view === 'table'}
					onclick={() => setView('table')}
				>
					{$m.dash_view_table}
				</button>
			</div>
		</div>

		{#if activityError}
			<p class="load-status is-error s-routes-dashboard-in-progress" role="status">
				{$m.dash_progress_load_error}: {activityError}
			</p>
		{/if}

		{#if view === 'table'}
			<div class="table-wrap s-routes-dashboard-in-progress">
				<div class="in-progress s-routes-dashboard-in-progress" class:no-project={!showProjects}>
					<span class="ip-h s-routes-dashboard-in-progress">{$m.dash_col_volume}</span>
					{#if showProjects}
						<span class="ip-h s-routes-dashboard-in-progress">{$m.dash_col_project}</span>
					{/if}
					<span class="ip-h s-routes-dashboard-in-progress">{$m.dash_col_progress}</span>
					<span class="ip-h s-routes-dashboard-in-progress">{$m.dash_col_last_activity}</span>
					<span class="ip-h s-routes-dashboard-in-progress">{$m.dash_col_actions}</span>

					{#each inProgress as row (row.volumeId)}
						{@const a = activityById.get(row.volumeId)}
						<div class="ip-row s-routes-dashboard-in-progress">
							<a
								class="ip-volume s-routes-dashboard-in-progress"
								href={volumeUrl(row.projectId, row.volumeId)}
							>
								<span class="ip-volume-name s-routes-dashboard-in-progress">{row.volumeName}</span>
								{#if row.signatura}<span class="ip-signatura s-routes-dashboard-in-progress"
										>{row.signatura}</span
									>{/if}
								<ColourCardFlag summary={row.colourCard} volumeId={row.volumeId} />
							</a>

							{#if showProjects}
								<a
									class="ip-project s-routes-dashboard-in-progress"
									href="/dashboard/projects/{row.projectId}"
									><span class="s-routes-dashboard-in-progress">{row.projectName}</span></a
								>
							{/if}

							<div class="ip-progress s-routes-dashboard-in-progress">
								{#if a}
									{@render statusBar(a)}
									<span class="pl-count s-routes-dashboard-in-progress"
										>{$m.dash_records_count(a.record_count)}</span
									>
								{:else}
									<span class="pl-count s-routes-dashboard-in-progress">—</span>
								{/if}
							</div>

							<span class="ip-date s-routes-dashboard-in-progress"
								>{formatDate(row.lastActivity)}</span
							>

							<div class="ip-actions s-routes-dashboard-in-progress">
								{#if canCapture}
									<button
										class="btn ip-btn ip-btn-capture s-routes-dashboard-in-progress"
										onclick={() => goto(captureUrl(row.projectId, row.volumeId))}
									>
										<span
											class="material-symbols-outlined s-routes-dashboard-in-progress"
											style="font-size:18px"
											aria-hidden="true">photo_camera</span
										>
										<span class="s-routes-dashboard-in-progress">{$m.vol_live_preview}</span>
									</button>
								{/if}

								<button
									class="btn ip-btn ip-btn-review s-routes-dashboard-in-progress"
									onclick={() => goto(volumeUrl(row.projectId, row.volumeId))}
								>
									<span
										class="material-symbols-outlined s-routes-dashboard-in-progress"
										style="font-size:18px"
										aria-hidden="true">rate_review</span
									>
									<span class="s-routes-dashboard-in-progress">{$m.tb_go_to_review}</span>
								</button>
							</div>
						</div>
					{/each}
				</div>
			</div>
		{:else if activity}
			<div class="board-wrap s-routes-dashboard-in-progress">
				<div class="board s-routes-dashboard-in-progress">
					{#each PIPELINE_STAGES as stage (stage)}
						{@const cards = board[stage]}
						<section
							class="board-col s-routes-dashboard-in-progress"
							aria-labelledby="stage-{stage}"
						>
							<div class="col-head s-routes-dashboard-in-progress">
								<div class="col-title-row s-routes-dashboard-in-progress">
									<span
										class="status-bar-dot seg-{stageStatus[stage]} s-routes-dashboard-in-progress"
										aria-hidden="true"
									></span>
									<h3 id="stage-{stage}" class="col-title s-routes-dashboard-in-progress">
										{stageText[stage].title}
									</h3>
									<span class="col-count s-routes-dashboard-in-progress" aria-hidden="true"
										>{formatCount(cards.length, $locale)}</span
									>
									<span class="visually-hidden s-routes-dashboard-in-progress"
										>{$m.proj_volumes_count(cards.length)}</span
									>
								</div>
								<p class="col-desc s-routes-dashboard-in-progress">{stageText[stage].desc}</p>
							</div>

							{#each cards as card (card.volume_id)}
								<article
									class="card s-routes-dashboard-in-progress"
									aria-labelledby="card-{card.volume_id}"
								>
									<div class="s-routes-dashboard-in-progress">
										<h4 id="card-{card.volume_id}" class="card-name s-routes-dashboard-in-progress">
											<a
												class="s-routes-dashboard-in-progress"
												href={volumeUrl(card.projectId, card.volume_id)}>{card.volumeName}</a
											>
										</h4>
										{#if showProjects}
											<div class="card-project s-routes-dashboard-in-progress">
												{card.projectName}
											</div>
										{/if}
									</div>

									{@render statusBar(card)}

									<div class="card-meta s-routes-dashboard-in-progress">
										<span class="s-routes-dashboard-in-progress"
											>{$m.dash_records_count(card.record_count)}</span
										>
										{#if card.last_status_change_at}
											<time
												class="s-routes-dashboard-in-progress"
												datetime={parseApiDate(card.last_status_change_at).toISOString()}
												>{formatDate(card.last_status_change_at)}</time
											>
										{:else}
											<span class="s-routes-dashboard-in-progress">—</span>
										{/if}
									</div>

									{#if canCapture && (stage === 'capture' || stage === 'recapture')}
										<button
											class="btn ip-btn ip-btn-capture card-btn s-routes-dashboard-in-progress"
											aria-describedby="card-{card.volume_id}"
											onclick={() => goto(captureUrl(card.projectId, card.volume_id))}
										>
											<span
												class="material-symbols-outlined s-routes-dashboard-in-progress"
												style="font-size:18px"
												aria-hidden="true">photo_camera</span
											>
											<span class="s-routes-dashboard-in-progress">{$m.vol_live_preview}</span>
										</button>
									{:else if stage === 'review'}
										<button
											class="btn ip-btn ip-btn-review card-btn s-routes-dashboard-in-progress"
											aria-describedby="card-{card.volume_id}"
											onclick={() => goto(volumeUrl(card.projectId, card.volume_id))}
										>
											<span
												class="material-symbols-outlined s-routes-dashboard-in-progress"
												style="font-size:18px"
												aria-hidden="true">rate_review</span
											>
											<span class="s-routes-dashboard-in-progress">{$m.tb_go_to_review}</span>
										</button>
									{/if}
								</article>
							{/each}
						</section>
					{/each}
				</div>
			</div>
		{:else if !activityError}
			<p class="load-status s-routes-dashboard-in-progress" role="status">
				{$m.common_loading_ellipsis}
			</p>
		{/if}
	</div>
{/if}
