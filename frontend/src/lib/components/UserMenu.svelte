<script lang="ts">
	// User avatar menu for the capture and volume top bars (NEH-234). Those are
	// the two screens an operator works in on the kiosk, and they have no
	// sidebar, so the avatar is where they sign out, reopen the tour, and shut
	// down or restart the unit (NEH-189). The entries, the closing rules and the
	// power confirmation are AccountMenu's, which the dashboard sidebar's user
	// row opens too; this file adds the avatar trigger and the identity header.
	//
	// Version: 0.5.0

	import { authStore } from '$lib/stores/auth';
	import { roleLabel } from '$lib/i18n';
	import AccountMenu from './AccountMenu.svelte';

	// The caller supplies the trigger's accessible label, because each screen
	// already has its own translated string for it.
	let { label }: { label: string } = $props();

	let user = $derived($authStore.user);
	let initials = $derived((user?.username ?? '').slice(0, 2).toUpperCase() || '?');
</script>

<AccountMenu>
	{#snippet trigger({ open, toggle })}
		<button
			class="user-avatar s-user-menu"
			aria-label={label}
			aria-haspopup="menu"
			aria-expanded={open}
			onclick={toggle}
		>
			{initials}
		</button>
	{/snippet}

	{#snippet identity()}
		<div class="menu-identity s-user-menu">
			<span class="menu-name s-user-menu">{user?.username ?? '—'}</span>
			<span class="menu-role s-user-menu">{$roleLabel(user?.role)}</span>
		</div>
	{/snippet}
</AccountMenu>
