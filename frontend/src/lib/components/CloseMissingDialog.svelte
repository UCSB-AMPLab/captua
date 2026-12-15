<script lang="ts">
	// The close dialog (NEH-317): an opening or a page that is not there to
	// capture is closed with a reason, through POST /records/{id}/close-missing.
	// The four reasons, details, and what closing does. "Something else" needs
	// the details, as the backend does; the dialog asks for them before
	// sending. The two 409s (not_missing, already_closed) and any other failure
	// are shown in the dialog, which stays open. On success the closed record
	// goes to `onClosed`; the caller takes it off its list or moves the guide on.
	//
	// No record has a folio, so the body names none (close_body).
	//
	// A record that misses one page (missing_side 'left' or 'right') gets the
	// page wording: title, body, the "elsewhere" reason, what closing does,
	// the button and the errors. A placeholder ('both') gets the opening's.
	//
	// It sits above the capture screen's modal, from which it can be opened.
	//
	// The keyboard stays in the dialog (trapFocus): the focus moves in on
	// open, Tab wraps inside, and the focus goes back on close.
	//
	// Version: 0.5.0

	import {
		recordsApi,
		ApiError,
		CLOSED_REASONS,
		type ClosedReason,
		type Record as ApiRecord
	} from '$lib/api';
	import { m } from '$lib/i18n';
	import { dismissible, trapFocus } from '$lib/dialog';

	let {
		record,
		onCancel,
		onClosed
	}: {
		record: Pick<ApiRecord, 'id' | 'missing_side'>;
		onCancel: () => void;
		onClosed: (record: ApiRecord) => void;
	} = $props();

	let reason = $state<ClosedReason>('foliation_skip');
	let note = $state('');
	let sending = $state(false);
	let error = $state<string | null>(null);
	let noteMissing = $state(false);

	// One page, not a whole opening.
	let isPage = $derived(record.missing_side === 'left' || record.missing_side === 'right');

	const reasonLabel = $derived({
		foliation_skip: $m.close_reason_skip,
		leaf_missing_from_volume: $m.close_reason_leaf_missing,
		captured_elsewhere: isPage ? $m.close_page_reason_elsewhere : $m.close_reason_elsewhere,
		other: $m.close_reason_other
	} satisfies { [K in ClosedReason]: string });

	function refusalText(err: unknown): string {
		if (err instanceof ApiError && err.status === 409) {
			const code = (err.detail as { code?: unknown } | undefined)?.code;
			if (code === 'not_missing') return $m.close_err_not_missing;
			if (code === 'already_closed')
				return isPage ? $m.close_page_err_already_closed : $m.close_err_already_closed;
		}
		return isPage ? $m.close_page_err_failed : $m.close_err_failed;
	}

	async function submit() {
		if (sending) return;
		const details = note.trim();
		noteMissing = reason === 'other' && !details;
		if (noteMissing) return;
		sending = true;
		error = null;
		try {
			const closed = await recordsApi.closeMissing(record.id, { reason, note: details || null });
			onClosed(closed);
		} catch (err) {
			// The backend's English text goes to the console only.
			console.error('[CloseMissingDialog] Error closing the record:', err);
			error = refusalText(err);
		} finally {
			sending = false;
		}
	}

	function cancel() {
		if (sending) return;
		onCancel();
	}
</script>

<div
	class="cm-backdrop s-close-missing-dialog"
	use:dismissible={{ onDismiss: cancel, escape: !sending }}
>
	<div
		class="cm-card dialog-fit s-close-missing-dialog"
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		use:trapFocus
		aria-labelledby="cm-title"
	>
		<div class="cm-head s-close-missing-dialog">
			<h2 class="cm-title s-close-missing-dialog" id="cm-title">
				{isPage ? $m.close_page_title : $m.close_title}
			</h2>
			<p class="cm-body s-close-missing-dialog">{isPage ? $m.close_page_body : $m.close_body}</p>
		</div>

		<fieldset class="cm-reasons s-close-missing-dialog">
			<legend class="cm-legend s-close-missing-dialog">{$m.close_legend}</legend>
			{#each CLOSED_REASONS as r (r)}
				<label class="cm-reason s-close-missing-dialog">
					<input
						class="s-close-missing-dialog"
						type="radio"
						name="cm-reason"
						value={r}
						bind:group={reason}
						disabled={sending}
					/>
					<span class="s-close-missing-dialog">{reasonLabel[r]}</span>
				</label>
			{/each}
		</fieldset>

		<label class="cm-field s-close-missing-dialog">
			<span class="input-label s-close-missing-dialog">{$m.close_details}</span>
			<textarea
				class="input cm-note s-close-missing-dialog"
				class:input-error={noteMissing}
				rows="3"
				bind:value={note}
				disabled={sending}
			></textarea>
		</label>
		{#if noteMissing}
			<p class="cm-hint s-close-missing-dialog" role="alert">{$m.close_note_required}</p>
		{/if}

		<p class="cm-after s-close-missing-dialog">
			{isPage ? $m.close_page_after_note : $m.close_after_note}
		</p>

		{#if error}
			<div class="cm-error s-close-missing-dialog" role="alert" aria-live="polite">{error}</div>
		{/if}

		<div class="cm-actions s-close-missing-dialog">
			<button class="btn btn-ghost s-close-missing-dialog" onclick={cancel} disabled={sending}
				>{$m.close_back}</button
			>
			<button class="btn btn-primary s-close-missing-dialog" onclick={submit} disabled={sending}
				>{isPage ? $m.close_page_submit : $m.close_submit}</button
			>
		</div>
	</div>
</div>
