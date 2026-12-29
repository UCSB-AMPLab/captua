<script lang="ts">
	// Capture screen, at /live-preview?projectId=X&volumeId=Y (optionally
	// &recordId=Z). The page holds the state its children share — camera mode,
	// exposure values, per-camera rotation, the volume's records — and passes it
	// down as props; `CameraControls`, `LiveViewport`, `ThumbnailStrip` and
	// `ImageViewerModal` do the rendering. Admin, operator and the testing
	// account may use it; a reviewer is redirected (role guard in `onMount`,
	// NEH-66). The testing account (NEH-391) reads neither the digitisation
	// lists nor the recapture summary, and is shown no control that saves the
	// camera set-up; when the cameras need set-up, a note blocks its screen. When the
	// volume is an item of a stored digitisation list, `CaptureInstruction`
	// shows that item's notes and action under the top bar: the item of the
	// newest list for this volume (GET /imports/digitisation-lists), or, when
	// no list has one, the notes the import kept in the volume's
	// custom_attributes.
	//
	// The focus check (NEH-339): on a unit whose capabilities report DSLR
	// settings, "Refocus" in the viewport opens RefocusModal, and the page
	// opens it by itself when the screen is opened or the tab comes back into
	// view and no check or capture is recorded since the sign-in, or the last
	// one is more than 15 minutes old (src/lib/focus-check.ts). Closing it,
	// completed or skipped, and every capture made here record the activity.
	// While it is open the capture key and the pedal do not capture.
	//
	// The camera check (NEH-339): "Check cameras" in the top bar opens
	// CameraCheck over the screen, with the same left camera as the viewport;
	// only the operator opens it and closes it. While it is open the capture
	// key and the pedal take no capture, and the focus check waits. Its
	// "Refocus" counts as a focus check done. It shows each capture at the
	// camera's rotation here, and its "Turn" goes through
	// handleRotateDegChange, so it is saved as the viewport's rotate buttons
	// save it.
	//
	// The records the screen knows the volume holds (`known`,
	// createKnownRecords) are those of every successful read of the records
	// plus every record a capture answer has confirmed since. One gate
	// (`captureGate`, createCaptureGate) is held while any capture is in
	// flight or being checked; every entry point asks it: LiveViewport's
	// button and capture key take it, a capture made here takes it
	// (pageCapture), and the image window's capture buttons, "Capture another
	// here", the thumbnails, "Check cameras" and "Refocus" (the two dialogs
	// with test captures of their own) are disabled while it is held
	// (`captureBusy`). A request and a read belong to the volume they began in:
	// an answer that arrives after the volume changed, or after the screen
	// went, shows nothing and starts no check, and a read of the records is
	// assigned only for the volume it was made for. Leaving the screen, or
	// another volume, stops a check and the still-working timer. No capture
	// starts until the volume's records have been read once (`known.ready`,
	// which the gate itself requires; an empty list counts); the capture
	// controls stay disabled until then, and a read that failed before any
	// succeeded shows lv_records_unread with a retry. Another volume on the
	// same screen clears every piece of state that names a record of the old
	// one (leaveVolume) and reads the new one's records; a request that names a
	// record the current volume's known records lack is not sent.
	//
	// Colour card shots (NEH-340): once the camera set-up is known and needs
	// nothing, the page reads whether the volume is asked for colour card
	// shots (ColourCardCheck, colour-card-check.svelte.ts), holding capture
	// until that read has settled, and opens ColourCardStep over the screen
	// when it is; capture stays held (captureBlocked, otherModalOpen, and the
	// retake and placeholder paths) until the step is answered. The state is
	// read again when the camera panel is closed, when the camera check or
	// the Refocus dialog closes, and when the tab comes back into view: the
	// places where exposure or zoom can have changed; and after a capture
	// from LiveViewport or a "Capture another here" the backend refused with
	// 409 colour_card_pending (NEH-425).
	// Nothing is read for the
	// testing account, a testing volume, a volume without a stem or with the
	// unit's setting off.
	//
	// The screen's state is one object (capture-screen-state.svelte.ts) that
	// this file creates; the parts that act on it are capture-screen-volume
	// (the volume's reads), capture-screen-turn (the recapture turn and its
	// guide), capture-screen-orientation (the cameras' rotation, roles and
	// alignment step) and capture-screen-capture (every capture made here and
	// its guards), each .svelte.ts with its part of this contract. This file
	// keeps every effect and lifecycle hook, in the order they run, the focus
	// check, the colour card step's inputs and the markup.
	//
	// Version: 0.5.2

	import { onDestroy, onMount, tick, untrack } from 'svelte';
	import { focusCheckNeeded, recordFocusActivity } from '$lib/focus-check';
	import { page } from '$app/stores';
	import { goto } from '$app/navigation';
	import { authStore, userRole } from '$lib/stores/auth';
	import { requireSession, savedUser } from '$lib/stores/session';
	import {
		canCapture,
		ensureUnit,
		inTestingSpace,
		projectsShownIn,
		takesPartInWorkflow,
		unitState
	} from '$lib/unit-mode';
	import { camerasApi, recordsApi, volumesApi } from '$lib/api';
	import { cameraStatus } from '$lib/stores/cameras';
	import { m } from '$lib/i18n';
	import { type CaptureGate } from '$lib/capture-check';
	import { folioHint, guideNextId } from '$lib/recapture-turn';
	import TopBar from './TopBar.svelte';
	import CameraControls from './CameraControls.svelte';
	import LiveViewport from './LiveViewport.svelte';
	import ThumbnailStrip from './ThumbnailStrip.svelte';
	import ImageViewerModal from './ImageViewerModal.svelte';
	import CaptureInstruction from './CaptureInstruction.svelte';
	import RefocusModal from './RefocusModal.svelte';
	import CameraCheck from './CameraCheck.svelte';
	import WhichCamera from './WhichCamera.svelte';
	import CameraKindNotice from '$lib/components/CameraKindNotice.svelte';
	import { loadCameraKind } from '$lib/camera-kind';
	import CloseMissingDialog from '$lib/components/CloseMissingDialog.svelte';
	import VolumeColourCard from '$lib/components/VolumeColourCard.svelte';
	import ColourCardStep from './ColourCardStep.svelte';
	import LensAfDialog from './LensAfDialog.svelte';
	import AlignmentRefusalDialog from './AlignmentRefusalDialog.svelte';
	import AlignmentCardDialog from './AlignmentCardDialog.svelte';
	import FocalLengthNoticeDialog from './FocalLengthNoticeDialog.svelte';
	import CaptureTurnStage from './CaptureTurnStage.svelte';
	import CaptureGuideBar from './CaptureGuideBar.svelte';
	import PlaceholderPanel from './PlaceholderPanel.svelte';
	import { dialogOpen } from '$lib/dialog';
	import { createScreenState, FocalReadings } from './capture-screen-state.svelte';
	import { createScreenOrientation } from './capture-screen-orientation.svelte';
	import { createScreenVolume, type VolumeLate } from './capture-screen-volume.svelte';
	import { createScreenTurn, type TurnLate } from './capture-screen-turn.svelte';
	import { createScreenCapture } from './capture-screen-capture.svelte';

	// The screen's state, and the parts of the screen that act on it. The
	// volume and the turn call functions of parts created after them through
	// `late`, filled in once those exist.
	const screen = createScreenState({
		page: () => $page,
		userRole: () => $userRole,
		unitState: () => $unitState,
		m: () => $m,
		dialogOpen: () => $dialogOpen,
		cameraStatus: () => $cameraStatus
	});
	const late = {} as VolumeLate & TurnLate;
	const orient = createScreenOrientation(screen, { controls: () => controls });
	const vol = createScreenVolume(screen, late);
	const turn = createScreenTurn(screen, vol, late);
	const cap = createScreenCapture(screen, vol, turn, orient, { noteFocusActivity });
	late.showAnotherError = cap.showAnotherError;
	late.setLastRecord = cap.setLastRecord;
	late.readFocalNotice = cap.readFocalNotice;
	late.loadRetakeSummary = turn.loadRetakeSummary;
	late.openRecord = cap.openRecord;

	// `check=1` opens the camera check on arrival (the Overview's link).
	let checkOnArrival = untrack(() => $page.url.searchParams.get('check') === '1');

	// `alignment=1` opens the alignment step on arrival, for an administrator (NEH-462).
	let alignmentOnArrival = untrack(() => $page.url.searchParams.get('alignment') === '1');

	let winW = $state(800);
	let winH = $state(480);
	let wide = $derived(winW >= 1920 && winH >= 1080);
	let scale = $derived(
		Math.max(1, Math.min(winW / (wide ? 1920 : 800), winH / (wide ? 1080 : 480)))
	);
	let film = $state(false);
	// The viewport, and with it the Wide layout's camera check, is not shown
	// while the turn stage stands in its place.
	let viewportShown = $derived(
		!(screen.setupBlocked || screen.guidePaused || screen.guideEnd || screen.blocked)
	);
	let help = $state(true);
	let hint = $derived(
		screen.records.length && takesPartInWorkflow($userRole) ? $m.lv_review_hint : $m.lv_start_hint
	);
	let steppedZoom = $state(false);
	const focals = new FocalReadings(() => screen.devices);
	const startFocalTest = (index: number) => focals.start(index);
	// A body that leaves the unit takes its test reading with it.
	$effect(() => {
		const devices = screen.devices;
		untrack(() => focals.prune(devices));
	});
	let controls: CameraControls | undefined = $state();
	function refreshReadings() {
		void controls?.refreshDevices().catch(() => {
			console.warn('[LivePreview] Could not refresh camera readings');
		});
	}

	// Exposure values shown in the viewport's metadata bar; `CameraControls`
	// reports changes to them.
	let shutterSpeed = $state('1.6s');

	let iso = $state('200');

	let aperture = $state('13.0');

	// A mark goes once its camera is other than 180° off, however it got there.
	$effect(() => {
		const kept = screen.upsideDownCams.filter((cam) =>
			orient.upsideDown(cam, screen.rotateDeg[cam] ?? 0)
		);
		if (kept.length !== screen.upsideDownCams.length) screen.upsideDownCams = kept;
	});

	$effect(() => {
		const id = screen.volumeId;
		if (!screen.inspectedRecord || !id || !takesPartInWorkflow($userRole)) return;
		if (untrack(() => screen.volumeRestorable?.volumeId) === id) return;
		let alive = true;
		volumesApi
			.getOffsiteState(id)
			.then((s) => {
				if (alive) screen.volumeRestorable = { volumeId: id, restorable: s.restorable };
			})
			.catch(() => {});
		return () => {
			alive = false;
		};
	});

	const stepGate: CaptureGate = {
		isBusy: () => screen.captureGate.isBusy(),
		serial: () => screen.captureGate.serial(),
		acquire(kind) {
			const release = screen.captureGate.acquire(kind);
			if (!release) return null;
			screen.stepHoldsGate = true;
			return () => {
				screen.stepHoldsGate = false;
				release();
			};
		}
	};

	const visitNow = () => screen.visit;

	// The session check on arrival (stores/session.ts), stopped when the screen goes.
	const sessionCheck = new AbortController();

	onDestroy(() => {
		screen.destroyed = true;
		screen.visit++;
		cap.closeLensAf();
		sessionCheck.abort();
		screen.pageCheckController?.abort();
		screen.cancelSlow?.();
		screen.reconciler.stopAll();
		screen.colourCard.destroy();
		if (screen.ownsNotice) cameraStatus.reportNotice(null);
	});

	let seenVolumeId = untrack(() => screen.volumeId);

	$effect(() => {
		const id = screen.volumeId;
		if (id === seenVolumeId) return;
		seenVolumeId = id;
		film = false;
		untrack(() => {
			screen.visit++;
			cap.closeLensAf();
			screen.pageCheckController?.abort();
			screen.cancelSlow?.();
			screen.reconciler.stopAll();
			if (screen.ownsNotice) cap.notice(null);
			vol.leaveVolume();
		});
	});

	$effect(() => {
		if (!screen.colourCardAsks) screen.colourCard.recovering = false;
		const may = screen.colourCardMayRead;
		untrack(() => screen.colourCard.update(may));
	});

	// The setting as the store holds it: off clears the verdict, on asks again.
	let settingSeen: boolean | null = null;

	$effect(() => {
		const on = screen.colourCardSettingOn;
		untrack(() => {
			if (settingSeen !== null && on !== settingSeen) {
				if (on) screen.colourCard.request();
				else screen.colourCard.evidence({ at: screen.colourCard.stamp(), need: false });
			}
			settingSeen = on;
		});
	});

	$effect(() => {
		if (screen.colourCardShown) return;
		untrack(() => {
			screen.colourCardShooting = false;
			screen.colourCardStepBusy = false;
		});
	});

	// The only place `swapped` follows the roles. The manual control is
	// hidden meanwhile, so nothing else writes it.
	$effect(() => {
		if (screen.rolesLeft !== null) screen.swapped = screen.rolesLeft === 1;
	});

	function askForFocusIfDue() {
		if (!screen.dslrUnit || screen.refocusOpen || screen.focusCheckWaits) return;
		if (focusCheckNeeded(authStore.getUser()?.id, Date.now())) screen.refocusOpen = true;
	}

	function noteFocusActivity() {
		recordFocusActivity(authStore.getUser()?.id, Date.now());
	}

	// Completed or skipped, the check counts as done for the next 15 minutes.
	function closeRefocus() {
		screen.refocusOpen = false;
		noteFocusActivity();
		screen.colourCard.request();
	}

	// On the first settle, once the capabilities report DSLR settings, and
	// whenever what it waits for has gone (the last dialog closing included),
	// the check opens if it is still due. It asks after the update has been
	// applied, so that a dialog mounted in the same update has registered.
	$effect(() => {
		if (!screen.dslrUnit || screen.focusCheckWaits) return;
		void tick().then(() => untrack(askForFocusIfDue));
	});

	onMount(() => {
		const onVisibility = () => {
			if (document.visibilityState === 'visible') {
				askForFocusIfDue();
				void orient.checkSetup();
				screen.colourCard.request();
			}
		};
		document.addEventListener('visibilitychange', onVisibility);
		// The first answer ends the capture hold, whether the devices load or not.
		void orient.checkSetup();
		return () => document.removeEventListener('visibilitychange', onVisibility);
	});

	$effect(() => {
		const g = screen.guide;
		const current = screen.inspectedRecord;
		screen.guideNextFolios = null;
		if (!g || !current) return;
		const nextId = guideNextId(g.order, turn.isPending, current.id);
		if (nextId === null) return;
		let stale = false;
		recordsApi
			.listRejections(nextId)
			.then((list) => {
				if (!stale) screen.guideNextFolios = folioHint(list[0]?.comment);
			})
			.catch((e) => console.error('[LivePreview] Error loading the next rejection:', e));
		return () => {
			stale = true;
		};
	});

	// How many of the next records to retake have their thumbnails loaded ahead.
	const PRELOAD_NEXT = 2;

	// Thumbnail URLs already asked for, so that a record is not loaded twice.
	const preloadedThumbs = new Set<string>();

	$effect(() => {
		const g = screen.guide;
		const current = screen.inspectedRecord;
		if (!g || !current) return;
		const nextIds = g.order
			.filter((id) => id !== current.id && turn.isPending(id))
			.slice(0, PRELOAD_NEXT);
		for (const id of nextIds) {
			for (const img of screen.records.find((r) => r.id === id)?.images ?? []) {
				const url = recordsApi.getImageThumbnailUrl(img.id);
				if (preloadedThumbs.has(url)) continue;
				preloadedThumbs.add(url);
				new Image().src = url;
			}
		}
	});

	onMount(async () => {
		ensureUnit();
		// The kind of camera, read again on every visit (NEH-252).
		loadCameraKind();
		// The capture screen is for admin and operator only. A reviewer cannot
		// trigger captures or delete (the backend answers 403 in
		// cameras.py/records.py), and this route sits outside the (dashboard)
		// group, so it checks the session and the role itself (NEH-66). With no
		// saved user the session is asked of the backend (NEH-415); a saved
		// user (savedUser: none after a sign-out in this browser), which
		// requireSession takes as it is, goes on in this same task, so the
		// screen's first reads start at once. The testing account (NEH-391)
		// captures into its own volumes.
		if (!savedUser() && !(await requireSession({ signal: sessionCheck.signal }))) return;
		if (!canCapture(authStore.getUser()?.role)) {
			goto('/dashboard');
			return;
		}

		openArrivalDialogs();
		// Not one of `tasks`: nothing waits for the focus check.
		readDslrUnit();

		// The reads below are this visit's: an answer after another volume applies nothing (NEH-440).
		const at = screen.visit;
		const tasks = screen.volumeChosen ? vol.startVolumeReads() : [];

		// Not one of `tasks` either: the retake modal must not wait for it.
		const summaryLoad = screen.volumeChosen ? turn.loadRetakeSummary() : Promise.resolve(false);

		await Promise.all(tasks);

		// With a `recordId` (NEH-209, Book view's "Recapture image" button), open
		// its retake modal directly and set the camera mode to the record's
		// actual `capture_mode`. Otherwise a dual record with `cameraMode` at
		// 'single' (or the reverse) would trip the backend's mode-mismatch guard
		// in cameras.py.
		if (screen.recordId && screen.visit === at) {
			const target = screen.records.find((r) => r.id === screen.recordId);
			if (target) await turn.openArrivalRecord(target, at, summaryLoad);
		}
		// An arrival record not among the records sets no mode.
		screen.arrivalSettled = true;
		// The recapture turn decides whether the block panel shows.
		await summaryLoad;
		screen.screenSettled = true;
	});

	// The camera check, or the alignment step for an administrator, when the
	// link that opened the screen asks for one.
	function openArrivalDialogs() {
		if (checkOnArrival) openCameraCheck();
		if (alignmentOnArrival && authStore.getUser()?.role === 'admin')
			screen.alignmentStepOpen = true;
	}

	function readDslrUnit() {
		camerasApi
			.getCapabilities()
			.then((caps) => {
				screen.dslrUnit = caps?.dslr_settings === true;
				steppedZoom = caps?.zoom_steps === true;
			})
			.catch((e) => console.error('[LivePreview] Error loading camera capabilities:', e));
	}

	// The line the modal shows about the capture in progress.
	function noticeText(notice: 'still_working' | 'maybe_saved' | 'found' | null): string | null {
		if (notice === 'still_working') return $m.lv_capture_still_working;
		if (notice === 'maybe_saved') return $m.lv_capture_maybe_saved;
		if (notice === 'found') return $m.lv_capture_found;
		return null;
	}

	// Captures are reviewed in the volume view.
	function handleGoToReview() {
		goto(`/dashboard/projects/${screen.projectId}/volumes/${screen.volumeId}`);
	}

	// "Check cameras" in the top bar, and `check=1` on arrival.
	function openCameraCheck() {
		if (screen.viewportCapturing || screen.pageCapturing || screen.captureBusy) return;
		screen.cameraCheckOpen = true;
		void orient.checkSetup();
	}

	async function handleCaptureDone() {
		noteFocusActivity();
		void cap.readFocalNotice();
		await vol.loadRecords();
	}

	function handleBack() {
		if (screen.projectId && screen.volumeId) {
			goto(`/dashboard/projects/${screen.projectId}/volumes/${screen.volumeId}`);
		} else {
			goto('/');
		}
	}
</script>

<!-- Full screen, without the dashboard sidebar -->
<svelte:window bind:innerWidth={winW} bind:innerHeight={winH} />
<div
	class="live-preview-wrapper s-routes-live-preview-page"
	class:capturing-volume={screen.volumeChosen}
	class:wide
	class:film-open={film && screen.volumeChosen}
	style="--capture-scale: {scale}"
>
	<!-- No project name while the unit hides projects (NEH-313). -->
	<TopBar
		hint={!wide && help && screen.volumeChosen ? hint : undefined}
		projectName={projectsShownIn($unitState) ? screen.projectName : ''}
		volumeName={screen.volumeName}
		testing={inTestingSpace($userRole)}
		onBack={handleBack}
		onGoToReview={takesPartInWorkflow($userRole) && screen.volumeChosen
			? handleGoToReview
			: undefined}
		onCheckCameras={wide && screen.volumeChosen && viewportShown ? undefined : openCameraCheck}
		checkCamerasDisabled={screen.pageCapturing || screen.viewportCapturing || screen.captureBusy}
	/>

	<!-- Cameras of another kind than the unit is set for (NEH-252): in the
	     page flow under the top bar, so it shows with the camera panel
	     collapsed and in every state of the screen; nothing when there is
	     nothing to say. -->
	<CameraKindNotice band />

	<CaptureInstruction instruction={screen.instruction} />

	{#if screen.unlockShown && screen.retakeSummary}
		<section class="turn-unlock s-routes-live-preview-page" aria-labelledby="turn-unlock-title">
			<span
				class="material-symbols-outlined turn-unlock-icon s-routes-live-preview-page"
				aria-hidden="true">check</span
			>
			<div class="turn-unlock-text s-routes-live-preview-page">
				<h2 id="turn-unlock-title" class="turn-unlock-title s-routes-live-preview-page">
					{$m.unlock_title}
				</h2>
				{#if screen.retakeSummary.turn.unlockedBy}
					<p class="turn-unlock-body s-routes-live-preview-page">
						{$m.unlock_body(screen.retakeSummary.turn.unlockedBy.name)}
					</p>
				{/if}
			</div>
			<button
				class="btn btn-primary btn-lg s-routes-live-preview-page"
				onclick={() => (screen.unlockDismissed = true)}>{$m.unlock_cta}</button
			>
		</section>
	{/if}

	{#if !viewportShown}
		<CaptureTurnStage
			setupBlocked={screen.setupBlocked}
			guidePaused={screen.guidePaused}
			guideEnd={screen.guideEnd}
			volumeName={screen.volumeName}
			guideRetrying={screen.guideRetrying}
			blockNext={screen.blockNext}
			isAdmin={screen.isAdmin}
			{handleBack}
			retryGuide={turn.retryGuide}
			onOverride={() => (screen.turnOverride = true)}
		/>
	{:else}
		<div class="content-area s-routes-live-preview-page">
			<CameraControls
				cameraMode={screen.cameraMode}
				{shutterSpeed}
				{iso}
				{aperture}
				onCameraModeChange={vol.chooseMode}
				onShutterSpeedChange={(v) => (shutterSpeed = v)}
				onIsoChange={(v) => (iso = v)}
				onApertureChange={(v) => (aperture = v)}
				bind:this={controls}
				onDevicesChange={orient.applyDevices}
				savesSeen={() => screen.rolesSaves}
				onRotateDegChange={screen.canSetUp ? orient.handleRotateDegChange : undefined}
				rotateDeg={screen.rotateDeg}
				onRescan={() => void orient.checkSetup()}
				onSettingsClosed={() => screen.colourCard.request()}
				onSettingsWritten={() => screen.colourCard.request()}
				setupControls={screen.canSetUp}
			/>

			<div class="center-column s-routes-live-preview-page">
				{#if screen.volumeChosen}
					<div class="capture-helpers s-routes-live-preview-page">
						<div class="capture-tip s-routes-live-preview-page">
							<button
								class="capture-tip-toggle s-routes-live-preview-page"
								aria-expanded={help}
								onclick={() => (help = !help)}
								>{$m.lv_guide}<span
									class="material-symbols-outlined icon-sm s-routes-live-preview-page"
									aria-hidden="true">{help ? 'remove' : 'add'}</span
								></button
							>
							{#if help && wide}<p class="capture-tip-text s-routes-live-preview-page">
									{hint}
								</p>{/if}
						</div>
						{#if screen.colourCardAsks && screen.colourCard.state?.enabled && screen.colourCard.latest}
							{@const latest = screen.colourCard.latest}
							<div class="capture-card s-routes-live-preview-page">
								{#if latest.outcome === 'taken'}
									{#key screen.volumeId}
										<VolumeColourCard
											volumeId={screen.volumeId}
											canOpen
											summary={{
												enabled: true,
												status: screen.colourCard.state.status,
												sets: screen.colourCard.state.sets.filter((s) => s.outcome === 'taken')
													.length
											}}
										>
											{#snippet trigger()}<span
													class="capture-card-title s-routes-live-preview-page"
													><span
														class="material-symbols-outlined icon-sm capture-card-done s-routes-live-preview-page"
														aria-hidden="true">check</span
													>{$m.cc_title}</span
												><small class="capture-card-state s-routes-live-preview-page"
													>{$m.cc_outcome_taken} · {latest.shots.length}/{latest.cameras
														.length}</small
												>{/snippet}
										</VolumeColourCard>
									{/key}
								{:else}
									<button
										class="btn btn-secondary capture-card-recover s-routes-live-preview-page"
										data-recover-card
										disabled={!screen.colourCardMayRead ||
											screen.captureLocked ||
											screen.focalHeld ||
											screen.colourCardHeld ||
											screen.refocusOpen ||
											screen.inspectedRecord !== null}
										onclick={() => screen.colourCard.recover()}
									>
										<span class="capture-card-title s-routes-live-preview-page">{$m.cc_title}</span
										><small class="capture-card-state s-routes-live-preview-page"
											>{latest.outcome === 'skipped' ? $m.cc_recover : $m.cc_outcome_open}</small
										>
									</button>
								{/if}
							</div>
						{/if}
					</div>
					<button
						class="film-toggle s-routes-live-preview-page"
						data-tour="pares-capturados"
						aria-expanded={film}
						aria-label={`${screen.records.length} ${$m.lv_film(screen.records.length)}`}
						onclick={() => (film = !film)}
						><strong class="film-toggle-count s-routes-live-preview-page"
							>{screen.records.length}</strong
						><span class="film-toggle-label s-routes-live-preview-page"
							>{$m.lv_film(screen.records.length)}</span
						></button
					>
				{/if}
				<LiveViewport
					layout={screen.volumeChosen ? (wide ? 'wide' : 'compact') : undefined}
					shortReadings={!wide}
					focals={screen.dslrUnit ? focals.values : {}}
					onZoomReady={steppedZoom ? refreshReadings : undefined}
					onCameraSettings={() => controls?.setSidebarOpen(true)}
					onCameraCheck={openCameraCheck}
					cameraMode={screen.cameraMode}
					projectId={screen.projectId}
					projectName={screen.projectName}
					volumeId={screen.volumeId}
					devices={screen.devices}
					rotateDeg={screen.rotateDeg}
					onCaptureDone={handleCaptureDone}
					onRotateDegChange={screen.canSetUp ? orient.handleRotateDegChange : undefined}
					otherModalOpen={screen.inspectedRecord !== null ||
						screen.refocusOpen ||
						screen.cameraCheckOpen ||
						screen.setupNeeded ||
						screen.whichByHand ||
						screen.colourCardShown ||
						screen.focalHeld}
					captureBlocked={screen.captureHeld || screen.colourCardHeld || screen.focalHeld}
					swapLocked={screen.rolesLeft !== null}
					needsStem={screen.volumeNeedsStem}
					stemFormHref={screen.stemFormHref}
					stemNote={screen.stemNote}
					onStemRefused={vol.recheckStem}
					onCaptureRefused={cap.rereadAfterRefusal}
					askCaptureAnyway={cap.askCaptureAnyway}
					{visitNow}
					pageCaptures={screen.pageCaptures}
					pageCapturing={screen.pageCapturing || screen.colourCardShooting}
					captureGate={screen.captureGate}
					setupView={!screen.volumeChosen}
					retakeLast={cap.lastRecord ? cap.retakeLastRecord : undefined}
					retakeLastId={cap.lastRecord?.id ?? null}
					captureBusy={screen.captureLocked}
					captureCheck={cap.viewportCheck}
					captureReconciler={screen.reconciler}
					onRefocus={screen.dslrUnit
						? () => {
								if (!screen.viewportCapturing && !screen.pageCapturing && !screen.captureBusy)
									screen.refocusOpen = true;
							}
						: undefined}
					bind:swapped={screen.swapped}
					bind:capturing={screen.viewportCapturing}
				/>

				<!-- On the capture layout, above the filmstrip when it is open. -->
				{#if screen.orientationFailedCams.length || orient.upsideDownShown || screen.recordsUnread}
					<div class="capture-alerts s-routes-live-preview-page">
						{#each screen.orientationFailedCams as cam (cam)}
							<div class="lv-orientation-failed s-routes-live-preview-page" role="alert">
								<p class="ph-error s-routes-live-preview-page">
									{$m.lv_orientation_save_failed(orient.orientationCameraName(cam))}
								</p>
								<button
									class="btn btn-secondary s-routes-live-preview-page"
									disabled={screen.savingOrientation[cam]}
									onclick={() => orient.retryOrientation(cam)}>{$m.common_retry}</button
								>
							</div>
						{/each}

						{#if orient.upsideDownShown}
							<div
								class="lv-orientation-failed lv-upside-down s-routes-live-preview-page"
								role="status"
							>
								<p class="lv-upside-down-text s-routes-live-preview-page">{$m.lv_upside_down}</p>
								<button
									class="btn btn-secondary s-routes-live-preview-page"
									onclick={() => (screen.whichByHand = true)}>{$m.camwhich_open}</button
								>
								<button
									class="btn btn-ghost s-routes-live-preview-page"
									onclick={() => (screen.upsideDownCams = [])}>{$m.common_close}</button
								>
							</div>
						{/if}

						{#if screen.recordsUnread}
							<div
								class="lv-orientation-failed lv-records-unread s-routes-live-preview-page"
								role="alert"
							>
								<p class="ph-error s-routes-live-preview-page">{$m.lv_records_unread}</p>
								<button
									class="btn btn-secondary s-routes-live-preview-page"
									disabled={screen.isLoading}
									onclick={() => void vol.loadRecords()}>{$m.common_retry}</button
								>
							</div>
						{/if}
					</div>
				{/if}

				{#if !screen.volumeChosen}
					<p class="setup-view-note s-routes-live-preview-page" role="status">
						{$m.lv_setup_no_volume}
					</p>
				{:else}
					<div class="thumbnail-area s-routes-live-preview-page" hidden={!film}>
						<ThumbnailStrip
							records={screen.records}
							selectedRecordId={screen.selectedRecordId}
							cameraMode={screen.cameraMode}
							disabled={screen.captureBusy}
							onSelect={(record) => {
								if (screen.captureBusy) return;
								screen.filled = null;
								screen.refreshFailed = false;
								screen.refreshing = false;
								// The screen follows the record opened, as in openRecord.
								vol.chooseMode(record.capture_mode === 'dual' ? 'double' : 'single');
								screen.selectedRecordId = record.id;
								screen.inspectedRecord = record;
							}}
						/>
					</div>
				{/if}
			</div>
		</div>
	{/if}
</div>

{#snippet guideBar(retaking: boolean)}
	{#if screen.guide && screen.inspectedRecord}
		<CaptureGuideBar
			guide={screen.guide}
			{retaking}
			guidePosition={screen.guidePosition}
			volumeName={screen.volumeName}
			guideDone={screen.guideDone}
			filled={screen.filled}
			anotherBusy={screen.anotherBusy}
			leaving={screen.leaving}
			guideNextFolios={screen.guideNextFolios}
			skipGuided={turn.skipGuided}
		/>
	{/if}
{/snippet}

{#snippet placeholderPanel(retaking: boolean)}
	{#if screen.inspectedRecord}
		<PlaceholderPanel
			hole={screen.inspectedRecord}
			{retaking}
			refreshFailed={screen.refreshFailed}
			afterSequence={screen.afterSequence}
			neighbours={screen.neighbours}
			filled={screen.filled}
			anotherError={screen.anotherError}
			refreshing={screen.refreshing}
			leaving={screen.leaving}
			anotherBusy={screen.anotherBusy}
			captureLocked={screen.captureLocked}
			retryRefresh={cap.retryRefresh}
			captureAnother={cap.captureAnother}
			continueAfterCapture={cap.continueAfterCapture}
			onCloseHole={() => (screen.closingPlaceholder = true)}
		/>
	{/if}
{/snippet}

{#if screen.inspectedRecord}
	<!-- Keyed, so that the next record of the guide opens with a fresh modal. -->
	{#key screen.inspectedRecord.id}
		<ImageViewerModal
			record={screen.inspectedRecord}
			cameraMode={screen.cameraMode}
			onClose={cap.closeInspected}
			onRetake={cap.retakeFromWindow}
			guide={screen.guide ? guideBar : undefined}
			pending={screen.pendingIds.includes(screen.inspectedRecord.id)}
			placeholder={placeholderPanel}
			offerCapture={screen.filled === null && !screen.leaving}
			busy={screen.anotherBusy || screen.leaving}
			captureLocked={screen.captureLocked}
			captureNote={noticeText($cameraStatus.notice)}
			restorable={screen.volumeRestorable?.volumeId === screen.volumeId
				? screen.volumeRestorable.restorable
				: undefined}
		/>
	{/key}
{/if}

{#if screen.lensAf}
	<LensAfDialog side={screen.lensAf.side} onAnswer={cap.answerLensAf} />
{/if}

{#if screen.alignAsk}
	<AlignmentRefusalDialog
		side={screen.alignAsk.side}
		mayOverride={screen.alignAsk.mayOverride}
		onAnswer={cap.answerAlignment}
	/>
{/if}

{#if screen.focalNotice}
	<FocalLengthNoticeDialog
		notice={screen.focalNotice}
		single={screen.cameraMode !== 'double'}
		onDismiss={cap.dismissFocalNotice}
	/>
{/if}

{#if screen.refocusOpen}
	<RefocusModal
		onFocal={startFocalTest}
		leftIndex={screen.leftCameraIndex}
		onClose={closeRefocus}
		captureGate={screen.captureGate}
	/>
{/if}

{#if screen.cameraCheckOpen}
	<CameraCheck
		onFocal={startFocalTest}
		leftIndex={screen.leftCameraIndex}
		projectName={projectsShownIn($unitState) ? screen.projectName : ''}
		volumeName={screen.volumeName}
		rotateDeg={screen.rotateDeg}
		onRotateDegChange={screen.canSetUp ? orient.handleRotateDegChange : undefined}
		savingOrientation={screen.savingOrientation}
		onClose={() => {
			screen.cameraCheckOpen = false;
			refreshReadings();
			screen.colourCard.request();
		}}
		onRefocusClosed={noteFocusActivity}
		onChangeRoles={screen.canSetUp ? () => (screen.whichByHand = true) : undefined}
		zoomControls={screen.canSetUp}
		captureGate={screen.captureGate}
		onSettingsWritten={() => screen.colourCard.request()}
		canRecordAlignment={screen.isAdminUser}
	/>
{/if}

{#if screen.alignmentStepOpen && screen.isAdminUser && !screen.setupNeeded && !screen.whichByHand}
	<AlignmentCardDialog
		mode="step"
		leftIndex={screen.leftCameraIndex}
		captureGate={screen.captureGate}
		onClose={() => (screen.alignmentStepOpen = false)}
	/>
{/if}

{#if screen.canSetUp && (screen.setupNeeded || screen.whichByHand)}
	<WhichCamera
		setup={screen.cameraSetup}
		cancellable={!screen.setupNeeded}
		projectName={projectsShownIn($unitState) ? screen.projectName : ''}
		volumeName={screen.volumeName}
		rotateDeg={screen.rotateDeg}
		onRotateDegChange={orient.handleRotateDegChange}
		savingOrientation={screen.savingOrientation}
		onSaved={orient.rolesSaved}
		onCancel={() => (screen.whichByHand = false)}
		onReread={orient.checkSetup}
		onLeave={handleBack}
		onDevices={orient.applyDevices}
	/>
{/if}

{#if screen.colourCardShown}
	{#key screen.volumeId}
		<ColourCardStep
			volumeId={screen.volumeId}
			captureMode={screen.cameraMode === 'double' ? 'dual' : 'single'}
			leftIndex={screen.leftCameraIndex}
			reason={screen.colourCard.state?.reason ?? null}
			cameraName={orient.orientationCameraName}
			projectName={projectsShownIn($unitState) ? screen.projectName : ''}
			volumeName={screen.volumeName}
			captureGate={stepGate}
			stamp={() => screen.colourCard.stamp()}
			onEvidence={(item) => screen.colourCard.evidence(item)}
			recovering={screen.colourCard.recovering}
			previousSkip={screen.colourCard.state?.sets.some((s) => s.outcome === 'skipped') ?? false}
			recoveredFrom={screen.colourCard.recoveredFrom}
			onEndRecovery={(discarded) => screen.colourCard.endRecovery(discarded)}
			heldState={() => screen.colourCard.state}
			need={() => screen.colourCard.requestedStep}
			onLeave={handleBack}
			onBusy={(busy) => (screen.colourCardShooting = busy)}
			onWorking={(busy) => (screen.colourCardStepBusy = busy)}
		/>
	{/key}
{/if}

{#if screen.closingPlaceholder && screen.inspectedRecord}
	<CloseMissingDialog
		record={screen.inspectedRecord}
		onCancel={() => (screen.closingPlaceholder = false)}
		onClosed={cap.handlePlaceholderClosed}
	/>
{/if}
