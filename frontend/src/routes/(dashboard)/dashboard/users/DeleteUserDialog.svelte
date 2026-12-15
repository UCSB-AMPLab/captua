<script lang="ts">
	// The Users page's delete dialog: it names the account, says the deletion
	// cannot be undone, and says how many quick-scan pictures nobody collected
	// the person has on the unit, and in how many quick scans, when the page
	// could count them (quickScan; null shows no line). A refused deletion is
	// shown here, in the interface's words, and the dialog stays open. The
	// keyboard stays in the dialog (trapFocus); Escape and the backdrop close
	// it while no deletion is being sent. It shows while `open` is true and a
	// user is given.
	//
	// Version: 0.5.0

	import type { UserRead } from '$lib/api';
	import { m } from '$lib/i18n';
	import { dismissible, trapFocus } from '$lib/dialog';

	let {
		open,
		user,
		quickScan,
		error,
		isDeleting,
		returnTo,
		onCancel,
		onConfirm
	}: {
		open: boolean;
		user: UserRead | null;
		quickScan: { pictures: number; sessions: number } | null;
		error: string;
		isDeleting: boolean;
		returnTo: () => HTMLElement | null;
		onCancel: () => void;
		onConfirm: () => void;
	} = $props();
</script>

{#if open && user}
	<div
		class="modal-backdrop s-routes-dashboard-users-page"
		use:dismissible={{
			onDismiss: onCancel,
			escape: !isDeleting,
			backdrop: !isDeleting
		}}
	>
		<div
			class="modal-card modal-confirm dialog-fit s-routes-dashboard-users-page"
			role="dialog"
			aria-modal="true"
			aria-labelledby="user-delete-title"
			use:trapFocus={{ returnTo }}
		>
			<h3 class="confirm-title s-routes-dashboard-users-page" id="user-delete-title">
				{$m.users_delete_title}
			</h3>

			<p class="confirm-desc s-routes-dashboard-users-page">
				{$m.users_delete_confirm_pre}
				<strong class="s-routes-dashboard-users-page">{user.username}</strong>{#if user.email}
					({user.email}){/if}?
				{$m.common_irreversible}
			</p>

			{#if quickScan}
				<p class="confirm-desc s-routes-dashboard-users-page" data-delete-quick-scan>
					{$m.users_delete_quick_scan(quickScan.pictures, quickScan.sessions)}
				</p>
			{/if}

			{#if error}
				<p class="form-error s-routes-dashboard-users-page" role="alert">{error}</p>
			{/if}

			<div class="modal-actions s-routes-dashboard-users-page">
				<button
					class="btn-ghost s-routes-dashboard-users-page"
					onclick={onCancel}
					disabled={isDeleting}
				>
					{$m.common_cancel}
				</button>
				<button
					class="btn-delete s-routes-dashboard-users-page"
					onclick={onConfirm}
					disabled={isDeleting}
				>
					{isDeleting ? $m.common_deleting : $m.users_delete_btn}
				</button>
			</div>
		</div>
	</div>
{/if}
