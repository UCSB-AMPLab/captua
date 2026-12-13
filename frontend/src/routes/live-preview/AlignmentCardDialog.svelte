<script lang="ts">
	// The alignment card (NEH-462): each camera photographs its own printed
	// card lying on its page, and the backend reads the camera's yaw on its
	// screw and its position along the gutter, where the card's gutter side
	// falls against the picture's edge and the DPI on the card
	// (capture/alignment_card.py). One dialog, two uses:
	//
	// - `check`: the camera check's "Check alignment with the card", for
	//   anyone who may take test captures (POST /cameras/alignment-check/{n}).
	//   Nothing is recorded, so this reading never refuses or allows a capture.
	// - `step`: the alignment step of the camera set-up, an administrator's
	//   (POST /cameras/alignment/{n}). Each reading in which the card was
	//   read is recorded for that camera; the backend refuses captures into a
	//   real volume while a recorded reading is in the band adjust. The step
	//   shows what is recorded for each camera (GET /cameras/alignment), and
	//   the capture screen opens it after the pages of the cameras are
	//   confirmed while the step is due, from the camera check, and on
	//   arrival with `alignment=1` (the Overview's notice). Opened as a check
	//   for an administrator (`canRecord`), the dialog offers "Record the
	//   cameras' alignment", which turns it into the step; readings on screen
	//   from the check are cleared, since none of them was recorded.
	//
	// One pane per camera, by the page it takes, the even/verso page first as
	// in the camera check: its button photographs the card, then the pane
	// shows the picture with the card's outline drawn on it, the band, what to
	// do in plain words (src/lib/alignment.ts), and the numbers under
	// "Details". One read at a time; each takes the capture screen's gate as
	// a test capture when one is given, so no capture runs meanwhile. The
	// cards' PDFs are served from the unit ("Print the card"): the left
	// camera's card and the right camera's card, each on Letter and A4.
	//
	// Escape, the backdrop and "Done" close it, except while a read runs.
	//
	// Version: 0.5.0

	import { onDestroy, onMount, untrack } from 'svelte';
	import {
		camerasApi,
		type AlignmentCamera,
		type AlignmentReading,
		type AlignmentStatus
	} from '$lib/api';
	import { locale, m } from '$lib/i18n';
	import {
		alignmentAdvice,
		alignmentDetails,
		alignmentReadErrorText,
		CARD_PDF
	} from '$lib/alignment';
	import { formatApiDate } from '$lib/format-date';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import type { CaptureGate } from '$lib/capture-check';

	type Role = 'left' | 'right';
	const ROLES: Role[] = ['left', 'right'];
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
	onDestroy(() => (destroyed = true));

	let mode = $state<'check' | 'step'>(untrack(() => openedAs));

	function cameraOf(role: Role): number {
		return role === 'left' ? leftIndex : 1 - leftIndex;
	}

	type Pane = { busy: boolean; reading: AlignmentReading | null; error: string | null };
	let panes = $state<Record<Role, Pane>>({
		left: { busy: false, reading: null, error: null },
		right: { busy: false, reading: null, error: null }
	});
	let busy = $derived(panes.left.busy || panes.right.busy);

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

	onMount(() => {
		if (mode === 'step') void readStatus();
	});

	async function photograph(role: Role) {
		if (busy) return;
		const release = captureGate ? captureGate.acquire('test') : () => {};
		if (!release) return;
		panes[role] = { ...panes[role], busy: true, error: null };
		try {
			const reading = await readCard(cameraOf(role));
			if (destroyed) return;
			panes[role] = { busy: false, reading, error: null };
			if (mode === 'step' && reading.recorded) void readStatus();
		} catch (err) {
			console.error('[AlignmentCard] Could not read the card:', err);
			if (destroyed) return;
			panes[role] = { ...panes[role], busy: false, error: alignmentReadErrorText(err, $m) };
		} finally {
			release();
		}
	}

	// The step records what the camera reads; the check only reads it.
	function readCard(camera: number): Promise<AlignmentReading> {
		return mode === 'step' ? camerasApi.recordAlignment(camera) : camerasApi.checkAlignment(camera);
	}

	function close() {
		if (!busy) onClose();
	}

	function toStep() {
		if (busy) return;
		mode = 'step';
		for (const role of ROLES) panes[role] = { busy: false, reading: null, error: null };
		void readStatus();
	}

	function cameraLabel(role: Role): string {
		return role === 'left' ? $m.cam_page_even : $m.cam_page_odd;
	}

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

<div
	class="al-backdrop"
	data-alignment-card={mode}
	use:toBody
	use:dismissible={{ onDismiss: close }}
>
	<div
		class="al-dialog dialog-fit"
		role="dialog"
		aria-modal="true"
		tabindex="-1"
		aria-labelledby="alignment-card-title"
		use:trapFocus={{ returnTo }}
	>
		<div class="al-head">
			<h3 class="al-title" id="alignment-card-title">
				{mode === 'step' ? $m.align_step_title : $m.align_check_open}
			</h3>
			<span class="al-head-actions">
				{#if mode === 'check' && canRecord}
					<button class="btn btn-ghost" disabled={busy} onclick={toStep}
						>{$m.align_step_open}</button
					>
				{/if}
				<button class="btn btn-ghost" disabled={busy} onclick={close}>{$m.align_done}</button>
			</span>
		</div>
		<p class="al-text">{$m.align_intro}</p>
		<p class="al-text al-note">{mode === 'step' ? $m.align_step_note : $m.align_check_note}</p>
		<p class="al-text al-print">
			<span class="al-print-label">{$m.align_print}:</span>
			{#each PRINT_CAMERAS as camera (camera)}
				<span class="al-print-label"
					>{camera === 'left' ? $m.align_print_left : $m.align_print_right}:</span
				>
				<a href={CARD_PDF[camera].letter} target="_blank" rel="noopener" download
					>{$m.align_print_letter}</a
				>
				<a href={CARD_PDF[camera].a4} target="_blank" rel="noopener" download>{$m.align_print_a4}</a
				>
			{/each}
			<span class="al-note">{$m.align_print_hint}</span>
		</p>

		<div class="al-panes">
			{#each ROLES as role (role)}
				{@const pane = panes[role]}
				{@const result = pane.reading?.result}
				<section class="al-pane" data-alignment-pane={role} aria-label={cameraLabel(role)}>
					<h4 class="al-camera">{cameraLabel(role)}</h4>
					{#if mode === 'step'}
						<p class="al-recorded" data-alignment-recorded>
							{recordedLine(recorded[role])}
							{#if recorded[role]?.state === 'recorded' && recorded[role]?.band}
								<span class="al-band al-band-{recorded[role]?.band}"
									>{$m.align_band(recorded[role]!.band!)}</span
								>
							{/if}
						</p>
					{/if}
					<button class="btn btn-primary al-take" disabled={busy} onclick={() => photograph(role)}
						>{pane.reading ? $m.align_take_again : $m.align_take}</button
					>
					{#if pane.busy}
						<p class="al-text" role="status">{$m.align_taking}</p>
					{/if}
					{#if pane.error}
						<p class="al-error" role="alert">{pane.error}</p>
					{/if}
					{#if pane.reading && !pane.busy}
						{#if pane.reading.overlay_jpeg}
							<img
								class="al-overlay"
								src={`data:image/jpeg;base64,${pane.reading.overlay_jpeg}`}
								alt={$m.align_overlay_alt($m.lv_camera_in_sentence({ role }))}
							/>
						{/if}
						{#if result?.read && result.band}
							<p class="al-result">
								<span class="al-band al-band-{result.band}" data-alignment-band={result.band}
									>{$m.align_band(result.band)}</span
								>
							</p>
						{/if}
						<ul class="al-advice" data-alignment-advice>
							{#each alignmentAdvice(result ?? { read: false }, $m) as line, i (i)}
								<li>{line}</li>
							{/each}
						</ul>
						{#if result?.read}
							<details class="al-details">
								<summary>{$m.align_details}</summary>
								<dl>
									{#each alignmentDetails(result, $m) as [label, value] (label)}
										<dt>{label}</dt>
										<dd>{value}</dd>
									{/each}
								</dl>
							</details>
						{/if}
					{/if}
				</section>
			{/each}
		</div>
	</div>
</div>
