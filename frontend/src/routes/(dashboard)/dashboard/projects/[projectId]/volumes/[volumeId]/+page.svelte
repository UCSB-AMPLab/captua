<script lang="ts">
	// A volume's gallery: list, grid and spread views of its records, plus
	// export (BagIt, image ZIP, capture manifest) and hand-over for review. The
	// page owns the records and the view state shared by its child views; the
	// top bar (breadcrumb, camera button) is in +layout@.svelte, and the page
	// puts its hand-over controls there through the volume top bar slot.
	// While any record is pending a retake (0.2.0), a sand band above the
	// views says how many page pairs wait and opens the capture screen on the
	// first of them. Pending is the backend's: rejected, or captured with a
	// current image that still carries its rejection (prepared for retake).
	// The records do not show the second, so the count and the first record
	// come from GET /records/to-retake/summary, read with every load of the
	// records; without it, the rejected records are counted. A record that
	// misses a side (0.3.2) is pending too, and the views draw its missing
	// page as an empty frame.
	//
	// The testing account (NEH-391) gets "Download pictures" in place of the
	// export chooser, whose other entries (the bag export, the capture
	// manifest) are not its; the page neither reads nor shows the recapture
	// summary, the retake band or the hand-over controls for it.
	//
	// A testing volume also offers a copy of its pictures to a USB drive, to the
	// testing account and the administrator (UsbCopyDialog.svelte).
	//
	// An administrator has, in the toolbar beside the export, the exchange of
	// the volume's odd and even pages (NEH-408, VolumeExchangePages.svelte):
	// for a volume captured with the cameras assigned to the wrong pages. After
	// an exchange the page reads its records again, so the pages are shown
	// exchanged.
	//
	// Version: 0.5.0

	import { onMount, untrack } from 'svelte';
	import { page } from '$app/stores';
	import { goto } from '$app/navigation';
	import type { PageData } from './$types';
	import { userRole } from '$lib/stores/auth';
	import { savedUser } from '$lib/stores/session';
	import {
		recordsApi,
		volumesApi,
		ApiError,
		backendFetch,
		sessionRequestInit,
		type Record,
		type RetakeSummaryVolume
	} from '$lib/api';
	import { readRetakeSummary } from '$lib/recapture-turn';
	import { m, locale } from '$lib/i18n';
	import {
		canCopyToUsb,
		canHandOver as handsOver,
		canManageOffsite,
		inTestingSpace,
		takesPartInWorkflow
	} from '$lib/unit-mode';
	import { formatCount } from '$lib/format-count';
	import JSZip from 'jszip';
	import { zipArchiveName, zipEntryName } from '$lib/image-zip';

	import LeftSidebar from './LeftSidebar.svelte';
	import ListView from './ListView.svelte';
	import ImageViewer from './ImageViewer.svelte';
	import ImageViewerModal from './ImageViewerModal.svelte';
	import GridView from './GridView.svelte';
	import RightToolbar from './RightToolbar.svelte';
	import UsbCopyDialog from './UsbCopyDialog.svelte';
	import ThumbnailStrip from './ThumbnailStrip.svelte';
	import RecordStatusBar from '$lib/components/RecordStatusBar.svelte';
	import HandoverControls from '$lib/components/HandoverControls.svelte';
	import VolumeExchangePages from '$lib/components/VolumeExchangePages.svelte';
	import { getVolumeTopbar } from '$lib/volume-topbar';
	import { retakeUrl } from '$lib/queue';
	import { dismissible, trapFocus } from '$lib/dialog';
	import { excludedRefusalText, fileHoldText } from '$lib/volume-refusals';
	import { freedExportText, freedZipText } from '$lib/offsite-free';
	import { reconcileInspected, selectionAfterLoad } from '$lib/record-selection';
	import { freedFromBody } from '$lib/image-display';
	import {
		canDownloadCaptureManifest,
		captureManifestErrorText,
		captureManifestFilename,
		captureManifestRefusal,
		type ManifestRefusalView
	} from '$lib/capture-manifest';

	let projectId = $derived(Number($page.params.projectId) || 0);
	let volumeId = $derived(Number($page.params.volumeId) || 0);
	let volumeName = $derived(($page.data as PageData).volumeName ?? '');

	let viewMode = $state<'list' | 'spread' | 'grid'>('list');
	let selectedRecordId = $state<number | null>(null);
	let records = $state<Record[]>([]);
	let zoom = $state(1);
	let rotation = $state(0);
	// Preview adjustments from the left panel, from -100 to 100. They are held
	// here and not in the panel because the viewer needs them too; the panel
	// only sets them. They do not alter the file: the viewer applies them as a
	// CSS filter on the image, as it does the rotation.
	let brightness = $state(0);
	let contrast = $state(0);
	let saturation = $state(0);
	let isLoading = $state(true);
	// First load finished. Reloads set `isLoading` again, and the hand-over
	// controls must not be unmounted in the middle of a hand-over.
	let hasLoaded = $state(false);
	// NEH-230: the zoom at which one image pixel fills one device pixel.
	// ImageViewer computes it from the measured reference page; it feeds the
	// "1:1" button and the zoom ceiling in RightToolbar.
	let oneToOne = $state(1);

	// Record inspected in the modal (opened from the export blockers list)
	let inspectedRecord = $state<Record | null>(null);

	// Mounted before the signed-in user is known (no saved user), the page
	// loads nothing: the layout's guard asks the backend and sends the browser
	// to sign in when there is no session (NEH-415), and once the user is
	// known the records load, as on a mount with the user known. A user saved
	// beside the sign-out mark counts as none (savedUser, stores/session.ts).
	let waitingForUser = $state(false);
	onMount(async () => {
		if (!savedUser()) {
			waitingForUser = true;
			return;
		}
		await loadRecords();
	});
	$effect(() => {
		if (waitingForUser && $userRole)
			untrack(() => {
				waitingForUser = false;
				loadRecords();
			});
	});

	// Volume whose records are on screen. SvelteKit reuses this page when the
	// user navigates from one volume to another (e.g. through the history), so
	// `volumeId` can change without a remount; without this, the previous
	// volume's records would sit beside actions aimed at the new one.
	let loadedFor = $state<number | null>(null);
	// Last volume requested. Not reactive: the effect below depends only on
	// `volumeId`.
	let requestedFor = 0;
	// Number of the last load requested: only that one may write the state.
	// Comparing the volume is not enough, because A→B→A leaves two loads of A
	// in flight, and the older one can arrive last and overwrite the newer.
	let loadSeq = 0;

	// Returns whether the list was updated, so a caller reloading after a
	// change can report it if not. With `inPlace` (NEH-248: what is freed in
	// the volume changed) the view skips the loading state and the selected
	// record is kept if it is still in the volume.
	// This volume's entry in the recapture summary, keyed by the volume it was
	// read for: `entry` is undefined until the summary arrives and when it
	// cannot be loaded, null when it lists nothing pending for the volume. An
	// entry for another volume counts as none, and the entry is reset when
	// the volume changes, before its load, and when a refresh fails; only the
	// latest request may write it, so a summary that arrives for a volume no
	// longer shown is dropped.
	let retakeState = $state<{ forId: number; entry: RetakeSummaryVolume | null | undefined }>({
		forId: 0,
		entry: undefined
	});
	let retakeEntry = $derived(retakeState.forId === volumeId ? retakeState.entry : undefined);
	let retakeSeq = 0;

	// The recapture summary, the retake band, hand-over and the export chooser:
	// not for the testing account.
	// Nothing of it is requested while the signed-in role is not known.
	// Copy to a USB drive: a testing volume, for the testing account and the administrator.
	let offersUsbCopy = $derived(
		canCopyToUsb($userRole, ($page.data as PageData).volumeTesting === true)
	);
	let showUsbDialog = $state(false);

	// The exchange of the volume's odd and even pages: the administrator only
	// (the backend refuses anyone else).
	let offersPageExchange = $derived(canManageOffsite($userRole));
	let exchangeDialog = $state<{ open: () => void } | null>(null);

	let followsWorkflow = $derived(!!$userRole && takesPartInWorkflow($userRole));

	async function loadRetakeEntry(forId: number) {
		if (!followsWorkflow) return;
		const seq = ++retakeSeq;
		if (retakeState.forId !== forId) retakeState = { forId, entry: undefined };
		try {
			const summary = readRetakeSummary(await recordsApi.toRetakeSummary());
			if (seq !== retakeSeq || forId !== volumeId) return;
			retakeState = {
				forId,
				entry: summary ? (summary.volumes.find((v) => v.volumeId === forId) ?? null) : undefined
			};
		} catch (err) {
			console.error('[Gallery] Error loading the recapture summary:', err);
			// A failed refresh leaves no entry, so the page counts the rejected
			// records it has just read rather than an older summary's.
			if (seq === retakeSeq && forId === volumeId) retakeState = { forId, entry: undefined };
		}
	}

	async function loadRecords({ inPlace = false }: { inPlace?: boolean } = {}): Promise<boolean> {
		const forId = volumeId;
		loadRetakeEntry(forId);
		const seq = ++loadSeq;
		requestedFor = forId;
		try {
			if (!inPlace) isLoading = true;
			const data = await recordsApi.listAll({ volume_id: forId });
			// A response superseded by a later load is discarded.
			if (seq !== loadSeq) return false;
			// Sort by sequence (nulls last), then by id
			records = data.sort((a, b) => {
				if (a.sequence == null && b.sequence == null) return a.id - b.id;
				if (a.sequence == null) return 1;
				if (b.sequence == null) return -1;
				return a.sequence - b.sequence;
			});
			// A different volume from the one shown never keeps the selection.
			selectedRecordId = selectionAfterLoad(
				records,
				selectedRecordId,
				inPlace && loadedFor === forId
			);
			// An open inspection modal switches to the reloaded copy of its record,
			// or closes if the record is no longer in the volume.
			if (inPlace) inspectedRecord = reconcileInspected(inspectedRecord, records);
			loadedFor = forId;
			return true;
		} catch (err) {
			console.error('[Gallery] Error loading records:', err);
			return false;
		} finally {
			if (seq === loadSeq) {
				isLoading = false;
				hasLoaded = true;
			}
		}
	}

	// On a move to another volume without a remount, load that volume's records.
	$effect(() => {
		const id = volumeId;
		if (requestedFor !== 0 && id !== requestedFor)
			untrack(() => {
				reorderNotice = null;
				renumberedCount = null;
				loadRecords();
			});
	});

	function handlePrev() {
		const idx = records.findIndex((r) => r.id === selectedRecordId);
		if (idx > 0) selectedRecordId = records[idx - 1].id;
	}

	function handleNext() {
		const idx = records.findIndex((r) => r.id === selectedRecordId);
		if (idx < records.length - 1) selectedRecordId = records[idx + 1].id;
	}

	function handleSelect(id: number) {
		selectedRecordId = id;
	}

	// Moving to another folio straightens the view, and nothing else. Rotation
	// belongs to the folio: one page may have been captured sideways and the
	// next not. Exposure belongs to the session — the same lamp and the same
	// settings all day — so a volume that is evenly dark is corrected once and
	// reviewed whole that way.
	//
	// This is an effect and not part of handlePrev/handleNext/handleSelect
	// because the selection also changes from the grid and the list, and a
	// reset spread over five call sites is easy to miss in one of them.
	$effect(() => {
		void selectedRecordId;
		rotation = 0;
	});

	function handleViewModeChange(mode: 'list' | 'spread' | 'grid') {
		viewMode = mode;
		zoom = 1;
		rotation = 0;
	}

	function handleRotateLeft() {
		rotation = (((rotation - 90) % 360) + 360) % 360;
	}
	function handleRotateRight() {
		rotation = (rotation + 90) % 360;
	}

	// Retake: goes to live-preview with the same project and volume plus the
	// record, so live-preview opens its retake modal for that record directly
	// (NEH-209).
	function handleRetake(record: Record) {
		inspectedRecord = null;
		goto(`/live-preview?projectId=${projectId}&volumeId=${volumeId}&recordId=${record.id}`);
	}

	// Recapture from the spread view (NEH-209): same destination as
	// handleRetake, triggered by the left panel's recapture button instead of
	// the inspection modal.
	function handleRecapture(record: Record) {
		goto(`/live-preview?projectId=${projectId}&volumeId=${volumeId}&recordId=${record.id}`);
	}

	// Why the last drag in the list or the grid was not saved. Held here and
	// not in the view because the reload after the refusal sets `isLoading`,
	// which unmounts the view that would show it.
	let reorderNotice = $state<string | null>(null);

	// How many records the last renumber touched, held here for the same
	// reason as reorderNotice; null when there is nothing to report.
	let renumberedCount = $state<number | null>(null);

	// Why the last record could not be deleted; null when there is no notice.
	let deleteRecordError = $state<string | null>(null);

	async function handleDeleteRecord(record: Record) {
		try {
			await recordsApi.delete(record.id);
			await loadRecords();
		} catch (err) {
			// The backend's English text goes to the console only.
			console.error('[Gallery] Error deleting record:', err);
			deleteRecordError =
				fileHoldText(err, $m) ?? excludedRefusalText(err, $m) ?? $m.vol_delete_record_retry;
		} finally {
			inspectedRecord = null;
		}
	}

	// BagIt export
	let showExportModal = $state(false);
	let isExporting = $state(false);
	let exportResult = $state<{ zip_filename: string } | null>(null);
	let exportError = $state<string | null>(null);
	let exportProgress = $state<{ done: number; total: number } | null>(null);
	// Records that block export: not approved, or without a current image
	let showBlockersModal = $state(false);

	const hasCurrentImage = (r: Record) => (r.images ?? []).some((i) => i.is_current);
	// A record Fisqua excluded is left out of the export (exported_records in
	// app/core/export_service.py), so it blocks nothing.
	let blockingRecords = $derived(
		records.filter(
			(r) => r.status !== 'excluded' && (r.status !== 'approved' || !hasCurrentImage(r))
		)
	);

	// Export/download chooser, and the image ZIP built in the browser
	let showChooserModal = $state(false);
	let isZipping = $state(false);
	let zipProgress = $state(0);
	let zipError = $state<string | null>(null);

	// Capture manifest for Fisqua: admin and operator only, as with hand-over
	// for review (the backend refuses the route to other roles).
	let canDownloadManifest = $derived(canDownloadCaptureManifest($userRole));
	let isManifestLoading = $state(false);
	let manifestRefusal = $state<ManifestRefusalView | null>(null);
	let manifestError = $state<string | null>(null);

	async function handleExport() {
		if (!canExport) {
			showBlockersModal = true;
			return;
		}
		showExportModal = true;
		isExporting = true;
		exportResult = null;
		exportError = null;
		exportProgress = null;
		try {
			// Export runs as a background job on the appliance
			const { job_id } = await volumesApi.exportBagit(volumeId);
			await followExport(job_id);
		} catch (err) {
			await exportRefused(err);
		} finally {
			isExporting = false;
		}
	}

	// Reads the export job's state until it is done or failed.
	async function followExport(jobId: string) {
		while (true) {
			await new Promise((r) => setTimeout(r, 700));
			const st = await volumesApi.getExportStatus(volumeId, jobId);
			exportProgress = { done: st.done, total: st.total };
			if (st.state === 'done' && st.zip_filename) {
				exportResult = { zip_filename: st.zip_filename };
				return;
			}
			if (st.state === 'failed') {
				// A free that followed the request: the worker checks again (NEH-248);
				// its detail says whether this unit can restore (NEH-380).
				exportError = freedExportText(st.error, $m, st.detail) ?? st.error ?? $m.vol_err_export;
				return;
			}
		}
	}

	// The client checks `canExport` against the local `records`, which can
	// be stale (another user approved or rejected records in the meantime).
	// If the backend still returns a 422 with `blocking_record_ids`, the
	// records are reloaded and the blockers modal is shown instead of the
	// generic error modal.
	async function exportRefused(err: unknown) {
		const detail =
			err instanceof ApiError
				? (err.detail as { blocking_record_ids?: number[] } | undefined)
				: undefined;
		if (detail?.blocking_record_ids) {
			showExportModal = false;
			await loadRecords();
			showBlockersModal = true;
		} else {
			// Masters freed from the card are stored offsite, not here: a restore comes first (NEH-248).
			exportError =
				freedExportText(err, $m) ??
				fileHoldText(err, $m) ??
				(err as Error | undefined)?.message ??
				$m.vol_err_export;
		}
	}

	// Downloads the manifest under the name the server gives. A 409 carries the
	// list of problems for which Fisqua would reject it (capture-manifest.ts).
	async function downloadCaptureManifest() {
		if (isManifestLoading) return;
		isManifestLoading = true;
		manifestRefusal = null;
		manifestError = null;
		const forId = volumeId;
		try {
			const { blob, contentDisposition } = await volumesApi.downloadCaptureManifest(forId);
			if (forId !== volumeId) return;
			const name = captureManifestFilename(contentDisposition, await blob.text());
			const url = URL.createObjectURL(blob);
			const a = document.createElement('a');
			a.href = url;
			a.download = name;
			document.body.appendChild(a);
			a.click();
			a.remove();
			URL.revokeObjectURL(url);
		} catch (e) {
			if (forId !== volumeId) return;
			const refusal = captureManifestRefusal(e, $m);
			if (refusal) manifestRefusal = refusal;
			else manifestError = captureManifestErrorText(e, $m);
		} finally {
			isManifestLoading = false;
		}
	}

	// A master freed from the card (410 from /file, NEH-248): it is in the
	// offsite copy, not on the appliance, so it cannot go in the ZIP.
	class FreedFromCard extends Error {
		restorable?: boolean;
		constructor(restorable?: boolean) {
			super('freed');
			this.restorable = restorable;
		}
	}
	// A 404 on a file for the testing account: the volume left the testing space or was removed.
	class FileNotFound extends Error {}

	// Image ZIP built in the browser, without a backend endpoint. Very large
	// volumes would be better served by one.
	async function downloadImagesZip() {
		const items = records.flatMap((r) => (r.images ?? []).map((img) => ({ img, r })));
		if (items.length === 0) return;
		isZipping = true;
		zipProgress = 0;
		zipError = null;
		try {
			const zip = new JSZip();
			for (const [index, { img, r }] of items.entries()) {
				zip.file(zipEntryName(index, r, img), await imageForZip(img.id));
				zipProgress = Math.round(((index + 1) / items.length) * 100);
			}
			const content = await zip.generateAsync({ type: 'blob' });
			const url = URL.createObjectURL(content);
			const a = document.createElement('a');
			a.href = url;
			a.download = zipArchiveName(volumeName, volumeId);
			document.body.appendChild(a);
			a.click();
			a.remove();
			URL.revokeObjectURL(url);
		} catch (e) {
			// No status code and no exception's text reaches the screen; they go to the console.
			console.error('[Gallery] Error building the image ZIP:', e);
			zipError = zipErrorText(e);
		} finally {
			isZipping = false;
		}
	}

	// One image's file for the ZIP. A master freed from the card, a file gone
	// from the testing space, and any other failed answer are thrown.
	async function imageForZip(imageId: number): Promise<Blob> {
		const res = await backendFetch(recordsApi.getImageFileUrl(imageId), sessionRequestInit());
		if (res.status === 410) {
			const freed = freedFromBody(410, await res.json().catch(() => null));
			if (freed) throw new FreedFromCard(freed.restorable);
		}
		if (res.status === 404 && inTestingSpace($userRole)) throw new FileNotFound();
		if (!res.ok) throw new Error(`HTTP ${res.status}`);
		return res.blob();
	}

	function zipErrorText(e: unknown): string {
		if (e instanceof FreedFromCard)
			return freedZipText({ restorable: volumeRestorable ?? e.restorable }, $m);
		return e instanceof FileNotFound ? $m.testing_err_not_found : $m.vol_zip_error;
	}

	// The volume's rejected records and those that miss a side (0.3.2) and
	// were not closed without capturing (NEH-317), the
	// lowest sequence first, and what is pending: the summary's count and
	// first record; none when the summary lists nothing for the volume; the
	// records on screen only while the summary is missing or failed.
	let pendingRecordsShown = $derived(
		records
			.filter(
				(r) =>
					r.status === 'rejected' ||
					(r.missing_side != null && !r.closed_reason && r.status !== 'excluded')
			)
			.sort((a, b) => (a.sequence ?? 0) - (b.sequence ?? 0))
	);
	let pendingCount = $derived(
		retakeEntry ? retakeEntry.pending : retakeEntry === null ? 0 : pendingRecordsShown.length
	);
	// How many of the pending records miss a side; null without the summary,
	// and HandoverControls then counts them from the records.
	let missingSidePending = $derived(
		retakeEntry ? (retakeEntry.missingSideRecordIds?.length ?? 0) : retakeEntry === null ? 0 : null
	);
	let firstPendingId = $derived(
		retakeEntry
			? retakeEntry.firstPendingRecordId
			: retakeEntry === null
				? null
				: (pendingRecordsShown[0]?.id ?? null)
	);

	let selectedRecord = $derived(records.find((r) => r.id === selectedRecordId) ?? null);
	let selectedIndex = $derived(records.findIndex((r) => r.id === selectedRecordId) + 1);
	// The export bags every record but those Fisqua excluded (exported_records
	// in app/core/export_service.py): it needs at least one of them, and none
	// that blocks it.
	let canExport = $derived(
		records.some((r) => r.status !== 'excluded') && blockingRecords.length === 0
	);

	// Hand-over for review (NEH-260). The controls go in the layout's top bar;
	// the page puts them there because it holds the records. Operator and
	// admin only: the backend refuses promote and take-back to other roles.
	const topbar = getVolumeTopbar();
	// Whether this unit can restore freed files, from the volume's offsite state
	// the layout reads (NEH-380); unset until read and from an older backend.
	let volumeRestorable = $derived(
		topbar?.offsite && topbar.offsite.volumeId === volumeId ? topbar.offsite.restorable : undefined
	);
	let canHandOver = $derived(followsWorkflow && handsOver($userRole));

	$effect(() => {
		if (!topbar) return;
		topbar.actions = canHandOver && hasLoaded && loadedFor === volumeId ? handoverActions : null;
		return () => {
			topbar.actions = null;
		};
	});

	// After a free or a restore of the volume (NEH-248), the layout reloads the
	// records so each image's freed state is current.
	$effect(() => {
		if (!topbar) return;
		topbar.reloadRecords = () => loadRecords({ inPlace: true });
		return () => {
			topbar.reloadRecords = null;
		};
	});
</script>

{#snippet handoverActions()}
	<!-- Keyed so a dialog open on one volume does not survive into another. -->
	{#key volumeId}
		<HandoverControls
			{records}
			{volumeId}
			pending={pendingCount}
			missingSide={missingSidePending}
			onChanged={loadRecords}
		/>
	{/key}
{/snippet}

<div class="gallery-wrapper s-routes-dashboard-projects-project-id-volumes-volume-id-page">
	{#if followsWorkflow && pendingCount > 0 && firstPendingId !== null}
		<section
			class="retake-band s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			aria-labelledby="retake-band-title"
		>
			<svg
				width="28"
				height="28"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
				stroke-linecap="round"
				aria-hidden="true"
				class="retake-band-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			>
				<path
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					d="M3 12a9 9 0 1 0 3-6.7"
				/><path
					class="s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					d="M3 4v5h5"
				/>
			</svg>
			<h2
				id="retake-band-title"
				class="retake-band-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			>
				{$m.vol_band_title(pendingCount)}
			</h2>
			{#if canHandOver}
				<a
					class="btn btn-recapture retake-band-cta s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					href={retakeUrl(projectId, volumeId, firstPendingId)}>{$m.vol_band_cta}</a
				>
			{/if}
		</section>
	{/if}

	<!-- In the list view the legend is inside the Reorder bar instead -->
	{#if viewMode !== 'list'}
		<RecordStatusBar {records} />
	{/if}

	{#if reorderNotice}
		<div
			class="action-notice s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			role="alert"
		>
			<span class="action-notice-text s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>{reorderNotice}</span
			>
			<button
				class="action-notice-close s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				onclick={() => (reorderNotice = null)}
				aria-label={$m.common_close}
			>
				<span
					class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>close</span
				>
			</button>
		</div>
	{/if}

	{#if renumberedCount !== null}
		<div
			class="action-notice is-success s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			role="status"
		>
			<span class="action-notice-text s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>{$m.vol_renumber_done(renumberedCount)}</span
			>
			<button
				class="action-notice-close s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				onclick={() => (renumberedCount = null)}
				aria-label={$m.common_close}
			>
				<span
					class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>close</span
				>
			</button>
		</div>
	{/if}

	<div class="content-area s-routes-dashboard-projects-project-id-volumes-volume-id-page">
		{#if viewMode === 'spread'}
			<LeftSidebar
				{viewMode}
				currentRecord={selectedRecord}
				currentIndex={selectedIndex}
				totalRecords={records.length}
				userRole={$userRole}
				bind:brightness
				bind:contrast
				bind:saturation
				onRotateLeft={handleRotateLeft}
				onRotateRight={handleRotateRight}
				onRecordUpdated={async () => {
					await loadRecords();
				}}
				onRecapture={handleRecapture}
			/>
		{/if}

		<div class="center-column s-routes-dashboard-projects-project-id-volumes-volume-id-page">
			{#if isLoading}
				<div class="loading-state s-routes-dashboard-projects-project-id-volumes-volume-id-page">
					<div class="spinner s-routes-dashboard-projects-project-id-volumes-volume-id-page"></div>
					<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						>{$m.vol_loading_images}</span
					>
				</div>
			{:else if viewMode === 'grid'}
				<GridView
					{records}
					{volumeId}
					onRecordsUpdate={loadRecords}
					onReorderNotice={(n) => (reorderNotice = n)}
					onRenumbered={(id, n) => {
						if (id === volumeId) renumberedCount = n;
					}}
					onRecordClick={(r) => {
						selectedRecordId = r.id;
						viewMode = 'spread';
					}}
				/>
			{:else if viewMode === 'list'}
				<ListView
					{records}
					{volumeId}
					onRecordClick={(r) => {
						selectedRecordId = r.id;
						viewMode = 'spread';
					}}
					onRecordsUpdate={loadRecords}
					onReorderNotice={(n) => (reorderNotice = n)}
				/>
			{:else if viewMode === 'spread'}
				<ImageViewer
					{viewMode}
					{records}
					{selectedRecordId}
					{zoom}
					{rotation}
					{brightness}
					{contrast}
					{saturation}
					onPrev={handlePrev}
					onNext={handleNext}
					onOneToOneChange={(z) => (oneToOne = z)}
					restorable={volumeRestorable}
				/>
				<div class="thumbnail-area s-routes-dashboard-projects-project-id-volumes-volume-id-page">
					<ThumbnailStrip {records} {selectedRecordId} {viewMode} onSelect={handleSelect} />
				</div>
			{/if}
		</div>

		<RightToolbar
			{viewMode}
			{zoom}
			{oneToOne}
			{canExport}
			onViewModeChange={handleViewModeChange}
			onZoomChange={(z) => (zoom = z)}
			onExport={followsWorkflow ? () => (showChooserModal = true) : undefined}
			onDownloadPictures={followsWorkflow ? undefined : downloadImagesZip}
			onCopyToUsb={offersUsbCopy ? () => (showUsbDialog = true) : undefined}
			onExchangePages={offersPageExchange ? () => exchangeDialog?.open() : undefined}
		/>
	</div>
</div>

{#if offersPageExchange}
	{#key volumeId}
		<VolumeExchangePages
			bind:this={exchangeDialog}
			{volumeId}
			onExchanged={(forId) => {
				if (forId === volumeId) loadRecords({ inPlace: true });
			}}
		/>
	{/key}
{/if}

{#if inspectedRecord}
	<ImageViewerModal
		record={inspectedRecord}
		userRole={$userRole}
		onClose={() => (inspectedRecord = null)}
		onRetake={handleRetake}
		onDelete={handleDeleteRecord}
		restorable={volumeRestorable}
	/>
{/if}

{#if showUsbDialog}
	<UsbCopyDialog {volumeId} onClose={() => (showUsbDialog = false)} />
{/if}

{#if showExportModal}
	<div
		class="export-modal-backdrop s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		use:dismissible={{
			onDismiss: () => (showExportModal = false),
			escape: !isExporting,
			backdrop: !isExporting
		}}
	>
		<div
			class="export-modal-card dialog-fit s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			role="dialog"
			aria-modal="true"
			tabindex="-1"
			use:trapFocus
		>
			{#if isExporting}
				<div class="spinner s-routes-dashboard-projects-project-id-volumes-volume-id-page"></div>
				<h3
					class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{$m.vol_export_generating}
				</h3>
				<p
					class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{#if exportProgress && exportProgress.total > 0}
						{formatCount(exportProgress.done, $locale)} / {formatCount(
							exportProgress.total,
							$locale
						)}
					{:else}
						{$m.vol_export_copying}
					{/if}
				</p>
			{:else if exportResult}
				<span
					class="material-symbols-outlined icon-lg export-success-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>check_circle</span
				>
				<h3
					class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{$m.vol_export_done}
				</h3>
				<p
					class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{exportResult.zip_filename}
				</p>
				<div
					class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					<a
						href={volumesApi.getExportDownloadUrl(volumeId)}
						download
						class="btn-primary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>
						<span
							class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volumes-volume-id-page"
							>download</span
						>
						{$m.vol_download_zip}
					</a>
					<button
						class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						onclick={() => (showExportModal = false)}>{$m.common_close}</button
					>
				</div>
			{:else if exportError}
				<span
					class="material-symbols-outlined icon-lg export-error-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>error</span
				>
				<h3
					class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{$m.vol_err_export}
				</h3>
				<p
					class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{exportError}
				</p>
				<div
					class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					<button
						class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						onclick={() => (showExportModal = false)}>{$m.common_close}</button
					>
				</div>
			{/if}
		</div>
	</div>
{/if}
{#if deleteRecordError}
	<div
		class="export-modal-backdrop s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		use:dismissible={{ onDismiss: () => (deleteRecordError = null) }}
	>
		<div
			class="export-modal-card dialog-fit s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			role="dialog"
			aria-modal="true"
			tabindex="-1"
			use:trapFocus
		>
			<span
				class="material-symbols-outlined icon-lg export-error-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>error</span
			>
			<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
				{$m.vol_delete_record_error_title}
			</h3>
			<p
				class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			>
				{deleteRecordError}
			</p>
			<div
				class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			>
				<button
					class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					onclick={() => (deleteRecordError = null)}>{$m.common_close}</button
				>
			</div>
		</div>
	</div>
{/if}
{#if showBlockersModal}
	<div
		class="export-modal-backdrop s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		use:dismissible={{ onDismiss: () => (showBlockersModal = false) }}
	>
		<div
			class="export-modal-card dialog-fit s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			role="dialog"
			aria-modal="true"
			tabindex="-1"
			use:trapFocus
		>
			<span
				class="material-symbols-outlined icon-lg export-error-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>block</span
			>
			<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
				{$m.vol_export_blocked_title}
			</h3>
			<p
				class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			>
				{$m.vol_export_blocked_desc}
			</p>
			<ul class="blockers-list s-routes-dashboard-projects-project-id-volumes-volume-id-page">
				{#each blockingRecords as r (r.id)}
					<li class="s-routes-dashboard-projects-project-id-volumes-volume-id-page">
						<button
							class="blocker-item s-routes-dashboard-projects-project-id-volumes-volume-id-page"
							onclick={() => {
								showBlockersModal = false;
								inspectedRecord = r;
							}}
						>
							<span
								class="material-symbols-outlined icon-sm s-routes-dashboard-projects-project-id-volumes-volume-id-page"
								>image</span
							>
							{r.title || $m.record_fallback_title(r.id)}
						</button>
					</li>
				{/each}
			</ul>
			<div
				class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			>
				<button
					class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					onclick={() => (showBlockersModal = false)}>{$m.common_close}</button
				>
			</div>
		</div>
	</div>
{/if}
{#if showChooserModal}
	<div
		class="export-modal-backdrop s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		use:dismissible={{ onDismiss: () => (showChooserModal = false) }}
	>
		<div
			class="export-modal-card dialog-fit s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			role="dialog"
			aria-modal="true"
			tabindex="-1"
			use:trapFocus
		>
			<h3 class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page">
				{$m.vol_download_choose_title}
			</h3>
			<p
				class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			>
				{$m.vol_download_choose_desc}
			</p>
			<div class="chooser-options s-routes-dashboard-projects-project-id-volumes-volume-id-page">
				<button
					class="chooser-option s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					onclick={() => {
						showChooserModal = false;
						handleExport();
					}}
				>
					<span
						class="material-symbols-outlined chooser-icon bagit s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						>inventory_2</span
					>
					<span class="chooser-text s-routes-dashboard-projects-project-id-volumes-volume-id-page">
						<span
							class="chooser-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
							>{$m.vol_bagit_option_title}</span
						>
						<span class="chooser-desc s-routes-dashboard-projects-project-id-volumes-volume-id-page"
							>{$m.vol_bagit_option_desc}</span
						>
						<span
							class="chooser-chip amber s-routes-dashboard-projects-project-id-volumes-volume-id-page"
							><span
								class="material-symbols-outlined s-routes-dashboard-projects-project-id-volumes-volume-id-page"
								>lock</span
							>{$m.vol_bagit_requires_approval}</span
						>
					</span>
				</button>
				<button
					class="chooser-option s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					onclick={() => {
						showChooserModal = false;
						downloadImagesZip();
					}}
				>
					<span
						class="material-symbols-outlined chooser-icon images s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						>image</span
					>
					<span class="chooser-text s-routes-dashboard-projects-project-id-volumes-volume-id-page">
						<span
							class="chooser-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
							>{$m.vol_images_option_title}</span
						>
						<span class="chooser-desc s-routes-dashboard-projects-project-id-volumes-volume-id-page"
							>{$m.vol_images_option_desc}</span
						>
						<span
							class="chooser-chip green s-routes-dashboard-projects-project-id-volumes-volume-id-page"
							><span
								class="material-symbols-outlined s-routes-dashboard-projects-project-id-volumes-volume-id-page"
								>check</span
							>{$m.vol_images_always}</span
						>
					</span>
				</button>
				{#if canDownloadManifest}
					<button
						class="chooser-option s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						onclick={() => {
							showChooserModal = false;
							downloadCaptureManifest();
						}}
					>
						<span
							class="material-symbols-outlined chooser-icon bagit s-routes-dashboard-projects-project-id-volumes-volume-id-page"
							>view_list</span
						>
						<span
							class="chooser-text s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						>
							<span
								class="chooser-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
								>{$m.vol_manifest_option_title}</span
							>
							<span
								class="chooser-desc s-routes-dashboard-projects-project-id-volumes-volume-id-page"
								>{$m.vol_manifest_option_desc}</span
							>
							<span
								class="chooser-chip amber s-routes-dashboard-projects-project-id-volumes-volume-id-page"
								><span
									class="material-symbols-outlined s-routes-dashboard-projects-project-id-volumes-volume-id-page"
									>lock</span
								>{$m.vol_manifest_requires}</span
							>
						</span>
					</button>
				{/if}
			</div>
			<div
				class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			>
				<button
					class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					onclick={() => (showChooserModal = false)}>{$m.common_close}</button
				>
			</div>
		</div>
	</div>
{/if}
{#if isZipping || zipError}
	<div
		class="export-modal-backdrop s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		use:dismissible={{
			onDismiss: () => (zipError = null),
			escape: !isZipping,
			backdrop: !isZipping
		}}
	>
		<div
			class="export-modal-card dialog-fit s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			role="dialog"
			aria-modal="true"
			tabindex="-1"
			use:trapFocus
		>
			{#if isZipping}
				<div class="spinner s-routes-dashboard-projects-project-id-volumes-volume-id-page"></div>
				<h3
					class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{$m.vol_zip_generating}
				</h3>
				<p
					class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{zipProgress}%
				</p>
			{:else if zipError}
				<span
					class="material-symbols-outlined icon-lg export-error-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>error</span
				>
				<h3
					class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{$m.vol_zip_error}
				</h3>
				<!-- The generic failure is the title alone. -->
				{#if zipError !== $m.vol_zip_error}<p
						class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>
						{zipError}
					</p>{/if}
				<div
					class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					<button
						class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						onclick={() => (zipError = null)}>{$m.common_close}</button
					>
				</div>
			{/if}
		</div>
	</div>
{/if}

{#if isManifestLoading || manifestRefusal || manifestError}
	<div
		class="export-modal-backdrop s-routes-dashboard-projects-project-id-volumes-volume-id-page"
		use:dismissible={{
			onDismiss: () => {
				manifestRefusal = null;
				manifestError = null;
			},
			escape: !isManifestLoading,
			backdrop: !isManifestLoading
		}}
	>
		<div
			class="export-modal-card dialog-fit s-routes-dashboard-projects-project-id-volumes-volume-id-page"
			role="dialog"
			aria-modal="true"
			tabindex="-1"
			use:trapFocus
		>
			{#if isManifestLoading}
				<div class="spinner s-routes-dashboard-projects-project-id-volumes-volume-id-page"></div>
				<h3
					class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{$m.vol_manifest_preparing}
				</h3>
			{:else if manifestRefusal}
				<span
					class="material-symbols-outlined icon-lg export-error-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>block</span
				>
				<h3
					class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{$m.vol_manifest_refused_title}
				</h3>
				<p
					class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{$m.vol_manifest_refused_body}
				</p>
				<ul class="manifest-problems s-routes-dashboard-projects-project-id-volumes-volume-id-page">
					{#each manifestRefusal.problems as problem, i (i)}
						<li class="s-routes-dashboard-projects-project-id-volumes-volume-id-page">
							<span class="s-routes-dashboard-projects-project-id-volumes-volume-id-page"
								>{problem.text}</span
							>
							{#if problem.records}
								<span
									class="manifest-problem-records s-routes-dashboard-projects-project-id-volumes-volume-id-page"
									>{problem.records}</span
								>
							{/if}
						</li>
					{/each}
				</ul>
				<div
					class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					<button
						class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						onclick={() => (manifestRefusal = null)}>{$m.common_close}</button
					>
				</div>
			{:else if manifestError}
				<span
					class="material-symbols-outlined icon-lg export-error-icon s-routes-dashboard-projects-project-id-volumes-volume-id-page"
					>error</span
				>
				<h3
					class="export-modal-title s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{$m.vol_manifest_err_title}
				</h3>
				<p
					class="export-modal-subtitle s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					{manifestError}
				</p>
				<div
					class="export-modal-actions s-routes-dashboard-projects-project-id-volumes-volume-id-page"
				>
					<button
						class="btn-secondary s-routes-dashboard-projects-project-id-volumes-volume-id-page"
						onclick={() => (manifestError = null)}>{$m.common_close}</button
					>
				</div>
			{/if}
		</div>
	</div>
{/if}
