<script lang="ts">
	// Quick scan (NEH-354): JPEG pictures taken with the unit's cameras
	// outside every project and volume, collected by download and then
	// removed from the unit.
	//
	// Full screen, like the capture screen, outside the (dashboard) group, so
	// it checks the session itself, asking the backend again so that a quick
	// scan switched off since sign-in is seen: anyone but an administrator or
	// an operator with quick scan switched on, or a quick-scan-only account
	// (canQuickScan), is sent to the overview, except an administrator or an
	// operator whose quick scan is switched off and whose session still holds
	// pictures (NEH-491, collectsQuickScanOnly). For them the screen reads
	// their session only: it shows the pictures and every way to collect or
	// remove them, says that an administrator turned quick scan off for their
	// account, and offers no camera, no Take picture, no Finish and no capture
	// key, and reads nothing from the cameras. With no pictures they are sent
	// to the overview too. A read of their session that fails sends them
	// nowhere: the screen says it went wrong and offers Retry, which reads
	// the session again.
	//
	// A quick-scan-only account (NEH-354) has this screen only: its header
	// has no link back to the overview, but its language and its account
	// menu (QuickScanAccountBar), with no power control. For every account
	// the unit is read once (ensureUnit), so the unit's capture key works
	// here; the backend gives a quick-scan-only account a reduced answer.
	//
	// The person chooses Both cameras, Left camera or Right camera; the
	// backend decides which body is which from the roles confirmed in the
	// camera set-up. While the set-up is needed the screen says so and offers
	// no capture button. The first picture starts the session. Each press of
	// Take picture, or of the capture key, sends one capture with an id of its
	// own; a capture that got no answer is sent again with the same id, so the
	// backend answers it from what it stored instead of taking it twice.
	//
	// The pictures are shown in the order they were taken, each with Enlarge
	// and Delete, with their count and the space they take. Download (ZIP)
	// downloads them all; the screen then reads the session every
	// POLL_DOWNLOAD_MS until the backend has recorded the whole download, and
	// asks whether the ZIP opened with every picture. Only that confirmation
	// removes them from the unit. Remove without collecting removes them
	// after a confirmation. While a capture of this page is pending, the
	// download, the confirmation and Remove without collecting are disabled.
	//
	// Where the person is decides how the pictures are collected. The screen
	// asks the backend directly once (isLocalUnit, first-run.ts): on the unit's
	// own screen it offers Copy to USB drive (the shared UsbCopyDialog) and
	// Collect on another device (CollectElsewhere, the unit's addresses and
	// the steps), and no download, which would be saved on the unit itself;
	// on any other device it offers Download (ZIP) only. The drive list and
	// the start of a copy go to the backend's loopback address directly, with
	// the session cookie: the backend refuses them through nginx
	// (app/api/quick_scan.py, app/core/kiosk_cors.py); the copy's status goes
	// through nginx as every other request. Until the answer is
	// known neither is offered. A confirmation already asked for after a
	// download is shown on both. After a copy that checked every picture and
	// released the drive, the backend removes the pictures from the unit; a
	// copy that removed nothing says why, and the session is read again.
	//
	// Taking pictures holds the cameras: from the first picture, and for ten
	// minutes after each one while the session is not finished, another
	// person's camera work is refused (app/core/camera_hold.py). Starting a
	// session holds nothing. Finish gives the cameras up and keeps the
	// pictures for volume; the next picture takes the hold again. A start or a capture refused because another person holds
	// the cameras, or did camera work a few minutes ago, says who.
	//
	// While the session holds pictures, the screen says until when Captua
	// keeps them if nobody collects them (QuickScanExpiry): 7 days after the
	// last picture, or 24 hours after a download that was not confirmed.
	//
	// Version: 0.5.0

	import { onDestroy, onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import {
		camerasApi,
		hasContinuousPreview,
		quickScanApi,
		type QuickScanCameras,
		type QuickScanUsbStatus,
		type QuickScanSession
	} from '$lib/api';
	import { m } from '$lib/i18n';
	import { authStore } from '$lib/stores/auth';
	import { requireSession } from '$lib/stores/session';
	import { canQuickScan, collectsQuickScanOnly, ensureUnit, quickScanOnly } from '$lib/unit-mode';
	import {
		cameraIndices,
		hasQuickScanPictures,
		nextCollectStep,
		quickScanErrorText,
		usbCopyDoneLines,
		usbCopyFailureText,
		type CollectStep
	} from '$lib/quick-scan';
	import { newClientCaptureId } from '$lib/capture-check';
	import { captureChords } from '$lib/capture-key-unit';
	import { shouldTrigger } from '$lib/capture-key';
	import { dialogOpen, dismissible, trapFocus } from '$lib/dialog';
	import { directBackendBase, isLocalUnit } from '$lib/first-run';
	import UsbCopyDialog from '$lib/components/UsbCopyDialog.svelte';
	import QuickScanPane from './QuickScanPane.svelte';
	import QuickScanDownload from './QuickScanDownload.svelte';
	import QuickScanAccountBar from './QuickScanAccountBar.svelte';
	import CollectElsewhere from './CollectElsewhere.svelte';
	import QuickScanExpiry from './QuickScanExpiry.svelte';

	const POLL_DOWNLOAD_MS = 2000;

	let allowed = $state(false);
	// Quick scan is switched off for this person: they collect, they take nothing (NEH-491).
	let collectOnly = $state(false);
	// The session of a collect-only person could not be read (NEH-491).
	let readFailed = $state(false);
	let loading = $state(true);
	let session = $state<QuickScanSession | null>(null);
	let needsSetup = $state(false);
	let indices = $state<{ left: number | null; right: number | null }>({ left: null, right: null });
	let continuous = $state(true);
	let cameras = $state<QuickScanCameras>('both');
	let capturing = $state(false);
	let busy = $state(false);
	let error = $state('');
	let step = $state<CollectStep>('idle');
	let enlarged = $state<number | null>(null);
	let confirmDiscard = $state(false);
	// How many pictures the last removal took off the unit, for its line.
	let removedCount = $state(0);
	// Whether this is the unit's own screen; null until the backend has answered.
	let onUnit = $state<boolean | null>(null);
	// The backend's loopback address, for the drive list and the start of a copy.
	let directBase = $state<string | null>(null);
	// The session the USB copy dialog copies, while it is open.
	let usbFor = $state<string | null>(null);
	let showElsewhere = $state(false);
	let usbButton = $state<HTMLButtonElement | null>(null);
	let elsewhereButton = $state<HTMLButtonElement | null>(null);

	// The id of a capture that got no answer, sent again with the next press.
	let pendingCaptureId: string | null = null;
	let keyHeld = false;
	let pollTimer: ReturnType<typeof setTimeout> | null = null;
	let discardButton = $state<HTMLButtonElement | null>(null);
	let enlargeOpener: HTMLElement | null = null;
	const sessionCheck = new AbortController();

	let ready = $derived(allowed && !collectOnly && !loading && !needsSetup);
	let onlyQuickScan = $derived(quickScanOnly($authStore.user?.role));
	let images = $derived(session?.images ?? []);

	function applySession(next: QuickScanSession | null) {
		session = next;
		step = next ? nextCollectStep(step, next.downloaded_at) : step;
	}

	onMount(async () => {
		if (!(await requireSession({ revalidate: true, signal: sessionCheck.signal }))) return;
		const user = authStore.getUser();
		if (!canQuickScan(user)) {
			if (!collectsQuickScanOnly(user)) {
				goto('/dashboard');
				return;
			}
			collectOnly = true;
			if (!(await readCollectSession()) && !readFailed) return;
		}
		allowed = true;
		ensureUnit();
		directBase = directBackendBase(window.location.hostname);
		void isLocalUnit(directBase).then((local) => {
			onUnit = local;
		});
		if (collectOnly) {
			loading = false;
			return;
		}
		try {
			const [current, setup, devices, caps] = await Promise.all([
				quickScanApi.session(),
				camerasApi.getSetup().catch(() => null),
				camerasApi.listDevices().catch(() => []),
				camerasApi.getCapabilities().catch(() => null)
			]);
			applySession(current);
			needsSetup = setup?.needs_setup === true;
			indices = cameraIndices(devices);
			continuous = hasContinuousPreview(caps);
		} catch (e) {
			console.error('[QuickScan] Error loading the screen:', e);
			error = quickScanErrorText(e, $m);
		} finally {
			loading = false;
		}
	});

	// The session of a person whose quick scan is switched off: true when it
	// holds pictures, which the screen then shows. With no pictures the person
	// is sent to the overview; a read that fails sets readFailed, and the
	// screen says so and offers a new try.
	async function readCollectSession(): Promise<boolean> {
		let held: QuickScanSession | null;
		try {
			held = await quickScanApi.session();
		} catch (e) {
			console.error('[QuickScan] Error reading the session:', e);
			readFailed = true;
			return false;
		}
		readFailed = false;
		if (!hasQuickScanPictures(held)) {
			goto('/dashboard');
			return false;
		}
		applySession(held);
		return true;
	}

	async function retryCollectRead() {
		if (busy) return;
		busy = true;
		try {
			await readCollectSession();
		} finally {
			busy = false;
		}
	}

	onDestroy(() => {
		sessionCheck.abort();
		if (pollTimer) clearTimeout(pollTimer);
	});

	function hasCode(e: unknown): boolean {
		const detail = (e as { detail?: unknown } | null)?.detail;
		return typeof detail === 'object' && detail !== null && 'code' in detail;
	}

	// Starts a session for the first picture. A session opened elsewhere (409
	// quick_scan_session_open) is read; any other refusal, such as another
	// person's hold, is thrown, to be shown.
	async function openSession() {
		try {
			applySession(await quickScanApi.start());
		} catch (e) {
			const current = await quickScanApi.session();
			if (!current) throw e;
			applySession(current);
		}
	}

	async function takePicture() {
		if (capturing || !ready) return;
		capturing = true;
		error = '';
		try {
			if (!session) await openSession();
			if (!session) throw new Error('No quick scan session');
			pendingCaptureId ??= newClientCaptureId();
			const answer = await quickScanApi.capture(session.id, cameras, pendingCaptureId);
			pendingCaptureId = null;
			if (step === 'removed') step = 'idle';
			applySession(answer.session);
		} catch (e) {
			console.error('[QuickScan] Error taking the picture:', e);
			// A refusal is final: the next press is a new capture.
			if (hasCode(e)) pendingCaptureId = null;
			error = quickScanErrorText(e, $m);
		} finally {
			capturing = false;
		}
	}

	async function deletePicture(seq: number) {
		if (!session || busy) return;
		busy = true;
		error = '';
		try {
			applySession(await quickScanApi.deleteImage(session.id, seq));
		} catch (e) {
			console.error('[QuickScan] Error deleting a picture:', e);
			error = quickScanErrorText(e, $m);
		} finally {
			busy = false;
		}
	}

	async function finishScan() {
		if (!session || busy) return;
		busy = true;
		error = '';
		try {
			applySession(await quickScanApi.finish());
		} catch (e) {
			console.error('[QuickScan] Error finishing:', e);
			error = quickScanErrorText(e, $m);
		} finally {
			busy = false;
		}
	}

	function pollDownload() {
		if (pollTimer) clearTimeout(pollTimer);
		pollTimer = setTimeout(async () => {
			pollTimer = null;
			if (step !== 'waiting' || !session) return;
			try {
				applySession(await quickScanApi.session());
			} catch (e) {
				console.error('[QuickScan] Error reading the session:', e);
			}
			if (step === 'waiting') pollDownload();
		}, POLL_DOWNLOAD_MS);
	}

	function downloadStarted() {
		error = '';
		step = 'waiting';
		pollDownload();
	}

	async function remove(how: 'collected' | 'discard') {
		if (!session || busy) return;
		busy = true;
		error = '';
		try {
			const removed =
				how === 'collected'
					? await quickScanApi.collected(session.id)
					: await quickScanApi.discard(session.id);
			removedCount = removed.removed;
			session = null;
			step = 'removed';
			confirmDiscard = false;
		} catch (e) {
			console.error('[QuickScan] Error removing the pictures:', e);
			error = quickScanErrorText(e, $m);
		} finally {
			busy = false;
		}
	}

	async function listUsbDrives() {
		if (!directBase) throw new Error('Not on the unit');
		const body = await quickScanApi.usbDrives(directBase);
		const mine = body.active && body.active.session_id === usbFor ? body.active.job_id : null;
		return { drives: body.drives, mine, busy: body.busy && mine === null };
	}

	// A copy ended: removed pictures end the session here; otherwise it is read again.
	async function usbEnded(status: QuickScanUsbStatus) {
		if (status.removed !== null) {
			removedCount = status.removed;
			session = null;
			step = 'removed';
			return;
		}
		try {
			applySession(await quickScanApi.session());
		} catch (e) {
			console.error('[QuickScan] Error reading the session:', e);
		}
	}

	function openEnlarged(seq: number, opener: HTMLElement) {
		enlargeOpener = opener;
		enlarged = seq;
	}

	function onKeydown(event: KeyboardEvent) {
		const trigger = shouldTrigger(event, {
			chords: $captureChords,
			modalOpen: $dialogOpen,
			activeElement: document.activeElement,
			keyHeld,
			capturing,
			ready
		});
		if (trigger) {
			event.preventDefault();
			keyHeld = true;
			void takePicture();
		}
	}

	function onKeyup() {
		keyHeld = false;
	}

	const CAMERA_CHOICES: {
		value: QuickScanCameras;
		key: 'qs_both_cameras' | 'qs_left_camera' | 'qs_right_camera';
	}[] = [
		{ value: 'both', key: 'qs_both_cameras' },
		{ value: 'left', key: 'qs_left_camera' },
		{ value: 'right', key: 'qs_right_camera' }
	];
</script>

<svelte:window onkeydown={onKeydown} onkeyup={onKeyup} />

{#if allowed}
	<div class="qs-screen">
		<header class="qs-header">
			{#if !onlyQuickScan}
				<a class="btn btn-ghost" href="/dashboard">{$m.qs_back}</a>
			{/if}
			<h1 class="qs-title">{$m.nav_quick_scan}</h1>
			<p class="qs-summary" role="status">
				{$m.qs_count(session?.count ?? 0)} · {$m.qs_size(session?.bytes ?? 0)}
			</p>
			{#if onlyQuickScan}
				<QuickScanAccountBar />
			{/if}
		</header>

		{#if readFailed}
			<p class="qs-message" role="alert">{$m.qs_err_other}</p>
			<button class="btn btn-ghost qs-retry" onclick={retryCollectRead} disabled={busy}>
				{$m.common_retry}
			</button>
		{:else if collectOnly}
			<p class="qs-notice" role="status">{$m.qs_switched_off}</p>
		{:else if needsSetup}
			<p class="qs-message" role="alert">{$m.qs_err_setup_needed}</p>
		{:else if !loading}
			<div class="qs-panes">
				{#if cameras !== 'right'}
					<QuickScanPane
						cameraIndex={indices.left}
						label={$m.qs_left_camera}
						{continuous}
						paused={capturing}
					/>
				{/if}
				{#if cameras !== 'left'}
					<QuickScanPane
						cameraIndex={indices.right}
						label={$m.qs_right_camera}
						{continuous}
						paused={capturing}
					/>
				{/if}
			</div>

			<div class="qs-controls">
				<fieldset class="qs-cameras">
					<legend class="visually-hidden">{$m.qs_cameras_legend}</legend>
					{#each CAMERA_CHOICES as choice (choice.value)}
						<label class="qs-camera-choice">
							<input
								type="radio"
								name="qs-cameras"
								value={choice.value}
								bind:group={cameras}
								disabled={capturing}
							/>
							<span>{$m[choice.key]}</span>
						</label>
					{/each}
				</fieldset>
				<button
					class="btn btn-primary qs-capture"
					onclick={takePicture}
					disabled={!ready || capturing}
				>
					{capturing ? $m.qs_capturing : $m.qs_capture}
				</button>
				{#if session && !session.finished_at}
					<button class="btn btn-ghost qs-finish" onclick={finishScan} disabled={busy || capturing}>
						{$m.qs_finish}
					</button>
				{/if}
			</div>
		{/if}

		{#if session?.finished_at && !collectOnly}
			<p class="qs-notice" role="status">{$m.qs_finished}</p>
		{/if}
		{#if session && session.count > 0 && session.expires_at && step !== 'removed'}
			<QuickScanExpiry {session} />
		{/if}

		{#if error}
			<p class="qs-message" role="alert">{error}</p>
		{/if}
		{#if step === 'removed'}
			<p class="qs-notice" role="status">{$m.qs_removed(removedCount)}</p>
		{/if}

		{#if session && images.length > 0}
			<ol class="qs-strip">
				{#each images as image, n (image.seq)}
					<li class="qs-thumb">
						<button
							class="qs-thumb-open"
							aria-label={$m.qs_enlarge(n + 1)}
							onclick={(e) => openEnlarged(image.seq, e.currentTarget)}
						>
							{#if image.has_thumbnail}
								<img
									src={quickScanApi.thumbnailUrl(session.id, image.seq)}
									alt={$m.qs_picture_alt(n + 1)}
								/>
							{:else}
								<span>{$m.qs_picture_alt(n + 1)}</span>
							{/if}
						</button>
						<button
							class="btn btn-ghost qs-thumb-delete"
							aria-label={$m.qs_delete_picture(n + 1)}
							onclick={() => deletePicture(image.seq)}
							disabled={busy || capturing}>×</button
						>
					</li>
				{/each}
			</ol>

			<div class="qs-footer">
				{#if onUnit === true}
					<button
						class="btn btn-primary qs-copy-usb"
						bind:this={usbButton}
						onclick={() => (usbFor = session?.id ?? null)}
						disabled={busy || capturing}
					>
						{$m.qs_copy_usb}
					</button>
					<button
						class="btn btn-ghost qs-collect-elsewhere"
						bind:this={elsewhereButton}
						onclick={() => (showElsewhere = true)}
					>
						{$m.qs_collect_elsewhere}
					</button>
				{/if}
				{#if onUnit === false || (onUnit === true && step === 'confirm')}
					<QuickScanDownload
						{session}
						{step}
						busy={busy || capturing}
						offerDownload={onUnit === false}
						onDownload={downloadStarted}
						onConfirm={() => remove('collected')}
					/>
				{/if}
				<button
					class="btn btn-ghost qs-discard"
					bind:this={discardButton}
					onclick={() => (confirmDiscard = true)}
					disabled={busy || capturing}
				>
					{$m.qs_discard}
				</button>
			</div>
		{:else if !loading && !needsSetup && !collectOnly && step !== 'removed'}
			<p class="qs-empty">{$m.qs_empty}</p>
		{/if}
	</div>

	{#if confirmDiscard && session}
		<div
			class="qs-backdrop"
			use:dismissible={{ onDismiss: () => (confirmDiscard = false), escape: !busy }}
		>
			<div
				class="qs-dialog dialog-fit"
				role="dialog"
				aria-modal="true"
				aria-labelledby="qs-discard-question"
				tabindex="-1"
				use:trapFocus={{ returnTo: () => discardButton }}
			>
				<p class="qs-dialog-text" id="qs-discard-question">
					{$m.qs_discard_question(session.count)}
				</p>
				<div class="qs-dialog-actions">
					<button class="btn btn-ghost" onclick={() => (confirmDiscard = false)} disabled={busy}>
						{$m.common_cancel}
					</button>
					<button
						class="btn btn-primary"
						onclick={() => remove('discard')}
						disabled={busy || capturing}
					>
						{$m.qs_discard_yes}
					</button>
				</div>
			</div>
		</div>
	{/if}

	{#if usbFor}
		{@const sid = usbFor}
		<UsbCopyDialog
			key={sid}
			listDrives={listUsbDrives}
			start={(device) => quickScanApi.startUsbCopy(sid, device, directBase ?? '')}
			status={(jobId: string): Promise<QuickScanUsbStatus> =>
				quickScanApi.usbCopyStatus(sid, jobId)}
			doneLines={usbCopyDoneLines}
			failureText={usbCopyFailureText}
			onEnded={usbEnded}
			onClose={() => {
				usbFor = null;
				usbButton?.focus();
			}}
		/>
	{/if}

	{#if showElsewhere}
		<CollectElsewhere onClose={() => (showElsewhere = false)} returnTo={() => elsewhereButton} />
	{/if}

	{#if enlarged !== null && session}
		<div class="qs-backdrop" use:dismissible={{ onDismiss: () => (enlarged = null), escape: true }}>
			<div
				class="qs-dialog qs-dialog-picture dialog-fit"
				role="dialog"
				aria-modal="true"
				aria-label={$m.qs_picture_alt(images.findIndex((i) => i.seq === enlarged) + 1)}
				tabindex="-1"
				use:trapFocus={{ returnTo: () => enlargeOpener }}
			>
				<img
					class="qs-picture"
					src={quickScanApi.fileUrl(session.id, enlarged)}
					alt={$m.qs_picture_alt(images.findIndex((i) => i.seq === enlarged) + 1)}
				/>
				<div class="qs-dialog-actions">
					<button class="btn btn-ghost" onclick={() => (enlarged = null)}>{$m.common_close}</button>
				</div>
			</div>
		</div>
	{/if}
{/if}
