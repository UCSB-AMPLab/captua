<script lang="ts">
	// The mark dialog (NEH-317, Insert.dc.html): marks openings never captured
	// after a record of the volume, through POST
	// /volumes/{id}/records/missing-opening. It names the record by its
	// sequence `n`, as no record has a folio (mark_body(n)). It asks how many
	// openings are missing: not known (count null, which the backend takes as
	// one; the operator adds the others from the capture screen), one, or more
	// than one with a count kept within 2 and 50; what should be there; and a
	// note for the operator. Empty fields are sent as null. A refusal is shown in
	// the dialog, which stays open; on success `onMarked` reloads the grid.
	//
	// The keyboard stays in the dialog (trapFocus): the focus moves in on
	// open, Tab wraps inside, and the focus goes back on close.
	//
	// Version: 0.5.0

	import { volumesApi, type Record as ApiRecord } from '$lib/api';
	import { m } from '$lib/i18n';
	import { dismissible, trapFocus } from '$lib/dialog';

	let {
		volumeId,
		afterRecord,
		n,
		onCancel,
		onMarked
	}: {
		volumeId: number;
		afterRecord: Pick<ApiRecord, 'id'>;
		// The record's sequence, as the grid shows it.
		n: number;
		onCancel: () => void;
		onMarked: () => void;
	} = $props();

	const MIN_MORE = 2;
	const MAX_COUNT = 50;

	let howMany = $state<'unknown' | 'one' | 'more'>('unknown');
	let more = $state<number>(MIN_MORE);
	let expected = $state('');
	let note = $state('');
	let sending = $state(false);
	let error = $state<string | null>(null);

	function count(): number | null {
		if (howMany === 'unknown') return null;
		if (howMany === 'one') return 1;
		const value = Math.round(Number(more));
		if (!Number.isFinite(value)) return MIN_MORE;
		return Math.min(MAX_COUNT, Math.max(MIN_MORE, value));
	}

	async function submit() {
		if (sending) return;
		sending = true;
		error = null;
		try {
			await volumesApi.markMissingOpenings(volumeId, {
				afterRecordId: afterRecord.id,
				count: count(),
				expected: expected.trim() || null,
				note: note.trim() || null
			});
			onMarked();
		} catch (err) {
			// The backend's English text goes to the console only.
			console.error('[MarkMissingDialog] Error marking openings missing:', err);
			error = $m.mark_error;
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
	class="mm-backdrop s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
	use:dismissible={{ onDismiss: cancel, escape: !sending }}
>
	<div
		class="mm-card dialog-fit s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		use:trapFocus
		aria-labelledby="mm-title"
	>
		<div
			class="mm-head s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
		>
			<h2
				class="mm-title s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
				id="mm-title"
			>
				{$m.mark_title}
			</h2>
			<p
				class="mm-body s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
			>
				{$m.mark_body(n)}
			</p>
		</div>

		<fieldset
			class="mm-count s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
		>
			<legend
				class="mm-legend s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
				>{$m.mark_count_legend}</legend
			>
			<label
				class="mm-option s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
			>
				<input
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
					type="radio"
					name="mm-count"
					value="unknown"
					bind:group={howMany}
					disabled={sending}
				/>
				<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
					>{$m.mark_count_unknown}</span
				>
			</label>
			<label
				class="mm-option s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
			>
				<input
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
					type="radio"
					name="mm-count"
					value="one"
					bind:group={howMany}
					disabled={sending}
				/>
				<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
					>{$m.mark_count_one}</span
				>
			</label>
			<div
				class="mm-option s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
			>
				<label
					class="mm-more s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
				>
					<input
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
						type="radio"
						name="mm-count"
						value="more"
						bind:group={howMany}
						disabled={sending}
					/>
					<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
						>{$m.mark_count_more}</span
					>
				</label>
				<input
					class="input mm-number s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
					type="number"
					min={MIN_MORE}
					max={MAX_COUNT}
					step="1"
					bind:value={more}
					aria-label={$m.mark_count_number_aria}
					disabled={sending || howMany !== 'more'}
				/>
			</div>
		</fieldset>

		<label
			class="mm-field s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
		>
			<span
				class="input-label s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
				>{$m.mark_expected}</span
			>
			<input
				class="input s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
				type="text"
				bind:value={expected}
				disabled={sending}
			/>
		</label>

		<label
			class="mm-field s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
		>
			<span
				class="input-label s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
				>{$m.mark_note}</span
			>
			<textarea
				class="input mm-note s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
				rows="3"
				bind:value={note}
				disabled={sending}
			></textarea>
		</label>

		{#if error}
			<div
				class="mm-error s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
				role="alert"
				aria-live="polite"
			>
				{error}
			</div>
		{/if}

		<div
			class="mm-actions s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
		>
			<button
				class="btn btn-ghost s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
				onclick={cancel}
				disabled={sending}>{$m.mark_cancel}</button
			>
			<button
				class="btn btn-primary s-routes-dashboard-projects-project-id-volumes-volume-id-mark-missing-dialog"
				onclick={submit}
				disabled={sending}>{$m.mark_submit}</button
			>
		</div>
	</div>
</div>
