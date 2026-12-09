<script lang="ts">
	// Left sidebar of the spread view: a strip of three icons, each of which opens
	// or closes a panel. The panel starts closed.
	//
	//   'info'     — per-image details of the current record
	//   'edit'     — rotation and the brightness/contrast/saturation preview sliders
	//   'comments' — annotations (error marks and notes) and the review actions
	//                (NEH-209), all in one panel with no modals so that approving
	//                or rejecting does not send the reviewer's eyes elsewhere on
	//                the screen. Reject and Approve stay visible after a decision
	//                so a mistake can be undone, behind a confirmation popup.
	//
	// Annotations are stored in the backend (`recordsApi.*Annotation*`), scoped to
	// the current record, and reloaded whenever the current record's id changes.
	//
	// A record Fisqua excluded (contract 1.6) takes no review here: only a later
	// Fisqua decision moves it, so Reject and Approve stay disabled and the
	// review section says what the exclusion means.
	//
	// Version: 0.5.0

	import type { Record, RecordImage, RecordAnnotation, PredefinedRejectionReason } from '$lib/api';
	import { recordsApi, ApiError } from '$lib/api';
	import { canCapture, canReview as reviews, takesPartInWorkflow } from '$lib/unit-mode';
	import { m, locale } from '$lib/i18n';
	import { formatApiDate } from '$lib/format-date';
	import { formatCount } from '$lib/format-count';
	import { formatBytes } from '$lib/format-bytes';
	import { REJECTION_REASONS, rejectionReasonText } from '$lib/rejectionReasons';
	import {
		REJECTION_COMMENT_MAX_LENGTH,
		isCommentTooLong,
		showsCommentCount
	} from '$lib/rejection-comment';
	import { dismissible, trapFocus } from '$lib/dialog';
	import ExcludedNotice from '$lib/components/ExcludedNotice.svelte';

	let {
		viewMode: _viewMode,
		currentRecord,
		currentIndex,
		totalRecords,
		userRole = null,
		brightness = $bindable(0),
		contrast = $bindable(0),
		saturation = $bindable(0),
		onRotateLeft,
		onRotateRight,
		onRecordUpdated,
		onRecapture
	}: {
		viewMode: 'list' | 'spread' | 'grid';
		currentRecord: Record | null;
		currentIndex: number;
		totalRecords: number;
		userRole?: string | null;
		// Preview adjustments, -100 to 100. The parent owns them because the viewer
		// needs them too; the panel only moves them. They do not modify the file —
		// they apply as a CSS filter on the image on screen, as rotation does.
		brightness?: number;
		contrast?: number;
		saturation?: number;
		onRotateLeft: () => void;
		onRotateRight: () => void;
		// May be async (`loadRecords` is). `confirmPendingAction` awaits it so that
		// `currentRecord` reflects the new status before the user can click again;
		// otherwise, for a moment `currentRecord.status` still holds the old status,
		// and a quick click on the opposite button computes the wrong confirmation
		// message.
		onRecordUpdated: () => void | Promise<void>;
		onRecapture: (record: Record) => void;
	} = $props();

	const canReview = $derived(reviews(userRole));
	// A retake fires the camera, so only admin/operator may start one, as on
	// /live-preview itself (which redirects a reviewer, NEH-66).
	// The Recapture button follows the capture screen's own rule.
	const canRetake = $derived(canCapture(userRole));
	// The Comments tab (annotations and review): not for the testing account
	// (NEH-391), whose records are never reviewed.
	const showsComments = $derived(takesPartInWorkflow(userRole));

	let activeTab = $state<'info' | 'edit' | 'comments'>('info');

	let isExpanded = $state(false);

	function toggleTab(tab: 'info' | 'edit' | 'comments') {
		if (isExpanded && activeTab === tab) {
			isExpanded = false;
		} else {
			activeTab = tab;
			isExpanded = true;
		}
	}

	let annotations = $state<RecordAnnotation[]>([]);
	let annotationsError = $state<string | null>(null);
	let isSavingAnnotation = $state(false);

	// Error types offered under "Mark error". The ids and colors live in
	// `$lib/rejectionReasons`, with the translated labels and glosses.
	const ERROR_TYPES = $derived(
		REJECTION_REASONS.map((r) => ({ ...r, ...rejectionReasonText($m, r.id) }))
	);

	// The effect below reloads the annotations whenever the active record
	// changes, so one record's annotations are never shown on another. It also
	// clears the "Add note"/"Mark error" state (NEH-209); otherwise a half-written
	// reason or note for one record would carry over to the next.
	// The load below and the saves and deletes made while it is in flight can
	// reach the list in any order: the load can answer after a save committed
	// (the annotation would show twice), before it (it would be lost), or
	// before a delete (it would come back). So the list is merged by id, minus
	// what was deleted meanwhile, and kept in the backend's order, newest
	// first, whatever path each annotation took: firstFlaggedReason reads the
	// oldest from the end.
	function byNewest(a: RecordAnnotation, b: RecordAnnotation): number {
		const t = (b.created_at ?? '').localeCompare(a.created_at ?? '');
		return t !== 0 ? t : b.id - a.id;
	}
	// Annotations deleted, or being deleted, from this panel. Annotation ids
	// are unique across records, so the set is not reset when the record
	// changes: a delete still in flight on a record left and reopened stays
	// out of its reload. A failed delete takes its id back out. Not reactive.
	const deletedIds = new Set<number>();
	function withAnnotation(list: RecordAnnotation[], added: RecordAnnotation): RecordAnnotation[] {
		const rest = list.filter((a) => a.id !== added.id);
		return (deletedIds.has(added.id) ? rest : [...rest, added]).sort(byNewest);
	}
	function mergeLoaded(loaded: RecordAnnotation[], local: RecordAnnotation[]): RecordAnnotation[] {
		const merged = [...local.filter((a) => !loaded.some((l) => l.id === a.id)), ...loaded];
		return merged.filter((a) => !deletedIds.has(a.id)).sort(byNewest);
	}

	// Keyed on the id, not the object: after a free or a restore (NEH-248) the
	// page reloads its records in place and passes a new object for the same
	// record, which must not erase a note or reasons the operator has not saved.
	const currentRecordId = $derived(currentRecord?.id ?? null);

	$effect(() => {
		const recordId = currentRecordId;
		annotations = [];
		annotationsError = null;
		noteText = '';
		selectedReasons = [];
		isReasonCardExpanded = false;
		isNoteCardExpanded = false;
		reviewError = null;
		pendingAction = null;
		if (recordId == null || !showsComments) return;

		let cancelled = false;
		recordsApi
			.getAnnotations(recordId)
			.then((data) => {
				if (!cancelled) annotations = mergeLoaded(data, annotations);
			})
			.catch((err) => {
				if (cancelled) return;
				console.error('[LeftSidebar] Error loading annotations:', err);
				annotationsError = $m.vol_annotation_load_error;
			});

		return () => {
			cancelled = true;
		};
	});

	// "Mark error" and "Add note" are two independent accordions, each with its
	// own "Done" button, and each creates its OWN annotation (only `error_types`,
	// or only `note`) rather than combining into one — by explicit request, the
	// two stay separate. The formal rejection endpoint accepts a single
	// `predefined_reason`, so "Reject" uses the one from the oldest saved error
	// annotation (see `firstFlaggedReason` below), not the live checkbox
	// selection.
	let noteText = $state('');
	let selectedReasons = $state<PredefinedRejectionReason[]>([]);
	let isReasonCardExpanded = $state(false);
	let isNoteCardExpanded = $state(false);

	// A rejected record accepts no more annotations: "Mark error" and "Add note"
	// stay disabled until the record leaves `rejected` — undoing the rejection
	// and a retake both return it to `in_review`. Only `rejected` locks them.
	let annotationsLocked = $derived(currentRecord?.status === 'rejected');

	// Reject/Approve (NEH-209) stay visible after a decision so a mistaken
	// approval or rejection can be undone. A button is disabled when the record
	// already has that status (no approving or rejecting twice), while the record
	// is still `captured`, and, for Reject, while an `other` rejection lacks its
	// note. Each click asks for confirmation first (`pendingAction`).
	let isRejecting = $state(false);
	let isApproving = $state(false);
	let reviewError = $state<string | null>(null);
	let pendingAction = $state<'approve' | 'reject' | null>(null);
	// Shown when the reviewer tries "Reject" before marking at least one error
	// type, so the reason the rejection cannot go ahead is stated.
	let showNoReasonPopup = $state(false);

	function getErrorLabel(id: string) {
		return ERROR_TYPES.find((e) => e.id === id)?.label ?? id;
	}

	function getErrorColor(id: string) {
		return ERROR_TYPES.find((e) => e.id === id)?.color ?? '#666';
	}

	function toggleReason(id: PredefinedRejectionReason) {
		selectedReasons = selectedReasons.includes(id)
			? selectedReasons.filter((r) => r !== id)
			: [...selectedReasons, id];
	}

	// The reason sent on rejection: the first error type of the OLDEST saved
	// annotation that has one (not the chips selected right now, which are
	// cleared on every "Done"). `annotations` is sorted newest first (`byNewest`),
	// so the oldest is the last in the array.
	let firstFlaggedReason: PredefinedRejectionReason | null = $derived.by(() => {
		for (let i = annotations.length - 1; i >= 0; i--) {
			const reason = annotations[i].error_types[0];
			if (reason) return reason as PredefinedRejectionReason;
		}
		return null;
	});

	// The comment sent with a formal rejection, whatever the reason: the note
	// being typed, or else the newest saved note (`annotations` is newest
	// first). A reviewer who saved the note with "Done" has emptied the
	// textarea, and the note still goes with the rejection. The backend
	// refuses `other` without a comment (422).
	let rejectionComment = $derived(
		noteText.trim() || annotations.find((a) => a.note?.trim())?.note?.trim() || undefined
	);

	// A formal rejection for `other` waits for a note; the button stays
	// disabled and a hint says why. Undoing an approval sends no reason.
	let rejectNeedsNote = $derived(
		currentRecord?.status === 'in_review' && firstFlaggedReason === 'other' && !rejectionComment
	);

	// The confirmation message depends on the requested action AND the record's
	// current status: "Reject" on an `approved` record undoes the approval (it is
	// not a formal rejection), and the same in reverse (NEH-209).
	// A `captured` record has not yet been handed over for review: the backend
	// does not allow captured -> approved, and rejection requires `in_review`. So
	// neither action applies, and both buttons stay disabled.
	// An excluded record is not reviewable either: the backend's status routes
	// answer 422 for every move out of 'excluded'.
	let isExcluded = $derived(currentRecord?.status === 'excluded');
	let notReviewable = $derived(currentRecord?.status === 'captured' || isExcluded);

	let pendingActionMessage = $derived.by(() => {
		if (!pendingAction || !currentRecord) return '';
		if (pendingAction === 'approve') {
			return currentRecord.status === 'rejected'
				? $m.vol_review_confirm_undo_reject
				: $m.vol_review_confirm_approve;
		}
		return currentRecord.status === 'approved'
			? $m.vol_review_confirm_undo_approve
			: $m.vol_review_confirm_reject;
	});

	// "Done" under "Mark error": saves the marked error types as their own
	// annotation (no note) and collapses the card.
	async function handleSaveErrors() {
		if (selectedReasons.length === 0 || !currentRecord || isSavingAnnotation) return;
		const recordId = currentRecord.id;
		isSavingAnnotation = true;
		annotationsError = null;
		try {
			const created = await recordsApi.addAnnotation(recordId, {
				error_types: selectedReasons,
				note: undefined
			});
			// If the active record changed while the request was in flight, the load
			// effect has already replaced `annotations` with the new record's; adding
			// it here would show an annotation from the previous record.
			if (currentRecord?.id === recordId) {
				annotations = withAnnotation(annotations, created);
			}
			selectedReasons = [];
			isReasonCardExpanded = false;
		} catch (err) {
			console.error('[LeftSidebar] Error saving the error reason:', err);
			annotationsError = $m.vol_annotation_save_error;
		} finally {
			isSavingAnnotation = false;
		}
	}

	// "Done" under "Add note": saves the note as its own annotation (no error
	// types) and collapses the card.
	async function handleSaveComment() {
		const note = noteText.trim();
		if (!note || !currentRecord || isSavingAnnotation) return;
		const recordId = currentRecord.id;
		isSavingAnnotation = true;
		annotationsError = null;
		try {
			const created = await recordsApi.addAnnotation(recordId, {
				error_types: [],
				note
			});
			if (currentRecord?.id === recordId) {
				annotations = withAnnotation(annotations, created);
			}
			noteText = '';
			isNoteCardExpanded = false;
		} catch (err) {
			console.error('[LeftSidebar] Error saving the note:', err);
			annotationsError = $m.vol_annotation_save_error;
		} finally {
			isSavingAnnotation = false;
		}
	}

	// Asks for confirmation before rejecting (or undoing an approval). A formal
	// rejection (from `in_review`) requires at least one saved error annotation;
	// without one, a popup says so instead of the confirmation (undoing an
	// approval does not need one).
	function requestReject() {
		if (
			!currentRecord ||
			notReviewable ||
			currentRecord.status === 'rejected' ||
			isRejecting ||
			rejectNeedsNote
		)
			return;
		if (currentRecord.status === 'in_review' && firstFlaggedReason === null) {
			showNoReasonPopup = true;
			return;
		}
		pendingAction = 'reject';
	}

	function closeNoReasonPopup() {
		showNoReasonPopup = false;
	}

	// Asks for confirmation before approving (or undoing a rejection).
	function requestApprove() {
		if (!currentRecord || notReviewable || currentRecord.status === 'approved' || isApproving)
			return;
		pendingAction = 'approve';
	}

	function cancelPendingAction() {
		pendingAction = null;
	}

	// Runs the action confirmed in the popup. If the record already has the
	// "opposite" status (approved when rejecting, rejected when approving), the
	// action is an undo: the record returns to `in_review` with no reason and no
	// rejection audit, instead of the formal action (NEH-209).
	async function confirmPendingAction() {
		if (!currentRecord || !pendingAction) return;
		const recordId = currentRecord.id;
		const status = currentRecord.status;
		reviewError = null;

		if (pendingAction === 'approve') await approve(recordId, status);
		else await reject(recordId, status);
		pendingAction = null;
	}

	// Approves the record, or returns a rejected one to review.
	async function approve(recordId: number, status: Record['status']) {
		isApproving = true;
		try {
			await recordsApi.updateStatus(recordId, status === 'rejected' ? 'in_review' : 'approved');
			// Await the refresh (it may be async) before clearing `isApproving`;
			// otherwise, for a moment `currentRecord.status` still holds the old
			// status while the buttons are enabled again, and a quick click on the
			// opposite button would compute the wrong confirmation message (or
			// action).
			await onRecordUpdated();
		} catch (err) {
			console.error('[LeftSidebar] Error approving the record:', err);
			reviewError = $m.vol_review_approve_error;
		} finally {
			isApproving = false;
		}
	}

	// Rejects the record with its first flagged reason, or returns an
	// approved one to review.
	async function reject(recordId: number, status: Record['status']) {
		isRejecting = true;
		try {
			if (status === 'approved') await recordsApi.updateStatus(recordId, 'in_review');
			else await rejectWithReason(recordId);
			await onRecordUpdated();
		} catch (err) {
			console.error('[LeftSidebar] Error rejecting the record:', err);
			reviewError = rejectErrorText(err);
		} finally {
			isRejecting = false;
		}
	}

	async function rejectWithReason(recordId: number) {
		await recordsApi.reject(recordId, {
			predefined_reason: firstFlaggedReason!,
			comment: rejectionComment
		});
		// A rejected record accepts no more annotations, so collapse any card
		// left open. `annotationsLocked` already disables the "Mark
		// error"/"Add note" buttons; this also discards anything unsaved.
		isReasonCardExpanded = false;
		isNoteCardExpanded = false;
		selectedReasons = [];
		noteText = '';
	}

	// The backend answers 422 to a comment over 2,000 characters, and to
	// `other` without a comment; its own message is not the interface's.
	function rejectErrorText(err: unknown): string {
		if (isCommentTooLong(err)) return $m.vol_reject_comment_too_long(REJECTION_COMMENT_MAX_LENGTH);
		return err instanceof ApiError && err.status === 422 && firstFlaggedReason === 'other'
			? $m.vol_reject_other_note_error
			: $m.vol_reject_error;
	}

	async function handleDeleteAnnotation(id: number) {
		if (annotationsLocked) return;
		const recordId = currentRecord?.id ?? null;
		const removed = annotations.find((a) => a.id === id);
		deletedIds.add(id);
		annotations = annotations.filter((a) => a.id !== id);
		try {
			await recordsApi.deleteAnnotation(id);
			// A load that answered while the delete was in flight may have put it
			// back.
			annotations = annotations.filter((a) => a.id !== id);
		} catch (err) {
			console.error('[LeftSidebar] Error deleting annotation:', err);
			deletedIds.delete(id);
			// Restore only if the same record is still active: if it changed, the
			// load effect has already loaded the new record's list, and restoring
			// here would overwrite it with the previous record's data. Only the
			// annotation that could not be deleted goes back, not the earlier list,
			// so anything saved meanwhile is kept.
			if (currentRecord?.id === recordId) {
				if (removed) annotations = withAnnotation(annotations, removed);
				annotationsError = $m.vol_annotation_delete_error;
			}
		}
	}

	function formatTime(dateStr?: string): string {
		if (!dateStr) return '';
		return formatApiDate(dateStr, $locale, { hour: '2-digit', minute: '2-digit' });
	}

	function formatDateTime(dateStr: string): string {
		return formatApiDate(dateStr, $locale, {
			day: '2-digit',
			month: '2-digit',
			year: 'numeric',
			hour: '2-digit',
			minute: '2-digit'
		});
	}

	let sortedImages = $derived(
		[...(currentRecord?.images ?? [])].sort((a, b) => {
			const order = (r?: string | null) => (r === 'left' ? 0 : r === 'right' ? 1 : 2);
			return order(a.role) - order(b.role) || a.id - b.id;
		})
	);

	// The camera letter of a picture of a page: role `right`, the odd/recto
	// page, is the left camera's; role `left`, the even/verso page, the right
	// camera's.
	function cameraLetter(img: RecordImage): string | null {
		if (img.role === 'left') return $m.badge_cam_right;
		if (img.role === 'right') return $m.badge_cam_left;
		return null;
	}

	function pageLabel(img: RecordImage): string | undefined {
		if (img.role === 'left') return $m.cam_page_even;
		if (img.role === 'right') return $m.cam_page_odd;
		return undefined;
	}

	function roleName(img: RecordImage, i: number): string {
		if (img.role === 'left') return $m.vol_role_left;
		if (img.role === 'right') return $m.vol_role_right;
		if (img.role === 'overview') return $m.vol_role_overview;
		return $m.vol_image_n(i + 1);
	}
</script>

<!-- Closed: the 60px strip only. Open: strip plus panel, 320px in all. -->
<div
	class="sidebar s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
	class:expanded={isExpanded}
>
	<div class="icon-strip s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar">
		<!-- Info -->
		<button
			class="strip-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			class:active={activeTab === 'info' && isExpanded}
			onclick={() => toggleTab('info')}
			aria-label={$m.vol_tab_info}
			title={$m.vol_tab_info}
		>
			<svg
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				width="20"
				height="20"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<circle
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					cx="12"
					cy="12"
					r="10"
				/><line
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					x1="12"
					y1="8"
					x2="12"
					y2="12"
				/><line
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					x1="12"
					y1="16"
					x2="12.01"
					y2="16"
				/>
			</svg>
		</button>

		<button
			class="strip-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			class:active={activeTab === 'edit' && isExpanded}
			onclick={() => toggleTab('edit')}
			aria-label={$m.vol_tab_edit}
			title={$m.vol_tab_edit}
		>
			<svg
				class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				width="20"
				height="20"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
			>
				<path
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"
				/>
				<path
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"
				/>
			</svg>
		</button>

		{#if showsComments}
			<button
				class="strip-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				class:active={activeTab === 'comments' && isExpanded}
				onclick={() => toggleTab('comments')}
				aria-label={$m.vol_tab_comments}
				title={$m.vol_tab_comments}
			>
				<svg
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					width="20"
					height="20"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
				>
					<path
						class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"
					/>
				</svg>
			</button>
		{/if}
	</div>

	{#if isExpanded}
		<div
			class="panel-content s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
		>
			{#if activeTab === 'info'}
				<div
					class="panel-section s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				>
					<h3
						class="panel-title s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					>
						{$m.vol_tab_info}
					</h3>

					{#if currentRecord}
						<div
							class="record-overview s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>
							<span
								class="overview-name s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								>{currentRecord.title || '—'}</span
							>
							<span
								class="overview-pos s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								>{formatCount(currentIndex, $locale)} / {formatCount(totalRecords, $locale)}</span
							>
						</div>

						{#if sortedImages.length === 0}
							<p
								class="empty-text s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								{$m.vol_no_images}
							</p>
						{:else}
							{#each sortedImages as img, i (img.id)}
								{@const letter = cameraLetter(img)}
								<div
									class="img-section s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									class:first={i === 0}
								>
									<div
										class="img-section-header s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>
										<span
											class="role-pill s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											class:role-right={img.role === 'right'}
											class:role-single={letter === null}
											title={pageLabel(img)}
											role={letter ? 'img' : undefined}
											aria-label={letter ? pageLabel(img) : undefined}
										>
											{#if letter}<span
													class="material-symbols-outlined badge-cam s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													aria-hidden="true">photo_camera</span
												><span
													class="badge-letter s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													aria-hidden="true">{letter}</span
												>{:else}·{/if}
										</span>
										<span
											class="img-section-title s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											aria-hidden={letter ? 'true' : undefined}>{roleName(img, i)}</span
										>
									</div>

									<div
										class="info-rows s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>
										{#if img.format}
											<div
												class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											>
												<span
													class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{$m.vol_info_format}</span
												>
												<span
													class="info-value s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{img.format.toUpperCase()}</span
												>
											</div>
										{/if}

										{#if img.resolution_width && img.resolution_height}
											<div
												class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											>
												<span
													class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{$m.vol_info_dimensions}</span
												>
												<span
													class="info-value s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{img.resolution_width} × {img.resolution_height}</span
												>
											</div>
										{/if}

										{#if img.file_size}
											<div
												class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											>
												<span
													class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{$m.vol_info_size}</span
												>
												<span
													class="info-value s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{formatBytes(img.file_size, $locale)}</span
												>
											</div>
										{/if}

										{#if img.sequence != null}
											<div
												class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											>
												<span
													class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{$m.vol_info_sequence}</span
												>
												<span
													class="info-value s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{img.sequence}</span
												>
											</div>
										{/if}

										{#if img.filename}
											<div
												class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											>
												<span
													class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{$m.vol_info_file}</span
												>
												<span
													class="info-value filename-val s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													title={img.filename}>{img.filename}</span
												>
											</div>
										{/if}

										{#if img.created_at}
											<div
												class="info-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											>
												<span
													class="info-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{$m.vol_info_captured}</span
												>
												<span
													class="info-value s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>{formatDateTime(img.created_at)}</span
												>
											</div>
										{/if}
									</div>
								</div>
							{/each}
						{/if}
					{:else}
						<p
							class="empty-text s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>
							{$m.vol_select_record}
						</p>
					{/if}
				</div>
			{:else if activeTab === 'edit'}
				<div
					class="panel-section s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				>
					<div
						class="preview-card s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					>
						<h3
							class="panel-title s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>
							{$m.vol_tab_edit}
						</h3>

						<div
							class="control-group s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>
							<label
								class="control-label s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								>{$m.vol_rotate}</label
							>
							<div
								class="rotate-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<button
									class="rotate-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									onclick={onRotateLeft}
								>
									<svg
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										width="16"
										height="16"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<path
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											d="M2.5 2v6h6M2.66 15.57a10 10 0 1 0 .57-8.38"
										/>
									</svg>
									<span
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>{$m.vol_rotate_left}</span
									>
								</button>
								<button
									class="rotate-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									onclick={onRotateRight}
								>
									<svg
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										width="16"
										height="16"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<path
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											d="M21.5 2v6h-6M21.34 15.57a10 10 0 1 1-.57-8.38"
										/>
									</svg>
									<span
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>{$m.vol_rotate_right}</span
									>
								</button>
							</div>
						</div>

						<!-- Brightness -->
						<div
							class="slider-group s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>
							<div
								class="slider-header s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<div
									class="slider-label-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								>
									<svg
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										width="16"
										height="16"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<circle
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											cx="12"
											cy="12"
											r="5"
										/><line
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											x1="12"
											y1="1"
											x2="12"
											y2="3"
										/><line
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											x1="12"
											y1="21"
											x2="12"
											y2="23"
										/>
										<line
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											x1="4.22"
											y1="4.22"
											x2="5.64"
											y2="5.64"
										/><line
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											x1="18.36"
											y1="18.36"
											x2="19.78"
											y2="19.78"
										/>
										<line
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											x1="1"
											y1="12"
											x2="3"
											y2="12"
										/><line
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											x1="21"
											y1="12"
											x2="23"
											y2="12"
										/>
										<line
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											x1="4.22"
											y1="19.78"
											x2="5.64"
											y2="18.36"
										/><line
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											x1="18.36"
											y1="5.64"
											x2="19.78"
											y2="4.22"
										/>
									</svg>
									<span
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>{$m.vol_brightness}</span
									>
								</div>
								<button
									class="slider-val s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									class:is-set={brightness !== 0}
									disabled={brightness === 0}
									onclick={() => (brightness = 0)}
									title={$m.vol_slider_reset}
									aria-label={$m.vol_slider_reset}
									>{brightness > 0 ? `+${brightness}` : brightness}</button
								>
							</div>
							<!-- The track gradient fills up to the current value -->
							<input
								class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								type="range"
								min="-100"
								max="100"
								bind:value={brightness}
								style="background: linear-gradient(to right, var(--color-primary) 0%, var(--color-primary) {((brightness +
									100) /
									200) *
									100}%, var(--color-surface) {((brightness + 100) / 200) *
									100}%, var(--color-surface) 100%)"
							/>
						</div>

						<!-- Contrast -->
						<div
							class="slider-group s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>
							<div
								class="slider-header s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<div
									class="slider-label-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								>
									<svg
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										width="16"
										height="16"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<circle
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											cx="12"
											cy="12"
											r="10"
										/><path
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											d="M12 2a10 10 0 0 1 0 20V2z"
										/>
									</svg>
									<span
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>{$m.vol_contrast}</span
									>
								</div>
								<button
									class="slider-val s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									class:is-set={contrast !== 0}
									disabled={contrast === 0}
									onclick={() => (contrast = 0)}
									title={$m.vol_slider_reset}
									aria-label={$m.vol_slider_reset}
									>{contrast > 0 ? `+${contrast}` : contrast}</button
								>
							</div>
							<input
								class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								type="range"
								min="-100"
								max="100"
								bind:value={contrast}
								style="background: linear-gradient(to right, var(--color-primary) 0%, var(--color-primary) {((contrast +
									100) /
									200) *
									100}%, var(--color-surface) {((contrast + 100) / 200) *
									100}%, var(--color-surface) 100%)"
							/>
						</div>

						<!-- Saturation -->
						<div
							class="slider-group s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>
							<div
								class="slider-header s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<div
									class="slider-label-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								>
									<svg
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										width="16"
										height="16"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<path
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"
										/>
									</svg>
									<span
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>{$m.vol_saturation}</span
									>
								</div>
								<button
									class="slider-val s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									class:is-set={saturation !== 0}
									disabled={saturation === 0}
									onclick={() => (saturation = 0)}
									title={$m.vol_slider_reset}
									aria-label={$m.vol_slider_reset}
									>{saturation > 0 ? `+${saturation}` : saturation}</button
								>
							</div>
							<input
								class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								type="range"
								min="-100"
								max="100"
								bind:value={saturation}
								style="background: linear-gradient(to right, var(--color-primary) 0%, var(--color-primary) {((saturation +
									100) /
									200) *
									100}%, var(--color-surface) {((saturation + 100) / 200) *
									100}%, var(--color-surface) 100%)"
							/>
						</div>
					</div>
				</div>
			{:else if activeTab === 'comments'}
				<div
					class="panel-section s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
				>
					<div
						class="preview-card s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					>
						<div
							class="annotations-header s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>
							<div
								class="annotations-title-row s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<svg
									class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									width="16"
									height="16"
									viewBox="0 0 24 24"
									fill="none"
									stroke="currentColor"
									stroke-width="2"
								>
									<path
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"
									/>
								</svg>
								<h3
									class="panel-title s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									style="margin:0"
								>
									{$m.vol_tab_comments}
								</h3>
							</div>
							<span
								class="annotation-count s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								>{formatCount(annotations.length, $locale)}</span
							>
						</div>

						{#if annotationsError}
							<p
								class="annotations-error s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								{annotationsError}
							</p>
						{/if}

						<div
							class="annotations-list s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
						>
							{#if annotations.length === 0}
								<p
									class="empty-text s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								>
									{$m.vol_no_annotations}
								</p>
							{:else}
								{#each annotations as ann (ann.id)}
									<div
										class="annotation-card s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>
										<div
											class="annotation-body s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>
											{#if ann.error_types.length > 0}
												<div
													class="error-tags s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
												>
													{#each ann.error_types as errorId, i (i)}
														<div
															class="error-tag s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
														>
															<div
																class="error-dot s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
																style="background-color: {getErrorColor(errorId)}"
															></div>
															<span
																class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
																>{getErrorLabel(errorId)}</span
															>
														</div>
													{/each}
												</div>
											{/if}
											{#if ann.note}
												<p
													class="annotation-text s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
												>
													{ann.note}
												</p>
											{/if}
										</div>
										<div
											class="annotation-footer s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>
											<span
												class="annotation-time s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
												>{formatTime(ann.created_at)}</span
											>
											<!-- Delete button (shown on hover). A rejected record
                           allows no changes to its annotations, deletion
                           included. -->
											{#if !annotationsLocked}
												<button
													class="delete-annotation-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													onclick={() => handleDeleteAnnotation(ann.id)}
													aria-label={$m.vol_delete_annotation}
												>
													<svg
														class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
														width="14"
														height="14"
														viewBox="0 0 24 24"
														fill="none"
														stroke="currentColor"
														stroke-width="2"
													>
														<line
															class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
															x1="18"
															y1="6"
															x2="6"
															y2="18"
														/><line
															class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
															x1="6"
															y1="6"
															x2="18"
															y2="18"
														/>
													</svg>
												</button>
											{/if}
										</div>
									</div>
								{/each}
							{/if}
						</div>

						{#if canReview}
							<div
								class="review-section s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<button
									type="button"
									class="annotation-toggle s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									disabled={annotationsLocked}
									onclick={() => (isReasonCardExpanded = !isReasonCardExpanded)}
									aria-expanded={isReasonCardExpanded}
								>
									<span
										class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>warning</span
									>
									<span
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>{$m.vol_mark_error_btn}</span
									>
								</button>

								{#if isReasonCardExpanded}
									<div
										class="expandable-card s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>
										<div
											class="reason-options s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>
											{#each ERROR_TYPES as errType (errType.id)}
												<button
													type="button"
													class="error-type-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													class:selected={selectedReasons.includes(errType.id)}
													aria-label={errType.label}
													aria-describedby="et-gloss-{errType.id}"
													onclick={() => toggleReason(errType.id)}
												>
													<div
														class="et-dot s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
														style="background-color: {errType.color}"
													></div>
													<span
														class="et-text s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
													>
														<span
															class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
															>{errType.label}</span
														>
														<span
															id="et-gloss-{errType.id}"
															class="et-gloss text-xs text-muted s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
															>{errType.gloss}</span
														>
													</span>
													{#if selectedReasons.includes(errType.id)}
														<svg
															width="18"
															height="18"
															viewBox="0 0 24 24"
															fill="none"
															stroke="var(--color-primary)"
															stroke-width="2.5"
															class="et-check s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
															><polyline
																class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
																points="20 6 9 17 4 12"
															/></svg
														>
													{/if}
												</button>
											{/each}
										</div>
										<button
											class="modal-btn confirm reason-done-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											disabled={selectedReasons.length === 0 ||
												!currentRecord ||
												isSavingAnnotation}
											onclick={handleSaveErrors}
										>
											{$m.vol_reason_done}
										</button>
									</div>
								{/if}
							</div>

							<div
								class="review-section review-section--tight s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								<button
									type="button"
									class="annotation-toggle s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									disabled={annotationsLocked}
									onclick={() => (isNoteCardExpanded = !isNoteCardExpanded)}
									aria-expanded={isNoteCardExpanded}
								>
									<svg
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										width="20"
										height="20"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2.5"
										><line
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											x1="12"
											y1="5"
											x2="12"
											y2="19"
										/><line
											class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											x1="5"
											y1="12"
											x2="19"
											y2="12"
										/></svg
									>
									<span
										class="s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
										>{$m.vol_add_note}</span
									>
								</button>

								{#if isNoteCardExpanded}
									<div
										class="expandable-card s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>
										<textarea
											class="note-textarea s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											bind:value={noteText}
											maxlength={REJECTION_COMMENT_MAX_LENGTH}
											placeholder={firstFlaggedReason === 'other'
												? $m.vol_annotation_note_required_placeholder
												: $m.vol_annotation_comment_placeholder}
											disabled={!currentRecord}
										></textarea>
										{#if showsCommentCount(noteText.length)}
											<p
												class="note-count s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
												aria-live="polite"
											>
												{$m.vol_annotation_note_count(
													noteText.length,
													REJECTION_COMMENT_MAX_LENGTH
												)}
											</p>
										{/if}
										<button
											class="modal-btn confirm reason-done-btn s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											disabled={!noteText.trim() || !currentRecord || isSavingAnnotation}
											onclick={handleSaveComment}
										>
											{$m.vol_reason_done}
										</button>
									</div>
								{/if}
							</div>
						{/if}

						<!-- Reject / Approve / Retake (NEH-209). A reviewer or admin sees
                 Approve and either Reject or, on a rejected record for an
                 admin, Retake; the button matching the current status is
                 disabled and the other stays enabled to undo a mistake. An
                 operator sees only "Recapture image", on a rejected record — an
                 operator does not approve or reject, but may capture again.
                 Each Reject/Approve click asks for confirmation
                 (`pendingAction`) first. -->
						{#if canReview || (canRetake && currentRecord?.status === 'rejected') || isExcluded}
							<div
								class="review-section s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
							>
								{#if isExcluded && currentRecord}
									<div
										class="review-hint s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>
										<ExcludedNotice record={currentRecord} />
									</div>
								{/if}
								{#if reviewError}
									<p
										class="annotations-error s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>
										{reviewError}
									</p>
								{/if}

								<!-- Why both buttons are disabled on a captured record: the
                     operator has not yet handed it over for review (NEH-260).
                     The touch screen has no tooltip. -->
								{#if canReview && notReviewable && !isExcluded}
									<p
										class="review-hint s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>
										{$m.vol_review_not_sent_hint}
									</p>
								{/if}
								{#if canReview && rejectNeedsNote}
									<p
										class="review-hint s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
									>
										{$m.vol_reject_other_needs_note}
									</p>
								{/if}

								<div
									class="review-actions s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
								>
									{#if currentRecord?.status === 'rejected' && canRetake}
										<button
											class="btn-review recapture s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											onclick={() => onRecapture(currentRecord!)}
										>
											<span
												class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
												>photo_camera</span
											>
											{$m.vol_recapture_btn}
										</button>
									{:else if canReview}
										<button
											class="btn-review reject s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											disabled={!currentRecord ||
												notReviewable ||
												currentRecord.status === 'rejected' ||
												isRejecting ||
												rejectNeedsNote}
											onclick={requestReject}
										>
											<span
												class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
												>cancel</span
											>
											{$m.vol_reject}
										</button>
									{/if}
									{#if canReview}
										<button
											class="btn-review approve s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
											data-tour="aprobar"
											disabled={!currentRecord ||
												notReviewable ||
												currentRecord.status === 'approved' ||
												isApproving}
											onclick={requestApprove}
										>
											<span
												class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
												>check_circle</span
											>
											{$m.vol_approve}
										</button>
									{/if}
								</div>
							</div>
						{/if}
					</div>
				</div>
			{/if}
		</div>
	{/if}
</div>

<!-- Confirmation popup for Approve/Reject, undo included (NEH-209) -->
{#if pendingAction}
	<div
		class="confirm-backdrop s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
		use:dismissible={{ onDismiss: cancelPendingAction }}
	>
		<div
			class="confirm-card dialog-fit s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			role="dialog"
			aria-modal="true"
			use:trapFocus
		>
			<p
				class="confirm-message s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			>
				{pendingActionMessage}
			</p>
			<div
				class="confirm-actions s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			>
				<button
					class="modal-btn cancel s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					onclick={cancelPendingAction}>{$m.common_cancel}</button
				>
				<button
					class="modal-btn confirm s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					onclick={confirmPendingAction}>{$m.common_confirm}</button
				>
			</div>
		</div>
	</div>
{/if}

<!-- Popup: rejecting needs a saved error reason first -->
{#if showNoReasonPopup}
	<div
		class="confirm-backdrop s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
		use:dismissible={{ onDismiss: closeNoReasonPopup }}
	>
		<div
			class="confirm-card dialog-fit s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			role="dialog"
			aria-modal="true"
			use:trapFocus
		>
			<p
				class="confirm-message s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			>
				{$m.vol_reject_needs_reason}
			</p>
			<div
				class="confirm-actions s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
			>
				<button
					class="modal-btn confirm s-routes-dashboard-projects-project-id-volumes-volume-id-left-sidebar"
					onclick={closeNoReasonPopup}>{$m.common_close}</button
				>
			</div>
		</div>
	</div>
{/if}
