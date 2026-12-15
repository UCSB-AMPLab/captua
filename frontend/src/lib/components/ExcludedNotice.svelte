<script lang="ts">
	// What it means that Fisqua excluded a record (contract 1.6): it is not a
	// page of the volume, and no retake is asked for. When Fisqua's latest
	// exclusion of the record carries a reason, the reason follows. The reason
	// is on the history row of that change, so it is read from GET
	// /volumes/{id}/status-changes, and only for an excluded record. If the
	// history cannot be read, the notice shows without the reason.
	//
	// Version: 0.5.0

	import { volumesApi, type Record } from '$lib/api';
	import { m } from '$lib/i18n';
	import { exclusionNote } from '$lib/excluded';

	let { record }: { record: Pick<Record, 'id' | 'status' | 'volume_id'> } = $props();

	let excluded = $derived(record.status === 'excluded');

	// The note read for `forId`; a note read for another record is not shown.
	let loaded = $state<{ forId: number; note: string | null }>({ forId: 0, note: null });
	let note = $derived(loaded.forId === record.id ? loaded.note : null);
	let seq = 0;

	$effect(() => {
		const id = record.id;
		const volumeId = record.volume_id;
		if (!excluded || volumeId == null) return;
		const mine = ++seq;
		volumesApi.statusChanges(volumeId).then(
			(changes) => {
				if (mine === seq) loaded = { forId: id, note: exclusionNote(changes, id) };
			},
			(err) => {
				console.error('[ExcludedNotice] Error loading the status history:', err);
			}
		);
	});
</script>

{#if excluded}
	<div class="excluded-notice s-excluded-notice" role="note">
		<p class="excluded-hint s-excluded-notice">{$m.status_excluded_hint}</p>
		{#if note}
			<p class="excluded-note s-excluded-notice">
				<span class="excluded-note-label s-excluded-notice">{$m.excluded_note_label}</span>
				<span class="s-excluded-notice">{note}</span>
			</p>
		{/if}
	</div>
{/if}
