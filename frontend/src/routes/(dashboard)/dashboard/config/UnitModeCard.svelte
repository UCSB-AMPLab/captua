<script lang="ts">
	// Configuración → Este equipo, the mode card (NEH-311, NEH-313), admin
	// only as the page is. Its description says what the mode decides. The
	// three modes as a radio group, each with its description; Guardar is
	// enabled only for a change. The projects switch is enabled only
	// with "Solo en el escáner" picked, and goes in the same PUT /system/unit,
	// which sends only what changed. Leaving Fisqua mode asks first, since
	// handovers not yet sent wait on the unit.
	//
	// Leaving "Solo en el escáner" while Captua keeps volumes on the unit
	// (NEH-320, `keptVolumes` of GET /system/unit) asks the admin to include
	// them all or keep them on the unit, listing each with its files, and
	// says that the catalogue copy carries every volume's records. The choice
	// goes in the PUT as `keptVolumes`. A 409 `kept_volumes_decision` (a volume
	// kept since the state was read) reads the state again and asks again.
	//
	// A refused switch (409) shows each problem as a translated line and the
	// mode the unit stays in, with Cancelar (back to the stored mode) and
	// Reintentar. `mode_changed` means another admin changed the
	// settings meanwhile: the state is read again, the selection goes back to
	// the stored mode, and a line says so, with no retry, so the admin picks
	// again and Guardar runs as usual (the leave-Fisqua confirmation
	// included). The backend's English is never shown.
	//
	// Under the modes, a line says who chose the stored mode and when
	// (NEH-373, `modeSetBy` and `modeSetAt` of GET /system/unit, and of the
	// PUT's answer after a switch): an administrator by name, Captua when the
	// unit first started (a date and no name), or a version before 0.4.0
	// (neither). The testing account's answer never names who chose it, so
	// that role gets no line rather than "Captua chose it".
	//
	// Version: 0.5.0

	import { onMount, tick } from 'svelte';
	import { locale, m } from '$lib/i18n';
	import { systemApi } from '$lib/api';
	import { authStore } from '$lib/stores/auth';
	import { formatApiDate } from '$lib/format-date';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import {
		UNIT_MODES,
		ensureUnit,
		inTestingSpace,
		writeUnit,
		keptDecisionNeeded,
		modeLabel,
		modeRefusal,
		reloadUnit,
		unitChangeBody,
		unitProblemText,
		unitState,
		type KeptVolumesDecision,
		type UnitMode
	} from '$lib/unit-mode';

	let loaded = $state(false);
	let selected = $state<UnitMode | null>(null);
	let projectsEnabled = $state(false);
	let saving = $state(false);
	let confirmOpen = $state(false);
	// The kept volumes' question (NEH-320).
	let keptOpen = $state(false);
	// The decision the last PUT carried, so Reintentar sends it again.
	let lastKept: KeptVolumesDecision | null = null;
	let saveError = $state(false);
	// Another admin changed the settings meanwhile (mode_changed).
	let changedElsewhere = $state(false);
	// A refused switch: the mode asked for and the problem codes.
	let refusal = $state<{ target: UnitMode; codes: string[] } | null>(null);

	onMount(async () => {
		await ensureUnit();
		loaded = true;
	});

	// Each state read (on load, after a save, after mode_changed) resets the
	// form to it.
	$effect(() => {
		const s = $unitState;
		if (!s) return;
		selected = s.mode;
		projectsEnabled = s.projectsEnabled;
	});

	const descriptions = $derived<{ [K in UnitMode]: string }>({
		offline: $m.unit_mode_offline_desc,
		backup: $m.unit_mode_backup_desc,
		fisqua: $m.unit_mode_fisqua_desc
	});

	let modeChanged = $derived(!!$unitState && selected !== null && selected !== $unitState.mode);
	let projectsChanged = $derived(
		!!$unitState && selected === 'offline' && projectsEnabled !== $unitState.projectsEnabled
	);
	let canSave = $derived((modeChanged || projectsChanged) && !saving);

	let setByLine = $derived.by(() => {
		const s = $unitState;
		if (!s || inTestingSpace($authStore.user?.role ?? null)) return null;
		if (!s.modeSetAt) return $m.unit_mode_set_before;
		const date = formatApiDate(s.modeSetAt, $locale, {
			day: 'numeric',
			month: 'long',
			year: 'numeric'
		});
		return s.modeSetBy ? $m.unit_mode_set_by(s.modeSetBy, date) : $m.unit_mode_set_by_unit(date);
	});

	function pick(mode: UnitMode) {
		selected = mode;
		refusal = null;
		saveError = false;
		changedElsewhere = false;
	}

	function onSave() {
		if (!canSave || !$unitState) return;
		if (keptDecisionNeeded($unitState, selected)) keptOpen = true;
		else if (modeChanged && $unitState.mode === 'fisqua') confirmOpen = true;
		else submit();
	}

	async function submit(kept: KeptVolumesDecision | null = null) {
		if (!$unitState || selected === null) return;
		confirmOpen = false;
		keptOpen = false;
		lastKept = kept;
		const body = unitChangeBody($unitState, selected, projectsEnabled, kept);
		if (Object.keys(body).length === 0) return;
		const target = selected;
		saving = true;
		saveError = false;
		changedElsewhere = false;
		refusal = null;
		try {
			await writeUnit(() => systemApi.setUnit(body));
		} catch (err) {
			console.error('[UnitMode] Change refused:', err);
			await showRefusal(modeRefusal(err), target);
		} finally {
			saving = false;
		}
	}

	// A change the unit refused (its problem codes), or that failed (null).
	async function showRefusal(codes: string[] | null, target: UnitMode) {
		if (codes?.includes('kept_volumes_decision')) await keptVolumesChanged(codes, target);
		else if (codes?.includes('mode_changed')) await modeChangedElsewhere();
		else if (codes) refusal = { target, codes };
		else saveError = true;
	}

	// Captua kept a volume since the state was read: read the list as it is now.
	async function keptVolumesChanged(codes: string[], target: UnitMode) {
		const fresh = await reloadUnit();
		// The read resets the form to the stored mode; the admin's pick stands.
		await tick();
		selected = target;
		const alone = codes.every((c) => c === 'kept_volumes_decision');
		if (alone && fresh && keptDecisionNeeded(fresh, target)) keptOpen = true;
		// With other problems the refusal is shown; Reintentar asks the
		// kept volumes' question first (retry), so it never resends without a choice.
		else refusal = { target, codes };
	}

	// Someone changed the mode meanwhile: the form shows the mode stored now.
	async function modeChangedElsewhere() {
		const fresh = await reloadUnit();
		if (fresh) {
			selected = fresh.mode;
			projectsEnabled = fresh.projectsEnabled;
		}
		changedElsewhere = true;
	}

	// Reintentar: the same decision again, or, when the switch needs one and
	// none was given (a refusal that carried kept_volumes_decision), the question.
	function retry() {
		if (lastKept === null && keptDecisionNeeded($unitState, selected)) {
			refusal = null;
			keptOpen = true;
		} else submit(lastKept);
	}

	function cancelRefusal() {
		refusal = null;
		if ($unitState) {
			selected = $unitState.mode;
			projectsEnabled = $unitState.projectsEnabled;
		}
	}
</script>

{#if loaded && !$unitState}
	<p class="unit-load-error s-routes-dashboard-config-unit-mode-card" role="alert">
		{$m.unit_err_load}
	</p>
{:else if $unitState}
	<div class="unit-card s-routes-dashboard-config-unit-mode-card">
		<p class="unit-desc s-routes-dashboard-config-unit-mode-card">{$m.unit_mode_card_desc}</p>
		<fieldset class="unit-modes s-routes-dashboard-config-unit-mode-card">
			<legend class="unit-legend s-routes-dashboard-config-unit-mode-card"
				>{$m.unit_mode_legend}</legend
			>
			{#each UNIT_MODES as mode (mode)}
				<label
					class="unit-mode s-routes-dashboard-config-unit-mode-card"
					class:is-selected={selected === mode}
				>
					<input
						class="s-routes-dashboard-config-unit-mode-card"
						type="radio"
						name="unit-mode"
						value={mode}
						checked={selected === mode}
						disabled={saving}
						onchange={() => pick(mode)}
					/>
					<span class="unit-mode-text s-routes-dashboard-config-unit-mode-card">
						<span class="unit-mode-name s-routes-dashboard-config-unit-mode-card">
							{modeLabel(mode, $m)}
							{#if refusal && mode === $unitState.mode}
								<span class="unit-current s-routes-dashboard-config-unit-mode-card"
									>{$m.unit_current}</span
								>
							{/if}
						</span>
						<span class="unit-mode-desc s-routes-dashboard-config-unit-mode-card"
							>{descriptions[mode]}</span
						>
					</span>
				</label>
			{/each}
		</fieldset>

		{#if setByLine}
			<p class="unit-set-by s-routes-dashboard-config-unit-mode-card">{setByLine}</p>
		{/if}

		{#if refusal}
			<div class="unit-refused s-routes-dashboard-config-unit-mode-card" role="alert">
				<strong class="s-routes-dashboard-config-unit-mode-card"
					>{$m.unit_refused_title(
						modeLabel(refusal.target, $m),
						modeLabel($unitState.mode, $m)
					)}</strong
				>
				<ul class="s-routes-dashboard-config-unit-mode-card">
					{#each refusal.codes as code, i (i)}
						<li class="s-routes-dashboard-config-unit-mode-card">{unitProblemText(code, $m)}</li>
					{/each}
				</ul>
			</div>
			<div class="unit-actions s-routes-dashboard-config-unit-mode-card">
				<button
					type="button"
					class="unit-btn-ghost s-routes-dashboard-config-unit-mode-card"
					onclick={cancelRefusal}
					disabled={saving}>{$m.common_cancel}</button
				>
				<button
					type="button"
					class="unit-btn-save s-routes-dashboard-config-unit-mode-card"
					onclick={retry}
					disabled={saving}
				>
					{saving ? $m.common_saving : $m.unit_try_again}
				</button>
			</div>
		{:else}
			{#if saveError}
				<p class="unit-save-error s-routes-dashboard-config-unit-mode-card" role="alert">
					{$m.unit_err_save}
				</p>
			{:else if changedElsewhere}
				<p class="unit-save-error s-routes-dashboard-config-unit-mode-card" role="alert">
					{$m.unit_problem_mode_changed}
				</p>
			{/if}
			<div class="unit-actions s-routes-dashboard-config-unit-mode-card">
				<button
					type="button"
					class="unit-btn-save s-routes-dashboard-config-unit-mode-card"
					onclick={onSave}
					disabled={!canSave}
				>
					{saving ? $m.common_saving : $m.common_save}
				</button>
			</div>
		{/if}
	</div>

	<div
		class="unit-card unit-projects s-routes-dashboard-config-unit-mode-card"
		class:is-off={selected !== 'offline'}
	>
		<span class="unit-mode-text s-routes-dashboard-config-unit-mode-card">
			<span class="unit-mode-name s-routes-dashboard-config-unit-mode-card"
				>{$m.unit_projects_title}</span
			>
			<span class="unit-mode-desc s-routes-dashboard-config-unit-mode-card"
				>{$m.unit_projects_desc}</span
			>
		</span>
		<label class="unit-projects-toggle s-routes-dashboard-config-unit-mode-card">
			<input
				class="s-routes-dashboard-config-unit-mode-card"
				type="checkbox"
				bind:checked={projectsEnabled}
				disabled={selected !== 'offline' || saving}
			/>
			<span class="s-routes-dashboard-config-unit-mode-card">{$m.unit_projects_toggle}</span>
		</label>
	</div>
{/if}

{#if keptOpen && selected && $unitState}
	<div
		class="modal-backdrop s-routes-dashboard-config-unit-mode-card"
		use:toBody
		use:dismissible={{ onDismiss: () => (keptOpen = false) }}
	>
		<div
			class="modal-card dialog-fit s-routes-dashboard-config-unit-mode-card"
			role="dialog"
			aria-modal="true"
			aria-labelledby="kept-volumes-title"
			aria-describedby="kept-volumes-desc"
			use:trapFocus
		>
			<h3 class="confirm-title s-routes-dashboard-config-unit-mode-card" id="kept-volumes-title">
				{$m.unit_kept_title}
			</h3>
			<p class="confirm-desc s-routes-dashboard-config-unit-mode-card" id="kept-volumes-desc">
				{$m.unit_kept_body(modeLabel(selected, $m))}
			</p>
			<ul class="kept-list s-routes-dashboard-config-unit-mode-card">
				{#each $unitState.keptVolumes as volume (volume.id)}
					<li class="s-routes-dashboard-config-unit-mode-card">
						<span class="kept-name s-routes-dashboard-config-unit-mode-card">{volume.name}</span>
						<span class="kept-files s-routes-dashboard-config-unit-mode-card"
							>{$m.unit_kept_files(volume.files)}</span
						>
					</li>
				{/each}
			</ul>
			<p class="confirm-desc s-routes-dashboard-config-unit-mode-card">{$m.unit_kept_catalogue}</p>
			<div class="modal-actions kept-actions s-routes-dashboard-config-unit-mode-card">
				<button
					type="button"
					class="unit-btn-ghost s-routes-dashboard-config-unit-mode-card"
					onclick={() => (keptOpen = false)}>{$m.common_cancel}</button
				>
				<button
					type="button"
					class="unit-btn-ghost s-routes-dashboard-config-unit-mode-card"
					onclick={() => submit('keep')}>{$m.unit_kept_keep}</button
				>
				<button
					type="button"
					class="unit-btn-save s-routes-dashboard-config-unit-mode-card"
					onclick={() => submit('include')}>{$m.unit_kept_include}</button
				>
			</div>
		</div>
	</div>
{/if}

{#if confirmOpen && selected}
	<div
		class="modal-backdrop s-routes-dashboard-config-unit-mode-card"
		use:toBody
		use:dismissible={{ onDismiss: () => (confirmOpen = false) }}
	>
		<div
			class="modal-card dialog-fit s-routes-dashboard-config-unit-mode-card"
			role="dialog"
			aria-modal="true"
			aria-labelledby="leave-fisqua-title"
			aria-describedby="leave-fisqua-desc"
			use:trapFocus
		>
			<h3 class="confirm-title s-routes-dashboard-config-unit-mode-card" id="leave-fisqua-title">
				{$m.unit_leave_fisqua_title}
			</h3>
			<p class="confirm-desc s-routes-dashboard-config-unit-mode-card" id="leave-fisqua-desc">
				{$m.unit_leave_fisqua_body}
			</p>
			<div class="modal-actions s-routes-dashboard-config-unit-mode-card">
				<button
					type="button"
					class="unit-btn-ghost s-routes-dashboard-config-unit-mode-card"
					onclick={() => (confirmOpen = false)}>{$m.common_cancel}</button
				>
				<button
					type="button"
					class="unit-btn-save s-routes-dashboard-config-unit-mode-card"
					onclick={() => submit()}>{$m.unit_leave_fisqua_confirm(modeLabel(selected, $m))}</button
				>
			</div>
		</div>
	</div>
{/if}
