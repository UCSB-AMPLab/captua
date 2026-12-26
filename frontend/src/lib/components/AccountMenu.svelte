<script lang="ts">
	// The account menu: Help, shut down, restart, sign out (NEH-189, NEH-95).
	// The avatar in the capture and volume top bars (UserMenu) and the user row
	// in the dashboard sidebar both open it, so the entries, the closing rules
	// and the power confirmation exist once and the two menus cannot differ.
	// The caller supplies the trigger, and optionally an identity header.
	//
	// The menu closes on a tap outside and on Escape. The Pi's touch screen has
	// no hover and no keyboard, so a tap outside is the real way out; Escape is
	// for a desktop keyboard, and it returns focus to the trigger.
	//
	// The testing account has no tour (NEH-391), so it gets no Help entry.
	// Nor has a quick-scan-only account (NEH-354), whose screen the tour does
	// not cover; it has no Shut down or Restart either (hasPowerControl): a
	// visitor does not stop the unit while someone else may be capturing.
	//
	// Change password (NEH-395) opens ChangePasswordDialog, for every role but
	// the testing account (changesOwnPassword), whose password an administrator
	// sets in Settings. Like the power confirmation, the dialog is rendered
	// outside the menu, since openChangePassword closes the menu.
	//
	// Version: 0.5.0

	import type { Snippet } from 'svelte';
	import { goto } from '$app/navigation';
	import { m } from '$lib/i18n';
	import { tour, tourScreenOf } from '$lib/tour';
	import { authStore } from '$lib/stores/auth';
	import {
		changesOwnPassword,
		hasPowerControl,
		inTestingSpace,
		quickScanOnly
	} from '$lib/unit-mode';
	import { authApi, type PowerAction } from '$lib/api';
	import PowerControl from './PowerControl.svelte';
	import ChangePasswordDialog from './ChangePasswordDialog.svelte';

	let {
		trigger,
		identity,
		placement = 'below-end',
		fill = false
	}: {
		trigger: Snippet<[{ open: boolean; toggle: () => void }]>;
		identity?: Snippet;
		// 'below-end' hangs the menu under the trigger, aligned to its right edge.
		// 'above-start' opens it upward from the trigger's left edge, for a
		// trigger at the bottom of the screen; it is positioned against the
		// viewport so that the sidebar's overflow clipping cannot cut it off.
		placement?: 'below-end' | 'above-start';
		// Stretch the wrapper to the width of its container.
		fill?: boolean;
	} = $props();

	let open = $state(false);
	let root = $state<HTMLDivElement | undefined>(undefined);
	let anchor = $state('');

	function toggle() {
		if (!open && placement === 'above-start' && root) {
			const rect = root.getBoundingClientRect();
			anchor = `left: ${rect.left}px; bottom: ${window.innerHeight - rect.top + 8}px;`;
		}
		open = !open;
	}

	// Rendered outside the menu, which closes as soon as an entry is chosen,
	// so that the confirmation and the blocking state outlive it.
	let power = $state<ReturnType<typeof PowerControl> | undefined>(undefined);

	let changingPassword = $state(false);

	// The caller's trigger. The power confirmation and the password dialog
	// give the focus back to it on close (NEH-433): the entry that opened them
	// went with the menu.
	function menuTrigger(): HTMLElement | null {
		return root?.querySelector<HTMLElement>('[aria-haspopup="menu"]') ?? null;
	}

	function openChangePassword() {
		open = false;
		changingPassword = true;
	}

	function askPower(action: PowerAction) {
		open = false;
		power?.ask(action);
	}

	// The session cookie is httpOnly, so only the backend can remove it:
	// authApi.logout() asks it to, then clears the local user (NEH-61).
	async function handleLogout() {
		open = false;
		await authApi.logout();
		goto('/');
	}

	// pointerdown is heard in the capture phase (true) so that a control that
	// stops propagation cannot leave the menu open.
	$effect(() => {
		if (!open) return;

		const onPointerDown = (event: PointerEvent) => {
			if (root && !root.contains(event.target as Node)) open = false;
		};
		const onKeyDown = (event: KeyboardEvent) => {
			if (event.key !== 'Escape') return;
			open = false;
			menuTrigger()?.focus();
		};

		document.addEventListener('pointerdown', onPointerDown, true);
		document.addEventListener('keydown', onKeyDown);
		return () => {
			document.removeEventListener('pointerdown', onPointerDown, true);
			document.removeEventListener('keydown', onKeyDown);
		};
	});
</script>

<div class="account-menu s-account-menu" class:fill bind:this={root}>
	{@render trigger({ open, toggle })}

	{#if open}
		<div
			class="menu s-account-menu"
			class:above-start={placement === 'above-start'}
			style={placement === 'above-start' ? anchor : undefined}
			role="menu"
		>
			{#if identity}
				{@render identity()}
				<div class="menu-sep s-account-menu"></div>
			{/if}

			<!-- On the capture and volume screens, which have no sidebar, this is
           the only place to reopen the tour (NEH-95). -->
			{#if !inTestingSpace($authStore.user?.role) && !quickScanOnly($authStore.user?.role)}
				<button
					class="menu-item s-account-menu"
					role="menuitem"
					onclick={() => {
						open = false;
						tour.start(tourScreenOf(window.location.pathname) ?? 'overview');
					}}
				>
					<svg
						class="s-account-menu"
						width="15"
						height="15"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
						aria-hidden="true"
					>
						<circle class="s-account-menu" cx="12" cy="12" r="10" />
						<path class="s-account-menu" d="M9.09 9a3 3 0 1 1 5.83 1c0 2-3 3-3 3" />
						<line class="s-account-menu" x1="12" y1="17" x2="12.01" y2="17" />
					</svg>
					<span class="s-account-menu">{$m.nav_help}</span>
				</button>

				<div class="menu-sep s-account-menu"></div>
			{/if}

			{#if changesOwnPassword($authStore.user?.role)}
				<button class="menu-item s-account-menu" role="menuitem" onclick={openChangePassword}>
					<svg
						class="s-account-menu"
						width="15"
						height="15"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
						aria-hidden="true"
					>
						<rect class="s-account-menu" x="3" y="11" width="18" height="11" rx="2" ry="2" />
						<path class="s-account-menu" d="M7 11V7a5 5 0 0 1 10 0v4" />
					</svg>
					<span class="s-account-menu">{$m.account_password_action}</span>
				</button>

				<div class="menu-sep s-account-menu"></div>
			{/if}

			<!-- One entry per action: each goes straight to its own confirmation.
           Same icons as the buttons in Settings. -->
			{#if hasPowerControl($authStore.user?.role)}
				<button
					class="menu-item s-account-menu"
					role="menuitem"
					onclick={() => askPower('poweroff')}
				>
					<svg
						class="s-account-menu"
						width="15"
						height="15"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
						aria-hidden="true"
					>
						<path class="s-account-menu" d="M18.36 6.64a9 9 0 1 1-12.73 0" />
						<line class="s-account-menu" x1="12" y1="2" x2="12" y2="12" />
					</svg>
					<span class="s-account-menu">{$m.config_shutdown_label}</span>
				</button>

				<button class="menu-item s-account-menu" role="menuitem" onclick={() => askPower('reboot')}>
					<svg
						class="s-account-menu"
						width="15"
						height="15"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
						aria-hidden="true"
					>
						<polyline class="s-account-menu" points="23 4 23 10 17 10" />
						<path class="s-account-menu" d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
					</svg>
					<span class="s-account-menu">{$m.config_reboot_label}</span>
				</button>

				<div class="menu-sep s-account-menu"></div>
			{/if}

			<button class="menu-item menu-logout s-account-menu" role="menuitem" onclick={handleLogout}>
				<svg
					class="s-account-menu"
					width="15"
					height="15"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					aria-hidden="true"
				>
					<path class="s-account-menu" d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
					<polyline class="s-account-menu" points="16 17 21 12 16 7" />
					<line class="s-account-menu" x1="21" y1="12" x2="9" y2="12" />
				</svg>
				<span class="s-account-menu">{$m.nav_logout}</span>
			</button>
		</div>
	{/if}
</div>

<PowerControl bind:this={power} returnTo={menuTrigger} />

{#if changingPassword && $authStore.user}
	<ChangePasswordDialog
		username={$authStore.user.username}
		onCancel={() => (changingPassword = false)}
		returnTo={menuTrigger}
	/>
{/if}
