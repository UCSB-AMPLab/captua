<script module lang="ts">
	import { writable } from 'svelte/store';
	// The volume whose menu is open, shared by every row, so opening one menu
	// closes the others.
	const openVolumeId = writable<number | null>(null);

	// The trigger of the menu whose entry was chosen last. The entry goes with
	// the menu, so the dialog it opens gives the focus back to this trigger on
	// close (trapFocus's `returnTo` in $lib/dialog).
	let lastTrigger: HTMLElement | null = null;
	export function volumeMenuTrigger(): HTMLElement | null {
		return lastTrigger;
	}
</script>

<script lang="ts">
	// A volume row's action menu (Editar, Eliminar), for the project page and
	// Volúmenes (NEH-313). The pages show it to the roles the backend lets edit
	// or delete a volume; without `onEdit` (the testing account, NEH-391) the
	// menu has Eliminar only. What each action does is the page's (the volume
	// form, the delete dialog). A click anywhere else closes it.
	//
	// Version: 0.5.0
	import { onDestroy } from 'svelte';
	import { m } from '$lib/i18n';
	import type { Volume } from '$lib/api';

	let {
		volume,
		onEdit,
		onDelete
	}: {
		volume: Volume;
		onEdit?: (volume: Volume) => void;
		onDelete: (volume: Volume) => void;
	} = $props();

	let open = $derived($openVolumeId === volume.id);

	// A menu left open when its row goes (another page, a reload) is closed,
	// so it does not come back open with the next list.
	onDestroy(() => {
		if (open) openVolumeId.set(null);
	});

	$effect(() => {
		if (open) {
			const close = () => openVolumeId.set(null);
			document.addEventListener('click', close, { once: true });
			return () => document.removeEventListener('click', close);
		}
	});

	function toggle(e: MouseEvent) {
		e.stopPropagation();
		openVolumeId.set(open ? null : volume.id);
	}

	let trigger = $state<HTMLButtonElement | undefined>(undefined);

	function act(e: MouseEvent, action: (volume: Volume) => void) {
		e.stopPropagation();
		lastTrigger = trigger ?? null;
		openVolumeId.set(null);
		action(volume);
	}
</script>

<div class="action-menu-wrap s-routes-dashboard-projects-project-id-volume-row-menu">
	<button
		class="btn-menu s-routes-dashboard-projects-project-id-volume-row-menu"
		bind:this={trigger}
		onclick={toggle}
		title={$m.common_actions}
	>
		<span
			class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volume-row-menu"
			>more_vert</span
		>
	</button>
	{#if open}
		<div class="action-menu s-routes-dashboard-projects-project-id-volume-row-menu">
			{#if onEdit}
				{@const edit = onEdit}
				<button
					class="action-item s-routes-dashboard-projects-project-id-volume-row-menu"
					onclick={(e) => act(e, edit)}
				>
					<span
						class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volume-row-menu"
						>edit</span
					>
					{$m.common_edit}
				</button>
			{/if}
			<button
				class="action-item action-item-danger s-routes-dashboard-projects-project-id-volume-row-menu"
				onclick={(e) => act(e, onDelete)}
			>
				<span
					class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volume-row-menu"
					>delete</span
				>
				{$m.common_delete}
			</button>
		</div>
	{/if}
</div>
