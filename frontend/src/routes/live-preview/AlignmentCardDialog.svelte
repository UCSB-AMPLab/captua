<script lang="ts">
	// The alignment card (NEH-462), as a live view over the whole screen. Each
	// camera has its own printed card lying on its page. One camera at a time
	// (a tab per camera, the left camera first): Captua reads the card from
	// the camera's preview over and over (POST /cameras/alignment-live/{n})
	// while the person turns the camera on its screw and slides it along its
	// bar, and shows the frame with the card's outline; where the camera
	// points along the gutter (the aim) as a figure, one meter from the front
	// to the back and the advice (src/lib/alignment-live.ts), beside a still
	// drawing of the camera from above that marks the front and the back,
	// with an arrow around the screw and one on the meter that show which
	// way to turn the camera (NEH-512);
	// where the gutter falls; and what the scanner fixes. One photograph then
	// confirms the reading; its band is the verdict, and when it puts the
	// camera's turn in the band adjust, the turn advice is added. Two uses:
	//
	// - `check`: the camera check's "Check alignment with the card", for
	//   anyone who may take test captures (POST /cameras/alignment-check/{n}).
	//   Nothing is recorded, so this reading never refuses or allows a capture.
	// - `step`: the alignment step of the camera set-up, an administrator's
	//   (POST /cameras/alignment/{n}). A photograph in which the card was read
	//   is recorded for that camera; the backend refuses captures into a real
	//   volume while a recorded reading is in the band adjust. Each tab shows
	//   what is recorded for its camera (GET /cameras/alignment) until the
	//   camera is photographed, and "Details" gives the recorded line. The
	//   capture screen opens the step after the pages of the cameras are
	//   confirmed while the step is due, from the camera check, and on arrival
	//   with `alignment=1` (the Overview's notice). Opened as a check for an
	//   administrator (`canRecord`), the dialog offers "Record the cameras'
	//   alignment" under "Print the cards", which turns it into the step; the
	//   photographs of the check are cleared, since none of them was recorded.
	//
	// One request at a time: the live reading waits 400 ms after each answer,
	// and Captua stops it while a photograph is taken, while the page is
	// hidden, and when the person closes the view; it keeps running under a
	// panel. Captua retries a frame the camera did not send; after five in
	// a row, or any other error, it stops the reading and offers "Resume".
	// After ten minutes of continuous live reading Captua pauses it, so that
	// no camera is left in live view unattended. The live reading and the
	// photograph hold the capture screen's gate as a test capture, so no
	// capture runs meanwhile; Captua releases it whenever the reading stops.
	//
	// "Print the cards" opens the cards' PDFs, served from the unit: the left
	// camera's card and the right camera's card, each on Letter and A4.
	// Escape closes an open panel first, then the view; "Done" closes the
	// view; neither does while a photograph is being taken.
	//
	// Version: 0.5.0

	import { onDestroy, onMount, untrack } from 'svelte';
	import {
		camerasApi,
		type AlignmentBand,
		type AlignmentCamera,
		type AlignmentLive,
		type AlignmentReading,
		type AlignmentStatus
	} from '$lib/api';
	import { locale, m } from '$lib/i18n';
	import { alignmentDetails, alignmentReadErrorText, CARD_PDF } from '$lib/alignment';
	import {
		cameraOfRole,
		isLiveFrameFailed,
		LIVE_FRAME_FAILURES_MAX,
		LIVE_LIMIT_MS,
		LIVE_POLL_MS,
		LIVE_ROLES,
		aimView,
		aimZones,
		alignmentArrows,
		liveLimits,
		liveStatus,
		otherRole,
		turnAdvice,
		type Role
	} from '$lib/alignment-live';
	import { formatApiDate } from '$lib/format-date';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import type { CaptureGate } from '$lib/capture-check';

	// The cards to print, by camera (not by page).
	const PRINT_CAMERAS = ['left', 'right'] as const;

	let {
		mode: openedAs,
		canRecord = false,
		leftIndex = 0,
		captureGate,
		returnTo,
		onClose
	}: {
		mode: 'check' | 'step';
		// An administrator, offered the step from the check.
		canRecord?: boolean;
		// The camera that takes the even/verso page (role left).
		leftIndex?: number;
		captureGate?: CaptureGate;
		returnTo?: () => HTMLElement | null | undefined;
		onClose: () => void;
	} = $props();

	let destroyed = false;

	let mode = $state<'check' | 'step'>(untrack(() => openedAs));

	function indexOf(role: Role): number {
		return role === 'left' ? leftIndex : 1 - leftIndex;
	}

	// The camera on screen, by its role.
	let selected = $state<Role>(LIVE_ROLES[0]);
	// live: the live reading runs; paused: Captua stopped it (pauseText says
	// why, null for the plain pause); photographing: a photograph is being
	// taken; photo: the photograph is on screen.
	let phase = $state<'live' | 'paused' | 'photographing' | 'photo'>('live');
	let pauseText = $state<string | null>(null);
	// The latest live answer for the camera on screen; null until the first.
	let live = $state<AlignmentLive | null>(null);
	// This session's photographs, by role.
	let photos = $state<Partial<Record<Role, AlignmentReading>>>({});
	let panel = $state<'print' | 'details' | null>(null);

	// What is recorded for each camera (step only); null until read, or when the read failed.
	let status = $state<AlignmentStatus | null>(null);
	let recorded = $derived.by((): Partial<Record<Role, AlignmentCamera>> => {
		const out: Partial<Record<Role, AlignmentCamera>> = {};
		for (const camera of status?.cameras ?? []) out[camera.role] = camera;
		return out;
	});

	async function readStatus() {
		try {
			const answer = await camerasApi.getAlignment();
			if (!destroyed) status = answer;
		} catch (err) {
			console.error('[AlignmentCard] Could not read the recorded alignment:', err);
		}
	}

	// ── The capture screen's gate ──────────────────────────────────────────
	let releaseGate: (() => void) | null = null;

	/** Holds the gate as a test capture; false when it is held elsewhere. */
	function holdGate(): boolean {
		if (releaseGate) return true;
		if (!captureGate) {
			releaseGate = () => {};
			return true;
		}
		const release = captureGate.acquire('test');
		if (!release) return false;
		releaseGate = release;
		return true;
	}

	function dropGate() {
		const release = releaseGate;
		releaseGate = null;
		release?.();
	}

	// ── The live reading ────────────────────────────────────────────────────
	// Each run of the loop has its generation; an answer for an older one is
	// dropped. `inFlight` settles when the request in flight does, so that a
	// new run (another camera, a photograph) waits for it.
	let generation = 0;
	let timer: ReturnType<typeof setTimeout> | undefined;
	let inFlight: Promise<void> | null = null;
	let failures = 0;
	let liveSince = 0;
	let waitingForPage = false;

	function stopLoop() {
		generation += 1;
		if (timer !== undefined) clearTimeout(timer);
		timer = undefined;
		waitingForPage = false;
	}

	function startLive() {
		stopLoop();
		if (destroyed) return;
		if (!holdGate()) {
			phase = 'paused';
			pauseText = null;
			return;
		}
		phase = 'live';
		pauseText = null;
		failures = 0;
		liveSince = Date.now();
		void readLive(generation);
	}

	function pause(text: string | null) {
		stopLoop();
		dropGate();
		phase = 'paused';
		pauseText = text;
	}

	async function readLive(run: number) {
		timer = undefined;
		if (run !== generation || destroyed) return;
		if (document.hidden) {
			waitingForPage = true;
			return;
		}
		if (Date.now() - liveSince >= LIVE_LIMIT_MS) {
			pause(null);
			return;
		}
		if (inFlight) {
			await inFlight;
			if (run !== generation || destroyed) return;
		}
		const request = camerasApi.liveAlignment(indexOf(selected));
		const settled = request.then(
			() => {},
			() => {}
		);
		inFlight = settled;
		try {
			const answer = await request;
			if (run !== generation || destroyed) return;
			failures = 0;
			live = answer;
		} catch (err) {
			if (run !== generation || destroyed) return;
			failures += 1;
			if (!isLiveFrameFailed(err) || failures >= LIVE_FRAME_FAILURES_MAX) {
				console.error('[AlignmentCard] Could not read the card live:', err);
				pause(alignmentReadErrorText(err, $m));
				return;
			}
		} finally {
			if (inFlight === settled) inFlight = null;
		}
		timer = setTimeout(() => void readLive(run), LIVE_POLL_MS);
	}

	function onVisibility() {
		if (document.hidden || !waitingForPage || phase !== 'live') return;
		waitingForPage = false;
		void readLive(generation);
	}

	onMount(() => {
		document.addEventListener('visibilitychange', onVisibility);
		if (mode === 'step') void readStatus();
		startLive();
	});

	onDestroy(() => {
		destroyed = true;
		stopLoop();
		dropGate();
		document.removeEventListener('visibilitychange', onVisibility);
	});

	function selectCamera(role: Role) {
		if (phase === 'photographing') return;
		if (role === selected && phase === 'live') return;
		selected = role;
		live = null;
		startLive();
	}

	// ── The photograph ──────────────────────────────────────────────────────
	async function photograph() {
		if (phase === 'photographing') return;
		const role = selected;
		stopLoop();
		if (!holdGate()) {
			phase = 'paused';
			pauseText = null;
			return;
		}
		phase = 'photographing';
		try {
			if (inFlight) await inFlight;
			const reading = await readCard(indexOf(role));
			if (destroyed) return;
			photos = { ...photos, [role]: reading };
			phase = 'photo';
			if (mode === 'step' && reading.recorded) void readStatus();
		} catch (err) {
			console.error('[AlignmentCard] Could not read the card:', err);
			if (destroyed) return;
			phase = 'paused';
			pauseText = alignmentReadErrorText(err, $m);
		} finally {
			dropGate();
		}
	}

	// The step records what the camera reads; the check only reads it.
	function readCard(camera: number): Promise<AlignmentReading> {
		return mode === 'step' ? camerasApi.recordAlignment(camera) : camerasApi.checkAlignment(camera);
	}

	function close() {
		if (phase !== 'photographing') onClose();
	}

	function dismiss() {
		if (panel) panel = null;
		else close();
	}

	function toStep() {
		if (phase === 'photographing') return;
		mode = 'step';
		photos = {};
		panel = null;
		if (phase === 'photo') startLive();
		void readStatus();
	}

	// ── What is on screen ───────────────────────────────────────────────────
	let photo = $derived(phase === 'photo' ? (photos[selected] ?? null) : null);
	let result = $derived(photo ? photo.result : (live?.result ?? null));
	let limits = $derived(liveLimits(photo ? photo.limits : live?.limits));
	let picture = $derived(photo ? photo.overlay_jpeg : (live?.frame_jpeg ?? null));
	let aim = $derived(aimView(result ?? { read: false }, limits));
	let zones = $derived(aimZones(limits));
	// Only a photograph judges the turn.
	let turn = $derived(photo ? turnAdvice(photo.result) : null);
	// The aim card's colour: the photograph's verdict, else the live aim's band.
	let cardBand = $derived(photo?.result.read ? (photo.result.band ?? aim.band) : aim.band);
	let dim = $derived(!result?.read);

	let aimHeadline = $derived(
		aim.band === 'good' ? $m.align_aim_ok : $m.align_aim(aim.magnitude, aim.direction)
	);
	// A photograph whose aim is good and whose turn is to adjust: the turn is the headline.
	let turnLeads = $derived(turn !== null && aim.band === 'good');
	// The arrows of the aim card: the drawing's swing of the lens, and the meter's way to the centre.
	let arrows = $derived(alignmentArrows(aim, turn));
	// The camera the drawing shows, as seen from above.
	let drawnCamera = $derived(cameraOfRole(selected));

	let statusLine = $derived.by((): string => {
		if (phase === 'photographing') return $m.align_taking;
		if (phase === 'paused') return pauseText ?? $m.align_live_paused;
		if (photo) {
			if (!photo.result.read) return $m.align_not_read(photo.result.why ?? 'no_markers');
			if (photo.result.focal_assumed) return $m.align_focal_assumed;
			return $m.align_live_photo_done(mode === 'step' && photo.recorded !== null);
		}
		if (!live) return $m.align_live_starting;
		const line = liveStatus(live.result, live.calibrated);
		switch (line.kind) {
			case 'not_read':
				return $m.align_not_read(line.why);
			case 'too_small':
				return $m.align_too_small;
			case 'marker_unread':
				return $m.align_marker_unread;
			case 'uncalibrated':
				return $m.align_live_uncalibrated;
			case 'good':
				return $m.align_live_status_good;
			default:
				return $m.align_live_status;
		}
	});

	let screenBand = $derived<AlignmentBand | null>(result?.read && result.band ? result.band : null);

	// The camera named on its tab and in sentences: role left is the right camera.
	function cameraName(role: Role): string {
		return role === 'left' ? $m.dash_camera_left : $m.dash_camera_right;
	}

	/** A tab's band: this session's photograph's, else (step) the recorded one; null for "Not checked". */
	function tabBand(role: Role): AlignmentBand | null {
		const shot = photos[role];
		if (shot?.result.read && shot.result.band) return shot.result.band;
		if (mode === 'step') {
			const camera = recorded[role];
			if (camera?.state === 'recorded' && camera.band) return camera.band;
		}
		return null;
	}

	let nextRole = $derived(photos[otherRole(selected)] ? null : otherRole(selected));

	function recordedLine(camera: AlignmentCamera | undefined): string {
		if (camera?.state === 'stale')
			return camera.stale_reason === 'card' ? $m.align_stale_card : $m.align_stale;
		if (!camera || camera.state === 'missing' || !camera.alignment) return $m.align_not_recorded;
		const date = formatApiDate(camera.alignment.recorded_at, $locale, {
			dateStyle: 'medium',
			timeStyle: 'short'
		});
		return $m.align_recorded(date, camera.alignment.recorded_by);
	}
</script>

{#snippet bandChip(band: AlignmentBand | null, attr: string)}
	{#if band}
		<span class="al-band al-band-{band}" data-alignment-band={band} data-chip={attr}
			>{$m.align_band(band)}</span
		>
	{:else}
		<span class="al-band al-band-none" data-alignment-band="none" data-chip={attr}
			>{$m.align_live_unchecked}</span
		>
	{/if}
{/snippet}

<div
	class="al-backdrop"
	data-alignment-card={mode}
	use:toBody
	use:dismissible={{ onDismiss: dismiss }}
>
	<div
		class="al-live"
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		aria-labelledby="alignment-card-title"
		use:trapFocus={{ returnTo }}
	>
		<header class="al-live-head">
			<h3 class="al-live-title" id="alignment-card-title">{$m.align_live_title}</h3>
			<div class="al-live-tabs" role="tablist">
				{#each LIVE_ROLES as role (role)}
					<button
						class="al-live-tab"
						class:al-live-tab-on={role === selected}
						role="tab"
						aria-selected={role === selected}
						data-alignment-tab={role}
						data-alignment-camera={cameraOfRole(role)}
						disabled={phase === 'photographing' && role !== selected}
						onclick={() => selectCamera(role)}
					>
						<span class="al-live-tab-name">{cameraName(role)}</span>
						{@render bandChip(tabBand(role), 'tab')}
					</button>
				{/each}
			</div>
			<span class="al-live-head-actions">
				<button
					class="btn btn-ghost al-live-btn"
					data-alignment-print-open
					onclick={() => (panel = panel === 'print' ? null : 'print')}
					>{$m.align_live_print_open}</button
				>
				<button
					class="btn btn-ghost al-live-btn"
					data-alignment-done-head
					disabled={phase === 'photographing'}
					onclick={close}>{$m.align_done}</button
				>
			</span>
		</header>

		<div class="al-live-body" role="tabpanel" aria-label={cameraName(selected)}>
			<div class="al-live-picture" data-alignment-picture={photo ? 'photo' : 'live'}>
				{#if picture}
					<img
						class="al-live-frame"
						class:al-live-frame-dim={phase === 'paused'}
						src={`data:image/jpeg;base64,${picture}`}
						alt={$m.align_overlay_alt($m.lv_camera_in_sentence({ role: selected }))}
					/>
					<span class="al-live-badge"
						>{photo ? $m.align_live_photo_badge : $m.align_live_badge}</span
					>
				{:else if phase === 'live'}
					<p class="al-live-starting" role="status">{$m.align_live_starting}</p>
				{/if}
				{#if phase === 'paused'}
					<div class="al-live-paused">
						<button
							class="btn btn-primary al-live-btn"
							data-alignment-resume
							onclick={() => startLive()}>{$m.align_live_resume}</button
						>
					</div>
				{/if}
				{#if photo}
					<div class="al-live-picture-actions">
						<button
							class="btn btn-secondary al-live-btn"
							data-alignment-back-to-live
							onclick={() => startLive()}>{$m.align_live_back_to_live}</button
						>
					</div>
				{/if}
			</div>

			<div class="al-live-side">
				<section
					class="al-live-card al-live-card-{cardBand ?? 'none'}"
					class:al-live-card-dim={dim}
					data-alignment-aim={aim.band ?? 'none'}
				>
					<!-- The camera from above, still: it marks the front and the back. The
					     arrow around the screw shows which way the lens is to swing; it is
					     drawn toward the front and mirrored for the back. The drawing is the
					     right camera's, lens up; the left camera stands on the operator's
					     left, so its mount is reflected about y = 81, lens down and clear of
					     the labels, which stay as they are. -->
					<svg
						class="al-live-drawing"
						viewBox="0 0 240 170"
						aria-hidden="true"
						data-alignment-camera={drawnCamera}
					>
						<line class="al-live-centre" x1="120" y1="20" x2="120" y2="150" />
						<g
							class="al-live-mount"
							transform={drawnCamera === 'left' ? 'translate(0 162) scale(1 -1)' : undefined}
						>
							<rect class="al-live-bar" x="14" y="98" width="212" height="26" rx="4" />
							<g class="al-live-camera">
								<rect x="68" y="86" width="104" height="50" rx="8" />
								<rect x="98" y="40" width="44" height="46" />
							</g>
							<circle class="al-live-screw" cx="120" cy="111" r="7" />
							{#if arrows.drawing}
								<g
									class="al-live-arrow"
									data-alignment-arrow={arrows.drawing}
									transform={arrows.drawing === 'toward_back'
										? 'translate(240 0) scale(-1 1)'
										: undefined}
								>
									<path d="M 149.1 31.1 A 85 85 0 0 0 71.2 41.4" />
									<polygon points="61.4,48.3 75.2,47.1 67.2,35.7" />
								</g>
							{/if}
						</g>
						<text class="al-live-end" x="14" y="160">{$m.align_live_front}</text>
						<text class="al-live-end" x="226" y="160" text-anchor="end">{$m.align_live_back}</text>
					</svg>
					<div class="al-live-card-text">
						<p class="al-live-label">
							<span>{$m.align_live_aim_title}</span>
							<span class="al-live-figure">{aim.read ? $m.align_aim_figure(aim.value) : '—'}</span>
						</p>
						{#if turn && turnLeads}
							<p class="al-live-headline" data-alignment-turn-advice={turn}>
								{$m.align_live_turn(turn)}
							</p>
							<p class="al-live-advice">{aimHeadline}</p>
						{:else}
							<p class="al-live-headline">{aim.read ? aimHeadline : '—'}</p>
							{#if turn}
								<p class="al-live-advice" data-alignment-turn-advice={turn}>
									{$m.align_live_turn(turn)}
								</p>
							{/if}
						{/if}
						<div class="al-live-meter" aria-hidden="true">
							{#each zones as zone, i (i)}
								<span class="al-live-zone al-live-zone-{zone.band}" style:width="{zone.width}%"
								></span>
							{/each}
							{#if aim.marker !== null}
								<span
									class="al-live-marker"
									data-alignment-marker={aim.marker}
									style:left="{aim.marker}%"
								></span>
							{/if}
							{#if arrows.meter && aim.marker !== null}
								<span
									class="al-live-meter-arrow al-live-meter-arrow-{arrows.meter}"
									data-alignment-meter-arrow={arrows.meter}
									style:left="{Math.min(aim.marker, 50)}%"
									style:width="{Math.abs(aim.marker - 50)}%"
								></span>
							{/if}
						</div>
						<div class="al-live-meter-labels" aria-hidden="true">
							<span>{$m.align_live_front}</span><span>{$m.align_live_centered}</span><span
								>{$m.align_live_back}</span
							>
						</div>
					</div>
				</section>

				<div class="al-live-tiles">
					<div class="al-live-tile" data-alignment-gutter>
						<p class="al-live-tile-title">{$m.align_live_gutter_title}</p>
						<p class="al-live-tile-value">
							{#if result?.read && result.gutter}
								{result.gutter.inside
									? $m.align_live_gutter_inside(result.gutter.distance_mm)
									: $m.align_live_gutter_outside(result.gutter.distance_mm)}
							{:else}
								—
							{/if}
						</p>
					</div>
					<div class="al-live-tile" data-alignment-fixed>
						<p class="al-live-tile-title">{$m.align_live_fixed_title}</p>
						<p class="al-live-tile-value">
							{#if result?.read}
								{$m.align_live_fixed(result.tilt_about_gutter_deg ?? 0, result.rotation_deg ?? 0)}
							{:else}
								—
							{/if}
						</p>
					</div>
				</div>
			</div>

			{#if panel === 'print'}
				<div class="al-live-panel" data-alignment-panel="print">
					<div class="al-live-panel-head">
						<h4 class="al-live-panel-title">{$m.align_live_print_open}</h4>
						<button class="btn btn-ghost al-live-btn" onclick={() => (panel = null)}
							>{$m.align_live_close}</button
						>
					</div>
					<p class="al-text">{$m.align_intro}</p>
					<p class="al-text al-note">
						{mode === 'step' ? $m.align_step_note : $m.align_check_note}
					</p>
					<p class="al-text al-print">
						<span class="al-print-label">{$m.align_print}:</span>
						{#each PRINT_CAMERAS as camera (camera)}
							<span class="al-print-label"
								>{camera === 'left' ? $m.align_print_left : $m.align_print_right}:</span
							>
							<a href={CARD_PDF[camera].letter} target="_blank" rel="noopener" download
								>{$m.align_print_letter}</a
							>
							<a href={CARD_PDF[camera].a4} target="_blank" rel="noopener" download
								>{$m.align_print_a4}</a
							>
						{/each}
						<span class="al-note">{$m.align_print_hint}</span>
					</p>
					{#if mode === 'check' && canRecord}
						<button
							class="btn btn-secondary al-live-btn al-live-panel-action"
							disabled={phase === 'photographing'}
							onclick={toStep}>{$m.align_step_open}</button
						>
					{/if}
				</div>
			{:else if panel === 'details'}
				<div class="al-live-panel" data-alignment-panel="details">
					<div class="al-live-panel-head">
						<h4 class="al-live-panel-title">
							{$m.align_details} · {cameraName(selected)}
						</h4>
						<button class="btn btn-ghost al-live-btn" onclick={() => (panel = null)}
							>{$m.align_live_close}</button
						>
					</div>
					{#if result?.read}
						<dl class="al-live-details">
							{#each alignmentDetails(result, $m) as [label, value] (label)}
								<dt>{label}</dt>
								<dd>{value}</dd>
							{/each}
						</dl>
					{/if}
					{#if mode === 'step'}
						<dl class="al-live-details" data-alignment-recorded>
							{#each LIVE_ROLES as role (role)}
								<dt>{cameraName(role)}</dt>
								<dd>
									{recordedLine(recorded[role])}
									{#if recorded[role]?.state === 'recorded' && recorded[role]?.band}
										{@render bandChip(recorded[role]!.band, 'recorded')}
									{/if}
								</dd>
							{/each}
						</dl>
					{/if}
				</div>
			{/if}
		</div>

		<footer class="al-live-foot">
			{@render bandChip(screenBand, 'foot')}
			<p
				class="al-live-status"
				class:al-error={phase === 'paused' && pauseText !== null}
				role="status"
				data-alignment-status
			>
				{statusLine}
			</p>
			<button
				class="btn btn-ghost al-live-btn"
				data-alignment-details
				disabled={!result?.read}
				onclick={() => (panel = panel === 'details' ? null : 'details')}>{$m.align_details}</button
			>
			{#if phase === 'photo'}
				{#if nextRole}
					<button
						class="btn btn-primary al-live-btn"
						data-alignment-next
						onclick={() => selectCamera(nextRole!)}
						>{$m.align_live_next(cameraOfRole(nextRole))}</button
					>
				{:else}
					<button class="btn btn-primary al-live-btn" data-alignment-done onclick={close}
						>{$m.align_done}</button
					>
				{/if}
			{:else}
				<button
					class="btn btn-primary al-live-btn"
					data-alignment-photograph
					disabled={phase === 'photographing'}
					onclick={photograph}>{$m.align_take}</button
				>
			{/if}
		</footer>
	</div>
</div>
