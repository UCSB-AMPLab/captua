<script lang="ts">
	// The volume form's "Raíz" field (filename_stem). Checks the value against
	// the backend's rule as the operator types (src/lib/volume-stem.ts), and
	// shows the field read-only, with the reason, once the stem is reserved:
	// the volume has a stem and has captured, so the backend refuses any change.
	// In Fisqua mode (NEH-311) the form gives it another label, another reason
	// for a locked field, and the backend's refusal of a code, shown under the
	// field as the others are.
	//
	// With `search` (NEH-321: a new volume in Fisqua mode, not kept on the
	// unit) the field is also a combobox over Fisqua's descriptions
	// (src/lib/description-search.ts): the matches in a list under it, chosen
	// by tap or by the arrow keys and Enter, closed with Esc. Choosing one
	// fills the field with its reference code and tells the form (`onchoose`).
	// The admin can still type a whole code; saving checks it as before.
	//
	// Version: 0.5.0
	import { onDestroy, untrack } from 'svelte';
	import { m } from '$lib/i18n';
	import { fisquaApi } from '$lib/api';
	import {
		createDescriptionSearch,
		matchMeta,
		type DescriptionMatch,
		type SearchView
	} from '$lib/description-search';
	import { stemProblem, stemProblemText } from '$lib/volume-stem';

	let {
		value = $bindable(''),
		locked = false,
		required = false,
		label,
		lockedNote,
		serverError = null,
		search = false,
		onchoose
	}: {
		value?: string;
		// stem_reserved on the volume being edited.
		locked?: boolean;
		// True on a new volume: the backend requires a stem at creation.
		required?: boolean;
		// The field's label; the plain stem label when not given.
		label?: string;
		// Why the field is locked, when not because the stem is reserved.
		lockedNote?: string;
		// A refusal of the value from the backend, already translated.
		serverError?: string | null;
		// Search Fisqua's descriptions as the admin types (NEH-321).
		search?: boolean;
		// A match the admin chose; the field already holds its code.
		onchoose?: (match: DescriptionMatch) => void;
	} = $props();

	const inputId = 'volume-stem-input';
	const helpId = 'volume-stem-help';
	const errorId = 'volume-stem-error';
	const listId = 'volume-stem-matches';
	const statusId = 'volume-stem-search-status';
	const optionId = (i: number) => `volume-stem-match-${i}`;

	// The search (NEH-321).
	const idle: SearchView = { state: 'idle', results: [] };
	let view = $state<SearchView>(idle);
	let open = $state(false);
	let active = $state(-1);
	let listEl = $state<HTMLUListElement | null>(null);
	let inputEl = $state<HTMLInputElement | null>(null);
	// The code a choice put in the field, which is not searched again.
	let chosen: string | null = null;
	const searcher = createDescriptionSearch(
		(q, signal) => fisquaApi.searchDescriptions(q, signal),
		(next) => {
			view = next;
			// A result opens the list only while the admin is still in the field.
			open = next.state === 'results' && inputEl !== null && document.activeElement === inputEl;
			active = -1;
		}
	);

	// Leaving the field or pressing Esc drops a search still waiting or out,
	// so its answer cannot open the list afterwards (Codex review of PR #169).
	function dropPending() {
		searcher.cancel();
		if (view.state === 'searching') view = idle;
	}

	$effect(() => {
		const current = value;
		const on = search;
		untrack(() => {
			if (!on) {
				searcher.cancel();
				view = idle;
				open = false;
				active = -1;
				return;
			}
			if (chosen !== null && current === chosen) return;
			chosen = null;
			searcher.input(current);
		});
	});
	onDestroy(() => searcher.cancel());

	let expanded = $derived(search && open && view.results.length > 0);
	let searchLine = $derived(
		!search
			? null
			: view.state === 'searching'
				? $m.pd_search_searching
				: view.state === 'none'
					? $m.pd_search_none
					: view.state === 'unavailable'
						? $m.pd_search_unavailable
						: null
	);

	function choose(match: DescriptionMatch) {
		// A search still waiting for its 400 ms, from typing just before, would reopen the list.
		searcher.cancel();
		chosen = match.referenceCode;
		value = match.referenceCode;
		touched = true;
		open = false;
		active = -1;
		view = idle;
		onchoose?.(match);
	}

	function show(index: number) {
		active = index;
		listEl?.querySelector(`#${optionId(index)}`)?.scrollIntoView({ block: 'nearest' });
	}

	function onKeydown(event: KeyboardEvent) {
		if (!search) return;
		if (event.key === 'ArrowDown') arrowDown(event);
		else if (event.key === 'ArrowUp') {
			if (!expanded) return;
			event.preventDefault();
			show(Math.max(active - 1, 0));
		} else if (event.key === 'Enter') {
			if (!expanded || active < 0) return;
			event.preventDefault();
			choose(view.results[active]);
		} else if (event.key === 'Escape') escape(event);
	}

	// Down opens a closed list with nothing marked, then marks the next match.
	function arrowDown(event: KeyboardEvent) {
		const count = view.results.length;
		if (count === 0) return;
		event.preventDefault();
		if (!open) {
			open = true;
			active = -1;
			return;
		}
		show(Math.min(active + 1, count - 1));
	}

	// Escape drops a search still waiting, and closes an open list without
	// letting the key reach the dialog.
	function escape(event: KeyboardEvent) {
		dropPending();
		if (!expanded) return;
		event.preventDefault();
		event.stopPropagation();
		open = false;
		active = -1;
	}

	// An empty required field shows its message from the start, since it is
	// why the form's save button is disabled. It is announced (role="alert")
	// only once the operator has typed in the field or left it, so opening
	// the form does not interrupt a screen reader.
	let touched = $state(false);

	let shownProblem = $derived(locked ? null : stemProblem(value, required));
	let announce = $derived(shownProblem !== 'required' || touched);
	// The value's own problem first; the backend's refusal when it has none.
	let shownServerError = $derived(shownProblem ? null : serverError);
	let invalid = $derived((shownProblem !== null && announce) || !!shownServerError);
</script>

<div class="form-field s-routes-dashboard-projects-project-id-volume-stem-field">
	<label class="field-label s-routes-dashboard-projects-project-id-volume-stem-field" for={inputId}>
		{label ?? $m.pd_field_stem}
		{#if required}<span
				class="field-required s-routes-dashboard-projects-project-id-volume-stem-field">*</span
			>{/if}
	</label>
	<input
		id={inputId}
		class="field-input s-routes-dashboard-projects-project-id-volume-stem-field"
		class:field-input--error={invalid}
		class:field-input--locked={locked}
		type="text"
		placeholder={locked ? undefined : $m.pd_ph_stem}
		bind:this={inputEl}
		bind:value
		readonly={locked}
		aria-readonly={locked}
		required={required && !locked}
		aria-required={required && !locked}
		aria-invalid={invalid}
		aria-describedby={shownProblem || shownServerError ? `${helpId} ${errorId}` : helpId}
		role={search ? 'combobox' : undefined}
		aria-autocomplete={search ? 'list' : undefined}
		aria-expanded={search ? expanded : undefined}
		aria-controls={search ? listId : undefined}
		aria-activedescendant={expanded && active >= 0 ? optionId(active) : undefined}
		autocomplete="off"
		autocapitalize="off"
		spellcheck="false"
		oninput={() => (touched = true)}
		onkeydown={onKeydown}
		onblur={() => {
			touched = true;
			open = false;
			active = -1;
			if (search) dropPending();
		}}
	/>
	{#if expanded}
		<!-- Pressing the list (its scrollbar too) keeps the focus in the field. -->
		<ul
			class="matches s-routes-dashboard-projects-project-id-volume-stem-field"
			id={listId}
			role="listbox"
			aria-label={$m.pd_search_list_label}
			bind:this={listEl}
			onmousedown={(e) => e.preventDefault()}
		>
			{#each view.results as match, i (i)}
				{@const meta = matchMeta(match, $m)}
				<!-- The keyboard reaches the options through the field (aria-activedescendant). -->
				<!-- svelte-ignore a11y_click_events_have_key_events -->
				<li
					id={optionId(i)}
					class="match s-routes-dashboard-projects-project-id-volume-stem-field"
					class:match--active={i === active}
					role="option"
					aria-selected={i === active}
					onmousedown={(e) => e.preventDefault()}
					onclick={() => choose(match)}
				>
					<div class="match-row s-routes-dashboard-projects-project-id-volume-stem-field">
						<span class="match-code s-routes-dashboard-projects-project-id-volume-stem-field"
							>{match.referenceCode}</span
						>
						{#if meta}<span
								class="match-meta s-routes-dashboard-projects-project-id-volume-stem-field"
								>{meta}</span
							>{/if}
					</div>
					{#if match.title}<div
							class="match-title s-routes-dashboard-projects-project-id-volume-stem-field"
						>
							{match.title}
						</div>{/if}
				</li>
			{/each}
		</ul>
	{/if}
	<!-- The live region, rendered all along so each change is announced: the
       visible line, and the number of matches for screen readers only. -->
	<p
		class="search-line s-routes-dashboard-projects-project-id-volume-stem-field"
		class:search-line--empty={!searchLine}
		id={statusId}
		role="status"
	>
		{#if searchLine}{searchLine}{/if}
		{#if expanded}<span
				class="visually-hidden s-routes-dashboard-projects-project-id-volume-stem-field"
				>{$m.pd_search_count(view.results.length)}</span
			>{/if}
	</p>
	{#if locked}
		<p
			class="stem-note stem-note--locked s-routes-dashboard-projects-project-id-volume-stem-field"
			id={helpId}
		>
			<span
				class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volume-stem-field"
				aria-hidden="true">lock</span
			>
			{lockedNote ?? $m.pd_stem_locked}
		</p>
	{:else}
		<p class="stem-note s-routes-dashboard-projects-project-id-volume-stem-field" id={helpId}>
			{search ? $m.pd_stem_search_help : $m.pd_stem_help}
		</p>
	{/if}
	{#if shownProblem}
		<p
			class="stem-error s-routes-dashboard-projects-project-id-volume-stem-field"
			id={errorId}
			role={announce ? 'alert' : undefined}
		>
			{stemProblemText(shownProblem, $m)}
		</p>
	{:else if shownServerError}
		<p
			class="stem-error s-routes-dashboard-projects-project-id-volume-stem-field"
			id={errorId}
			role="alert"
		>
			{shownServerError}
		</p>
	{/if}
</div>
