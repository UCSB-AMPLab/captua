<script lang="ts">
	// Project list (/dashboard/projects). Search filters client-side by name
	// and description; a row opens /dashboard/projects/{id}. One modal creates
	// and edits a project (name, description, fondo, serie, signatura); the
	// delete modal can move the project's volumes to another project first.
	//
	// The testing account (NEH-391) creates and renames its own projects; its
	// form has the name only, and every refusal it can get has its own
	// message, never the backend's text. Its new project captures JPEG only
	// unless RAW and JPEG is chosen; the choice is offered only while the
	// unit's cameras offer both formats (GET /cameras/capabilities), and
	// otherwise nothing about the format is sent.
	//
	// While the unit hides projects the list goes to Volúmenes, as a project's
	// own page does (hiddenProjectRedirect), and is neither shown nor read
	// before the unit's state is known. The testing account's state always
	// shows projects, so its list stays.
	//
	// Version: 0.5.0

	import { onDestroy, onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { m, locale } from '$lib/i18n';
	import { formatApiDate } from '$lib/format-date';
	import { authStore, userRole } from '$lib/stores/auth';
	import {
		projectsApi,
		volumesApi,
		recordsApi,
		camerasApi,
		type CaptureFormat,
		type Project
	} from '$lib/api';
	import TestingFormatChoice from './TestingFormatChoice.svelte';
	import { fileHoldText } from '$lib/volume-refusals';
	import {
		nameOnlyCreateBody,
		projectCreateBody,
		projectFields,
		projectSaveErrorText
	} from '$lib/project-form';
	import {
		canCreateProjects,
		canDeleteProjects,
		ensureUnit,
		hiddenProjectRedirect,
		inTestingSpace
	} from '$lib/unit-mode';
	import {
		offersFormatChoice,
		projectDeleteRefusalText,
		testingProjectDeleteText
	} from '$lib/testing-space';
	import { dismissible, trapFocus } from '$lib/dialog';

	let projects = $state<Project[]>([]);
	let isLoading = $state(true);
	let searchQuery = $state('');

	let filteredProjects = $derived(
		searchQuery.trim()
			? projects.filter(
					(p) =>
						p.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
						(p.description ?? '').toLowerCase().includes(searchQuery.toLowerCase())
				)
			: projects
	);

	// The administrator creates projects, and the testing account its own —
	// the backend enforces it too (`allow_admin` in `create_project`, NEH-80);
	// operator can create and delete volumes inside a project, but not projects.
	let canCreate = $derived(canCreateProjects($authStore.user?.role));
	// The testing account's form has the name only.
	let nameOnly = $derived(inTestingSpace($authStore.user?.role));
	// The testing account's choice of capture format, when the cameras offer both.
	let formatChoice = $state(false);
	let formFormat = $state<CaptureFormat>('JPEG');

	let showCreateModal = $state(false);

	let formName = $state('');
	let formDesc = $state('');
	let formFondo = $state('');
	let formSerie = $state('');
	let formSignatura = $state('');

	let isCreating = $state(false);
	let createError = $state('');

	// Project being edited (null = create mode).
	let editingProject = $state<Project | null>(null);

	let openMenuId = $state<number | null>(null);

	let showDeleteModal = $state(false);
	let deletingProject = $state<Project | null>(null);
	let deleteVolumeCount = $state(0);
	let deleteImageCount = $state(0);
	let deleteMoveTarget = $state<number | ''>('');
	let isDeleting = $state(false);
	let deleteError = $state('');
	let isLoadingDeleteInfo = $state(false);

	// Closes the open row menu on the next click anywhere.
	$effect(() => {
		if (openMenuId !== null) {
			const close = () => {
				openMenuId = null;
			};
			document.addEventListener('click', close, { once: true });
			return () => document.removeEventListener('click', close);
		}
	});

	// False until the unit's state is read and projects are shown.
	let routeReady = $state(false);
	let left = false;
	onDestroy(() => (left = true));

	onMount(async () => {
		const away = hiddenProjectRedirect(await ensureUnit(), null);
		if (left) return;
		if (away) {
			goto(away, { replaceState: true });
			return;
		}
		routeReady = true;
		if (nameOnly) loadFormatChoice();
		await loadProjects();
	});

	async function loadFormatChoice() {
		try {
			formatChoice = offersFormatChoice((await camerasApi.getCapabilities()).image_formats);
		} catch (err) {
			console.error('[Projects] Error reading the camera capabilities:', err);
		}
	}

	async function loadProjects() {
		try {
			isLoading = true;
			const data = await projectsApi.list();
			projects = data;
		} catch (err) {
			console.error('[Projects] Error:', err);
		} finally {
			isLoading = false;
		}
	}

	async function handleCreateProject() {
		if (!formName.trim()) return;
		isCreating = true;
		createError = '';

		try {
			await saveProject();
			await loadProjects();
			showCreateModal = false;
			resetForm();
		} catch (err) {
			if (nameOnly) console.error('[Projects] Error saving the project:', err);
			createError = projectSaveErrorText(err, $m, nameOnly, $authStore.user?.role);
		} finally {
			isCreating = false;
		}
	}

	// The form's request: a rename or a new project; the testing account's
	// form has the name (and the capture format) only.
	async function saveProject() {
		const values = {
			name: formName,
			description: formDesc,
			fondo: formFondo,
			serie: formSerie,
			signatura: formSignatura
		};
		if (nameOnly && editingProject)
			await projectsApi.update(editingProject.id, { name: formName.trim() });
		else if (nameOnly)
			await projectsApi.create(nameOnlyCreateBody(formName, formatChoice ? formFormat : null));
		else if (editingProject) await projectsApi.update(editingProject.id, projectFields(values));
		else await projectsApi.create(projectCreateBody(values, $authStore.user?.username));
	}

	function resetForm() {
		formName = '';
		formDesc = '';
		formFondo = '';
		formSerie = '';
		formSignatura = '';
		createError = '';
		editingProject = null;
		formFormat = 'JPEG';
	}

	function closeModal() {
		showCreateModal = false;
		resetForm();
	}

	function handleProjectClick(id: number) {
		goto(`/dashboard/projects/${id}`);
	}

	// The row's actions button that opened the menu. Edit and Delete go with
	// the menu, so their dialogs give the focus back to it on close (NEH-433).
	let menuOpener: HTMLElement | null = null;

	function openMenu(e: MouseEvent, id: number) {
		e.stopPropagation();
		menuOpener = e.currentTarget instanceof HTMLElement ? e.currentTarget : null;
		openMenuId = openMenuId === id ? null : id;
	}

	function startEdit(e: MouseEvent, project: Project) {
		e.stopPropagation();
		openMenuId = null;
		editingProject = project;
		formName = project.name;
		formDesc = project.description ?? '';
		formFondo = project.fondo ?? '';
		formSerie = project.serie ?? '';
		formSignatura = project.signatura ?? '';
		showCreateModal = true;
	}

	async function openDeleteModal(e: MouseEvent, project: Project) {
		e.stopPropagation();
		openMenuId = null;
		deletingProject = project;
		deleteMoveTarget = '';
		deleteError = '';
		deleteVolumeCount = 0;
		deleteImageCount = 0;
		showDeleteModal = true;
		isLoadingDeleteInfo = true;
		try {
			const [colCount, imgs] = await Promise.all([
				volumesApi.count({ project_id: project.id }),
				recordsApi.count({ project_id: project.id })
			]);
			deleteVolumeCount = colCount;
			deleteImageCount = imgs;
		} catch (err) {
			console.error('[Projects] Error fetching project info:', err);
		} finally {
			isLoadingDeleteInfo = false;
		}
	}

	function closeDeleteModal() {
		showDeleteModal = false;
		deletingProject = null;
		deleteMoveTarget = '';
		deleteError = '';
		isDeleting = false;
	}

	async function executeDelete() {
		if (!deletingProject) return;
		isDeleting = true;
		deleteError = '';
		try {
			if (deleteMoveTarget !== '') {
				await projectsApi.moveVolumes(deletingProject.id, deleteMoveTarget as number);
			}
			await projectsApi.delete(deletingProject.id);
			await loadProjects();
			closeDeleteModal();
		} catch (err) {
			// A move of the volumes refused while an export or the offsite upload
			// reads their files has its own message.
			const hold = fileHoldText(err, $m, 'project');
			const msg = err instanceof Error ? err.message : String(err);
			const testingText = testingProjectDeleteText(err, $m, $authStore.user?.role);
			if (testingText) console.error('[Projects] Error deleting the project:', err);
			deleteError =
				testingText ?? hold ?? $m.proj_err_delete(projectDeleteRefusalText(err, $m) ?? msg);
			isDeleting = false;
		}
	}
</script>

{#if routeReady}
	<div class="page s-routes-dashboard-projects-page">
		<!-- Header -->
		<div class="page-header s-routes-dashboard-projects-page">
			<div class="s-routes-dashboard-projects-page">
				<h1 class="page-title s-routes-dashboard-projects-page">{$m.proj_title}</h1>
				<p class="page-subtitle s-routes-dashboard-projects-page">{$m.proj_subtitle}</p>
			</div>
			<!-- Only once projects exist: the empty state has its own create button. -->
			{#if canCreate && projects.length > 0}
				<button
					class="btn-primary s-routes-dashboard-projects-page"
					data-tour="nuevo-proyecto"
					onclick={() => (showCreateModal = true)}
				>
					<svg
						class="s-routes-dashboard-projects-page"
						width="15"
						height="15"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2.5"
					>
						<line class="s-routes-dashboard-projects-page" x1="12" y1="5" x2="12" y2="19" /><line
							class="s-routes-dashboard-projects-page"
							x1="5"
							y1="12"
							x2="19"
							y2="12"
						/>
					</svg>
					{$m.proj_new}
				</button>
			{/if}
		</div>

		<div class="toolbar s-routes-dashboard-projects-page">
			<div class="search-wrapper s-routes-dashboard-projects-page">
				<svg
					width="15"
					height="15"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					class="search-icon s-routes-dashboard-projects-page"
				>
					<circle class="s-routes-dashboard-projects-page" cx="11" cy="11" r="8" /><line
						class="s-routes-dashboard-projects-page"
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
					class="search-input s-routes-dashboard-projects-page"
				/>
			</div>
		</div>

		{#if isLoading}
			<div class="loading s-routes-dashboard-projects-page">
				<div class="spinner s-routes-dashboard-projects-page"></div>
				<span class="s-routes-dashboard-projects-page">{$m.proj_loading}</span>
			</div>
		{:else if filteredProjects.length === 0}
			<div class="empty-state s-routes-dashboard-projects-page">
				<svg
					class="s-routes-dashboard-projects-page"
					width="40"
					height="40"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="1.5"
				>
					<path
						class="s-routes-dashboard-projects-page"
						d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"
					/>
				</svg>
				<span class="s-routes-dashboard-projects-page"
					>{searchQuery ? $m.proj_empty_search : $m.proj_empty}</span
				>
				{#if canCreate && !searchQuery}
					<button
						class="btn-primary s-routes-dashboard-projects-page"
						onclick={() => (showCreateModal = true)}>{$m.proj_create_first}</button
					>
				{/if}
			</div>
		{:else}
			<div class="table-wrapper s-routes-dashboard-projects-page">
				<table class="projects-table s-routes-dashboard-projects-page">
					<thead class="s-routes-dashboard-projects-page">
						<tr class="s-routes-dashboard-projects-page">
							<th class="s-routes-dashboard-projects-page">{$m.proj_col_project}</th>
							<th class="s-routes-dashboard-projects-page">{$m.proj_col_reference}</th>
							<th class="s-routes-dashboard-projects-page">{$m.proj_col_start_date}</th>
							<th class="text-right s-routes-dashboard-projects-page">{$m.common_actions}</th>
						</tr>
					</thead>
					<tbody class="s-routes-dashboard-projects-page">
						{#each filteredProjects as project (project.id)}
							<tr
								onclick={() => handleProjectClick(project.id)}
								class="table-row s-routes-dashboard-projects-page"
							>
								<td class="s-routes-dashboard-projects-page">
									<div class="project-cell s-routes-dashboard-projects-page">
										<div class="project-icon s-routes-dashboard-projects-page">
											<svg
												class="s-routes-dashboard-projects-page"
												width="16"
												height="16"
												viewBox="0 0 24 24"
												fill="none"
												stroke="var(--color-warning)"
												stroke-width="2"
											>
												<path
													class="s-routes-dashboard-projects-page"
													d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"
												/>
											</svg>
										</div>
										<div class="s-routes-dashboard-projects-page">
											<p class="project-name s-routes-dashboard-projects-page">{project.name}</p>
											<p class="project-code s-routes-dashboard-projects-page">
												{project.description?.slice(0, 30) ?? '—'}
											</p>
										</div>
									</div>
								</td>

								<td class="s-routes-dashboard-projects-page">
									{#if project.signatura}
										<span class="signatura-badge s-routes-dashboard-projects-page"
											>{project.signatura}</span
										>
									{:else if project.fondo || project.serie}
										<div class="breadcrumb-cell s-routes-dashboard-projects-page">
											{#if project.fondo}<span
													class="breadcrumb-part s-routes-dashboard-projects-page"
													>{project.fondo}</span
												>{/if}
											{#if project.fondo && project.serie}<span
													class="breadcrumb-sep s-routes-dashboard-projects-page">›</span
												>{/if}
											{#if project.serie}<span
													class="breadcrumb-part s-routes-dashboard-projects-page"
													>{project.serie}</span
												>{/if}
										</div>
									{:else}
										<span class="text-muted s-routes-dashboard-projects-page">—</span>
									{/if}
								</td>

								<td class="s-routes-dashboard-projects-page">
									<div class="date-cell s-routes-dashboard-projects-page">
										<svg
											class="s-routes-dashboard-projects-page"
											width="13"
											height="13"
											viewBox="0 0 24 24"
											fill="none"
											stroke="currentColor"
											stroke-width="2"
										>
											<rect
												class="s-routes-dashboard-projects-page"
												x="3"
												y="4"
												width="18"
												height="18"
												rx="2"
											/><line
												class="s-routes-dashboard-projects-page"
												x1="16"
												y1="2"
												x2="16"
												y2="6"
											/>
											<line
												class="s-routes-dashboard-projects-page"
												x1="8"
												y1="2"
												x2="8"
												y2="6"
											/><line
												class="s-routes-dashboard-projects-page"
												x1="3"
												y1="10"
												x2="21"
												y2="10"
											/>
										</svg>
										{project.created_at
											? formatApiDate(project.created_at, $locale, {
													day: 'numeric',
													month: 'short',
													year: 'numeric'
												})
											: '—'}
									</div>
								</td>

								<td class="text-right s-routes-dashboard-projects-page">
									<div class="action-menu-wrap s-routes-dashboard-projects-page">
										<button
											class="btn-menu s-routes-dashboard-projects-page"
											onclick={(e) => openMenu(e, project.id)}
											title={$m.common_actions}
										>
											<span
												class="material-symbols-outlined icon-sm s-routes-dashboard-projects-page"
												>more_vert</span
											>
										</button>
										{#if openMenuId === project.id}
											<div class="action-menu s-routes-dashboard-projects-page">
												<button
													class="action-item s-routes-dashboard-projects-page"
													onclick={(e) => startEdit(e, project)}
												>
													<span
														class="material-symbols-outlined icon-sm s-routes-dashboard-projects-page"
														>edit</span
													>
													{$m.common_edit}
												</button>
												{#if canDeleteProjects($userRole)}
													<button
														class="action-item action-item-danger s-routes-dashboard-projects-page"
														onclick={(e) => openDeleteModal(e, project)}
													>
														<span
															class="material-symbols-outlined icon-sm s-routes-dashboard-projects-page"
															>delete</span
														>
														{$m.common_delete}
													</button>
												{/if}
											</div>
										{/if}
									</div>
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
	<div
		class="modal-backdrop s-routes-dashboard-projects-page"
		use:dismissible={{ onDismiss: closeModal, escape: false }}
	>
		<!-- No Escape: it would throw away what was typed. -->
		<div
			class="modal-card dialog-fit s-routes-dashboard-projects-page"
			role="dialog"
			aria-modal="true"
			use:trapFocus={{ returnTo: () => menuOpener }}
		>
			<div class="modal-header s-routes-dashboard-projects-page">
				<div class="s-routes-dashboard-projects-page">
					<h3 class="modal-title s-routes-dashboard-projects-page">
						{editingProject ? $m.proj_modal_edit_title : $m.proj_new}
					</h3>
				</div>
				<button class="modal-close s-routes-dashboard-projects-page" onclick={closeModal}>
					<svg
						class="s-routes-dashboard-projects-page"
						width="18"
						height="18"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<line class="s-routes-dashboard-projects-page" x1="18" y1="6" x2="6" y2="18" /><line
							class="s-routes-dashboard-projects-page"
							x1="6"
							y1="6"
							x2="18"
							y2="18"
						/>
					</svg>
				</button>
			</div>

			<div class="form-section s-routes-dashboard-projects-page">
				<div class="form-field s-routes-dashboard-projects-page">
					<label class="field-label s-routes-dashboard-projects-page"
						>{$m.proj_field_name}
						<span class="field-required s-routes-dashboard-projects-page">*</span></label
					>
					<input
						class="field-input s-routes-dashboard-projects-page"
						type="text"
						placeholder={$m.proj_ph_name}
						bind:value={formName}
						autofocus
					/>
				</div>

				{#if !nameOnly}
					<div class="form-field s-routes-dashboard-projects-page">
						<label class="field-label s-routes-dashboard-projects-page"
							>{$m.proj_field_description}</label
						>
						<input
							class="field-input s-routes-dashboard-projects-page"
							type="text"
							placeholder={$m.proj_ph_description}
							bind:value={formDesc}
						/>
					</div>

					<div class="form-row s-routes-dashboard-projects-page">
						<div class="form-field s-routes-dashboard-projects-page">
							<label class="field-label s-routes-dashboard-projects-page"
								>{$m.proj_field_fonds}</label
							>
							<input
								class="field-input s-routes-dashboard-projects-page"
								type="text"
								placeholder={$m.proj_ph_fonds}
								bind:value={formFondo}
							/>
						</div>
						<div class="form-field s-routes-dashboard-projects-page">
							<label class="field-label s-routes-dashboard-projects-page"
								>{$m.proj_field_series}</label
							>
							<input
								class="field-input s-routes-dashboard-projects-page"
								type="text"
								placeholder={$m.proj_ph_series}
								bind:value={formSerie}
							/>
						</div>
					</div>

					<div class="form-field s-routes-dashboard-projects-page">
						<label class="field-label s-routes-dashboard-projects-page"
							>{$m.proj_field_refcode}</label
						>
						<input
							class="field-input s-routes-dashboard-projects-page"
							type="text"
							placeholder={$m.proj_ph_refcode}
							bind:value={formSignatura}
						/>
					</div>
				{/if}

				{#if nameOnly && formatChoice && !editingProject}
					<TestingFormatChoice value={formFormat} onchange={(f) => (formFormat = f)} />
				{/if}
			</div>

			{#if createError}
				<div class="create-error s-routes-dashboard-projects-page">
					<svg
						class="s-routes-dashboard-projects-page"
						width="14"
						height="14"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
						style="flex-shrink:0"
					>
						<circle class="s-routes-dashboard-projects-page" cx="12" cy="12" r="10" />
						<line
							class="s-routes-dashboard-projects-page"
							x1="4.93"
							y1="4.93"
							x2="19.07"
							y2="19.07"
						/>
					</svg>
					{createError}
				</div>
			{/if}

			<!-- Footer -->
			<div class="modal-footer s-routes-dashboard-projects-page">
				<button class="btn-ghost s-routes-dashboard-projects-page" onclick={closeModal}
					>{$m.common_cancel}</button
				>
				<button
					class="btn-primary s-routes-dashboard-projects-page"
					onclick={handleCreateProject}
					disabled={isCreating || !formName.trim()}
				>
					{#if isCreating}
						<div class="spinner-sm s-routes-dashboard-projects-page"></div>
						{editingProject ? $m.common_saving : $m.common_creating}
					{:else}
						<svg
							class="s-routes-dashboard-projects-page"
							width="14"
							height="14"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2.5"
						>
							<line class="s-routes-dashboard-projects-page" x1="12" y1="5" x2="12" y2="19" /><line
								class="s-routes-dashboard-projects-page"
								x1="5"
								y1="12"
								x2="19"
								y2="12"
							/>
						</svg>
						{editingProject ? $m.common_save_changes : $m.proj_create_btn}
					{/if}
				</button>
			</div>
		</div>
	</div>
{/if}

{#if showDeleteModal && deletingProject}
	<div
		class="modal-backdrop s-routes-dashboard-projects-page"
		use:dismissible={{ onDismiss: closeDeleteModal, escape: !isDeleting, backdrop: !isDeleting }}
	>
		<div
			class="modal-card delete-modal-card dialog-fit s-routes-dashboard-projects-page"
			role="dialog"
			aria-modal="true"
			use:trapFocus={{ returnTo: () => menuOpener }}
		>
			<div class="modal-header s-routes-dashboard-projects-page">
				<div class="s-routes-dashboard-projects-page">
					<h3 class="modal-title s-routes-dashboard-projects-page">{$m.proj_delete_title}</h3>
					<p class="modal-subtitle s-routes-dashboard-projects-page">"{deletingProject.name}"</p>
				</div>
				<button class="modal-close s-routes-dashboard-projects-page" onclick={closeDeleteModal}>
					<svg
						class="s-routes-dashboard-projects-page"
						width="18"
						height="18"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<line class="s-routes-dashboard-projects-page" x1="18" y1="6" x2="6" y2="18" /><line
							class="s-routes-dashboard-projects-page"
							x1="6"
							y1="6"
							x2="18"
							y2="18"
						/>
					</svg>
				</button>
			</div>

			{#if isLoadingDeleteInfo}
				<div class="delete-loading s-routes-dashboard-projects-page">
					<div class="spinner s-routes-dashboard-projects-page"></div>
					<span class="s-routes-dashboard-projects-page">{$m.proj_checking_contents}</span>
				</div>
			{:else if deleteVolumeCount > 0}
				<div class="delete-warning s-routes-dashboard-projects-page">
					<div class="delete-warning-icon s-routes-dashboard-projects-page">
						<span class="material-symbols-outlined icon-md s-routes-dashboard-projects-page"
							>warning</span
						>
					</div>
					<div class="s-routes-dashboard-projects-page">
						<p class="delete-warning-title s-routes-dashboard-projects-page">{$m.proj_not_empty}</p>
						<p class="delete-warning-body s-routes-dashboard-projects-page">
							{$m.proj_contains_pre}<strong class="s-routes-dashboard-projects-page"
								>{$m.proj_volumes_count(deleteVolumeCount)}</strong
							>
							{#if deleteImageCount > 0}
								{$m.proj_contains_mid}<strong class="s-routes-dashboard-projects-page"
									>{$m.proj_images_count(deleteImageCount)}</strong
								>
							{/if}.
							{$m.proj_delete_warning}
						</p>
					</div>
				</div>

				<div class="delete-move-section s-routes-dashboard-projects-page">
					<label class="field-label s-routes-dashboard-projects-page">{$m.proj_move_label}</label>
					<select
						class="field-input s-routes-dashboard-projects-page"
						bind:value={deleteMoveTarget}
					>
						<option class="s-routes-dashboard-projects-page" value="">{$m.proj_move_none}</option>
						{#each projects.filter((p) => p.id !== deletingProject!.id) as p (p.id)}
							<option class="s-routes-dashboard-projects-page" value={p.id}>{p.name}</option>
						{/each}
					</select>
					{#if deleteMoveTarget !== ''}
						<p class="delete-move-hint s-routes-dashboard-projects-page">
							{$m.proj_move_hint(deleteVolumeCount)}
						</p>
					{/if}
				</div>
			{:else}
				<p class="delete-confirm-text s-routes-dashboard-projects-page">
					{$m.proj_delete_confirm_pre}<strong class="s-routes-dashboard-projects-page"
						>"{deletingProject.name}"</strong
					>?
					{$m.common_irreversible}
				</p>
			{/if}

			{#if deleteError}
				<div class="create-error s-routes-dashboard-projects-page">
					<svg
						class="s-routes-dashboard-projects-page"
						width="14"
						height="14"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
						style="flex-shrink:0"
					>
						<circle class="s-routes-dashboard-projects-page" cx="12" cy="12" r="10" />
						<line
							class="s-routes-dashboard-projects-page"
							x1="4.93"
							y1="4.93"
							x2="19.07"
							y2="19.07"
						/>
					</svg>
					{deleteError}
				</div>
			{/if}

			<!-- Footer -->
			<div class="modal-footer s-routes-dashboard-projects-page">
				<button
					class="btn-ghost s-routes-dashboard-projects-page"
					onclick={closeDeleteModal}
					disabled={isDeleting}>{$m.common_cancel}</button
				>
				{#if deleteVolumeCount > 0 && deleteMoveTarget !== ''}
					<button
						class="btn-danger s-routes-dashboard-projects-page"
						onclick={executeDelete}
						disabled={isDeleting}
					>
						{#if isDeleting}
							<div class="spinner-sm s-routes-dashboard-projects-page"></div>
							{$m.proj_deleting_moving}
						{:else}
							<span class="material-symbols-outlined icon-sm s-routes-dashboard-projects-page"
								>drive_file_move</span
							>
							{$m.proj_move_and_delete}
						{/if}
					</button>
				{:else}
					<button
						class="btn-danger s-routes-dashboard-projects-page"
						onclick={executeDelete}
						disabled={isDeleting || isLoadingDeleteInfo}
					>
						{#if isDeleting}
							<div class="spinner-sm s-routes-dashboard-projects-page"></div>
							{$m.common_deleting}
						{:else}
							<span class="material-symbols-outlined icon-sm s-routes-dashboard-projects-page"
								>delete</span
							>
							{deleteVolumeCount > 0 ? $m.proj_delete_without_moving : $m.proj_delete_title}
						{/if}
					</button>
				{/if}
			</div>
		</div>
	</div>
{/if}
