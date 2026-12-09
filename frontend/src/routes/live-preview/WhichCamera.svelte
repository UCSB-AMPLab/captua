<script lang="ts">
	// "Which camera is this?" (NEH-343), the camera check's step that tells
	// Captua which page each camera photographs. A camera's role is the page
	// it photographs; the unit stores it per camera body (NEH-342).
	//
	// The capture screen opens it by itself when GET /cameras/setup says
	// set-up is needed; then nothing dismisses it (no Cancel, Escape and the
	// backdrop do nothing) and the capture screen takes no capture. The
	// operator is not held here, though: "Leave the capture screen"
	// (`onLeave`) goes where the capture screen's back button goes, in every
	// variant, and the step shows again on coming back. It is also opened by
	// hand from the camera check's camera details, when it can be cancelled
	// and has no "Leave". The capture screen owns `setup`; this screen reads
	// the device list itself on opening and after a refused save, and calls
	// `onReread` then so the capture screen asks for the set-up again. "Check
	// again" reconnects the cameras (POST /cameras/rescan, as "Reconnect
	// cameras" does), then asks for the set-up. Every listing it reads, either
	// way, goes to the capture screen too (`onDevices`).
	//
	// What it says follows the most specific reason (src/lib/camera-roles.ts),
	// never the backend's English:
	// - a camera Captua cannot identify, or fewer than two cameras: what is
	//   wrong and what to do, with "Check again"; nothing to confirm. On a
	//   CHDK unit an administrator is offered "Assign an ID to the camera"
	//   (NEH-363), which writes a page parity, and with it an ID, onto the
	//   card of the body identityToAssign names (POST /cameras/side/{n}, one
	//   body a press), then reads the set-up again. An administrator with no
	//   body Captua can give an ID to here is told why and to reconnect; a
	//   refused write is told apart by status (409, another body holds that
	//   ID or page; anything else, the write failed). Everyone else is told
	//   to ask the administrator. On a gphoto2 unit the screen says the cameras
	//   are identified by their serial, for everyone;
	// - two cameras on the same page, a role not confirmed, another pair: the
	//   question, a current frame from each camera (GET /cameras/preview/{n},
	//   once per camera, "Refresh" for new ones), each turned by its camera's
	//   saved orientation, with "Turn". The operator presses the image of the
	//   odd/recto page: that camera, the left camera, takes role `right`, and
	//   the other, the right camera, role `left`; "Confirm" saves both in one
	//   request (PUT /cameras/roles). Nothing is chosen beforehand: a guess of
	//   the backend's (role_guess) shows only as a faint note;
	// - a known camera on another USB socket: the same question and the same
	//   press, with the two frames labelled by their current roles and no
	//   image pressed until the operator presses one. Pressing the image
	//   already labelled odd/recto saves the same roles again; pressing the
	//   other exchanges them.
	// No socket name or USB path is shown. A save refused because a camera
	// went away reads everything again and asks to choose again.
	//
	// A reconnect, a roles save or an ID written to a card, refused because
	// another person's quick scan holds the cameras (NEH-354), names that
	// person.
	//
	// Version: 0.5.0

	import { onDestroy, onMount } from 'svelte';
	import {
		camerasApi,
		type CameraDevice,
		type CameraRolesResponse,
		type CameraSetup
	} from '$lib/api';
	import { m } from '$lib/i18n';
	import { cameraHoldText } from '$lib/quick-scan';
	import { identityToAssign, whichScreen } from '$lib/camera-roles';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import { PairPanZoom } from '$lib/pair-pan-zoom.svelte';
	import PageCameraLabel from '$lib/components/PageCameraLabel.svelte';
	import CameraKindNotice from '$lib/components/CameraKindNotice.svelte';
	import { cameraKind, loadCameraKind } from '$lib/camera-kind';
	import { userRole } from '$lib/stores/auth';

	let {
		setup,
		cancellable = false,
		projectName = '',
		volumeName = '',
		rotateDeg = {},
		onRotateDegChange,
		savingOrientation = {},
		onSaved,
		onCancel,
		onReread,
		onLeave,
		onDevices
	}: {
		// The capture screen's last answer from GET /cameras/setup; null when
		// it has none.
		setup: CameraSetup | null;
		// Opened by hand, while set-up is not needed: Cancel and Escape close it.
		cancellable?: boolean;
		projectName?: string;
		volumeName?: string;
		// Clockwise degrees by camera index, and the capture screen's writer.
		rotateDeg?: Record<number, number>;
		onRotateDegChange?: (cam: number, deg: number) => void;
		// A camera whose orientation save is in flight.
		savingOrientation?: Record<number, boolean>;
		// The roles were saved: the devices and the set-up after the save.
		onSaved: (answer: CameraRolesResponse) => void;
		onCancel?: () => void;
		// Ask the backend for the set-up again.
		onReread?: () => Promise<void> | void;
		// Leave the capture screen, while set-up is needed.
		onLeave?: () => void;
		// Each listing this screen reads: on opening, after a refused save, and
		// from "Check again".
		onDevices?: (devices: CameraDevice[]) => void;
	} = $props();

	let destroyed = false;

	// ---------------------------------------------------------------------------
	// Devices
	// ---------------------------------------------------------------------------
	// Null until the first answer.
	let devices = $state<CameraDevice[] | null>(null);
	let devicesFailed = $state(false);
	let reading = $state(false);
	let deviceSeq = 0;

	let screen = $derived(devices === null ? null : whichScreen(setup, devices));
	let asking = $derived(screen?.kind === 'ask');
	// Both the ask screen and the USB-socket screen take a press and a Confirm.
	let picking = $derived(screen?.kind === 'ask' || screen?.kind === 'port');
	// The two cameras on screen: by index while asking; on another USB socket,
	// the even/verso page (role left) first, so it stands on the left.
	let cameras = $derived.by((): CameraDevice[] => {
		if (!screen || !devices) return [];
		if (screen.kind === 'port') return [screen.left, screen.right];
		if (screen.kind !== 'ask') return [];
		return [...devices].sort((a, b) => a.index - b.index).slice(0, 2);
	});

	// Every listing this screen reads (on opening, after a refused save, from
	// "Check again") goes through here, and the capture screen gets each one
	// that is still the newest (`onDevices`), so its devices and rotations
	// never lag behind the ones shown here.
	function listed(seq: number, list: CameraDevice[]) {
		if (destroyed || seq !== deviceSeq) return;
		devices = list;
		devicesFailed = false;
		onDevices?.(list);
	}

	async function readDevices(): Promise<void> {
		const seq = ++deviceSeq;
		try {
			listed(seq, await camerasApi.listDevices());
		} catch (err) {
			if (destroyed || seq !== deviceSeq) return;
			console.error('[WhichCamera] Could not read the devices:', err);
			devicesFailed = true;
		}
	}

	// The devices and the set-up again, then new frames when there are
	// cameras to show.
	async function readAgain() {
		if (reading) return;
		reading = true;
		try {
			await Promise.all([readDevices(), Promise.resolve(onReread?.())]);
		} finally {
			if (!destroyed) reading = false;
		}
		if (destroyed) return;
		framesForList();
	}

	// A pick of a camera no longer listed is dropped, and the cameras listed
	// get new frames.
	function framesForList() {
		if (oddPick && !cameras.some((d) => d.hardware_id === oddPick)) oddPick = null;
		void fetchFrames();
	}

	// "Check again": reconnect the cameras, then the set-up. A rescan that
	// fails says so; the set-up is asked for all the same.
	let rescanning = $state(false);
	let rescanFailed = $state(false);
	// The refusal's message when another person's quick scan holds the cameras.
	let rescanHeld = $state<string | null>(null);

	// Reconnects the cameras. False when the screen has gone meanwhile.
	async function rescan(): Promise<boolean> {
		const seq = ++deviceSeq;
		try {
			const list = await camerasApi.rescan();
			// The cameras connected may now be of another kind (NEH-252).
			loadCameraKind({ fresh: true });
			if (destroyed) return false;
			listed(seq, list);
		} catch (err) {
			if (destroyed) return false;
			console.error('[WhichCamera] Could not reconnect the cameras:', err);
			rescanFailed = true;
			rescanHeld = cameraHoldText(err, $m);
		}
		return true;
	}

	async function checkAgain() {
		if (rescanning || reading) return;
		rescanning = true;
		rescanFailed = false;
		rescanHeld = null;
		if (!(await rescan())) return;
		try {
			await onReread?.();
		} finally {
			if (!destroyed) rescanning = false;
		}
		if (destroyed) return;
		framesForList();
	}

	// ---------------------------------------------------------------------------
	// Frames, by camera index
	// ---------------------------------------------------------------------------
	type Frame = { status: 'busy' | 'ok' | 'error'; url?: string };
	let frames = $state<Record<number, Frame>>({});
	let framesBusy = $derived(cameras.some((d) => frames[d.index]?.status === 'busy'));
	let frameSeq: Record<number, number> = {};

	function setFrame(cam: number, frame: Frame) {
		const old = frames[cam]?.url;
		if (old && old !== frame.url) URL.revokeObjectURL(old);
		frames = { ...frames, [cam]: frame };
	}

	// One request per camera; the frame on screen stays until the next arrives.
	async function fetchFrames() {
		const cams = cameras.map((d) => d.index);
		await Promise.all(
			cams.map(async (cam) => {
				const seq = (frameSeq[cam] = (frameSeq[cam] ?? 0) + 1);
				frames = { ...frames, [cam]: { ...(frames[cam] ?? {}), status: 'busy' } };
				try {
					const blob = await camerasApi.previewFrame(cam);
					if (destroyed || seq !== frameSeq[cam]) return;
					setFrame(cam, { status: 'ok', url: URL.createObjectURL(blob) });
				} catch (err) {
					if (destroyed || seq !== frameSeq[cam]) return;
					console.error('[WhichCamera] No frame from camera', cam, err);
					setFrame(cam, { status: 'error' });
				}
			})
		);
	}

	function refresh() {
		if (framesBusy || saving) return;
		void fetchFrames();
	}

	// ---------------------------------------------------------------------------
	// Orientation, by pane
	// ---------------------------------------------------------------------------
	function rotationOf(cam: number): number {
		return rotateDeg[cam] ?? 0;
	}

	const panes = new PairPanZoom(
		() => false,
		(i) => (cameras[i] ? rotationOf(cameras[i].index) : 0)
	);

	function turnDisabled(cam: number): boolean {
		return saving || savingOrientation[cam] === true;
	}

	function turn(cam: number) {
		if (turnDisabled(cam)) return;
		onRotateDegChange?.(cam, (rotationOf(cam) + 90) % 360);
	}

	// ---------------------------------------------------------------------------
	// The answer
	// ---------------------------------------------------------------------------
	// The body pressed as the odd/recto page (role `right`); the other camera
	// takes the even/verso page (role `left`).
	let oddPick = $state<string | null>(null);
	let saving = $state(false);
	let saveError = $state<string | null>(null);

	// The role a card is labelled with: the press when there is one; before
	// it, the current role on the USB-socket screen, none on the ask screen.
	function roleOf(device: CameraDevice): 'left' | 'right' | null {
		if (oddPick !== null) return device.hardware_id === oddPick ? 'right' : 'left';
		if (screen?.kind === 'port') return device.role === 'left' ? 'left' : 'right';
		return null;
	}

	function choose(device: CameraDevice) {
		if (saving) return;
		oddPick = device.hardware_id;
		saveError = null;
	}

	function errorCode(err: unknown): string | null {
		const detail = (err as { detail?: unknown })?.detail;
		if (detail && typeof detail === 'object' && 'code' in detail)
			return String((detail as { code: unknown }).code);
		return null;
	}

	async function save(left: CameraDevice, right: CameraDevice) {
		if (saving) return;
		saving = true;
		saveError = null;
		try {
			const answer = await camerasApi.setRoles(left.hardware_id, right.hardware_id);
			if (destroyed) return;
			if (Array.isArray(answer?.devices) && answer.devices.length > 0) devices = answer.devices;
			oddPick = null;
			onSaved(answer);
		} catch (err) {
			if (destroyed) return;
			// The backend's English goes to the console only.
			console.error('[WhichCamera] The roles were not saved:', err);
			await saveRefused(err);
		} finally {
			if (!destroyed) saving = false;
		}
	}

	// A camera gone or an identity Captua cannot use: the pick is dropped and
	// the devices are read again. The unit busy, or any other failure: said so.
	async function saveRefused(err: unknown) {
		const held = cameraHoldText(err, $m);
		if (held !== null) {
			saveError = held;
			return;
		}
		const status = (err as { status?: number })?.status;
		const code = status === 409 ? errorCode(err) : null;
		if (code === 'camera_not_connected' || code === 'camera_identity_unusable') {
			saveError =
				code === 'camera_not_connected' ? $m.camwhich_err_not_connected : $m.camwhich_err_identity;
			oddPick = null;
			await readAgain();
		} else {
			saveError = status === 503 ? $m.camwhich_err_unavailable : $m.camwhich_err_failed;
		}
	}

	function confirm() {
		if (!picking || oddPick === null) return;
		const right = cameras.find((d) => d.hardware_id === oddPick);
		const left = cameras.find((d) => d.hardware_id !== oddPick);
		if (left && right) void save(left, right);
	}

	function cancel() {
		if (!cancellable || saving) return;
		onCancel?.();
	}

	// ---------------------------------------------------------------------------
	// An ID for a camera Captua cannot identify (NEH-363)
	// ---------------------------------------------------------------------------
	// The kind in effect, once read; nothing changes before it is.
	let kindInEffect = $derived(
		$cameraKind.status === 'ready' ? $cameraKind.report.configured : null
	);
	let identityByAdmin = $derived(
		screen?.kind === 'identity' && kindInEffect === 'chdk' && $userRole === 'admin'
	);
	let toAssign = $derived(devices === null ? null : identityToAssign(setup, devices));
	let assigning = $state(false);
	// Why the last write was refused: another body holds that ID or parity
	// (409), or anything else, a body gone (404) included.
	let assignFailed = $state<'conflict' | 'failed' | null>(null);
	// The refusal's message when another person's quick scan holds the cameras.
	let assignHeld = $state<string | null>(null);

	// Another body holds that ID or parity (409), or the write failed: said
	// so, and the devices are read again.
	async function assignRefused(err: unknown) {
		// The backend's English goes to the console only.
		console.error('[WhichCamera] The ID was not written:', err);
		assignFailed = (err as { status?: number })?.status === 409 ? 'conflict' : 'failed';
		assignHeld = cameraHoldText(err, $m);
		assigning = false;
		await readAgain();
	}

	async function assignIdentity() {
		if (assigning || reading || rescanning || !toAssign) return;
		const { index, side } = toAssign;
		assigning = true;
		assignFailed = null;
		assignHeld = null;
		const seq = ++deviceSeq;
		try {
			listed(seq, await camerasApi.assignSide(index, side));
			await onReread?.();
		} catch (err) {
			if (!destroyed) await assignRefused(err);
			return;
		} finally {
			if (!destroyed) assigning = false;
		}
		if (!destroyed) void fetchFrames();
	}

	let lead = $derived.by(() => {
		if (screen?.kind === 'port') return $m.camwhich_lead_port;
		if (screen?.kind !== 'ask') return '';
		if (screen.reason === 'conflict') return $m.camwhich_lead_conflict;
		if (screen.reason === 'unconfirmed') return $m.camwhich_lead_unconfirmed;
		if (screen.reason === 'pair_changed') return $m.camwhich_lead_pair_changed;
		return '';
	});

	let anyGuess = $derived(
		asking && cameras.some((d) => d.role_guess === 'left' || d.role_guess === 'right')
	);

	onMount(() => {
		void (async () => {
			await readDevices();
			if (!destroyed) void fetchFrames();
		})();
	});

	onDestroy(() => {
		destroyed = true;
		for (const frame of Object.values(frames)) if (frame.url) URL.revokeObjectURL(frame.url);
	});
</script>

{#snippet rescanState()}
	{#if rescanning}
		<p class="sf-small s-routes-live-preview-which-camera" role="status">
			<span class="img-viewer-spinner s-routes-live-preview-which-camera" aria-hidden="true"
			></span>{$m.camwhich_rescanning}
		</p>
	{:else if rescanFailed}
		<div class="action-notice is-error s-routes-live-preview-which-camera" role="alert">
			<span class="material-symbols-outlined s-routes-live-preview-which-camera" aria-hidden="true"
				>error</span
			>
			<span class="action-notice-text s-routes-live-preview-which-camera"
				>{rescanHeld ?? $m.camwhich_rescan_failed}</span
			>
		</div>
	{/if}
{/snippet}

{#snippet picture(device: CameraDevice, i: number)}
	{@const frame = frames[device.index]}
	<div
		class="id-frame s-routes-live-preview-which-camera"
		bind:clientWidth={panes.frameW[i]}
		bind:clientHeight={panes.frameH[i]}
	>
		{#if frame?.url}
			<img
				class="id-img s-routes-live-preview-which-camera"
				src={frame.url}
				alt=""
				draggable="false"
				bind:naturalWidth={panes.naturalW[i]}
				bind:naturalHeight={panes.naturalH[i]}
				style={panes.imageStyle(i)}
			/>
		{/if}
		{#if frame?.status === 'busy' && !frame.url}
			<p class="empty-msg s-routes-live-preview-which-camera" role="status">
				<span class="img-viewer-spinner s-routes-live-preview-which-camera" aria-hidden="true"
				></span>{$m.camwhich_frame_busy}
			</p>
		{:else if frame?.status === 'error'}
			<p class="empty-msg is-error s-routes-live-preview-which-camera" role="alert">
				<span
					class="material-symbols-outlined s-routes-live-preview-which-camera"
					aria-hidden="true">error</span
				>{$m.camwhich_frame_failed}
			</p>
		{/if}
	</div>
{/snippet}

<div
	class="id-view s-routes-live-preview-which-camera"
	data-which-camera
	role="dialog"
	aria-modal="true"
	aria-labelledby="id-title"
	tabindex="-1"
	use:toBody
	use:trapFocus
	use:dismissible={{ onDismiss: cancel, escape: cancellable && !saving, backdrop: false }}
>
	<div class="topbar s-routes-live-preview-which-camera">
		<div class="topbar-left s-routes-live-preview-which-camera">
			<div class="topbar-title s-routes-live-preview-which-camera">
				<span class="ck-name s-routes-live-preview-which-camera">{$m.camcheck_title}</span>
				{#if projectName || volumeName}
					<nav
						class="breadcrumb s-routes-live-preview-which-camera"
						aria-label={$m.tb_breadcrumb_nav}
					>
						{#if projectName}<span class="bc-item s-routes-live-preview-which-camera"
								>{projectName}</span
							>{/if}
						{#if projectName && volumeName}<span
								class="bc-item bc-sep s-routes-live-preview-which-camera"
								aria-hidden="true">/</span
							>{/if}
						{#if volumeName}<span class="bc-item bc-volume s-routes-live-preview-which-camera"
								>{volumeName}</span
							>{/if}
					</nav>
				{/if}
			</div>
		</div>
	</div>

	<div class="sf s-routes-live-preview-which-camera">
		<div class="sf-body s-routes-live-preview-which-camera">
			<!-- Cameras of another kind than the unit is set for (NEH-252): this
			     step covers the capture screen, whose own notice is under it. -->
			<CameraKindNotice />
			{#if devicesFailed && devices === null}
				<div class="id-head s-routes-live-preview-which-camera">
					<div class="action-notice is-error s-routes-live-preview-which-camera" role="alert">
						<span
							class="material-symbols-outlined s-routes-live-preview-which-camera"
							aria-hidden="true">error</span
						>
						<span class="action-notice-text s-routes-live-preview-which-camera"
							>{$m.camcheck_devices_failed}</span
						>
					</div>
				</div>
				{@render rescanState()}
			{:else if screen === null}
				<p class="sf-small s-routes-live-preview-which-camera" role="status">
					<span class="img-viewer-spinner s-routes-live-preview-which-camera" aria-hidden="true"
					></span>{$m.camwhich_loading}
				</p>
			{:else if screen.kind === 'identity'}
				<div class="id-head s-routes-live-preview-which-camera">
					<h2 class="id-q s-routes-live-preview-which-camera" id="id-title">
						{$m.camwhich_identity_title}
					</h2>
					<p class="sf-small s-routes-live-preview-which-camera">
						{kindInEffect === 'gphoto2'
							? $m.camwhich_identity_body_serial
							: identityByAdmin
								? toAssign
									? $m.camwhich_identity_body_admin
									: $m.camwhich_identity_body_admin_none
								: $m.camwhich_identity_body}
					</p>
				</div>
				{#if assigning}
					<p class="sf-small s-routes-live-preview-which-camera" role="status">
						<span class="img-viewer-spinner s-routes-live-preview-which-camera" aria-hidden="true"
						></span>{$m.camwhich_identity_assigning}
					</p>
				{:else if assignFailed}
					<div class="action-notice is-error s-routes-live-preview-which-camera" role="alert">
						<span
							class="material-symbols-outlined s-routes-live-preview-which-camera"
							aria-hidden="true">error</span
						>
						<span class="action-notice-text s-routes-live-preview-which-camera"
							>{assignHeld ??
								(assignFailed === 'conflict'
									? $m.camwhich_identity_err_conflict
									: $m.camwhich_identity_err_failed)}</span
						>
					</div>
				{/if}
				{@render rescanState()}
			{:else if screen.kind === 'one_camera'}
				<div class="id-head s-routes-live-preview-which-camera">
					<h2 class="id-q s-routes-live-preview-which-camera" id="id-title">
						{$m.camwhich_one_title}
					</h2>
					<p class="sf-small s-routes-live-preview-which-camera">{$m.camwhich_one_body}</p>
				</div>
				{@render rescanState()}
			{:else}
				<div class="id-head s-routes-live-preview-which-camera">
					<h2 class="id-q s-routes-live-preview-which-camera" id="id-title">
						{$m.camwhich_ask_title}
					</h2>
					<p class="sf-small s-routes-live-preview-which-camera">
						{lead}{lead ? ' ' : ''}{$m.camwhich_how}
					</p>
				</div>
				{#if saveError}
					<div class="action-notice is-error s-routes-live-preview-which-camera" role="alert">
						<span
							class="material-symbols-outlined s-routes-live-preview-which-camera"
							aria-hidden="true">error</span
						>
						<span class="action-notice-text s-routes-live-preview-which-camera">{saveError}</span>
					</div>
				{/if}
				<div class="id-cards s-routes-live-preview-which-camera">
					{#each cameras as device, i (device.hardware_id)}
						{@const role = roleOf(device)}
						{@const pressed = oddPick === device.hardware_id}
						{@const n = device.index + 1}
						<div class="id-card s-routes-live-preview-which-camera" data-card={device.index}>
							<div class="id-stage s-routes-live-preview-which-camera">
								<button
									class="id-pick s-routes-live-preview-which-camera"
									class:selected={pressed}
									data-pick
									aria-label={$m.camwhich_pick_aria(n)}
									aria-describedby={role ? `id-label-${device.index}` : undefined}
									aria-pressed={pressed}
									disabled={saving}
									onclick={() => choose(device)}
								>
									{@render picture(device, i)}
									{#if role}
										<PageCameraLabel
											{role}
											width={panes.frameW[i]}
											id="id-label-{device.index}"
											class="feed-label is-role"
										/>
									{:else}
										<span
											class="feed-label s-routes-live-preview-which-camera"
											id="id-label-{device.index}">{$m.camwhich_camera(n)}</span
										>
									{/if}
								</button>
								<button
									class="float-btn id-turn s-routes-live-preview-which-camera"
									data-turn
									aria-label={$m.camwhich_turn_aria(n)}
									title={$m.camcheck_turn_title}
									disabled={turnDisabled(device.index)}
									onclick={() => turn(device.index)}
								>
									<!-- The camera check's "turn" icon. -->
									<svg
										class="s-routes-live-preview-which-camera"
										width="22"
										height="22"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
										stroke-linecap="round"
										stroke-linejoin="round"
										aria-hidden="true"
									>
										<path class="s-routes-live-preview-which-camera" d="M4 12a8 8 0 1 0 2.3-5.6" />
										<path class="s-routes-live-preview-which-camera" d="M4 4v4h4" />
									</svg>
								</button>
							</div>
							<span class="id-cap s-routes-live-preview-which-camera"
								><b class="s-routes-live-preview-which-camera">{$m.camwhich_camera(n)}</b
								>{#if device.model}<span class="s-routes-live-preview-which-camera"
										>· {device.model}</span
									>{/if}</span
							>
							{#if anyGuess}
								<span class="id-guess s-routes-live-preview-which-camera"
									>{device.role_guess === 'left' || device.role_guess === 'right'
										? $m.camwhich_guess(device.role_guess)
										: ''}</span
								>
							{/if}
						</div>
					{/each}
				</div>
			{/if}
		</div>

		<div class="sf-foot s-routes-live-preview-which-camera">
			<span class="sf-small id-note s-routes-live-preview-which-camera"
				>{cancellable ? '' : $m.camwhich_needed}</span
			>
			{#if !cancellable && onLeave}
				<button
					class="btn btn-ghost s-routes-live-preview-which-camera"
					onclick={onLeave}
					disabled={saving}>{$m.camwhich_leave}</button
				>
			{/if}
			{#if cancellable}
				<button
					class="btn btn-ghost s-routes-live-preview-which-camera"
					onclick={cancel}
					disabled={saving}>{$m.common_cancel}</button
				>
			{/if}
			{#if screen && (screen.kind === 'ask' || screen.kind === 'port')}
				<button
					class="btn btn-secondary s-routes-live-preview-which-camera"
					onclick={refresh}
					disabled={framesBusy || saving}
				>
					<span
						class="material-symbols-outlined s-routes-live-preview-which-camera"
						aria-hidden="true">refresh</span
					>
					<span class="s-routes-live-preview-which-camera">{$m.camwhich_refresh}</span>
				</button>
			{:else if devices !== null || devicesFailed}
				<button
					class="btn btn-secondary s-routes-live-preview-which-camera"
					onclick={checkAgain}
					disabled={rescanning || reading || assigning}
				>
					<span
						class="material-symbols-outlined s-routes-live-preview-which-camera"
						aria-hidden="true">refresh</span
					>
					<span class="s-routes-live-preview-which-camera">{$m.camwhich_check_again}</span>
				</button>
			{/if}
			{#if identityByAdmin && toAssign}
				<button
					class="btn btn-primary s-routes-live-preview-which-camera"
					onclick={assignIdentity}
					disabled={assigning || reading || rescanning}>{$m.camwhich_identity_assign}</button
				>
			{/if}
			{#if picking}
				<button
					class="btn btn-primary s-routes-live-preview-which-camera"
					onclick={confirm}
					disabled={oddPick === null || saving}>{$m.camwhich_confirm}</button
				>
			{/if}
		</div>
	</div>
</div>
