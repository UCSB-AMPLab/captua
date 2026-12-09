<script lang="ts">
	// Shutting down or restarting the unit (NEH-189), so that nobody has to
	// pull the plug, which corrupts the SD card. Settings and the account menu
	// both use this one component: the caller renders its own buttons and
	// calls `ask(action)`; this component owns the confirmation, the request
	// and the blocking state that follows. The backend accepts the order from
	// any signed-in role.
	//
	//   200 → shutdown/reboot under way (the backend goes away at once)
	//   501 → power control unavailable (development machine)
	//   401 → session expired
	//
	// A caller that passes `onError` shows the failure itself (Settings does,
	// inside its Power card). Without it, the failure appears in a dialog here,
	// because the account menu has already closed by then.
	//
	// The dialogs are moved to <body>: the top bars and the sidebar that hold
	// the account menu are stacking contexts, and a fixed overlay inside one
	// could be covered by the page underneath.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import { systemApi, healthApi, PowerControlError, type PowerAction } from '$lib/api';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import { holdPowerControlOpen, holdRestartAwaited } from '$lib/stores/power';

	// `returnTo`: the control that takes the focus back when a dialog here
	// closes and the control that asked is gone (the account menu's entry,
	// once the menu has closed): trapFocus in $lib/dialog.
	let {
		onError,
		returnTo
	}: {
		onError?: (message: string | null) => void;
		returnTo?: () => HTMLElement | null | undefined;
	} = $props();

	let pendingAction = $state<PowerAction | null>(null); // action awaiting confirmation
	let sending = $state(false); // request in flight (dialog open)
	let phase = $state<'idle' | 'poweroff' | 'reboot'>('idle');
	let error = $state<string | null>(null); // shown here only without onError

	// While anything here is on screen, the capture key must not fire behind it.
	$effect(() => {
		if (pendingAction === null && error === null && phase === 'idle') return;
		return holdPowerControlOpen();
	});

	// While a restart is awaited, the banner for a unit that is not answering
	// stays away: the overlay below says the unit is restarting.
	$effect(() => {
		if (phase !== 'reboot') return;
		return holdRestartAwaited();
	});

	let confirmTitle = $derived(
		pendingAction === 'reboot' ? $m.config_confirm_reboot_title : $m.config_confirm_shutdown_title
	);
	let confirmDesc = $derived(
		pendingAction === 'reboot' ? $m.config_confirm_reboot_desc : $m.config_confirm_shutdown_desc
	);

	function report(message: string | null) {
		if (onError) onError(message);
		else error = message;
	}

	export function ask(action: PowerAction) {
		if (sending || phase !== 'idle') return;
		report(null);
		pendingAction = action;
	}

	function cancel() {
		if (sending) return; // an order already sent cannot be cancelled
		pendingAction = null;
	}

	async function confirm() {
		const action = pendingAction;
		if (!action || sending) return;
		report(null);
		// The dialog stays open with its buttons disabled while the request is
		// in flight. The blocking state appears only once the backend confirms
		// (200) — a 501/401 must not block the page.
		sending = true;
		try {
			await systemApi.powerControl(action);
			phase = action;
			if (action === 'reboot') pollForRecovery();
		} catch (e: unknown) {
			report(powerErrorText(e));
		} finally {
			sending = false;
			pendingAction = null;
		}
	}

	// A power order the unit refused: unavailable here (501), the session
	// over (401), a copy to a USB drive running (409 usb_copy_running), or
	// the error's own message.
	function powerErrorText(e: unknown): string {
		if (e instanceof PowerControlError && e.status === 501) return $m.config_err_power_unavailable;
		if (e instanceof PowerControlError && e.code === 'usb_copy_running')
			return $m.camera_kind_refused_usb_copy_running;
		if (e instanceof PowerControlError && e.status === 401) return $m.config_err_session_expired;
		return (e instanceof Error ? e.message : null) || $m.config_err_operation;
	}

	// A restart another request started (the camera kind's PUT or DELETE
	// answering `restarting`): the same blocking state and wait as a reboot.
	export function awaitRestart() {
		if (phase !== 'idle') return;
		pendingAction = null;
		phase = 'reboot';
		pollForRecovery();
	}

	// After a reboot the backend goes down and comes back. Once /health
	// responds again, the app is reloaded to start from a clean session.
	async function pollForRecovery() {
		// Gives the backend time to start shutting down before polling.
		await new Promise((r) => setTimeout(r, 8000));
		while (phase === 'reboot') {
			try {
				await healthApi.check();
				window.location.reload();
				return;
			} catch {
				await new Promise((r) => setTimeout(r, 3000));
			}
		}
	}
</script>

<!-- Styled like the confirmations on the Users page, so that a single tap
     cannot power the unit off. -->
{#if pendingAction}
	<div class="modal-backdrop s-power-control" use:toBody use:dismissible={{ onDismiss: cancel }}>
		<div
			class="modal-card dialog-fit s-power-control"
			role="dialog"
			aria-modal="true"
			aria-labelledby="power-confirm-title"
			use:trapFocus={{ returnTo }}
		>
			<h3 class="confirm-title s-power-control" id="power-confirm-title">{confirmTitle}</h3>
			<p class="confirm-desc s-power-control">{confirmDesc}</p>

			<div class="modal-actions s-power-control">
				<button class="btn-ghost s-power-control" onclick={cancel} disabled={sending}
					>{$m.common_cancel}</button
				>
				{#if pendingAction === 'reboot'}
					<button class="btn-confirm-power s-power-control" onclick={confirm} disabled={sending}>
						{sending ? $m.config_sending : $m.config_confirm_reboot_btn}
					</button>
				{:else}
					<button class="btn-delete s-power-control" onclick={confirm} disabled={sending}>
						{sending ? $m.config_sending : $m.config_confirm_shutdown_btn}
					</button>
				{/if}
			</div>
		</div>
	</div>
{/if}

{#if error}
	<div
		class="modal-backdrop s-power-control"
		use:toBody
		use:dismissible={{ onDismiss: () => (error = null) }}
	>
		<div
			class="modal-card dialog-fit s-power-control"
			role="alertdialog"
			aria-modal="true"
			aria-labelledby="power-error-title"
			aria-describedby="power-error-desc"
			use:trapFocus={{ returnTo }}
		>
			<h3 class="confirm-title s-power-control" id="power-error-title">
				{$m.config_section_power}
			</h3>
			<p class="confirm-desc s-power-control" id="power-error-desc">{error}</p>
			<div class="modal-actions s-power-control">
				<button class="btn-ghost s-power-control" onclick={() => (error = null)}
					>{$m.common_close}</button
				>
			</div>
		</div>
	</div>
{/if}

<!-- Blocking state while the backend shuts down or reboots. No buttons: it
     ends only when the unit powers off (poweroff) or the app reloads itself
     (reboot). -->
{#if phase !== 'idle'}
	<div class="power-overlay s-power-control" use:toBody>
		<div class="power-overlay-card s-power-control" role="status" aria-live="polite">
			<div class="spinner-lg s-power-control"></div>
			{#if phase === 'poweroff'}
				<h3 class="power-overlay-title s-power-control">{$m.config_shutting_down}</h3>
				<p class="power-overlay-desc s-power-control">{$m.config_shutdown_overlay_desc}</p>
			{:else}
				<h3 class="power-overlay-title s-power-control">{$m.config_rebooting}</h3>
				<p class="power-overlay-desc s-power-control">{$m.config_reboot_overlay_desc}</p>
			{/if}
		</div>
	</div>
{/if}
