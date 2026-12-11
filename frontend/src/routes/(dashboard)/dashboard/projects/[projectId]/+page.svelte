<script lang="ts">
	// Project detail (/dashboard/projects/[projectId]): the project's volumes,
	// with KPIs, a name search, and the modals that create, edit and delete a
	// volume and manage the project's members. The volume form owns the
	// filename stem rules (see `VolumeStemField`); the delete modal moves a
	// volume's records to another volume first when it has any. The Status
	// column shows the volume's pipeline stage, as Cola labels it, from one
	// GET /activity/volumes for the project. The volume form lives in
	// VolumeFormModal, which Volúmenes opens too. In Fisqua mode (NEH-311) an
	// operator has no Nuevo volumen, and the form keeps their stem
	// read-only. While the unit hides projects (NEH-313) the page goes to
	// Volúmenes, carrying ?editVolume=, so the form opens there.
	//
	// The testing account (NEH-391) gets New volume and the row's Delete, and
	// each row says when Captua removes the volume. Its page neither requests
	// nor shows the project's members or the volumes' stages (activity
	// totals), which the backend refuses it. It sees the project's capture
	// format and, while the unit's cameras offer both, changes it with one
	// PUT; the change applies to the captures made after it.
	//
	// Version: 0.5.0

	import { onDestroy, onMount } from 'svelte';
	import { get } from 'svelte/store';
	import { m, roleLabel, locale } from '$lib/i18n';
	import { formatApiDate } from '$lib/format-date';
	import { formatCount } from '$lib/format-count';
	import { page } from '$app/stores';
	import { goto } from '$app/navigation';
	import { authStore } from '$lib/stores/auth';
	import TestingFormatChoice from '../TestingFormatChoice.svelte';
	import { camerasApi, type CaptureFormat } from '$lib/api';
	import {
		projectsApi,
		volumesApi,
		recordsApi,
		projectMembersApi,
		activityApi,
		type Project,
		type Volume,
		type ProjectMember,
		type UserRead,
		type StatusCounts
	} from '$lib/api';
	import { needsStem } from '$lib/volume-stem';
	import {
		canCreateVolumes,
		canDeleteVolumes,
		canEditVolumes,
		canManageMembers as membersManaged,
		ensureUnit,
		hiddenProjectRedirect,
		inTestingSpace,
		takesPartInWorkflow,
		unitState
	} from '$lib/unit-mode';
	import { offersFormatChoice, testingExpiry, testingRefusalText } from '$lib/testing-space';
	import VolumeFormModal from './VolumeFormModal.svelte';
	import VolumeRowMenu, { volumeMenuTrigger } from './VolumeRowMenu.svelte';
	import VolumeDeleteModal from './VolumeDeleteModal.svelte';
	import { dismissible, trapFocus } from '$lib/dialog';
	import ColourCardFlag from '$lib/components/ColourCardFlag.svelte';
	import { placeVolume, stageBadgeStyle, type PipelineStage } from '$lib/pipeline';

	let projectId = $derived(Number($page.params.projectId) || 0);

	let project = $state<Project | null>(null);
	let volumes = $state<Volume[]>([]);
	let isLoading = $state(true);
	let searchQuery = $state('');

	// Records living directly under the project (no volume) — the
	// single-parent DB constraint means a record's project_id is NULL as
	// soon as it's filed into a volume, so this alone undercounts.
	let directRecordCount = $state<number | null>(null);

	// Total = direct records + each volume's own record_count (populated
	// by GET /volumes/, NEH-179). The UI does not nest volumes, so
	// summing the flat, top-level list covers every record under the project
	// without a recursive traversal.
	let recordCount = $derived(
		directRecordCount === null
			? null
			: directRecordCount + volumes.reduce((sum, c) => sum + (c.record_count ?? 0), 0)
	);

	// Editing: admin and operator. A new volume: the same, but no operator
	// in Fisqua mode (NEH-311).
	let canCreate = $derived(canEditVolumes($authStore.user?.role));
	let canCreateNew = $derived(canCreateVolumes($authStore.user?.role, $unitState));
	// The row's Delete: the editors, and the testing account in its own volumes.
	let canDelete = $derived(canDeleteVolumes($authStore.user?.role));
	// Members and the volumes' stages: not for the testing account.
	let showsWorkflow = $derived(takesPartInWorkflow($authStore.user?.role));
	let showsExpiry = $derived(inTestingSpace($authStore.user?.role));

	// A testing project's capture format, and whether the cameras offer a choice.
	let formatChoice = $state(false);
	let formatSaving = $state(false);
	let formatError = $state('');

	async function loadFormatChoice() {
		try {
			formatChoice = offersFormatChoice((await camerasApi.getCapabilities()).image_formats);
		} catch (err) {
			console.error('[ProjectDetail] Error reading the camera capabilities:', err);
		}
	}

	async function changeFormat(format: CaptureFormat) {
		if (!project || format === project.capture_format) return;
		formatSaving = true;
		formatError = '';
		const before = project;
		try {
			project = await projectsApi.update(projectId, { capture_format: format });
		} catch (err) {
			console.error('[ProjectDetail] Error changing the capture format:', err);
			// The radio shows the format the project still has.
			project = { ...before };
			formatError = testingRefusalText(err, $m, $authStore.user?.role) ?? $m.testing_err_other;
		} finally {
			formatSaving = false;
		}
	}

	function formatLabel(format: CaptureFormat): string {
		return format === 'RAW+JPEG' ? $m.testing_format_raw : $m.testing_format_jpeg;
	}
	// Only admin adds or removes members — the backend enforces it too
	// (`allow_admin` in `add_project_member`/`remove_project_member`, NEH-80).
	// Operator and reviewer cannot even read the user list (GET /auth/users is
	// admin-only), so the picker must not try to load it for them.
	let canManageMembers = $derived(membersManaged($authStore.user?.role));

	let showCreateModal = $state(false);
	let editingVolume = $state<Volume | null>(null);

	let filteredVolumes = $derived(
		searchQuery.trim()
			? volumes.filter((c) => c.name.toLowerCase().includes(searchQuery.toLowerCase()))
			: volumes
	);

	// False until the unit's state is read: while projects are hidden the
	// page goes to Volúmenes without ever showing itself (NEH-313).
	let routeReady = $state(false);
	let left = false;
	onDestroy(() => (left = true));

	onMount(async () => {
		const here = get(page).url.pathname;
		const away = hiddenProjectRedirect(
			await ensureUnit(),
			get(page).url.searchParams.get('editVolume')
		);
		if (away) {
			// Only while this page is still the one shown.
			if (!left && get(page).url.pathname === here) goto(away, { replaceState: true });
			return;
		}
		if (left) return;
		routeReady = true;
		await Promise.all([
			loadProject(),
			loadVolumes(),
			loadRecordCount(),
			showsWorkflow ? loadMembers() : undefined,
			showsExpiry ? loadFormatChoice() : undefined
		]);
		openRequestedForm();
	});

	// ?editVolume=<id> opens that volume's form: the capture screen links
	// here when the volume has no stem yet.
	function openRequestedForm() {
		const editId = Number($page.url.searchParams.get('editVolume')) || 0;
		if (!editId || !canCreate) return;
		const target = volumes.find((c) => c.id === editId);
		if (target) openEditVolume(target);
	}

	async function loadProject() {
		try {
			project = await projectsApi.get(projectId);
		} catch (err) {
			console.error('[ProjectDetail] Error loading project:', err);
		}
	}

	async function loadRecordCount() {
		try {
			directRecordCount = await recordsApi.count({ project_id: projectId });
		} catch (err) {
			console.error('[ProjectDetail] Error loading record count:', err);
		}
	}

	let members = $state<ProjectMember[]>([]);
	let showMembersModal = $state(false);
	let allUsers = $state<UserRead[]>([]);
	let addUserId = $state<number | null>(null);
	let addRole = $state<'operator' | 'reviewer'>('reviewer');
	let isAddingMember = $state(false);
	let memberError = $state('');

	let filteredUsers = $derived(
		allUsers.filter(
			(u) =>
				u.role !== 'admin' && // admins are always implicit
				u.role !== 'testing' && // never a member of a real project
				u.role !== 'quick_scan' && // works on no volume (NEH-354)
				!members.some((m) => m.user_id === u.id) && // not already a member
				u.id !== $authStore.user?.id // not yourself
		)
	);

	async function loadMembers() {
		try {
			members = await projectMembersApi.list(projectId);
		} catch (err) {
			console.error('[ProjectDetail] Error loading members:', err);
		}
	}

	async function openMembersModal() {
		showMembersModal = true;
		memberError = '';
		if (canManageMembers && allUsers.length === 0) {
			try {
				const { usersApi } = await import('$lib/api');
				allUsers = await usersApi.list();
			} catch (err) {
				console.error('[ProjectDetail] Error loading users:', err);
			}
		}
	}

	async function handleAddMember() {
		if (!addUserId) return;
		isAddingMember = true;
		memberError = '';
		try {
			await projectMembersApi.add(projectId, { user_id: addUserId, role: addRole });
			await loadMembers();
			addUserId = null;
			addRole = 'reviewer';
		} catch (err) {
			memberError = err instanceof Error ? err.message : $m.pd_err_member_add;
		} finally {
			isAddingMember = false;
		}
	}

	async function handleRemoveMember(userId: number) {
		try {
			await projectMembersApi.remove(projectId, userId);
			await loadMembers();
		} catch (err) {
			memberError = err instanceof Error ? err.message : $m.pd_err_member_remove;
		}
	}

	async function loadVolumes() {
		try {
			isLoading = true;
			// The stages are reloaded with the list, so a volume created, or one
			// that received records from a deleted volume, shows its current stage.
			const [data] = await Promise.all([
				volumesApi.listAll({ project_id: projectId }),
				showsWorkflow ? loadStages() : undefined
			]);
			volumes = data;
		} catch (err) {
			console.error('[ProjectDetail] Error loading volumes:', err);
		} finally {
			isLoading = false;
		}
	}

	function closeModal() {
		showCreateModal = false;
		editingVolume = null;
	}

	function handleVolumeClick(volumeId: number) {
		goto(`/dashboard/projects/${projectId}/volumes/${volumeId}`);
	}

	// The volume whose delete dialog is open (VolumeDeleteModal).
	let deletingCol = $state<Volume | null>(null);

	function startEditVolume(e: MouseEvent, col: Volume) {
		e.stopPropagation();
		openEditVolume(col);
	}

	function openEditVolume(col: Volume) {
		editingVolume = col;
		showCreateModal = true;
	}

	// Each volume's status counts, by volume id, from one request for the
	// project. A volume without an entry (the request failed) shows no stage.
	let statusCounts = $state<Map<number, StatusCounts>>(new Map());

	async function loadStages() {
		try {
			const rows = await activityApi.volumes({ project_id: projectId });
			statusCounts = new Map(rows.map((r) => [r.volume_id, r.status_counts]));
		} catch (err) {
			console.error('[ProjectDetail] Error loading volume stages:', err);
		}
	}

	let stageTitle = $derived<{ [K in PipelineStage]: string }>({
		capture: $m.dash_stage_capture,
		recapture: $m.dash_stage_recapture,
		review: $m.dash_stage_review,
		approved: $m.dash_stage_approved
	});
</script>

{#if routeReady}
	<div class="page s-routes-dashboard-projects-project-id-page">
		<!-- Header -->
		<div class="page-header s-routes-dashboard-projects-project-id-page">
			<div class="s-routes-dashboard-projects-project-id-page">
				<h1 class="page-title s-routes-dashboard-projects-project-id-page">
					{project?.name ?? '—'}
				</h1>
				<p class="page-subtitle s-routes-dashboard-projects-project-id-page">{$m.pd_subtitle}</p>
			</div>
			<!-- Only once volumes exist: the empty state has its own create button. -->
			{#if canCreateNew && volumes.length > 0}
				<button
					class="btn-primary s-routes-dashboard-projects-project-id-page"
					data-tour="nuevo-volumen"
					onclick={() => {
						editingVolume = null;
						showCreateModal = true;
					}}
				>
					<svg
						class="s-routes-dashboard-projects-project-id-page"
						width="14"
						height="14"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2.5"
					>
						<line
							class="s-routes-dashboard-projects-project-id-page"
							x1="12"
							y1="5"
							x2="12"
							y2="19"
						/><line
							class="s-routes-dashboard-projects-project-id-page"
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

		<button
			class="btn-back s-routes-dashboard-projects-project-id-page"
			onclick={() => goto('/dashboard/projects')}
		>
			<svg
				class="s-routes-dashboard-projects-project-id-page"
				width="14"
				height="14"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<path
					class="s-routes-dashboard-projects-project-id-page"
					d="M2.5 12H21M2.5 12l5-5M2.5 12l5 5"
				/>
			</svg>
			{$m.pd_back}
		</button>

		{#if showsExpiry && project?.capture_format}
			<div class="testing-format s-routes-dashboard-projects-project-id-page">
				{#if formatChoice}
					<TestingFormatChoice
						value={project.capture_format}
						onchange={changeFormat}
						disabled={formatSaving}
						hint={$m.testing_format_applies}
					/>
				{:else}
					<p class="testing-format-line s-routes-dashboard-projects-project-id-page">
						{$m.testing_format_current(formatLabel(project.capture_format))}
					</p>
				{/if}
				{#if formatError}<p
						class="testing-format-error s-routes-dashboard-projects-project-id-page"
						role="alert"
					>
						{formatError}
					</p>{/if}
			</div>
		{/if}

		<div class="kpi-bar s-routes-dashboard-projects-project-id-page">
			<div class="kpi-row s-routes-dashboard-projects-project-id-page">
				<div class="kpi-card s-routes-dashboard-projects-project-id-page">
					<div
						class="kpi-line s-routes-dashboard-projects-project-id-page"
						style="background: var(--color-primary)"
					></div>
					<div class="kpi-num s-routes-dashboard-projects-project-id-page">
						{formatCount(volumes.length, $locale)}
					</div>
					<div class="kpi-lbl s-routes-dashboard-projects-project-id-page">
						{$m.dash_kpi_volumes}
					</div>
				</div>

				<div class="kpi-card s-routes-dashboard-projects-project-id-page">
					<div
						class="kpi-line s-routes-dashboard-projects-project-id-page"
						style="background: var(--color-secondary)"
					></div>
					<div class="kpi-num s-routes-dashboard-projects-project-id-page">
						{recordCount ?? '—'}
					</div>
					<div class="kpi-lbl s-routes-dashboard-projects-project-id-page">
						{$m.pd_kpi_total_records}
					</div>
				</div>
			</div>

			{#if showsWorkflow}
				<button
					class="btn-collaborators s-routes-dashboard-projects-project-id-page"
					onclick={openMembersModal}
				>
					<span
						class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-page"
						>group</span
					>
					<span class="s-routes-dashboard-projects-project-id-page">{$m.pd_members}</span>
					{#if members.length > 0}
						<span class="member-badge s-routes-dashboard-projects-project-id-page"
							>{formatCount(members.length, $locale)}</span
						>
					{/if}
				</button>
			{/if}
		</div>

		<div class="toolbar s-routes-dashboard-projects-project-id-page">
			<div class="search-wrapper s-routes-dashboard-projects-project-id-page">
				<svg
					width="14"
					height="14"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					class="search-icon s-routes-dashboard-projects-project-id-page"
				>
					<circle class="s-routes-dashboard-projects-project-id-page" cx="11" cy="11" r="8" /><line
						class="s-routes-dashboard-projects-project-id-page"
						x1="21"
						y1="21"
						x2="16.65"
						y2="16.65"
					/>
				</svg>
				<input
					type="text"
					placeholder={$m.proj_search_placeholder}
					bind:value={searchQuery}
					class="search-input s-routes-dashboard-projects-project-id-page"
				/>
			</div>
		</div>

		{#if isLoading}
			<div class="loading s-routes-dashboard-projects-project-id-page">
				<div class="spinner s-routes-dashboard-projects-project-id-page"></div>
				<span class="s-routes-dashboard-projects-project-id-page">{$m.pd_loading}</span>
			</div>
		{:else if filteredVolumes.length === 0}
			<div class="empty-state s-routes-dashboard-projects-project-id-page">
				<svg
					class="s-routes-dashboard-projects-project-id-page"
					width="36"
					height="36"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="1.5"
				>
					<path
						class="s-routes-dashboard-projects-project-id-page"
						d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"
					/>
				</svg>
				<span class="s-routes-dashboard-projects-project-id-page"
					>{searchQuery ? $m.pd_empty_search : $m.pd_empty}</span
				>
				{#if canCreateNew && !searchQuery}
					<button
						class="btn-primary s-routes-dashboard-projects-project-id-page"
						onclick={() => {
							editingVolume = null;
							showCreateModal = true;
						}}>{$m.pd_create_first}</button
					>
				{/if}
			</div>
		{:else}
			<div class="table-wrapper s-routes-dashboard-projects-project-id-page">
				<table class="volumes-table s-routes-dashboard-projects-project-id-page">
					<thead class="s-routes-dashboard-projects-project-id-page">
						<tr class="s-routes-dashboard-projects-project-id-page">
							<th class="s-routes-dashboard-projects-project-id-page">{$m.pd_col_volume}</th>
							<th class="s-routes-dashboard-projects-project-id-page">{$m.common_status}</th>
							<th class="s-routes-dashboard-projects-project-id-page">{$m.pd_col_records}</th>
							<th class="s-routes-dashboard-projects-project-id-page">{$m.pd_col_date}</th>
							<th class="text-right s-routes-dashboard-projects-project-id-page"
								>{$m.common_actions}</th
							>
						</tr>
					</thead>
					<tbody class="s-routes-dashboard-projects-project-id-page">
						{#each filteredVolumes as col (col.id)}
							{@const counts = statusCounts.get(col.id)}
							{@const stage = counts ? placeVolume(counts) : null}

							<tr
								class="table-row s-routes-dashboard-projects-project-id-page"
								onclick={() => handleVolumeClick(col.id)}
							>
								<td class="s-routes-dashboard-projects-project-id-page">
									<div class="col-cell s-routes-dashboard-projects-project-id-page">
										<div class="col-icon s-routes-dashboard-projects-project-id-page">
											<svg
												class="s-routes-dashboard-projects-project-id-page"
												width="16"
												height="16"
												viewBox="0 0 24 24"
												fill="none"
												stroke="var(--color-primary)"
												stroke-width="2"
											>
												<path
													class="s-routes-dashboard-projects-project-id-page"
													d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"
												/>
											</svg>
										</div>
										<div class="s-routes-dashboard-projects-project-id-page">
											<p class="col-name s-routes-dashboard-projects-project-id-page">
												{col.name}
												{#if needsStem(col)}
													{#if canCreate}
														<button
															type="button"
															class="no-stem-badge s-routes-dashboard-projects-project-id-page"
															title={$m.pd_no_stem_title}
															onclick={(e) => startEditVolume(e, col)}>{$m.pd_no_stem_badge}</button
														>
													{:else}
														<span
															class="no-stem-badge s-routes-dashboard-projects-project-id-page"
															title={$m.pd_no_stem_title}>{$m.pd_no_stem_badge}</span
														>
													{/if}
												{/if}
												<ColourCardFlag summary={col.colour_card} volumeId={col.id} />
											</p>
											<!-- Only a signatura the volume has: no code is built from the project's or the row number. -->
											{#if col.archival_metadata?.signatura}
												<p class="col-code s-routes-dashboard-projects-project-id-page">
													{col.archival_metadata.signatura}
												</p>
											{/if}
											{#if showsExpiry}
												{@const expiry = testingExpiry(col.testing_expires_at)}
												{#if expiry}
													<p
														class="testing-expiry s-routes-dashboard-projects-project-id-page"
														class:soon={expiry.soon}
													>
														{expiry.due
															? $m.testing_expires_due
															: $m.testing_expires_on(
																	formatApiDate(expiry.at.toISOString(), $locale, {
																		day: 'numeric',
																		month: 'long',
																		year: 'numeric'
																	})
																)}
													</p>
												{/if}
											{/if}
										</div>
									</div>
								</td>

								<td class="s-routes-dashboard-projects-project-id-page">
									{#if stage}
										<span
											class="status-badge s-routes-dashboard-projects-project-id-page"
											style={stageBadgeStyle(stage)}>{stageTitle[stage]}</span
										>
									{/if}
								</td>

								<td class="s-routes-dashboard-projects-project-id-page">
									<div class="img-count s-routes-dashboard-projects-project-id-page">
										<svg
											class="s-routes-dashboard-projects-project-id-page"
											width="13"
											height="13"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="2"
										>
											<rect
												class="s-routes-dashboard-projects-project-id-page"
												x="3"
												y="3"
												width="18"
												height="18"
												rx="2"
											/><circle
												class="s-routes-dashboard-projects-project-id-page"
												cx="8.5"
												cy="8.5"
												r="1.5"
											/>
											<polyline
												class="s-routes-dashboard-projects-project-id-page"
												points="21 15 16 10 5 21"
											/>
										</svg>
										{col.record_count ?? 0}
									</div>
								</td>

								<td class="s-routes-dashboard-projects-project-id-page">
									<div class="date-cell s-routes-dashboard-projects-project-id-page">
										<svg
											class="s-routes-dashboard-projects-project-id-page"
											width="12"
											height="12"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="2"
										>
											<rect
												class="s-routes-dashboard-projects-project-id-page"
												x="3"
												y="4"
												width="18"
												height="18"
												rx="2"
											/><line
												class="s-routes-dashboard-projects-project-id-page"
												x1="16"
												y1="2"
												x2="16"
												y2="6"
											/>
											<line
												class="s-routes-dashboard-projects-project-id-page"
												x1="8"
												y1="2"
												x2="8"
												y2="6"
											/><line
												class="s-routes-dashboard-projects-project-id-page"
												x1="3"
												y1="10"
												x2="21"
												y2="10"
											/>
										</svg>
										{col.created_at
											? formatApiDate(col.created_at, $locale, {
													day: 'numeric',
													month: 'short',
													year: 'numeric'
												})
											: '—'}
									</div>
								</td>

								<td class="text-right s-routes-dashboard-projects-project-id-page">
									{#if canCreate}
										<VolumeRowMenu
											volume={col}
											onEdit={openEditVolume}
											onDelete={(v) => (deletingCol = v)}
										/>
									{:else if canDelete}
										<VolumeRowMenu volume={col} onDelete={(v) => (deletingCol = v)} />
									{/if}
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
			</div>
		{/if}
	</div>
{/if}

{#if showCreateModal}
	<VolumeFormModal
		editing={editingVolume}
		{projectId}
		projectName={project?.name ?? null}
		onClose={closeModal}
		onSaved={loadVolumes}
		returnTo={volumeMenuTrigger}
	/>
{/if}

{#if showMembersModal}
	<div
		class="modal-backdrop s-routes-dashboard-projects-project-id-page"
		use:dismissible={{ onDismiss: () => (showMembersModal = false) }}
	>
		<div
			class="modal-card modal-card--wide dialog-fit s-routes-dashboard-projects-project-id-page"
			role="dialog"
			aria-modal="true"
			use:trapFocus
		>
			<div class="modal-header s-routes-dashboard-projects-project-id-page">
				<div class="s-routes-dashboard-projects-project-id-page">
					<h3 class="modal-title s-routes-dashboard-projects-project-id-page">{$m.pd_members}</h3>
					<p class="modal-subtitle s-routes-dashboard-projects-project-id-page">
						{$m.pd_modal_project(project?.name ?? '—')}
					</p>
				</div>
				<button
					class="modal-close modal-close--circle s-routes-dashboard-projects-project-id-page"
					onclick={() => (showMembersModal = false)}
					aria-label={$m.common_close}
				>
					<svg
						class="s-routes-dashboard-projects-project-id-page"
						width="18"
						height="18"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<line
							class="s-routes-dashboard-projects-project-id-page"
							x1="18"
							y1="6"
							x2="6"
							y2="18"
						/><line
							class="s-routes-dashboard-projects-project-id-page"
							x1="6"
							y1="6"
							x2="18"
							y2="18"
						/>
					</svg>
				</button>
			</div>

			<div class="modal-body s-routes-dashboard-projects-project-id-page">
				<!-- Current members list -->
				<ul class="members-list s-routes-dashboard-projects-project-id-page">
					{#each members as member (member.user_id)}
						<li
							class="member-row s-routes-dashboard-projects-project-id-page"
							class:member-row--implicit={member.is_implicit}
						>
							<div class="member-av s-routes-dashboard-projects-project-id-page">
								{member.username.slice(0, 2).toUpperCase()}
							</div>
							<div class="member-info s-routes-dashboard-projects-project-id-page">
								<span class="member-name s-routes-dashboard-projects-project-id-page"
									>{member.username}</span
								>
								{#if member.email}
									<span class="member-email s-routes-dashboard-projects-project-id-page"
										>{member.email}</span
									>
								{/if}
							</div>
							<!-- The CSS class keeps the raw enum value; only the text is translated. -->
							<span
								class="role-badge role-badge--{member.role} s-routes-dashboard-projects-project-id-page"
								>{$roleLabel(member.role)}</span
							>
							{#if member.is_implicit}
								<span
									class="member-implicit-icon s-routes-dashboard-projects-project-id-page"
									title={$m.pd_member_implicit}
								>
									<span
										class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-page"
										>lock</span
									>
								</span>
							{:else if canManageMembers}
								<button
									class="btn-remove-member s-routes-dashboard-projects-project-id-page"
									onclick={() => handleRemoveMember(member.user_id)}
									title={$m.pd_member_remove}
								>
									<span
										class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-page"
										>person_remove</span
									>
								</button>
							{/if}
						</li>
					{/each}
				</ul>

				{#if canManageMembers}
					<div class="add-member-section s-routes-dashboard-projects-project-id-page">
						<p class="add-member-title s-routes-dashboard-projects-project-id-page">
							{$m.pd_member_add}
						</p>
						<div class="add-member-row s-routes-dashboard-projects-project-id-page">
							<select
								class="field-input add-member-select s-routes-dashboard-projects-project-id-page"
								bind:value={addUserId}
							>
								<option class="s-routes-dashboard-projects-project-id-page" value={null}
									>{$m.pd_member_select}</option
								>
								{#each filteredUsers as u (u.id)}
									<option class="s-routes-dashboard-projects-project-id-page" value={u.id}
										>{u.email ? `${u.username} (${u.email})` : u.username}</option
									>
								{/each}
							</select>
							<select
								class="field-input add-role-select s-routes-dashboard-projects-project-id-page"
								bind:value={addRole}
							>
								<option class="s-routes-dashboard-projects-project-id-page" value="reviewer"
									>{$m.role_reviewer}</option
								>
								<option class="s-routes-dashboard-projects-project-id-page" value="operator"
									>{$m.role_operator}</option
								>
							</select>
							<button
								class="btn-crear s-routes-dashboard-projects-project-id-page"
								onclick={handleAddMember}
								disabled={!addUserId || isAddingMember}
							>
								<span
									class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-page"
									>person_add</span
								>
								{isAddingMember ? $m.pd_member_adding : $m.pd_member_add_btn}
							</button>
						</div>
					</div>
				{/if}

				{#if memberError}
					<div class="create-error s-routes-dashboard-projects-project-id-page">
						<svg
							class="s-routes-dashboard-projects-project-id-page"
							width="14"
							height="14"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
							style="flex-shrink:0"
						>
							<circle
								class="s-routes-dashboard-projects-project-id-page"
								cx="12"
								cy="12"
								r="10"
							/><line
								class="s-routes-dashboard-projects-project-id-page"
								x1="4.93"
								y1="4.93"
								x2="19.07"
								y2="19.07"
							/>
						</svg>
						{memberError}
					</div>
				{/if}
			</div>
		</div>
	</div>
{/if}

{#if deletingCol}
	<!-- The focus trap is the caller's, as on the adoption screen, which
	     starts it on Cancel (VolumeAdoptActions). -->
	<div
		class="s-routes-dashboard-projects-project-id-page"
		use:trapFocus={{ returnTo: volumeMenuTrigger }}
	>
		<VolumeDeleteModal
			volume={deletingCol}
			moveTargets={volumes}
			onClose={() => (deletingCol = null)}
			onChanged={loadVolumes}
		/>
	</div>
{/if}
