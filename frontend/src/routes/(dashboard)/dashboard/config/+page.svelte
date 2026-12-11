<script lang="ts">
	// Settings page (/dashboard/config), for every role (NEH-253). A list of
	// sections, then the one chosen: Network and Language for everyone, and
	// for administrators the Unit group, whose sections (UnitSections) are the
	// ones this page held before it was split, of which the operator opens
	// Storage only (NEH-380). Which sections a role sees and
	// may open is decided in settings-sections.ts; a section asked for that the
	// role may not open shows Network instead.
	//
	// The section is addressable: ?section=<id> (the sidebar's network status
	// links to ?section=network), and the hash of older links (#offsite-copy)
	// is read too. Choosing a section replaces the URL without a new history
	// entry. From 1000 px wide the list is a column beside the section; below
	// that, as on the unit's 800x480 screen, it is a row of tabs above it,
	// scrolled sideways; the row is scrolled, without animation, so that the
	// current section's tab is on screen, also when the URL names one at the
	// end of the row.
	//
	// Version: 0.5.0

	import { goto } from '$app/navigation';
	import { page } from '$app/stores';
	import { m } from '$lib/i18n';
	import { authStore } from '$lib/stores/auth';
	import NetworkSection from './NetworkSection.svelte';
	import UnitSections from './UnitSections.svelte';
	import LanguageSection from './LanguageSection.svelte';
	import CaptureKeySection from './CaptureKeySection.svelte';
	import { resolveSection, sectionInUrl, sectionsFor } from './settings-sections';
	import { opensUnitSettings } from '$lib/unit-mode';
	import { onMount } from 'svelte';
	import { cameraKind, loadCameraKind } from '$lib/camera-kind';

	let role = $derived($authStore.user?.role ?? null);
	let isAdmin = $derived(opensUnitSettings(role));
	// Cameras (NEH-252) is left out once the backend says it has no such
	// route (404); until the first answer, and after a failed read, it is
	// listed, so that it does not appear late on every current backend.
	let kindAbsent = $derived($cameraKind.status === 'absent');
	let sections = $derived(sectionsFor(role).filter((s) => !(kindAbsent && s.id === 'cameras')));
	onMount(() => {
		loadCameraKind();
	});
	let general = $derived(sections.filter((s) => !s.unit));
	let unitSections = $derived(sections.filter((s) => s.unit));

	// The URL's choice, then the person's; a new URL (the sidebar link while
	// this page is open) replaces the person's choice. Derived, so the first
	// render already shows the section the URL names (no other section mounts
	// and fires its requests first); writable, so a choice takes effect at
	// once.
	let chosen = $derived<string | null>(sectionInUrl($page.url));

	let current = $derived(resolveSection(kindAbsent && chosen === 'cameras' ? null : chosen, role));

	let nav = $state<HTMLElement | null>(null);

	// Scroll the row of tabs, and only it, so that the current tab shows.
	$effect(() => {
		const id = current.id;
		if (!nav || nav.scrollWidth <= nav.clientWidth) return;
		const tab = nav.querySelector<HTMLElement>(`[data-settings-section="${id}"]`);
		if (!tab) return;
		const row = nav.getBoundingClientRect();
		const box = tab.getBoundingClientRect();
		if (box.left < row.left) nav.scrollLeft -= row.left - box.left;
		else if (box.right > row.right) nav.scrollLeft += box.right - row.right;
	});

	function choose(id: string) {
		chosen = id;
		goto(`?section=${id}`, { replaceState: true, noScroll: true, keepFocus: true });
	}
</script>

<div class="page s-routes-dashboard-config-page">
	<div class="page-header s-routes-dashboard-config-page">
		<div class="s-routes-dashboard-config-page">
			<h1 class="page-title s-routes-dashboard-config-page">{$m.nav_settings}</h1>
			<p class="page-subtitle s-routes-dashboard-config-page">
				{isAdmin ? $m.config_subtitle : $m.config_subtitle_personal}
			</p>
		</div>
	</div>

	<div class="settings-layout s-routes-dashboard-config-page">
		<nav
			class="settings-nav s-routes-dashboard-config-page"
			aria-label={$m.config_sections_label}
			bind:this={nav}
		>
			{#each general as s (s.id)}
				<button
					type="button"
					class="settings-item s-routes-dashboard-config-page"
					class:active={current.id === s.id}
					aria-current={current.id === s.id ? 'page' : undefined}
					data-settings-section={s.id}
					onclick={() => choose(s.id)}>{$m[s.labelKey]}</button
				>
			{/each}
			{#if unitSections.length > 0}
				<div class="settings-sep s-routes-dashboard-config-page" aria-hidden="true"></div>
				<p class="settings-group s-routes-dashboard-config-page">{$m.config_group_unit}</p>
				{#each unitSections as s (s.id)}
					<button
						type="button"
						class="settings-item s-routes-dashboard-config-page"
						class:active={current.id === s.id}
						aria-current={current.id === s.id ? 'page' : undefined}
						data-settings-section={s.id}
						onclick={() => choose(s.id)}>{$m[s.labelKey]}</button
					>
				{/each}
			{/if}
		</nav>

		<div class="settings-body s-routes-dashboard-config-page">
			{#if current.id === 'network'}
				<NetworkSection {role} />
			{:else if current.id === 'language'}
				<!-- My language, and for an administrator the unit's (NEH-336). -->
				<LanguageSection {role} />
			{:else if current.id === 'capture-key'}
				<!-- The unit's capture key: administrator and operator (NEH-336). -->
				<CaptureKeySection />
			{:else if current.unit}
				<!-- `current` is one of the role's sections (resolveSection). -->
				<UnitSections section={current.id} canManageDrives={isAdmin} />
			{/if}
		</div>
	</div>
</div>
