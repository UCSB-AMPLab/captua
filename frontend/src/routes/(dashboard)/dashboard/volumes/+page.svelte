<script lang="ts">
	// Volúmenes (/dashboard/volumes, NEH-313): every volume on the unit in one
	// list, whatever its project, for the side menu's Volúmenes while the unit
	// hides projects. Searchable by name, stem and reference code (the Fisqua
	// code and the signatura), and filterable by stage. Each volume's stage is
	// the one the project page shows, placed by $lib/pipeline from one
	// GET /activity/volumes for the whole unit. A row opens the volume
	// page in its own project. Nuevo volumen opens the volume form without a
	// project: the backend files the volume in the unit's default project. In
	// Fisqua mode an operator has no Nuevo volumen (NEH-311).
	//
	// A sub-volume (no project, a parent volume) is not listed: it belongs to
	// its parent, as on the project page.
	//
	// ?editVolume=<id> opens that volume's form for an admin or operator: the
	// capture screen's needs-stem link and a project page reached while
	// projects are hidden send it here. While the unit shows projects, the
	// page goes to Proyectos, if it is still the page shown.
	//
	// Each row has the project page's actions, for the same roles (admin and
	// operator): the menu with Editar and Eliminar (VolumeRowMenu,
	// VolumeDeleteModal) and the "Sin raíz" shortcut to the form. In Fisqua
	// mode an operator's form keeps the stem read-only. A volume with records
	// can be deleted once they are moved to any other listed volume, whatever
	// its project: the backend takes any target attached to a project, and a
	// volume alone in an old project would otherwise have nowhere to go.
	//
	// Version: 0.5.0

	import { onDestroy, onMount } from 'svelte';
	import { get } from 'svelte/store';
	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { m, locale } from '$lib/i18n';
	import { formatCount } from '$lib/format-count';
	import { authStore } from '$lib/stores/auth';
	import { activityApi, volumesApi, type Volume, type StatusCounts } from '$lib/api';
	import { PIPELINE_STAGES, placeVolume, stageBadgeStyle, type PipelineStage } from '$lib/pipeline';
	import { canCreateVolumes, ensureUnit, projectsShownIn, unitState } from '$lib/unit-mode';
	import { needsStem } from '$lib/volume-stem';
	import { trapFocus } from '$lib/dialog';
	import ColourCardFlag from '$lib/components/ColourCardFlag.svelte';
	import VolumeFormModal from '../projects/[projectId]/VolumeFormModal.svelte';
	import VolumeRowMenu, { volumeMenuTrigger } from '../projects/[projectId]/VolumeRowMenu.svelte';
	import VolumeDeleteModal from '../projects/[projectId]/VolumeDeleteModal.svelte';

	let volumes = $state<Volume[]>([]);
	let statusCounts = $state<Map<number, StatusCounts>>(new Map());
	let isLoading = $state(true);
	let loadError = $state(false);
	let searchQuery = $state('');
	let stageFilter = $state<PipelineStage | ''>('');
	let showCreateModal = $state(false);
	// The volume whose form is open for editing; null for a new volume.
	let editingVolume = $state<Volume | null>(null);

	let canCreate = $derived(canCreateVolumes($authStore.user?.role, $unitState));
	// Editing and deleting a volume: admin and operator, as the backend allows.
	let canEdit = $derived($authStore.user?.role === 'admin' || $authStore.user?.role === 'operator');
	// The volume whose delete dialog is open.
	let deletingVolume = $state<Volume | null>(null);

	function openEdit(volume: Volume) {
		editingVolume = volume;
		showCreateModal = true;
	}

	let stageTitle = $derived<{ [K in PipelineStage]: string }>({
		capture: $m.dash_stage_capture,
		recapture: $m.dash_stage_recapture,
		review: $m.dash_stage_review,
		approved: $m.dash_stage_approved
	});

	function stageOf(volume: Volume): PipelineStage | null {
		const counts = statusCounts.get(volume.id);
		return counts ? placeVolume(counts) : null;
	}

	let filtered = $derived.by(() => {
		const q = searchQuery.trim().toLowerCase();
		return volumes.filter((v) => {
			if (stageFilter && stageOf(v) !== stageFilter) return false;
			if (!q) return true;
			return [v.name, v.filename_stem, v.external_id, v.archival_metadata?.signatura].some(
				(field) => typeof field === 'string' && field.toLowerCase().includes(q)
			);
		});
	});

	async function loadStages() {
		try {
			const rows = await activityApi.volumes();
			statusCounts = new Map(rows.map((r) => [r.volume_id, r.status_counts]));
		} catch (err) {
			// Without the counts the rows show no stage.
			console.error('[Volumes] Error loading volume stages:', err);
		}
	}

	async function loadVolumes() {
		try {
			const [all] = await Promise.all([volumesApi.listAll(), loadStages()]);
			volumes = all.filter((v) => v.project_id != null);
			loadError = false;
		} catch (err) {
			console.error('[Volumes] Error loading volumes:', err);
			loadError = true;
		} finally {
			isLoading = false;
		}
	}

	let left = false;
	onDestroy(() => (left = true));

	onMount(async () => {
		const here = get(page).url.pathname;
		const unitRead = ensureUnit();
		await loadVolumes();
		const state = await unitRead;
		// Projects shown: the volumes are listed by project. Only while this
		// page is still the one shown.
		if (state && projectsShownIn(state)) {
			if (!left && get(page).url.pathname === here)
				goto('/dashboard/projects', { replaceState: true });
			return;
		}
		if (left) return;
		openRequestedForm();
	});

	// ?editVolume=<id> opens that volume's form, for an administrator or an operator.
	function openRequestedForm() {
		const role = $authStore.user?.role;
		const editId = Number($page.url.searchParams.get('editVolume')) || 0;
		if (!editId || (role !== 'admin' && role !== 'operator')) return;
		const target = volumes.find((v) => v.id === editId);
		if (target) {
			editingVolume = target;
			showCreateModal = true;
		}
	}

	function closeForm() {
		showCreateModal = false;
		editingVolume = null;
	}

	function openVolume(volume: Volume) {
		goto(`/dashboard/projects/${volume.project_id}/volumes/${volume.id}`);
	}
</script>

<div class="page s-routes-dashboard-volumes-page">
	<div class="page-header s-routes-dashboard-volumes-page">
		<div class="s-routes-dashboard-volumes-page">
			<h1 class="page-title s-routes-dashboard-volumes-page">{$m.nav_volumes}</h1>
			{#if !isLoading && !loadError}
				<p class="page-subtitle s-routes-dashboard-volumes-page">{$m.vols_count(volumes.length)}</p>
			{/if}
		</div>
		{#if canCreate}
			<button
				class="btn-primary s-routes-dashboard-volumes-page"
				data-tour="nuevo-volumen"
				onclick={() => {
					editingVolume = null;
					showCreateModal = true;
				}}
			>
				<svg
					class="s-routes-dashboard-volumes-page"
					width="14"
					height="14"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2.5"
					aria-hidden="true"
				>
					<line class="s-routes-dashboard-volumes-page" x1="12" y1="5" x2="12" y2="19" /><line
						class="s-routes-dashboard-volumes-page"
						x1="5"
						y1="12"
						x2="19"
						y2="12"
					/>
				</svg>
				{$m.pd_new_volume}
			</button>
		{/if}
	</div>

	<div class="toolbar s-routes-dashboard-volumes-page">
		<label class="tool-field tool-search s-routes-dashboard-volumes-page">
			<span class="tool-label s-routes-dashboard-volumes-page">{$m.vols_search_label}</span>
			<input
				type="search"
				class="tool-input s-routes-dashboard-volumes-page"
				placeholder={$m.vols_search_placeholder}
				bind:value={searchQuery}
			/>
		</label>
		<label class="tool-field s-routes-dashboard-volumes-page">
			<span class="tool-label s-routes-dashboard-volumes-page">{$m.vols_stage_label}</span>
			<select class="tool-input s-routes-dashboard-volumes-page" bind:value={stageFilter}>
				<option class="s-routes-dashboard-volumes-page" value="">{$m.vols_stage_all}</option>
				{#each PIPELINE_STAGES as stage (stage)}
					<option class="s-routes-dashboard-volumes-page" value={stage}>{stageTitle[stage]}</option>
				{/each}
			</select>
		</label>
	</div>

	{#if isLoading}
		<div class="loading s-routes-dashboard-volumes-page">
			<div class="spinner s-routes-dashboard-volumes-page"></div>
			<span class="s-routes-dashboard-volumes-page">{$m.pd_loading}</span>
		</div>
	{:else if loadError}
		<p class="empty-state s-routes-dashboard-volumes-page" role="alert">{$m.vols_load_error}</p>
	{:else if filtered.length === 0}
		<p class="empty-state s-routes-dashboard-volumes-page">
			{searchQuery || stageFilter ? $m.pd_empty_search : $m.vols_empty}
		</p>
	{:else}
		<div class="table-wrapper s-routes-dashboard-volumes-page">
			<table class="volumes-table s-routes-dashboard-volumes-page">
				<thead class="s-routes-dashboard-volumes-page">
					<tr class="s-routes-dashboard-volumes-page">
						<th class="s-routes-dashboard-volumes-page">{$m.pd_col_volume}</th>
						<th class="s-routes-dashboard-volumes-page">{$m.vols_col_stem}</th>
						<th class="text-right s-routes-dashboard-volumes-page">{$m.pd_col_records}</th>
						<th class="s-routes-dashboard-volumes-page">{$m.vols_stage_label}</th>
						{#if canEdit}<th class="text-right s-routes-dashboard-volumes-page"
								>{$m.common_actions}</th
							>{/if}
					</tr>
				</thead>
				<tbody class="s-routes-dashboard-volumes-page">
					{#each filtered as volume (volume.id)}
						{@const stage = stageOf(volume)}
						<tr
							class="table-row s-routes-dashboard-volumes-page"
							onclick={() => openVolume(volume)}
						>
							<td class="s-routes-dashboard-volumes-page">
								<span class="vol-name s-routes-dashboard-volumes-page">{volume.name}</span>
								{#if needsStem(volume)}
									{#if canEdit}
										<button
											type="button"
											class="no-stem-badge s-routes-dashboard-volumes-page"
											title={$m.pd_no_stem_title}
											onclick={(e) => {
												e.stopPropagation();
												openEdit(volume);
											}}>{$m.pd_no_stem_badge}</button
										>
									{:else}
										<span
											class="no-stem-badge s-routes-dashboard-volumes-page"
											title={$m.pd_no_stem_title}>{$m.pd_no_stem_badge}</span
										>
									{/if}
								{/if}
								<ColourCardFlag summary={volume.colour_card} volumeId={volume.id} />
							</td>
							<td class="s-routes-dashboard-volumes-page"
								><span class="vol-stem s-routes-dashboard-volumes-page"
									>{volume.filename_stem ?? '—'}</span
								></td
							>
							<td class="text-right s-routes-dashboard-volumes-page"
								>{formatCount(volume.record_count ?? 0, $locale)}</td
							>
							<td class="s-routes-dashboard-volumes-page">
								{#if stage}
									<span
										class="status-badge s-routes-dashboard-volumes-page"
										style={stageBadgeStyle(stage)}>{stageTitle[stage]}</span
									>
								{/if}
							</td>
							{#if canEdit}
								<td class="text-right s-routes-dashboard-volumes-page">
									<VolumeRowMenu
										{volume}
										onEdit={openEdit}
										onDelete={(v) => (deletingVolume = v)}
									/>
								</td>
							{/if}
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
</div>

{#if showCreateModal}
	<VolumeFormModal
		editing={editingVolume}
		onClose={closeForm}
		onSaved={loadVolumes}
		returnTo={volumeMenuTrigger}
	/>
{/if}

{#if deletingVolume}
	<!-- The focus trap is the caller's, as on the project page. -->
	<div class="s-routes-dashboard-volumes-page" use:trapFocus={{ returnTo: volumeMenuTrigger }}>
		<VolumeDeleteModal
			volume={deletingVolume}
			moveTargets={volumes}
			onClose={() => (deletingVolume = null)}
			onChanged={loadVolumes}
		/>
	</div>
{/if}
