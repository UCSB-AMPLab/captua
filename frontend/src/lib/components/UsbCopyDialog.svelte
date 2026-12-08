<script lang="ts" generics="S extends UsbCopyProgress">
	// A copy of pictures to a USB drive plugged into the unit, for any source:
	// a testing volume (NEH-391) or a person's quick scan (NEH-354). The
	// caller gives the three requests (`listDrives`, `start`, `status`), the
	// lines that describe a finished copy (`doneLines`), and the message for
	// each failure code (`failureText`).
	//
	// On open the dialog asks for the drives. The person chooses one (the
	// only drive is chosen already) and Copy starts the job; the dialog then
	// polls its status every 700 ms, the export job's interval, and shows the
	// files done of the total and a bar by bytes. A job that ends `done` is
	// described by `doneLines`; one that ends `failed`, or a refusal of the
	// start, shows the message for its code. `onEnded` is told of either end.
	//
	// The copy runs in the backend whatever the dialog does. A status request
	// that fails (other than a 404) leaves the dialog polling; after
	// UNREACHABLE_AFTER failures in a row a line says the progress cannot be
	// read. A 404 means the unit no longer knows the job. When the drive list
	// names a copy of this caller's (`mine`) the dialog follows it; when
	// another copy holds the unit's one slot (`busy`) it says the unit is
	// busy and offers no copy. Closing the dialog does not cancel a copy,
	// since the backend has no route for it. The polling stops with the
	// dialog, and a reopened dialog lists the drives again. When `key`
	// changes (the page shows another volume or session) the dialog closes.
	//
	// Version: 0.5.0

	import { onDestroy, onMount, untrack } from 'svelte';
	import { ApiError, type UsbCopyProgress, type UsbDrive, type UsbDriveChoice } from '$lib/api';
	import { m, locale, type Messages } from '$lib/i18n';
	import { dismissible, trapFocus } from '$lib/dialog';
	import { formatBytes } from '$lib/format-bytes';
	import { usbFailureCode } from '$lib/testing-space';

	let {
		key,
		listDrives,
		start,
		status: readStatus,
		doneLines,
		failureText,
		onEnded,
		onClose
	}: {
		key: unknown;
		listDrives: () => Promise<UsbDriveChoice>;
		start: (device: string) => Promise<{ job_id: string }>;
		status: (jobId: string) => Promise<S>;
		doneLines: (status: S, msgs: Messages) => string[];
		failureText: (code: string | null | undefined, msgs: Messages) => string | null;
		onEnded?: (status: S) => void;
		onClose: () => void;
	} = $props();

	// The polling interval of the export job.
	const POLL_MS = 700;
	// Failed status requests in a row after which the progress is said to be unreadable.
	const UNREACHABLE_AFTER = 3;

	type Phase = 'choose' | 'starting' | 'copying' | 'done' | 'failed';

	let phase = $state<Phase>('choose');
	let loading = $state(true);
	let listError = $state(false);
	let drives = $state<UsbDrive[]>([]);
	let selected = $state<string | null>(null);
	let status = $state<S | null>(null);
	let failure = $state<string | null>(null);
	// The message of a refused start, shown above the drive list.
	let startError = $state<string | null>(null);
	// Another copy holds the unit's one slot.
	let busyElsewhere = $state(false);
	let pollFailures = $state(0);

	let alive = true;
	let timer: ReturnType<typeof setTimeout> | null = null;
	// Number of the last list request: only that one may write the list.
	let listSeq = 0;

	async function loadDrives() {
		const seq = ++listSeq;
		loading = true;
		listError = false;
		startError = null;
		try {
			const body = await listDrives();
			if (!alive || seq !== listSeq) return;
			showDrives(body);
		} catch {
			if (!alive || seq !== listSeq) return;
			drives = [];
			selected = null;
			listError = true;
		} finally {
			if (alive && seq === listSeq) loading = false;
		}
	}

	// The drives as listed. A copy of this caller's is followed; another copy
	// hides the list. The only drive is chosen; of several, the one chosen
	// stays chosen while it is listed.
	function showDrives(body: UsbDriveChoice) {
		busyElsewhere = false;
		if (body.mine) {
			phase = 'copying';
			schedule(body.mine);
			return;
		}
		if (body.busy) {
			busyElsewhere = true;
			drives = [];
			selected = null;
			return;
		}
		drives = body.drives;
		if (drives.length === 1) selected = drives[0].name;
		else if (!drives.some((d) => d.name === selected)) selected = null;
	}

	onMount(loadDrives);

	function stopPolling() {
		alive = false;
		if (timer) clearTimeout(timer);
		timer = null;
	}

	onDestroy(stopPolling);

	let shownFor = untrack(() => key);
	$effect(() => {
		if (key !== shownFor) {
			shownFor = key;
			stopPolling();
			untrack(onClose);
		}
	});

	function failWith(code: string | null | undefined) {
		failure = failureText(code, $m) ?? $m.testing_err_other;
		phase = 'failed';
	}

	async function begin() {
		if (!selected || phase !== 'choose') return;
		phase = 'starting';
		try {
			const { job_id } = await start(selected);
			if (!alive) return;
			phase = 'copying';
			schedule(job_id);
		} catch (err) {
			if (!alive) return;
			// Back to the list, with the message above it.
			startError = failureText(usbFailureCode(err), $m) ?? $m.testing_err_other;
			phase = 'choose';
		}
	}

	function schedule(jobId: string) {
		timer = setTimeout(() => poll(jobId), POLL_MS);
	}

	async function poll(jobId: string) {
		timer = null;
		if (!alive) return;
		try {
			const st = await readStatus(jobId);
			if (!alive) return;
			status = st;
			pollFailures = 0;
			showStatus(st, jobId);
		} catch (err) {
			if (!alive) return;
			pollFailed(err, jobId);
		}
	}

	// A status read: the end of the copy, or the next poll.
	function showStatus(st: S, jobId: string) {
		if (st.state === 'done') {
			phase = 'done';
			onEnded?.(st);
		} else if (st.state === 'failed') {
			failWith(st.error);
			onEnded?.(st);
		} else {
			schedule(jobId);
		}
	}

	// A failed status read: a 404 means the unit no longer knows the job;
	// anything else counts as one more failure and polls again.
	function pollFailed(err: unknown, jobId: string) {
		if (err instanceof ApiError && err.status === 404) {
			failure = $m.testing_usb_err_lost;
			phase = 'failed';
			return;
		}
		pollFailures += 1;
		schedule(jobId);
	}

	let driveName = (d: UsbDrive) => d.label || d.name;
</script>

<div class="export-modal-backdrop" use:dismissible={{ onDismiss: onClose }}>
	<div
		class="export-modal-card dialog-fit usb-card"
		role="dialog"
		aria-modal="true"
		aria-labelledby="usb-title"
		tabindex="-1"
		use:trapFocus
	>
		<h3 class="export-modal-title" id="usb-title">{$m.testing_usb_copy}</h3>

		{#if phase === 'choose'}
			{#if startError}
				<p class="export-modal-subtitle">{startError}</p>
			{/if}
			{#if loading}
				<p class="export-modal-subtitle">{$m.testing_usb_loading}</p>
			{:else if busyElsewhere}
				<p class="export-modal-subtitle">{$m.testing_usb_err_copy_busy}</p>
			{:else if listError}
				<p class="export-modal-subtitle">{$m.testing_usb_err_list}</p>
			{:else if drives.length === 0}
				<p class="export-modal-subtitle">{$m.testing_usb_none}</p>
			{:else}
				<div class="usb-drives" role="radiogroup" aria-label={$m.testing_usb_list_label}>
					{#each drives as d (d.name)}
						<label class="usb-drive">
							<input type="radio" name="usb-drive" value={d.name} bind:group={selected} />
							<span
								>{$m.testing_usb_drive(driveName(d), formatBytes(d.size, $locale), d.fstype)}</span
							>
						</label>
					{/each}
				</div>
			{/if}
			<div class="export-modal-actions">
				<button class="btn-secondary" onclick={loadDrives} disabled={loading}
					>{$m.testing_usb_refresh}</button
				>
				{#if !busyElsewhere}
					<button class="btn-primary" onclick={begin} disabled={!selected || loading}
						>{$m.testing_usb_start}</button
					>
				{/if}
				<button class="btn-secondary" onclick={onClose}>{$m.common_close}</button>
			</div>
		{:else if phase === 'starting' || phase === 'copying'}
			{#if status}
				<p class="export-modal-subtitle">{$m.testing_usb_files(status.done, status.total)}</p>
				<progress
					class="usb-bar"
					aria-label={$m.testing_usb_progress_label}
					value={status.bytes_done}
					max={status.bytes_total > 0 ? status.bytes_total : 1}
				></progress>
				<p class="usb-bytes">
					{$m.testing_usb_bytes(
						formatBytes(status.bytes_done, $locale),
						formatBytes(status.bytes_total, $locale)
					)}
				</p>
			{:else}
				<p class="export-modal-subtitle">{$m.testing_usb_starting}</p>
			{/if}
			{#if pollFailures >= UNREACHABLE_AFTER}
				<p class="usb-note">{$m.testing_usb_status_unreachable}</p>
			{/if}
			<p class="usb-note">{$m.testing_usb_close_note}</p>
			<div class="export-modal-actions">
				<button class="btn-secondary" onclick={onClose}>{$m.common_close}</button>
			</div>
		{:else if phase === 'done' && status}
			{#each doneLines(status, $m) as line, n (n)}
				<p class="export-modal-subtitle">{line}</p>
			{/each}
			<div class="export-modal-actions">
				<button class="btn-secondary" onclick={onClose}>{$m.common_close}</button>
			</div>
		{:else if phase === 'failed'}
			<p class="export-modal-subtitle">{failure}</p>
			<div class="export-modal-actions">
				<button class="btn-secondary" onclick={onClose}>{$m.common_close}</button>
			</div>
		{/if}
	</div>
</div>
