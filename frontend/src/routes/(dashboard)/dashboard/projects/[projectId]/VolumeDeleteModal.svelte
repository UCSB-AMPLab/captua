<script lang="ts">
	// The delete dialog of a volume, for the project page and Volúmenes
	// (NEH-313), as the project page had it: it counts the volume's records
	// when it opens; a volume with records needs a target among `moveTargets`
	// (the project page's volumes, or every volume on Volúmenes), and its
	// records are moved there first; a
	// volume that reserves its stem cannot be deleted, and the dialog says why;
	// sub-volumes block the delete. The testing account's delete removes a
	// testing volume whole, whatever it holds: one confirmation line, no stem
	// refusal, no target, and no move. The backend's English goes to the console
	// only. `onChanged` reloads the page's list; `onClose` closes the dialog.
	//
	// Version: 0.5.0
	import { onMount, untrack } from 'svelte';
	import { m } from '$lib/i18n';
	import { authStore } from '$lib/stores/auth';
	import { volumesApi, recordsApi, type Volume } from '$lib/api';
	import { deleteRefused, stemConflict } from '$lib/volume-stem';
	import { isNotEmptyRefusal, notEmptyCounts, volumeDeleteErrorText } from '$lib/volume-errors';
	import { dismissible } from '$lib/dialog';
	import { inTestingSpace } from '$lib/unit-mode';

	let {
		volume,
		moveTargets,
		onClose,
		onChanged
	}: {
		volume: Volume;
		moveTargets: Volume[];
		onClose: () => void;
		onChanged: () => void | Promise<void>;
	} = $props();

	let deletingCol = $state<Volume>(untrack(() => volume));
	let deleteColRecordCount = $state(0);
	let deleteMoveColTarget = $state<number | ''>('');
	let isDeletingCol = $state(false);
	let deleteColError = $state('');
	let isLoadingDeleteColInfo = $state(true);
	// Set when the backend refused the delete because the volume still holds
	// sub-volumes. This dialog cannot move those, so it offers no target, the
	// delete stays disabled, and records are never moved.
	let deleteBlockedBySubvolumes = $state(false);
	// The testing account's delete removes the volume whole: the backend takes
	// no move target, and a reserved stem does not refuse it.
	const testing = $derived(inTestingSpace($authStore.user?.role));
	const stemRefused = $derived(!testing && deleteRefused(deletingCol));

	onMount(async () => {
		if (untrack(() => testing)) {
			isLoadingDeleteColInfo = false;
			return;
		}
		try {
			deleteColRecordCount = await recordsApi.count({ volume_id: deletingCol.id });
		} catch (err) {
			console.error('[VolumeDelete] Error fetching volume info:', err);
		} finally {
			isLoadingDeleteColInfo = false;
		}
	});

	async function executeDeleteCol() {
		if (stemRefused || deleteBlockedBySubvolumes) return;
		isDeletingCol = true;
		deleteColError = '';
		try {
			if (deleteMoveColTarget !== '' && !(await moveRecordsFirst())) return;
			await volumesApi.delete(deletingCol.id);
			await onChanged();
			onClose();
		} catch (err) {
			await showDeleteFailure(err);
			isDeletingCol = false;
		}
	}

	/**
	 * Moves the records to the chosen volume before the delete. The list may
	 * be older than the volume's last capture. Moving the records out of a
	 * volume the backend then refuses to delete would leave them moved and the
	 * volume still there, so the volume is read again first and the move is
	 * skipped once it reserves its stem: false, and nothing is deleted.
	 */
	async function moveRecordsFirst(): Promise<boolean> {
		const fresh = await volumesApi.get(deletingCol.id);
		if (deleteRefused(fresh)) {
			deletingCol = fresh;
			isDeletingCol = false;
			await onChanged();
			return false;
		}
		await volumesApi.moveRecords(deletingCol.id, Number(deleteMoveColTarget));
		return true;
	}

	// The backend's English text goes to the console only.
	function deleteErrorText(err: unknown): string {
		return volumeDeleteErrorText(err, $m, $authStore.user?.role);
	}

	async function showDeleteFailure(err: unknown) {
		if (testing) {
			deleteColError = deleteErrorText(err);
			console.error('[VolumeDelete] Error deleting volume:', err);
		} else if (stemConflict(err) === 'stem_reserved') {
			// The backend refused: the modal switches to the reserved notice,
			// which says why, and the delete stays disabled.
			deletingCol = { ...deletingCol, stem_reserved: true };
			await onChanged();
		} else if (isNotEmptyRefusal(err)) {
			console.error('[VolumeDelete] Error deleting volume:', err);
			await showNotEmpty(err);
		} else {
			deleteColError = deleteErrorText(err);
			console.error('[VolumeDelete] Error deleting volume:', err);
		}
	}

	// The backend refused to delete a volume that still holds something.
	async function showNotEmpty(err: unknown) {
		const counts = notEmptyCounts(err);
		if (counts && counts.subVolumes > 0) {
			// Sub-volumes block the delete, with or without records: moving
			// the records would not be enough, so no target is offered.
			deleteBlockedBySubvolumes = true;
			deleteMoveColTarget = '';
			deleteColError = $m.pd_err_delete_has_subvolumes;
		} else if (deleteMoveColTarget === '') {
			// The modal opened believing the volume was empty, and it is not.
			// The count is read again so the target select appears here.
			try {
				deleteColRecordCount = await recordsApi.count({ volume_id: deletingCol.id });
			} catch (countErr) {
				console.error('[VolumeDelete] Error fetching volume info:', countErr);
			}
			// The count could not be read, or the records left meanwhile.
			if (deleteColRecordCount === 0) deleteColError = deleteErrorText(err);
		} else {
			deleteColError = deleteErrorText(err);
		}
	}
</script>

<div
	class="modal-backdrop s-routes-dashboard-projects-project-id-volume-delete-modal"
	use:dismissible={{ onDismiss: onClose, escape: !isDeletingCol, backdrop: !isDeletingCol }}
>
	<div
		class="modal-card delete-modal-card dialog-fit s-routes-dashboard-projects-project-id-volume-delete-modal"
		role="dialog"
		aria-modal="true"
	>
		<div class="modal-header s-routes-dashboard-projects-project-id-volume-delete-modal">
			<div class="s-routes-dashboard-projects-project-id-volume-delete-modal">
				<h3 class="modal-title s-routes-dashboard-projects-project-id-volume-delete-modal">
					{$m.pd_delete_volume_title}
				</h3>
				<p class="modal-subtitle s-routes-dashboard-projects-project-id-volume-delete-modal">
					{deletingCol.name}
				</p>
			</div>
			<button
				class="modal-close s-routes-dashboard-projects-project-id-volume-delete-modal"
				onclick={onClose}
			>
				<svg
					class="s-routes-dashboard-projects-project-id-volume-delete-modal"
					width="18"
					height="18"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
				>
					<line
						class="s-routes-dashboard-projects-project-id-volume-delete-modal"
						x1="18"
						y1="6"
						x2="6"
						y2="18"
					/><line
						class="s-routes-dashboard-projects-project-id-volume-delete-modal"
						x1="6"
						y1="6"
						x2="18"
						y2="18"
					/>
				</svg>
			</button>
		</div>

		{#if stemRefused}
			<!-- The backend refuses this delete (409); nothing is moved first. -->
			<div
				class="delete-warning s-routes-dashboard-projects-project-id-volume-delete-modal"
				role="note"
			>
				<div class="delete-warning-icon s-routes-dashboard-projects-project-id-volume-delete-modal">
					<span
						class="material-symbols-outlined icon-md s-routes-dashboard-projects-project-id-volume-delete-modal"
						>lock</span
					>
				</div>
				<p class="delete-warning-body s-routes-dashboard-projects-project-id-volume-delete-modal">
					{$m.pd_delete_stem_reserved}
				</p>
			</div>
		{:else if testing}
			<p class="delete-confirm-text s-routes-dashboard-projects-project-id-volume-delete-modal">
				{$m.testing_delete_volume_confirm}
			</p>
		{:else if deleteBlockedBySubvolumes}
			<!-- No target select: the error below says why the delete is refused. -->
		{:else if isLoadingDeleteColInfo}
			<div class="delete-loading s-routes-dashboard-projects-project-id-volume-delete-modal">
				<div class="spinner s-routes-dashboard-projects-project-id-volume-delete-modal"></div>
				{$m.pd_delete_loading}
			</div>
		{:else if deleteColRecordCount > 0}
			<div class="delete-warning s-routes-dashboard-projects-project-id-volume-delete-modal">
				<div class="delete-warning-icon s-routes-dashboard-projects-project-id-volume-delete-modal">
					<span
						class="material-symbols-outlined icon-md s-routes-dashboard-projects-project-id-volume-delete-modal"
						>warning</span
					>
				</div>
				<div class="s-routes-dashboard-projects-project-id-volume-delete-modal">
					<p
						class="delete-warning-title s-routes-dashboard-projects-project-id-volume-delete-modal"
					>
						{$m.pd_col_not_empty}
					</p>
					<p class="delete-warning-body s-routes-dashboard-projects-project-id-volume-delete-modal">
						{$m.proj_contains_pre}<strong
							class="s-routes-dashboard-projects-project-id-volume-delete-modal"
							>{$m.pd_records_count(deleteColRecordCount)}</strong
						>.
						{$m.pd_delete_warning}
					</p>
				</div>
			</div>

			<div class="delete-move-section s-routes-dashboard-projects-project-id-volume-delete-modal">
				<!-- The backend refuses to delete a volume that still has records,
             so a target is required and the empty option is a placeholder. -->
				<label
					class="field-label s-routes-dashboard-projects-project-id-volume-delete-modal"
					for="delete-move-target">{$m.pd_move_label}</label
				>
				<select
					id="delete-move-target"
					class="field-input s-routes-dashboard-projects-project-id-volume-delete-modal"
					bind:value={deleteMoveColTarget}
					required
					aria-required="true"
				>
					<option
						class="s-routes-dashboard-projects-project-id-volume-delete-modal"
						value=""
						disabled>{$m.pd_move_none}</option
					>
					{#each moveTargets.filter((c) => c.id !== deletingCol.id) as c (c.id)}
						<option class="s-routes-dashboard-projects-project-id-volume-delete-modal" value={c.id}
							>{c.name}</option
						>
					{/each}
				</select>
				{#if deleteMoveColTarget === ''}
					<p class="delete-move-hint s-routes-dashboard-projects-project-id-volume-delete-modal">
						{$m.pd_move_hint_none}
					</p>
				{:else}
					<p class="delete-move-hint s-routes-dashboard-projects-project-id-volume-delete-modal">
						{$m.pd_move_hint_selected}
					</p>
				{/if}
			</div>
		{:else}
			<p class="delete-confirm-text s-routes-dashboard-projects-project-id-volume-delete-modal">
				{$m.pd_delete_confirm_pre}<strong
					class="s-routes-dashboard-projects-project-id-volume-delete-modal"
					>"{deletingCol.name}"</strong
				>? {$m.common_irreversible}
			</p>
		{/if}

		{#if deleteColError}
			<div class="create-error s-routes-dashboard-projects-project-id-volume-delete-modal">
				<svg
					class="s-routes-dashboard-projects-project-id-volume-delete-modal"
					width="14"
					height="14"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					style="flex-shrink:0"
				>
					<circle
						class="s-routes-dashboard-projects-project-id-volume-delete-modal"
						cx="12"
						cy="12"
						r="10"
					/><line
						class="s-routes-dashboard-projects-project-id-volume-delete-modal"
						x1="4.93"
						y1="4.93"
						x2="19.07"
						y2="19.07"
					/>
				</svg>
				{deleteColError}
			</div>
		{/if}

		<div class="modal-actions s-routes-dashboard-projects-project-id-volume-delete-modal">
			<button
				class="btn-ghost s-routes-dashboard-projects-project-id-volume-delete-modal"
				onclick={onClose}
				disabled={isDeletingCol}>{$m.common_cancel}</button
			>
			<button
				class="btn-danger s-routes-dashboard-projects-project-id-volume-delete-modal"
				onclick={executeDeleteCol}
				disabled={isDeletingCol ||
					isLoadingDeleteColInfo ||
					stemRefused ||
					deleteBlockedBySubvolumes ||
					(!testing && deleteColRecordCount > 0 && deleteMoveColTarget === '')}
			>
				<span
					class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volume-delete-modal"
					>delete</span
				>
				{isDeletingCol
					? $m.common_deleting
					: deleteMoveColTarget !== ''
						? $m.proj_move_and_delete
						: $m.pd_delete_volume_title}
			</button>
		</div>
	</div>
</div>
