<script lang="ts">
	// The colour card step (NEH-340): over the whole capture screen, as "Which
	// camera is this?" is, when the volume is asked for colour card shots
	// (GET /volumes/{id}/colour-card says needed). A colour card shot is a
	// photograph of the colour reference card, one per camera, under the light
	// and settings of the pages. The capture screen decides when it opens and
	// takes no page capture while it is open; nothing dismisses it.
	//
	// - On opening it opens a set for the screen's mode (POST .../sets: the
	//   volume's open set if it has one, with its shots), which records the
	//   cameras' settings. The cameras are shown in the screen's order, the
	//   left pane's first; a single-camera screen has camera 0.
	// - One camera at a time: "Take shot" is enabled on the first camera
	//   without a shot; a camera with a shot shows it (its preview route)
	//   with "Take again", which replaces it. A RAW shot with no preview says
	//   that it was saved and cannot be shown here.
	// - "Continue" completes the set (POST .../complete), enabled only once
	//   every camera of the set has its shot. "Skip" records a skipped request
	//   (POST .../skip), after one confirmation that says the volume will be
	//   marked as lacking its shots. "Leave the capture screen" goes where the
	//   capture screen's back button goes; the step shows again on return.
	// - Opening a set, a shot and a skip take the capture screen's one gate
	//   (`captureGate`, kind `test`), so none starts while a capture or a test
	//   capture is in flight, and none of those starts meanwhile.
	// - Refusals ($lib/colour-card): a busy camera, a camera not connected and
	//   a camera that did not take the shot say so, and that camera can try
	//   again; a set finished or skipped on another screen, a set the backend
	//   says still lacks a shot, and any request that timed out read the
	//   volume's state again, with the cameras. While that answer says shots
	//   are needed the step goes on with the answer's reason and its open set,
	//   or a fresh set when none is open. Shots carry no client id, so a shot
	//   that timed out is known only from that read. A volume deleted
	//   meanwhile leaves only "Leave". A set that could not be opened offers
	//   Retry.
	// - Whether the step stays is not the step's to decide. Every answer it
	//   reads and every outcome it reaches (set completed, request skipped,
	//   refused as not enabled) goes to the capture screen's check
	//   (`onEvidence`), stamped by the check's clock (`stamp`): a read when it
	//   starts, an outcome when it is known. The screen shows the step from the
	//   check's verdict and the step's own requests in flight.
	// - A camera that read its exposure as automatic when the set opened is
	//   named under its name, with what is automatic (NEH-412,
	//   ExposureAutomaticNote); the shots are not refused.
	// - Every answer acts only while its operation is current
	//   ($lib/page-life): not after the step has gone, which the capture
	//   screen does when the volume changes.
	//
	// An open, a shot or a skip refused because another person's quick scan
	// holds the cameras (NEH-354) names that person.
	//
	// Recovering a skipped card (NEH-515): the operator asks for the shots
	// after the volume's request was skipped (`recovering`), and the step
	// knows the sets the unit held at that moment (`recoveredFrom`).
	// - The step never sets need to false over a verdict the unit gave: an
	//   outcome ends the step, and the unit's needed decides.
	// - While a set is shown, only that set's state on the unit decides the
	//   step. A read after a lost reply (a shot, a completion, a skip) finds
	//   it still open, and the step carries on with it; closed, and that is
	//   the outcome, handed over with the read, whose needed decides; or
	//   gone, and the recovery ends with no outcome. With no
	//   set shown, a set closed since the operator asked is the outcome (a
	//   skip whose reply was lost). No other set is opened.
	// - Cancel, offered only when a set closed before this attempt, discards
	//   the open set and its shots (POST .../sets/{id}/discard); no skip is
	//   recorded and the earlier sets stay as they were. Cancel deletes only
	//   a set this screen has shown, only after the operator confirms in the
	//   skip's dialog (dismissed, the set stays as it was), and never says
	//   shots are not needed:
	//   the recovery ends with no outcome (`onEndRecovery`), the check reads
	//   the volume again, and the unit's verdict decides whether the step
	//   stays. With no set shown, Cancel discards nothing and ends the
	//   recovery the same way. A discard that failed or timed out is read
	//   again, apart from the step's retry, and the read goes to the check
	//   (a reply the check refuses as older is not acted on, and the check's
	//   sets, `heldState`, decide instead): that set, matched by id and still
	//   open, is shown again with Cancel; gone or closed, the recovery ends.
	//   No set is opened.
	//
	// Version: 0.5.0

	import { untrack } from 'svelte';
	import ExposureAutomaticNote from './ExposureAutomaticNote.svelte';
	import { colourCardApi } from '$lib/api';
	import { m } from '$lib/i18n';
	import { cameraHoldText } from '$lib/quick-scan';
	import { userRole } from '$lib/stores/auth';
	import { canFreeVolumes } from '$lib/unit-mode';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import { pageLife, type Operation } from '$lib/page-life';
	import { createCaptureGate, type CaptureGate } from '$lib/capture-check';
	import {
		cameraOrder,
		colourCardRefusal,
		colourCardRefusalText,
		colourCardRereads,
		setComplete,
		type ColourCardReason,
		type ColourCardRefusal,
		type ColourCardState,
		type ColourCardSet
	} from '$lib/colour-card';

	let {
		volumeId,
		captureMode,
		leftIndex = 0,
		reason,
		cameraName,
		projectName = '',
		volumeName = '',
		captureGate,
		stamp,
		onEvidence,
		recovering = false,
		previousSkip = false,
		recoveredFrom = [],
		onEndRecovery,
		heldState,
		need,
		onLeave,
		onBusy,
		onWorking
	}: {
		volumeId: number;
		// The capture screen's mode: the cameras that take a shot.
		captureMode: 'single' | 'dual';
		// The camera of the left pane, shown first.
		leftIndex?: number;
		reason: ColourCardReason | null;
		// A camera's name inside a sentence, as the capture screen names it.
		cameraName: (cam: number) => string;
		projectName?: string;
		volumeName?: string;
		captureGate?: CaptureGate;
		// The capture screen's check owns whether shots are needed: the step
		// stamps each request when it starts (a recovery read) or each outcome
		// when it is known (completed, skipped, refused as not enabled), and
		// hands it over; it keeps no verdict of its own.
		stamp: () => number;
		// Whether the check applied the item; the step acts on an answer only
		// when it did, and only while `need` says shots are needed.
		onEvidence: (item: {
			at: number;
			state?: ColourCardState;
			need?: boolean;
			outcome?: boolean;
		}) => boolean;
		// The operator's own request for the shots after a skip (NEH-515).
		recovering?: boolean;
		previousSkip?: boolean;
		// The sets the unit held when the operator asked, and whether each was closed.
		recoveredFrom?: readonly { id: number; closed: boolean }[];
		// Ends the recovery with no outcome, when Cancel finds nothing of this
		// attempt's to discard; the check then reads the volume again.
		onEndRecovery?: (discarded?: number) => void;
		// The volume's state as the check holds it, for a reply it refused as older.
		heldState?: () => ColourCardState | null;
		need: () => boolean;
		onLeave?: () => void;
		// A shot is in flight: the capture screen asks the cameras for no
		// preview frame meanwhile.
		onBusy?: (busy: boolean) => void;
		// Any request of the step's is in flight (a set opened, read again,
		// completed or skipped, or a shot): the capture screen keeps the step
		// up until it has answered.
		onWorking?: (busy: boolean) => void;
	} = $props();

	const gate: CaptureGate = untrack(() => captureGate) ?? createCaptureGate();
	const life = pageLife();

	let set = $state<ColourCardSet | null>(null);
	// The request in flight on the set (open, read again, complete, skip).
	let working = $state(false);
	// The camera whose shot is in flight.
	let shooting = $state<number | null>(null);
	let error = $state<string | null>(null);
	// The volume is no longer on the unit: only "Leave" is offered.
	let gone = $state(false);
	// The confirmation open: a skip, or the discard of the set shown (Cancel).
	let confirming = $state<'skip' | 'discard' | null>(null);
	// The set whose discard was asked for (Cancel), until the step goes.
	let discarding = $state<number | null>(null);
	// Shots whose image the browser could not show, by capture id.
	let unshown = $state<Record<string, true>>({});

	// The reason on screen: the capture screen's, then each read's.
	let shownReason = $state<ColourCardReason | null>(untrack(() => reason));
	let busy = $derived(working || shooting !== null);
	let order = $derived(set ? cameraOrder(set, leftIndex) : []);
	let nextCamera = $derived(order.find((c) => !set?.shots.some((s) => s.camera_index === c)));
	let complete = $derived(set !== null && setComplete(set));
	let cancellable = $derived(recovering && recoveredFrom.some((s) => s.closed));

	// Only while mounted; the capture screen clears both when the step goes.
	$effect(() => {
		onBusy?.(shooting !== null);
	});
	$effect(() => {
		onWorking?.(busy);
	});

	function body() {
		return captureMode === 'single'
			? { capture_mode: 'single' as const, camera_index: 0 }
			: { capture_mode: 'dual' as const };
	}

	function capitalised(text: string): string {
		return text.charAt(0).toUpperCase() + text.slice(1);
	}

	function shotOf(cam: number) {
		return set?.shots.find((s) => s.camera_index === cam) ?? null;
	}

	// What a refusal or a failure shows, and what the step does next.
	// `rereadOnFailed`: a skip or a discard that fails with no answer may
	// still have reached the unit, so its state is read, as after a timeout.
	function refused(err: unknown, cam: number | null = null, rereadOnFailed = false) {
		const kind = shownRefusal(err, cam);
		if (kind === null) return;
		if (colourCardRereads(kind) || (rereadOnFailed && kind === 'failed')) void readAgain();
	}

	// Shows what a refusal or a failure says; null when nothing more follows
	// (the cameras held by another person's quick scan, or not enabled).
	function shownRefusal(err: unknown, cam: number | null): ColourCardRefusal | null {
		const kind = colourCardRefusal(err);
		// The backend's English goes to the console only.
		console.error('[ColourCard] Request refused or failed:', err);
		const held = cameraHoldText(err, $m);
		if (held !== null) {
			error = held;
			return null;
		}
		const name = cam === null ? '' : cameraName(cam);
		if (kind === 'not_enabled') {
			onEvidence({ at: stamp(), need: false });
			return null;
		}
		if (kind === 'volume_gone' || kind === 'adopted_away') gone = true;
		error = colourCardRefusalText(kind, $m, name, canFreeVolumes($userRole));
		return kind;
	}

	async function openSet() {
		const release = gate.acquire('test');
		if (!release) {
			error = $m.cc_err_busy;
			return;
		}
		const op = life.begin('set');
		working = true;
		try {
			const opened = await colourCardApi.openSet(volumeId, body(), op.signal);
			if (!op.current()) return;
			set = opened;
			error = null;
		} catch (err) {
			if (!op.current()) return;
			refused(err);
		} finally {
			release();
			if (op.current()) working = false;
		}
	}

	// The volume's state as the unit holds it, without touching a camera.
	async function readAgain() {
		const op = life.begin('set');
		const at = stamp();
		working = true;
		try {
			const state = await colourCardApi.state(volumeId, { readCameras: true }, op.signal);
			if (!op.current()) return;
			// The check decides whether the step stays; the step goes on with a
			// set only from an answer the check applied, while it says needed.
			if (!onEvidence({ at, state }) || !need()) return;
			// A lost reply (a shot, a completion, a skip) may have reached the
			// unit: what it decided is followed, and no other set is opened.
			if (recovering && recoveryFollows(state)) return;
			shownReason = state.reason;
			const open = [...state.sets].reverse().find((s) => s.outcome === null);
			if (open) {
				set = open;
				return;
			}
			set = null;
			working = false;
			await openSet();
		} catch (err) {
			if (!op.current()) return;
			// A failed read leaves the step as it was, with a line saying so.
			console.error('[ColourCard] Could not read the volume again:', err);
			const kind = colourCardRefusal(err);
			if (kind === 'volume_gone') {
				gone = true;
				error = $m.cc_err_volume_gone;
			} else if (kind === 'not_enabled') onEvidence({ at: stamp(), need: false });
			else error = $m.cc_err_unread;
		} finally {
			if (op.current()) working = false;
		}
	}

	// While recovering (NEH-515), what a read decides; false when the step
	// goes on as for any read. While a set is shown, only that set's state on
	// the unit decides the step: still open, it is shown and the step carries
	// on; closed, that is the outcome; gone, the recovery ends with no
	// outcome. With no set shown, a set closed since the operator asked is
	// the outcome (a skip whose reply was lost).
	function recoveryFollows(state: ColourCardState): boolean {
		if (set !== null) {
			const shown = state.sets.find((s) => s.id === set?.id);
			if (shown && shown.outcome === null) {
				set = shown;
				shownReason = state.reason;
				return true;
			}
			if (shown) return !outcomeRead(state);
			endRecovery();
			return true;
		}
		const closedBefore = new Set(recoveredFrom.filter((s) => s.closed).map((s) => s.id));
		if (!state.sets.some((s) => s.outcome !== null && !closedBefore.has(s.id))) return false;
		return !outcomeRead(state);
	}

	// An outcome found by a read. The step never sets need to false over a
	// verdict the unit gave: with needed true or false the outcome carries
	// the read, and the unit's needed decides; only with needed null does the
	// outcome end the step. Returns whether the step goes on, as for any read.
	function outcomeRead(state: ColourCardState): boolean {
		if (state.needed === null) {
			onEvidence({ at: stamp(), need: false, outcome: true });
			return false;
		}
		onEvidence({ at: stamp(), state, outcome: true });
		return state.needed && need();
	}

	// Ends the recovery with no outcome: the check reads the volume again, and
	// the unit's verdict decides whether the step stays.
	// `discarded`: the set whose discard the unit confirmed, which the check
	// drops from its history.
	function endRecovery(discarded?: number) {
		set = null;
		onEndRecovery?.(discarded);
	}

	// Cancel asks first when there is a set to discard; with none shown it
	// ends the recovery at once, since nothing is discarded.
	function askCancel() {
		if (busy || gone || !cancellable) return;
		if (set === null) void cancel();
		else confirming = 'discard';
	}

	// Cancel (NEH-515): discard the open set on screen and return to capture.
	// Cancel deletes only a set this screen has shown.
	async function cancel() {
		if (busy || gone || !cancellable) return;
		// With no set shown there is nothing of this screen's to discard: the
		// recovery ends with no outcome, and the check reads the volume again.
		if (set === null) {
			onEndRecovery?.();
			return;
		}
		const op = life.begin('set');
		working = true;
		error = null;
		try {
			discarding = set.id;
			await colourCardApi.discard(volumeId, set.id, op.signal);
			if (!op.current()) return;
			confirming = null;
			// Cancel never says shots are not needed: the unit's verdict does.
			endRecovery(discarding ?? undefined);
		} catch (err) {
			if (!op.current()) return;
			confirming = null;
			// A discard that failed or timed out may still have reached the
			// unit: its sets decide, off the step's retry path.
			const kind = shownRefusal(err, null);
			if (kind !== null && (colourCardRereads(kind) || kind === 'failed')) void cancelReadAgain();
		} finally {
			if (op.current()) working = false;
		}
	}

	// After a discard that failed: the read goes to the check, stamped when it
	// started, so its needed decides. The set whose discard was asked for,
	// still open, did not reach the unit and is shown again with Cancel; gone
	// or closed, the recovery ends with no outcome. It never opens a set.
	async function cancelReadAgain() {
		const op = life.begin('set');
		const at = stamp();
		working = true;
		try {
			const held = await colourCardApi.state(volumeId, { readCameras: true }, op.signal);
			if (!op.current()) return;
			// A reply the check finds older than what it holds is not acted on:
			// the check's current sets decide, if it holds any.
			const sets = onEvidence({ at, state: held }) ? held : heldState?.();
			if (!sets) return;
			const asked = sets.sets.find((s) => s.id === discarding && s.outcome === null);
			if (asked) set = asked;
			else if (sets.sets.some((s) => s.id === discarding)) endRecovery();
			else endRecovery(discarding ?? undefined);
		} catch (err) {
			if (!op.current()) return;
			console.error('[ColourCard] Could not read the volume again:', err);
			const kind = colourCardRefusal(err);
			if (kind === 'volume_gone') {
				gone = true;
				error = $m.cc_err_volume_gone;
			} else if (kind === 'not_enabled') onEvidence({ at: stamp(), need: false });
			else error = $m.cc_err_unread;
		} finally {
			if (op.current()) working = false;
		}
	}

	// A shot's answer is shown while its request is the newest and the set it
	// was taken for is the one shown.
	function shotStillWanted(op: Operation, setId: number): boolean {
		return op.current() && set?.id === setId;
	}

	async function take(cam: number) {
		if (!set || busy || gone) return;
		const release = gate.acquire('test');
		if (!release) {
			error = $m.cc_err_busy;
			return;
		}
		const op = life.begin('shot');
		const setId = set.id;
		shooting = cam;
		error = null;
		try {
			const shot = await colourCardApi.takeShot(volumeId, setId, cam, op.signal);
			if (!shotStillWanted(op, setId)) return;
			set = {
				...set,
				shots: [...set.shots.filter((s) => s.camera_index !== cam), shot]
			};
		} catch (err) {
			if (!op.current()) return;
			refused(err, cam);
		} finally {
			release();
			if (op.current()) shooting = null;
		}
	}

	async function finish() {
		if (!set || !complete || busy || gone) return;
		const op = life.begin('set');
		working = true;
		error = null;
		try {
			await colourCardApi.complete(volumeId, set.id, op.signal);
			if (!op.current()) return;
			// An outcome: the check asks the unit again once it has it.
			onEvidence({ at: stamp(), need: false, outcome: true });
		} catch (err) {
			if (!op.current()) return;
			refused(err);
		} finally {
			if (op.current()) working = false;
		}
	}

	async function skip() {
		if (busy || gone) return;
		const release = gate.acquire('test');
		if (!release) {
			confirming = null;
			error = $m.cc_err_busy;
			return;
		}
		const op = life.begin('set');
		working = true;
		error = null;
		try {
			await colourCardApi.skip(volumeId, body(), op.signal);
			if (!op.current()) return;
			confirming = null;
			onEvidence({ at: stamp(), need: false, outcome: true });
		} catch (err) {
			if (!op.current()) return;
			confirming = null;
			refused(err, null, true);
		} finally {
			release();
			if (op.current()) working = false;
		}
	}

	$effect(() => {
		untrack(() => void openSet());
	});
</script>

<div
	class="cc-view s-routes-live-preview-colour-card-step"
	data-colour-card
	role="dialog"
	aria-modal="true"
	aria-labelledby="cc-heading"
	tabindex="-1"
	use:toBody
	use:trapFocus
	use:dismissible={{ onDismiss: () => {}, escape: false, backdrop: false }}
>
	<div class="topbar s-routes-live-preview-colour-card-step">
		<div class="topbar-title s-routes-live-preview-colour-card-step">
			<span class="cc-name s-routes-live-preview-colour-card-step">{$m.cc_title}</span>
			{#if projectName || volumeName}
				<nav
					class="breadcrumb s-routes-live-preview-colour-card-step"
					aria-label={$m.tb_breadcrumb_nav}
				>
					{#if projectName}<span class="bc-item s-routes-live-preview-colour-card-step"
							>{projectName}</span
						>{/if}
					{#if projectName && volumeName}<span
							class="bc-item bc-sep s-routes-live-preview-colour-card-step"
							aria-hidden="true">/</span
						>{/if}
					{#if volumeName}<span class="bc-item bc-volume s-routes-live-preview-colour-card-step"
							>{volumeName}</span
						>{/if}
				</nav>
			{/if}
		</div>
	</div>

	<div class="sf s-routes-live-preview-colour-card-step">
		<div class="sf-body s-routes-live-preview-colour-card-step">
			<div class="cc-head s-routes-live-preview-colour-card-step">
				<h2 class="cc-q s-routes-live-preview-colour-card-step" id="cc-heading">{$m.cc_heading}</h2>
				{#if !gone}
					<p class="sf-small s-routes-live-preview-colour-card-step">
						{#if recovering && previousSkip}{$m.cc_recover_hint}{:else if shownReason === 'start'}{$m.cc_reason_start}{:else if shownReason === 'begun_without'}{$m.cc_reason_begun_without}{:else if shownReason === 'settings_changed'}{$m.cc_reason_settings_changed}{/if}
						{$m.cc_how}
					</p>
				{/if}
			</div>
			{#if error}
				<div class="action-notice is-error s-routes-live-preview-colour-card-step" role="alert">
					<span
						class="material-symbols-outlined s-routes-live-preview-colour-card-step"
						aria-hidden="true">error</span
					>
					<span class="action-notice-text s-routes-live-preview-colour-card-step">{error}</span>
				</div>
			{/if}
			{#if set && !gone}
				<div class="cc-cards s-routes-live-preview-colour-card-step">
					{#each order as cam (cam)}
						{@const shot = shotOf(cam)}
						<div
							class="cc-card s-routes-live-preview-colour-card-step"
							data-cc-camera={cam}
							class:is-next={cam === nextCamera}
						>
							<span class="cc-cam s-routes-live-preview-colour-card-step"
								>{capitalised(cameraName(cam))}</span
							>
							<ExposureAutomaticNote
								camera={capitalised(cameraName(cam))}
								settings={set.automatic?.[cam]}
							/>
							<div class="cc-frame s-routes-live-preview-colour-card-step">
								{#if shooting === cam}
									<p class="empty-msg s-routes-live-preview-colour-card-step" role="status">
										<span
											class="img-viewer-spinner s-routes-live-preview-colour-card-step"
											aria-hidden="true"
										></span>{$m.cc_taking}
									</p>
								{:else if shot && shot.preview && !unshown[shot.capture_id]}
									<img
										class="cc-img s-routes-live-preview-colour-card-step"
										src={colourCardApi.shotImageUrl(volumeId, shot)}
										alt={$m.cc_shot_alt(cameraName(cam))}
										draggable="false"
										onerror={() => (unshown = { ...unshown, [shot.capture_id]: true })}
									/>
								{:else if shot}
									<p class="empty-msg s-routes-live-preview-colour-card-step">
										{shot.preview ? $m.cc_shot_unshown : $m.cc_shot_raw}
									</p>
								{:else}
									<p class="empty-msg s-routes-live-preview-colour-card-step">{$m.cc_no_shot}</p>
								{/if}
							</div>
							<button
								class="btn {shot
									? 'btn-secondary'
									: 'btn-primary'} cc-take s-routes-live-preview-colour-card-step"
								data-cc-take
								disabled={busy || (!shot && cam !== nextCamera)}
								onclick={() => take(cam)}>{shot ? $m.cc_take_again : $m.cc_take}</button
							>
						</div>
					{/each}
				</div>
			{:else if !gone && working}
				<p class="sf-small s-routes-live-preview-colour-card-step" role="status">
					<span class="img-viewer-spinner s-routes-live-preview-colour-card-step" aria-hidden="true"
					></span>{$m.cc_opening}
				</p>
			{/if}
		</div>

		<div class="sf-foot s-routes-live-preview-colour-card-step">
			<span class="cc-spacer s-routes-live-preview-colour-card-step"></span>
			{#if onLeave}
				<button
					class="btn btn-ghost s-routes-live-preview-colour-card-step"
					onclick={onLeave}
					disabled={shooting !== null}>{$m.camwhich_leave}</button
				>
			{/if}
			{#if !gone}
				{#if cancellable}
					<button
						class="btn btn-ghost s-routes-live-preview-colour-card-step"
						data-cc-cancel
						onclick={askCancel}
						disabled={busy}>{$m.common_cancel}</button
					>
				{/if}
				{#if set === null && !working}
					<button
						class="btn btn-secondary s-routes-live-preview-colour-card-step"
						onclick={() => void openSet()}>{$m.common_retry}</button
					>
				{/if}
				<button
					class="btn btn-secondary s-routes-live-preview-colour-card-step"
					onclick={() => (confirming = 'skip')}
					disabled={busy}>{$m.cc_skip}</button
				>
				<button
					class="btn btn-primary s-routes-live-preview-colour-card-step"
					onclick={finish}
					disabled={!complete || busy}>{$m.cc_continue}</button
				>
			{/if}
		</div>
	</div>
</div>

{#if confirming}
	<div
		class="cc-backdrop s-routes-live-preview-colour-card-step"
		use:toBody
		use:dismissible={{ onDismiss: () => !working && (confirming = null) }}
	>
		<div
			class="cc-confirm dialog-fit s-routes-live-preview-colour-card-step"
			role="dialog"
			aria-modal="true"
			tabindex="-1"
			aria-labelledby="cc-confirm-title"
			aria-describedby="cc-confirm-body"
			use:trapFocus
		>
			<h3 class="cc-confirm-title s-routes-live-preview-colour-card-step" id="cc-confirm-title">
				{confirming === 'discard' ? $m.cc_discard_title : $m.cc_skip_title}
			</h3>
			<p class="cc-confirm-body s-routes-live-preview-colour-card-step" id="cc-confirm-body">
				{confirming === 'discard'
					? $m.cc_discard_body
					: recovering && previousSkip
						? $m.cc_skip_again
						: $m.cc_skip_body}
			</p>
			<div class="cc-confirm-actions s-routes-live-preview-colour-card-step">
				<button
					class="btn btn-ghost s-routes-live-preview-colour-card-step"
					disabled={working}
					onclick={() => (confirming = null)}
					>{confirming === 'discard' ? $m.cc_discard_keep : $m.common_cancel}</button
				>
				<button
					class="btn btn-primary s-routes-live-preview-colour-card-step"
					disabled={working}
					onclick={confirming === 'discard' ? cancel : skip}
					>{confirming === 'discard' ? $m.cc_discard_confirm : $m.cc_skip_confirm}</button
				>
			</div>
		</div>
	</div>
{/if}
