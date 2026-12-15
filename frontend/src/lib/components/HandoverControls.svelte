<script lang="ts">
	// ============================================================================
	// Handover controls (NEH-260): "Enviar a revisión" and "Retirar de revisión"
	// in a volume's top bar, with their confirmation and refusal dialogs and the
	// notice that reports the result.
	//
	// Shown to operators and admins only; the backend refuses both calls to
	// anyone else (allow_contributor in volumes.py).
	//
	// A volume with any record pending a retake cannot be handed over (0.2.0):
	// the backend refuses the promotion with a 409 `recaptures_pending`. Its
	// pending counts the rejected records and those prepared for retake, which
	// the records do not show, so the page passes `pending` from the recapture
	// summary; without it, the rejected records are counted. While anything is pending
	// the send button is disabled, says how many retakes are left, and carries
	// a hint underneath.
	//
	// A record that misses a side (0.3.2) is pending, but the backend's promote
	// leaves it captured and sends the others: it locks the send only when no
	// other record is left to send ($lib/handover). The page passes how many
	// of the pending records miss a side (`missingSide`); without it, the
	// captured records that miss a side are counted.
	//
	// Promote also leaves captured a record with no image and no missing side
	// (NEH-463) and answers how many (`left_without_image`). The notice of a
	// send then says how many records Captua did not send and why; when it
	// sent none, that sentence alone.
	//
	// The Overview's "Needs attention" sends one volume's new records from a
	// row (NEH-457) through this same confirmation, refusal and notice. It
	// passes no records, the number promote would send (`toSend`, from GET
	// /volumes/to-send), its own button (`trigger`, given the function
	// that opens the confirmation and whether a send is in flight) in place
	// of the top bar's, and `onNotice`, which takes the notice to draw it
	// outside the row (the row can be gone by then), with how many records
	// were sent when the notice reports a send. Every answered send reaches
	// `onNotice`, the refusal over records that cannot go (which also opens
	// its dialog) included. A refusal then names its records by their
	// fallback titles.
	//
	// After every answer to a send, accepted or refused, `onChanged` is
	// called, so the caller reads again what the send may have changed.
	// `onSending` is told when a send starts (the confirmation) and when it
	// is over (after that re-read and the notice), so a caller with several
	// of these can hold the others meanwhile.
	// ============================================================================
	//
	// Version: 0.5.0

	import { tick, type Snippet } from 'svelte';
	import { volumesApi, type Record } from '$lib/api';
	import { m } from '$lib/i18n';
	import { dismissible, keepTabInButtons } from '$lib/dialog';
	import {
		handoverCounts,
		handoverLock,
		handoverOffer,
		missingSideCount,
		promoteBlockers
	} from '$lib/handover';
	import { recapturesPendingCount } from '$lib/recapture-turn';

	let {
		records,
		volumeId,
		pending = null,
		missingSide = null,
		toSend = null,
		trigger,
		onNotice,
		onSending,
		onChanged
	}: {
		records: Record[];
		volumeId: number;
		// The backend's pending count for the volume, when known.
		pending?: number | null;
		// How many of those miss a side, when known.
		missingSide?: number | null;
		// How many records a send hands over, when the records are not given.
		toSend?: number | null;
		// A button of the caller's in place of the top bar's: open() asks for the confirmation.
		trigger?: Snippet<[open: () => void, busy: boolean]>;
		// Takes the notice instead of drawing it here; `promoted` is set when it reports an accepted send,
		// and `leftWithoutImage` when that send left records with no image captured.
		onNotice?: (notice: {
			kind: 'success' | 'error';
			text: string;
			promoted?: number;
			leftWithoutImage?: number;
		}) => void;
		// True when a send starts, false once it is over, re-read and notice included.
		onSending?: (sending: boolean) => void;
		// Reloads the records; resolves false if the list could not be refreshed.
		onChanged: () => Promise<boolean>;
	} = $props();

	let counts = $derived(handoverCounts(records));
	let sendCount = $derived(toSend ?? counts.captured);
	let offer = $derived(handoverOffer(counts));
	let missingCount = $derived(missingSide ?? missingSideCount(records));
	let pendingCount = $derived(pending ?? counts.rejected + missingCount);
	let lockCount = $derived(handoverLock(pendingCount, missingCount, offer));

	let dialog = $state<'send' | 'take-back' | 'refused' | null>(null);
	let busy = $state(false);
	let blockers = $state<number[]>([]);
	let notice = $state<{ kind: 'success' | 'error'; text: string } | null>(null);
	let noticeTimer: ReturnType<typeof setTimeout> | undefined;

	let controlsEl = $state<HTMLElement | null>(null);
	let cardEl = $state<HTMLElement | null>(null);
	// Where focus was when a dialog opened, to put it back on close.
	let returnTo: HTMLElement | null = null;

	let blockerTitles = $derived(
		blockers.map((id) => records.find((r) => r.id === id)?.title || $m.record_fallback_title(id))
	);

	function showNotice(
		kind: 'success' | 'error',
		text: string,
		promoted?: number,
		leftWithoutImage?: number
	) {
		if (onNotice) {
			onNotice({ kind, text, promoted, leftWithoutImage });
			return;
		}
		clearTimeout(noticeTimer);
		notice = { kind, text };
		// An error stays until it is closed; a success clears itself.
		if (kind === 'success') noticeTimer = setTimeout(() => (notice = null), 6000);
	}

	function openDialog(d: 'send' | 'take-back') {
		returnTo = document.activeElement as HTMLElement | null;
		dialog = d;
	}

	// Back to the control that opened the dialog, or, when an action has
	// removed or disabled it, to the first handover control still enabled.
	async function restoreFocus() {
		await tick();
		const back = returnTo;
		returnTo = null;
		if (back?.isConnected && !(back as HTMLButtonElement).disabled) {
			back.focus();
			return;
		}
		// The bar's other controls (camera, user menu) stay when no handover
		// control is left, for instance after a send that found nothing to send.
		const bar = controlsEl?.parentElement;
		// The notice's close button is left out: the notice can expire.
		const next =
			bar?.querySelector<HTMLButtonElement>('.handover-btn:not(:disabled)') ??
			[...(bar?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? [])].find(
				(b) => !b.closest('.handover-notice')
			);
		next?.focus();
	}

	function closeDialog() {
		if (busy) return;
		dialog = null;
		restoreFocus();
	}

	// After a change the server accepted: report it, unless the records could
	// not be reloaded, in which case the counts on screen may be out of date.
	async function reportChange(text: string, promoted?: number, leftWithoutImage?: number) {
		const fresh = await onChanged();
		showNotice(
			fresh ? 'success' : 'error',
			fresh ? text : $m.vol_records_reload_error,
			promoted,
			leftWithoutImage
		);
	}

	// The notice of an accepted send: how many were sent, and how many records
	// with no image Captua did not send; that sentence alone when none was sent.
	function sentText(promoted: number, leftWithoutImage: number): string {
		const left = leftWithoutImage > 0 ? $m.vol_handover_left_without_image(leftWithoutImage) : '';
		if (promoted > 0)
			return left ? `${$m.vol_handover_sent(promoted)} ${left}` : $m.vol_handover_sent(promoted);
		return left || $m.vol_handover_nothing_to_send;
	}

	async function confirmSend() {
		busy = true;
		onSending?.(true);
		try {
			const { promoted, left_without_image: left = 0 } = await volumesApi.promote(volumeId);
			dialog = null;
			await reportChange(sentText(promoted, left), promoted, left);
		} catch (err) {
			const ids = promoteBlockers(err);
			if (ids) {
				// Reload first so the titles in the refusal are the current ones.
				await onChanged();
				// A caller that draws its own result line gets the refusal too, so
				// the line does not keep an earlier result; the dialog is shown as well.
				onNotice?.({ kind: 'error', text: $m.vol_handover_refused_body(ids.length) });
				blockers = ids;
				dialog = 'refused';
				// The card stays mounted while its contents change, and the button
				// that had focus is gone: put focus back on the card.
				await tick();
				cardEl?.focus();
			} else {
				dialog = null;
				const pending = recapturesPendingCount(err);
				if (pending !== null) {
					// The records on screen were out of date: reload, so the button
					// says what the backend said.
					await onChanged();
					showNotice('error', $m.err_recaptures_pending(pending));
				} else {
					// Whatever the answer was, the records may have changed meanwhile.
					await onChanged();
					showNotice('error', $m.vol_handover_send_error);
				}
			}
		} finally {
			busy = false;
			if (dialog === null) restoreFocus();
			onSending?.(false);
		}
	}

	async function confirmTakeBack() {
		busy = true;
		try {
			const { taken_back } = await volumesApi.takeBack(volumeId);
			dialog = null;
			await reportChange(
				taken_back > 0 ? $m.vol_takeback_done(taken_back) : $m.vol_takeback_nothing
			);
		} catch {
			dialog = null;
			showNotice('error', $m.vol_takeback_error);
		} finally {
			busy = false;
			if (dialog === null) restoreFocus();
		}
	}

	// Keep Tab inside the dialog: aria-modal tells assistive technology the
	// rest of the page is inert, but it does not stop the focus leaving.
	function handleKeydown(e: KeyboardEvent) {
		if (dialog && cardEl) keepTabInButtons(e, cardEl);
	}

	function focusOnOpen(node: HTMLElement) {
		node.focus();
	}
</script>

<svelte:window onkeydown={handleKeydown} />

<span class="handover-controls s-handover-controls" bind:this={controlsEl}>
	{#if trigger}
		{@render trigger(() => openDialog('send'), busy)}
	{:else}
		{#if offer.takeBack}
			<button
				class="btn btn-ghost handover-btn s-handover-controls"
				disabled={busy}
				onclick={() => openDialog('take-back')}
			>
				{$m.vol_handover_take_back}
			</button>
		{/if}
		{#if lockCount > 0}
			<span class="handover-blocked s-handover-controls">
				<button
					class="btn btn-primary handover-btn s-handover-controls"
					data-tour="entregar"
					disabled
					aria-describedby="handover-hint"
				>
					<span
						class="material-symbols-outlined s-handover-controls"
						style="font-size:16px"
						aria-hidden="true">lock</span
					>
					{$m.vol_handover_disabled(lockCount)}
				</button>
				<span id="handover-hint" class="handover-hint s-handover-controls"
					>{$m.vol_handover_hint}</span
				>
			</span>
		{:else if offer.send}
			<button
				class="btn btn-primary handover-btn s-handover-controls"
				data-tour="entregar"
				disabled={busy}
				onclick={() => openDialog('send')}
			>
				{offer.send === 'new' ? $m.vol_handover_send_new(sendCount) : $m.vol_handover_send}
			</button>
		{/if}
	{/if}
</span>

{#if dialog}
	<div
		class="handover-backdrop s-handover-controls"
		use:dismissible={{ onDismiss: closeDialog, escape: !busy, backdrop: !busy }}
	>
		<div
			class="handover-card dialog-fit s-handover-controls"
			role="dialog"
			aria-modal="true"
			aria-labelledby="handover-title"
			tabindex="-1"
			bind:this={cardEl}
			use:focusOnOpen
		>
			{#if dialog === 'send'}
				<h3 id="handover-title" class="handover-title s-handover-controls">
					{$m.vol_handover_confirm_title}
				</h3>
				<p class="handover-body s-handover-controls">{$m.vol_handover_confirm_body(sendCount)}</p>
				<p class="handover-body s-handover-controls">{$m.vol_handover_confirm_keep}</p>
				<p class="handover-body s-handover-controls">{$m.vol_handover_confirm_undo(sendCount)}</p>
				<div class="handover-actions s-handover-controls">
					<button class="btn btn-ghost s-handover-controls" disabled={busy} onclick={closeDialog}
						>{$m.common_cancel}</button
					>
					<button class="btn btn-primary s-handover-controls" disabled={busy} onclick={confirmSend}
						>{$m.vol_handover_confirm_submit}</button
					>
				</div>
			{:else if dialog === 'take-back'}
				<h3 id="handover-title" class="handover-title s-handover-controls">
					{$m.vol_takeback_confirm_title}
				</h3>
				<p class="handover-body s-handover-controls">
					{$m.vol_takeback_confirm_body(counts.inReview)}
				</p>
				{#if counts.approved + counts.rejected > 0}
					<p class="handover-body s-handover-controls">
						{$m.vol_takeback_confirm_kept(counts.approved, counts.rejected)}
					</p>
				{/if}
				<div class="handover-actions s-handover-controls">
					<button class="btn btn-ghost s-handover-controls" disabled={busy} onclick={closeDialog}
						>{$m.common_cancel}</button
					>
					<button
						class="btn btn-primary s-handover-controls"
						disabled={busy}
						onclick={confirmTakeBack}>{$m.vol_takeback_confirm_submit}</button
					>
				</div>
			{:else if dialog === 'refused'}
				<h3 id="handover-title" class="handover-title s-handover-controls">
					{$m.vol_handover_refused_title}
				</h3>
				<p class="handover-body s-handover-controls">
					{$m.vol_handover_refused_body(blockers.length)}
				</p>
				<ul class="handover-blockers s-handover-controls">
					{#each blockerTitles as title, i (i)}
						<li class="s-handover-controls">{title}</li>
					{/each}
				</ul>
				<p class="handover-body handover-muted s-handover-controls">
					{$m.vol_handover_refused_unchanged}
				</p>
				<div class="handover-actions s-handover-controls">
					<button class="btn btn-ghost s-handover-controls" onclick={closeDialog}
						>{$m.common_close}</button
					>
				</div>
			{/if}
		</div>
	</div>
{/if}

{#if notice}
	<!-- The live region is the message alone, so a screen reader does not
       read the icon's ligature name or the close button with it. -->
	<div class="handover-notice {notice.kind} s-handover-controls">
		<span class="material-symbols-outlined s-handover-controls" aria-hidden="true"
			>{notice.kind === 'error' ? 'error' : 'check_circle'}</span
		>
		<span
			class="handover-notice-text s-handover-controls"
			role={notice.kind === 'error' ? 'alert' : 'status'}>{notice.text}</span
		>
		<button
			class="handover-notice-close s-handover-controls"
			onclick={() => (notice = null)}
			aria-label={$m.common_close}
		>
			<span class="material-symbols-outlined s-handover-controls" aria-hidden="true">close</span>
		</button>
	</div>
{/if}
