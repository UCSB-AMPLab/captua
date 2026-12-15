<script lang="ts">
	// Change password (NEH-395): the signed-in user changes their own password
	// through POST /auth/password-reset, with their current password. The
	// account menu opens it for every role but the testing account, whose
	// password an administrator sets in Settings.
	//
	// Before a request the dialog checks the current password is given and the
	// new one is not blank, has at least PASSWORD_MIN_LENGTH characters and is
	// typed the same twice, as the Users page's create form checks it; until
	// then no request is sent. A wrong current password (the backend's 401 "Old
	// password incorrect") gets its own message and the dialog stays open for
	// another try; it counts against the login throttle on the backend, and
	// once the account is locked the route answers 429 as the login does, which
	// the dialog shows with the login page's message. Any other 401 means this
	// tab's session is already dead: the dialog ends it as the rest of the app
	// does. Other refusals are shown in the interface's own words. The checks
	// and the words for each refusal are in $lib/change-password.
	//
	// On success the backend has ended every session of the user, this one
	// included, so the dialog ends this tab's session at once, as any dead
	// session is ended (endDeadSession: the local session cleared, renewals
	// stopped, the login page opened), and leaves the confirmation for the
	// login page in loginNotice. A 401 that reaches another request first
	// takes the screen to the login page before the answer arrives; the
	// notice set then still appears there.
	//
	// The answer acts only for the session it was sent in. At submit the
	// dialog notes the signed-in user's id; `destroyed` is set when it goes.
	// If the answer arrives after the dialog has gone and someone else is
	// signed in, it does nothing at all; if nobody is signed in, it sets the
	// notice only, since the screen is already at the login page. The auth
	// store holds the user and nothing that marks one sign-in from the next,
	// so a later sign-in by the same person reads as the same session.
	//
	// The browser's password manager: the form carries the signed-in user's
	// username in a read-only autocomplete="username" field, the current
	// password is autocomplete="current-password" and the new ones
	// autocomplete="new-password", so the browser can offer to update the
	// saved password of this account.
	//
	// The dialog is moved to <body> (toBody): the account menu sits in top bars
	// and the sidebar, which are stacking contexts. The keyboard stays in it
	// (trapFocus).
	//
	// Version: 0.5.0

	import { onDestroy, onMount } from 'svelte';
	import { authStore, type AuthUser } from '$lib/stores/auth';
	import { authApi, endDeadSession } from '$lib/api';
	import { loginNotice } from '$lib/stores/login-notice';
	import { m } from '$lib/i18n';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import PasswordField from './PasswordField.svelte';
	import { passwordFormProblem, passwordRefusal, type PasswordProblem } from '$lib/change-password';

	// `returnTo`: the control that takes the focus back on close when the one
	// that opened the dialog is gone (the account menu's entry).
	let {
		username,
		onCancel,
		returnTo
	}: {
		username: string;
		onCancel: () => void;
		returnTo?: () => HTMLElement | null | undefined;
	} = $props();

	let current = $state('');
	let newPassword = $state('');
	let repeat = $state('');
	let sending = $state(false);
	let error = $state<string | null>(null);
	let invalidField = $state<'current' | 'new' | 'repeat' | null>(null);
	let currentInput = $state<HTMLInputElement | undefined>(undefined);

	onMount(() => {
		currentInput?.focus();
	});

	let destroyed = false;
	onDestroy(() => {
		destroyed = true;
	});

	function show(problem: PasswordProblem) {
		invalidField = problem.field;
		error = problem.text;
	}

	// Whether the session the request was sent in (`sentAs`) is gone: the
	// dialog has gone and someone else (`now`) is signed in.
	function sessionReplaced(now: AuthUser | null, sentAs: number | undefined): boolean {
		return destroyed && now !== null && now.id !== sentAs;
	}

	async function submit(event: SubmitEvent) {
		event.preventDefault();
		if (sending) return;
		error = null;
		invalidField = null;
		const problem = passwordFormProblem(current, newPassword, repeat, $m);
		if (problem) {
			show(problem);
			return;
		}
		sending = true;
		const sentAs = authStore.getUser()?.id;
		try {
			await authApi.resetPassword(current, newPassword);
			const now = authStore.getUser();
			if (sessionReplaced(now, sentAs)) return;
			loginNotice.set('password_changed');
			if (destroyed && now === null) return;
			endDeadSession();
		} catch (err) {
			// The backend's English text goes to the console only; it never carries a password.
			console.error('[ChangePasswordDialog] Error changing the password:', err);
			const refusal = passwordRefusal(err, $m);
			if (refusal !== 'session') show(refusal);
			else if (!sessionReplaced(authStore.getUser(), sentAs)) endDeadSession();
		} finally {
			current = '';
			newPassword = '';
			repeat = '';
			sending = false;
		}
	}

	function cancel() {
		if (sending) return;
		onCancel();
	}
</script>

<div
	class="cp-backdrop s-change-password-dialog"
	use:toBody
	use:dismissible={{ onDismiss: cancel, escape: !sending, backdrop: false }}
>
	<div
		class="cp-card dialog-fit s-change-password-dialog"
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		use:trapFocus={{ returnTo }}
		aria-labelledby="cp-title"
	>
		<form class="cp-form s-change-password-dialog" onsubmit={submit} novalidate>
			<h2 class="cp-title s-change-password-dialog" id="cp-title">{$m.account_password_title}</h2>

			<div class="cp-field s-change-password-dialog">
				<label class="cp-label s-change-password-dialog" for="cp-username"
					>{$m.users_field_username}</label
				>
				<input
					id="cp-username"
					class="cp-input s-change-password-dialog"
					type="text"
					autocomplete="username"
					readonly
					value={username}
				/>
			</div>

			<PasswordField
				id="cp-current"
				label={$m.account_password_current_label}
				autocomplete="current-password"
				bind:value={current}
				bind:input={currentInput}
				disabled={sending}
				invalid={invalidField === 'current'}
			/>
			<PasswordField
				id="cp-new"
				label={$m.account_password_new_label}
				autocomplete="new-password"
				bind:value={newPassword}
				disabled={sending}
				invalid={invalidField === 'new'}
			/>
			<PasswordField
				id="cp-repeat"
				label={$m.account_password_repeat_label}
				autocomplete="new-password"
				bind:value={repeat}
				disabled={sending}
				invalid={invalidField === 'repeat'}
			/>

			<p class="cp-note s-change-password-dialog">{$m.account_password_signout_note}</p>

			{#if error}
				<div class="cp-error s-change-password-dialog" role="alert">{error}</div>
			{/if}

			<div class="cp-actions s-change-password-dialog">
				<button
					type="button"
					class="btn-ghost s-change-password-dialog"
					onclick={cancel}
					disabled={sending}>{$m.common_cancel}</button
				>
				<button type="submit" class="cp-save s-change-password-dialog" disabled={sending}
					>{sending ? $m.common_saving : $m.common_save}</button
				>
			</div>
		</form>
	</div>
</div>
