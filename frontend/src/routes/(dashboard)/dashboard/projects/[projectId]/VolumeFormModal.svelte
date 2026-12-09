<script lang="ts">
	// The volume form, for a new volume or an existing one: title, stem
	// (VolumeStemField), signatura, creator, dates and notes. The project page
	// opens it with its project; Volúmenes (NEH-313) opens it without one, and
	// the new volume is posted without project_id, so the backend files it in
	// the unit's default project.
	//
	// In Fisqua mode (NEH-311) an operator edits a volume with its stem
	// read-only, and sends none; the signatura stays editable, as the backend
	// gates only the stem and external_id, which the form never sends. An admin sees the note that the
	// stem must be a Fisqua reference code. Fisqua's refusals are shown where
	// they belong: a code Fisqua does not know (unknown_reference_code) and a
	// stem cleared (stem_required) under the stem field, while it holds the
	// value refused; no answer from Fisqua (fisqua_unreachable,
	// fisqua_no_lookup) as a notice that points to the list import in Cola. A
	// 403 volumes_from_fisqua shows its message, and the unit's mode is read
	// again. The backend's English text goes to the console only.
	//
	// A new volume's "keep on this unit" box (NEH-320) is the admin's, in every
	// mode: ticked and fixed in "Solo en el escáner", where Captua keeps every
	// new volume on the unit. Ticked in Fisqua mode, the volume is not checked
	// with Fisqua (the backend skips the lookup), so the Fisqua note and label
	// give way to the plain stem field.
	//
	// On a new volume in Fisqua mode, while it is not kept on the unit, the
	// stem field searches Fisqua's descriptions (NEH-321, contract 1.10):
	// choosing a match fills the stem with its reference code, and the name
	// with its title when the name is still empty. Saving runs the 1.8 check
	// as before.
	//
	// The testing account (NEH-391) gives a volume its name and descriptive
	// fields only: the backend assigns the stem, and a testing volume has no
	// reference code, is always kept on the unit and is never looked up in
	// Fisqua. Its form has no stem, reference code or "keep on this unit"
	// field, and sends no filename_stem, external_id or kept_on_unit.
	//
	// Version: 0.5.0

	import { untrack } from 'svelte';
	import { m } from '$lib/i18n';
	import { authStore } from '$lib/stores/auth';
	import { volumesApi, type Volume, type DescriptionMatch } from '$lib/api';
	import { NAME_MAX_LENGTH, nameFromTitle } from '$lib/description-search';
	import { stemProblem } from '$lib/volume-stem';
	import { volumeCreateBody, volumeUpdateBody, type VolumeFormValues } from '$lib/volume-form';
	import {
		fisquaRefusalText,
		fisquaVolumeRefusal,
		volumeSaveErrorText,
		type FisquaVolumeRefusal
	} from '$lib/volume-errors';
	import {
		canKeepOnUnit,
		checksStemWithFisqua,
		reloadUnit,
		setsVolumeCodes,
		unitState,
		volumeCodesReadOnly
	} from '$lib/unit-mode';
	import { dismissible, trapFocus } from '$lib/dialog';
	import VolumeStemField from './VolumeStemField.svelte';

	let {
		editing = null,
		projectId,
		projectName = null,
		onClose,
		onSaved,
		returnTo
	}: {
		// The volume being edited; null for a new one.
		editing?: Volume | null;
		// The project a new volume goes into; undefined while projects are hidden.
		projectId?: number;
		projectName?: string | null;
		onClose: () => void;
		// After a successful save, before the form closes.
		onSaved: () => void | Promise<void>;
		// The control that takes the focus back on close when the one that
		// opened the form is gone (a row menu's Edit): trapFocus.
		returnTo?: () => HTMLElement | null | undefined;
	} = $props();

	// The form starts from the volume it opened with.
	const start = untrack(() => editing);
	let colName = $state(start?.name ?? '');
	let colDesc = $state(start?.description ?? '');
	let colDateStart = $state(start?.archival_metadata?.date_start ?? '');
	let colDateEnd = $state(start?.archival_metadata?.date_end ?? '');
	let colCreator = $state(start?.archival_metadata?.creator ?? '');
	let colSignatura = $state(start?.archival_metadata?.signatura ?? '');
	// The stem ("raíz", filename_stem). Required on a new volume; on an
	// existing one it can be given once while empty, and is read-only once
	// the volume reserves it (stem_reserved).
	let colStem = $state(start?.filename_stem ?? '');
	let isCreating = $state(false);
	let createError = $state('');

	let role = $derived($authStore.user?.role);
	// The stem, reference code, kept box and Fisqua lookup; off for the testing account.
	let withCodes = $derived(setsVolumeCodes(role));
	let fisquaMode = $derived(withCodes && $unitState?.mode === 'fisqua');
	// An operator in Fisqua mode: the stem comes from Fisqua.
	let codesReadOnly = $derived(!!editing && volumeCodesReadOnly(role, $unitState));
	// An admin in Fisqua mode: the override, with its note.
	// A new volume kept on the unit (NEH-320): the admin's choice, fixed in offline mode.
	let offlineMode = $derived($unitState?.mode === 'offline');
	let keptChoice = $state(false);
	let showKept = $derived(withCodes && !editing && canKeepOnUnit(role));
	let keptOnUnit = $derived(offlineMode || keptChoice);
	let fisquaAdmin = $derived(fisquaMode && checksStemWithFisqua(role) && !(showKept && keptOnUnit));
	// The search of Fisqua's descriptions: a new volume only.
	let searchFisqua = $derived(!editing && fisquaAdmin);

	function chooseMatch(match: DescriptionMatch) {
		// Never over a name already typed; a long title cut at a word boundary.
		if (!colName.trim()) colName = nameFromTitle(match.title);
	}

	// The Fisqua refusal of the last save, and the stem it refused.
	let refusal = $state<FisquaVolumeRefusal | null>(null);
	let refusedStem = $state('');
	let stemServerError = $derived(
		refusal &&
			(refusal.code === 'unknown_reference_code' || refusal.code === 'stem_required') &&
			colStem === refusedStem
			? fisquaRefusalText(refusal, $m)
			: null
	);
	let fisquaNotice = $derived(
		refusal?.code === 'fisqua_unreachable' || refusal?.code === 'fisqua_no_lookup'
			? refusal.code
			: null
	);

	/** Validates a partial ISO 8601 date: YYYY, YYYY-MM, or YYYY-MM-DD. */
	function isValidISODate(s: string): boolean {
		// Full date: YYYY-MM-DD
		if (/^\d{4}-\d{2}-\d{2}$/.test(s)) {
			const [y, m, d] = s.split('-').map(Number);
			if (m < 1 || m > 12 || d < 1 || d > 31) return false;
			const daysInMonth = new Date(y, m, 0).getDate();
			return d <= daysInMonth;
		}
		// Year + month: YYYY-MM
		if (/^\d{4}-\d{2}$/.test(s)) {
			const m = Number(s.slice(5));
			return m >= 1 && m <= 12;
		}
		// Year only: YYYY
		if (/^\d{4}$/.test(s)) {
			return Number(s) >= 1;
		}
		return false;
	}

	let stemReserved = $derived(!!editing?.stem_reserved);
	let stemLocked = $derived(stemReserved || codesReadOnly);
	// Required on a new volume and on one that already has a stem: a stem can
	// be changed before the first capture, but never blanked. Only a volume
	// that has never had one may be saved without it.
	let stemRequired = $derived(!editing || !!editing.filename_stem);
	let stemInvalid = $derived(
		withCodes && !stemLocked && stemProblem(colStem, stemRequired) !== null
	);

	let dateError = $derived(
		colDateStart && !isValidISODate(colDateStart)
			? $m.pd_val_start_date
			: colDateEnd && !isValidISODate(colDateEnd)
				? $m.pd_val_end_date
				: colDateStart && colDateEnd && colDateEnd < colDateStart
					? $m.pd_val_date_range
					: ''
	);

	async function handleSave() {
		if (!colName.trim() || stemInvalid) return;
		isCreating = true;
		createError = '';
		refusal = null;

		try {
			const values: VolumeFormValues = {
				name: colName,
				description: colDesc,
				dateStart: colDateStart,
				dateEnd: colDateEnd,
				creator: colCreator,
				signatura: colSignatura,
				stem: colStem
			};
			if (editing) {
				await volumesApi.update(
					editing.id,
					volumeUpdateBody(values, { withCodes, stemLocked, savedStem: editing.filename_stem })
				);
			} else {
				await volumesApi.create(
					volumeCreateBody(values, {
						withCodes,
						projectId,
						createdBy: $authStore.user?.username,
						keptOnUnit: showKept && keptOnUnit
					})
				);
			}
			await onSaved();
			onClose();
		} catch (err) {
			console.error('[VolumeForm] Error saving the volume:', err);
			showSaveError(err);
		} finally {
			isCreating = false;
		}
	}

	function showSaveError(err: unknown) {
		const fisqua = fisquaVolumeRefusal(err);
		if (fisqua && fisqua.code !== 'volumes_from_fisqua') {
			refusal = fisqua;
			refusedStem = colStem;
		} else {
			// Known cases have their own message, anything else a generic one.
			createError = volumeSaveErrorText(err, $m, role);
			// The unit is in Fisqua mode after all: the screens follow it.
			if (fisqua) reloadUnit();
		}
	}
</script>

<div
	class="modal-backdrop s-routes-dashboard-projects-project-id-volume-form-modal"
	use:dismissible={{ onDismiss: onClose, escape: false }}
>
	<!-- No Escape: it would throw away what was typed. -->
	<div
		class="modal-card dialog-fit s-routes-dashboard-projects-project-id-volume-form-modal"
		role="dialog"
		aria-modal="true"
		use:trapFocus={{ returnTo }}
	>
		<div class="modal-header s-routes-dashboard-projects-project-id-volume-form-modal">
			<div class="s-routes-dashboard-projects-project-id-volume-form-modal">
				<h3 class="modal-title s-routes-dashboard-projects-project-id-volume-form-modal">
					{editing ? $m.pd_modal_edit_title : $m.pd_modal_create_title}
				</h3>
				{#if projectId !== undefined}
					<p class="modal-subtitle s-routes-dashboard-projects-project-id-volume-form-modal">
						{$m.pd_modal_project(projectName ?? '—')}
					</p>
				{/if}
			</div>
			<button
				class="modal-close s-routes-dashboard-projects-project-id-volume-form-modal"
				onclick={onClose}
			>
				<svg
					class="s-routes-dashboard-projects-project-id-volume-form-modal"
					width="18"
					height="18"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
				>
					<line
						class="s-routes-dashboard-projects-project-id-volume-form-modal"
						x1="18"
						y1="6"
						x2="6"
						y2="18"
					/><line
						class="s-routes-dashboard-projects-project-id-volume-form-modal"
						x1="6"
						y1="6"
						x2="18"
						y2="18"
					/>
				</svg>
			</button>
		</div>

		{#if fisquaAdmin}
			<p class="fisqua-note s-routes-dashboard-projects-project-id-volume-form-modal">
				{$m.pd_fisqua_admin_note}
			</p>
		{/if}

		<div class="modal-body s-routes-dashboard-projects-project-id-volume-form-modal">
			<div class="form-field s-routes-dashboard-projects-project-id-volume-form-modal">
				<label class="field-label s-routes-dashboard-projects-project-id-volume-form-modal"
					>{$m.pd_field_title}
					<span class="field-required s-routes-dashboard-projects-project-id-volume-form-modal"
						>*</span
					></label
				>
				<input
					class="field-input s-routes-dashboard-projects-project-id-volume-form-modal"
					type="text"
					placeholder={$m.pd_ph_title}
					maxlength={NAME_MAX_LENGTH}
					bind:value={colName}
					autofocus
				/>
			</div>

			{#if withCodes}
				<VolumeStemField
					bind:value={colStem}
					locked={stemLocked}
					required={stemRequired}
					label={fisquaMode && !(showKept && keptOnUnit)
						? $m.pd_field_stem_fisqua
						: $m.pd_field_stem}
					lockedNote={!stemReserved && codesReadOnly ? $m.pd_fisqua_codes_readonly : undefined}
					serverError={stemServerError}
					search={searchFisqua}
					onchoose={chooseMatch}
				/>

				<div class="form-field s-routes-dashboard-projects-project-id-volume-form-modal">
					<label
						class="field-label s-routes-dashboard-projects-project-id-volume-form-modal"
						for="volume-signatura-input">{$m.pd_field_refcode}</label
					>
					<input
						id="volume-signatura-input"
						class="field-input s-routes-dashboard-projects-project-id-volume-form-modal"
						type="text"
						placeholder={$m.pd_ph_refcode}
						bind:value={colSignatura}
					/>
				</div>
			{/if}

			<div class="form-field s-routes-dashboard-projects-project-id-volume-form-modal">
				<label class="field-label s-routes-dashboard-projects-project-id-volume-form-modal"
					>{$m.pd_field_creator}</label
				>
				<input
					class="field-input s-routes-dashboard-projects-project-id-volume-form-modal"
					type="text"
					placeholder={$m.pd_ph_creator}
					bind:value={colCreator}
				/>
			</div>

			<div class="form-field s-routes-dashboard-projects-project-id-volume-form-modal">
				<label class="field-label s-routes-dashboard-projects-project-id-volume-form-modal"
					>{$m.pd_field_dates}</label
				>
				<div class="date-range-row s-routes-dashboard-projects-project-id-volume-form-modal">
					<div class="date-field s-routes-dashboard-projects-project-id-volume-form-modal">
						<span class="date-sub-label s-routes-dashboard-projects-project-id-volume-form-modal"
							>{$m.pd_date_from}</span
						>
						<input
							class="field-input s-routes-dashboard-projects-project-id-volume-form-modal"
							class:field-input--error={colDateStart !== '' && !isValidISODate(colDateStart)}
							type="text"
							placeholder={$m.pd_ph_date_from}
							bind:value={colDateStart}
						/>
					</div>
					<span class="date-sep s-routes-dashboard-projects-project-id-volume-form-modal">—</span>
					<div class="date-field s-routes-dashboard-projects-project-id-volume-form-modal">
						<span class="date-sub-label s-routes-dashboard-projects-project-id-volume-form-modal"
							>{$m.pd_date_to}</span
						>
						<input
							class="field-input s-routes-dashboard-projects-project-id-volume-form-modal"
							class:field-input--error={colDateEnd !== '' && !isValidISODate(colDateEnd)}
							type="text"
							placeholder={$m.pd_ph_date_to}
							bind:value={colDateEnd}
						/>
					</div>
				</div>
				{#if dateError}
					<p class="date-error s-routes-dashboard-projects-project-id-volume-form-modal">
						{dateError}
					</p>
				{/if}
			</div>

			{#if showKept}
				<div class="form-field s-routes-dashboard-projects-project-id-volume-form-modal">
					<label class="kept-toggle s-routes-dashboard-projects-project-id-volume-form-modal">
						<input
							class="s-routes-dashboard-projects-project-id-volume-form-modal"
							type="checkbox"
							checked={keptOnUnit}
							disabled={offlineMode}
							onchange={(e) => (keptChoice = (e.currentTarget as HTMLInputElement).checked)}
						/>
						<span class="s-routes-dashboard-projects-project-id-volume-form-modal"
							>{$m.pd_kept_on_unit}</span
						>
					</label>
					<p class="kept-note s-routes-dashboard-projects-project-id-volume-form-modal">
						{offlineMode ? $m.pd_kept_on_unit_offline : $m.pd_kept_on_unit_help}
					</p>
				</div>
			{/if}

			<div class="form-field s-routes-dashboard-projects-project-id-volume-form-modal">
				<label class="field-label s-routes-dashboard-projects-project-id-volume-form-modal"
					>{$m.pd_field_notes}</label
				>
				<textarea
					class="field-textarea s-routes-dashboard-projects-project-id-volume-form-modal"
					placeholder={$m.pd_ph_notes}
					bind:value={colDesc}
				></textarea>
			</div>
		</div>

		{#if fisquaNotice}
			<div
				class="fisqua-notice s-routes-dashboard-projects-project-id-volume-form-modal"
				role="alert"
			>
				<strong class="s-routes-dashboard-projects-project-id-volume-form-modal"
					>{fisquaNotice === 'fisqua_no_lookup'
						? $m.pd_fisqua_no_lookup_title
						: $m.pd_fisqua_unreachable_title}</strong
				>
				<span class="s-routes-dashboard-projects-project-id-volume-form-modal"
					>{$m.pd_fisqua_list_instead}</span
				>
			</div>
		{/if}

		{#if createError}
			<div
				class="create-error s-routes-dashboard-projects-project-id-volume-form-modal"
				role="alert"
			>
				<svg
					class="s-routes-dashboard-projects-project-id-volume-form-modal"
					width="14"
					height="14"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					style="flex-shrink:0"
				>
					<circle
						class="s-routes-dashboard-projects-project-id-volume-form-modal"
						cx="12"
						cy="12"
						r="10"
					/>
					<line
						class="s-routes-dashboard-projects-project-id-volume-form-modal"
						x1="4.93"
						y1="4.93"
						x2="19.07"
						y2="19.07"
					/>
				</svg>
				{createError}
			</div>
		{/if}

		<div class="modal-actions s-routes-dashboard-projects-project-id-volume-form-modal">
			<button
				class="btn-ghost s-routes-dashboard-projects-project-id-volume-form-modal"
				onclick={onClose}>{$m.common_cancel}</button
			>
			<button
				class="btn-crear s-routes-dashboard-projects-project-id-volume-form-modal"
				onclick={handleSave}
				disabled={isCreating || !colName.trim() || dateError !== '' || stemInvalid}
			>
				<svg
					class="s-routes-dashboard-projects-project-id-volume-form-modal"
					width="14"
					height="14"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
				>
					<path
						class="s-routes-dashboard-projects-project-id-volume-form-modal"
						d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"
					/>
				</svg>
				{isCreating
					? editing
						? $m.common_saving
						: $m.common_creating
					: editing
						? $m.common_save_changes
						: $m.pd_create_btn}
			</button>
		</div>
	</div>
</div>
