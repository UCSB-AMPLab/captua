<script lang="ts">
	// Settings > Cameras (NEH-252, NEH-348): which kind of camera Captua uses
	// on this unit (GET /system/camera-kind, read into the shared store of
	// lib/camera-kind.ts) and why, one sentence per source; the cameras
	// connected now of each kind, "not known" for a count that could not be
	// measured; and the notice for cameras of another kind or of two kinds.
	//
	// The administrator also chooses the kind: the three kinds, a kind whose
	// driver the unit lacks disabled with the reason, and "By the cameras that
	// are connected", which clears the stored choice (DELETE). Save is
	// enabled only for a change. A choice that restarts Captua (any kind
	// other than the one in effect; that choice while a stored choice is in
	// effect, app/api/system.py) asks first. On `restarting`
	// PowerControl's restart overlay takes over: it waits for /health and
	// reloads the page. On `restart_needed` the card says the unit has to be
	// restarted and offers PowerControl's restart. While a restart is
	// pending, "Restart now" sends the stored choice again (or the DELETE).
	// A refusal (409) gets the sentence for its code; the backend's English
	// is never shown.
	//
	// Operators and reviewers see the facts and no control. A backend
	// without the route (404) shows nothing.
	//
	// Version: 0.5.0

	import { onMount } from 'svelte';
	import { m } from '$lib/i18n';
	import { cameraKindApi, type CameraKindChange } from '$lib/api';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import { authStore } from '$lib/stores/auth';
	import { opensUnitSettings } from '$lib/unit-mode';
	import {
		CAMERA_KINDS,
		cameraKind,
		choiceRestarts,
		sameKindReport,
		kindName,
		kindRefusal,
		kindRefusalText,
		loadCameraKind,
		readCameraKindNow,
		sourceText,
		type CameraKind
	} from '$lib/camera-kind';
	import PowerControl from '$lib/components/PowerControl.svelte';
	import CameraKindNotice from '$lib/components/CameraKindNotice.svelte';

	type Choice = CameraKind | 'follow';
	const CHOICES: Choice[] = [...CAMERA_KINDS, 'follow'];

	let canChoose = $derived(opensUnitSettings($authStore.user?.role ?? null));
	let report = $derived($cameraKind.status === 'ready' ? $cameraKind.report : null);
	let storedChoice = $derived<Choice | null>(report ? (report.stored ?? 'follow') : null);

	// The person's pick; null shows the stored choice.
	let picked = $state<Choice | null>(null);
	let selected = $derived(picked ?? storedChoice);
	let saving = $state(false);
	// The choice waiting for the confirmation.
	let confirming = $state<Choice | null>(null);
	// The control that asked for the confirmation (ask).
	let asker: HTMLElement | null = null;
	let refusal = $state<string | null>(null);
	// The read at Save or "Restart now" failed: nothing was sent.
	let readFailed = $state(false);
	let restartNeeded = $state(false);
	let power = $state<ReturnType<typeof PowerControl> | undefined>(undefined);
	let powerError = $state<string | null>(null);

	let canSave = $derived(!saving && selected !== null && selected !== storedChoice);

	onMount(() => {
		loadCameraKind();
	});

	// Save and "Restart now" decide from the kind as it is at that moment:
	// the report is read afresh first. When it differs from the one on
	// screen (another tab, a restart), the card shows the new one and sends
	// nothing; the person presses again against what is now shown. Otherwise
	// the request is confirmed first when it restarts Captua
	// (choiceRestarts), and sent at once when it does not. When that read
	// fails, nothing is sent and the card says Captua could not read the kind
	// (readCameraKindNow never answers with a report read before).
	async function ask(what: 'save' | 'restart-now') {
		if (saving) return;
		// The button pressed: it is disabled during the read below, which takes
		// the focus from it, so the confirmation gives the focus back to it.
		asker = document.activeElement instanceof HTMLElement ? document.activeElement : null;
		refusal = null;
		readFailed = false;
		const shown = report;
		saving = true;
		const fresh = await readCameraKindNow();
		saving = false;
		// Without an answer read now, nothing is sent: the one on screen may be out of date.
		if (!fresh) {
			readFailed = true;
			return;
		}
		if (!sameKindReport(shown, fresh)) return;
		const choice: Choice | null =
			what === 'save' ? selected : fresh.pendingRestart ? (fresh.stored ?? 'follow') : null;
		if (choice === null) return;
		if (choiceRestarts(fresh, choice)) confirming = choice;
		else send(choice);
	}

	async function send(choice: Choice) {
		confirming = null;
		saving = true;
		refusal = null;
		let answer: CameraKindChange;
		try {
			answer = choice === 'follow' ? await cameraKindApi.clear() : await cameraKindApi.set(choice);
		} catch (error) {
			refusal = kindRefusal(error) ?? 'other';
			saving = false;
			return;
		}
		if (answer.restart === 'restarting') {
			// The overlay stays until the page reloads.
			power?.awaitRestart();
			return;
		}
		restartNeeded = answer.restart === 'restart_needed';
		await loadCameraKind({ fresh: true });
		picked = null;
		saving = false;
	}

	const optionName = (choice: Choice) =>
		choice === 'follow' ? $m.camera_kind_follow : kindName(choice, $m);
</script>

<div class="kind s-routes-dashboard-config-camera-kind-card" data-kind-state={$cameraKind.status}>
	{#if $cameraKind.status === 'failed'}
		<p class="kind-error s-routes-dashboard-config-camera-kind-card" role="alert">
			{$m.camera_kind_err_load}
		</p>
	{:else if report}
		<p class="kind-desc s-routes-dashboard-config-camera-kind-card">{$m.camera_kind_desc}</p>
		<div class="kind-card s-routes-dashboard-config-camera-kind-card">
			<div class="kind-row s-routes-dashboard-config-camera-kind-card" data-kind-in-use>
				<span class="kind-label s-routes-dashboard-config-camera-kind-card"
					>{$m.camera_kind_in_use}</span
				>
				<span class="kind-value s-routes-dashboard-config-camera-kind-card"
					>{kindName(report.configured, $m)}</span
				>
				{#if sourceText(report.source, $m)}
					<span class="kind-note s-routes-dashboard-config-camera-kind-card"
						>{sourceText(report.source, $m)}</span
					>
				{/if}
			</div>
			<div class="kind-row s-routes-dashboard-config-camera-kind-card" data-kind-connected>
				<span class="kind-label s-routes-dashboard-config-camera-kind-card"
					>{$m.camera_kind_connected}</span
				>
				<ul class="kind-counts s-routes-dashboard-config-camera-kind-card">
					{#each CAMERA_KINDS as kind (kind)}
						<li class="s-routes-dashboard-config-camera-kind-card">
							<span class="s-routes-dashboard-config-camera-kind-card">{kindName(kind, $m)}</span>
							<span class="kind-count s-routes-dashboard-config-camera-kind-card"
								>{report.connected[kind] ?? $m.camera_kind_count_unknown}</span
							>
						</li>
					{/each}
				</ul>
			</div>
			<CameraKindNotice action={false} />

			{#if report.pendingRestart && !restartNeeded}
				<div class="kind-pending s-routes-dashboard-config-camera-kind-card" role="status">
					<span class="s-routes-dashboard-config-camera-kind-card"
						>{report.stored
							? $m.camera_kind_pending(kindName(report.stored, $m))
							: $m.camera_kind_pending_follow}</span
					>
					{#if canChoose}
						<button
							type="button"
							class="kind-btn-ghost s-routes-dashboard-config-camera-kind-card"
							disabled={saving}
							onclick={() => ask('restart-now')}>{$m.camera_kind_restart_now}</button
						>
					{/if}
				</div>
			{/if}
		</div>

		{#if canChoose}
			<div class="kind-card s-routes-dashboard-config-camera-kind-card">
				<fieldset class="kind-options s-routes-dashboard-config-camera-kind-card">
					<legend class="kind-legend s-routes-dashboard-config-camera-kind-card"
						>{$m.camera_kind_choose_legend}</legend
					>
					{#each CHOICES as choice (choice)}
						{@const lacks = choice !== 'follow' && !report.available[choice]}
						<label
							class="kind-option s-routes-dashboard-config-camera-kind-card"
							class:is-selected={selected === choice}
							class:is-disabled={lacks}
						>
							<input
								class="s-routes-dashboard-config-camera-kind-card"
								type="radio"
								name="camera-kind"
								value={choice}
								checked={selected === choice}
								disabled={saving || lacks}
								onchange={() => (picked = choice)}
							/>
							<span class="kind-option-text s-routes-dashboard-config-camera-kind-card">
								<span class="kind-option-name s-routes-dashboard-config-camera-kind-card"
									>{optionName(choice)}</span
								>
								{#if lacks}
									<span class="kind-option-desc s-routes-dashboard-config-camera-kind-card"
										>{$m.camera_kind_lacks_driver}</span
									>
								{:else if choice === 'follow'}
									<span class="kind-option-desc s-routes-dashboard-config-camera-kind-card"
										>{$m.camera_kind_follow_desc}</span
									>
								{/if}
							</span>
						</label>
					{/each}
				</fieldset>

				{#if refusal}
					<p class="kind-error s-routes-dashboard-config-camera-kind-card" role="alert">
						{kindRefusalText(refusal, $m)}
					</p>
				{/if}
				{#if readFailed}
					<p class="kind-error s-routes-dashboard-config-camera-kind-card" role="alert">
						{$m.camera_kind_err_load}
					</p>
				{/if}
				{#if restartNeeded}
					<div class="kind-pending s-routes-dashboard-config-camera-kind-card" role="status">
						<span class="s-routes-dashboard-config-camera-kind-card"
							>{$m.camera_kind_restart_needed}</span
						>
						<button
							type="button"
							class="kind-btn-ghost s-routes-dashboard-config-camera-kind-card"
							onclick={() => power?.ask('reboot')}>{$m.config_reboot_btn}</button
						>
					</div>
					{#if powerError}
						<p class="kind-error s-routes-dashboard-config-camera-kind-card" role="alert">
							{powerError}
						</p>
					{/if}
				{/if}
				<div class="kind-actions s-routes-dashboard-config-camera-kind-card">
					<button
						type="button"
						class="kind-btn-save s-routes-dashboard-config-camera-kind-card"
						disabled={!canSave}
						onclick={() => ask('save')}
					>
						{saving ? $m.common_saving : $m.common_save}
					</button>
				</div>
			</div>
		{/if}
	{/if}
</div>

{#if confirming}
	<div
		class="modal-backdrop s-routes-dashboard-config-camera-kind-card"
		use:toBody
		use:dismissible={{ onDismiss: () => (confirming = null) }}
	>
		<div
			class="modal-card dialog-fit s-routes-dashboard-config-camera-kind-card"
			role="dialog"
			aria-modal="true"
			aria-labelledby="camera-kind-confirm-title"
			aria-describedby="camera-kind-confirm-desc"
			use:trapFocus={{ returnTo: () => asker }}
		>
			<h3
				class="confirm-title s-routes-dashboard-config-camera-kind-card"
				id="camera-kind-confirm-title"
			>
				{$m.camera_kind_confirm_title}
			</h3>
			<p
				class="confirm-desc s-routes-dashboard-config-camera-kind-card"
				id="camera-kind-confirm-desc"
			>
				{$m.camera_kind_confirm_body}
			</p>
			<div class="modal-actions s-routes-dashboard-config-camera-kind-card">
				<button
					type="button"
					class="kind-btn-ghost s-routes-dashboard-config-camera-kind-card"
					onclick={() => (confirming = null)}>{$m.common_cancel}</button
				>
				<button
					type="button"
					class="kind-btn-save s-routes-dashboard-config-camera-kind-card"
					onclick={() => confirming && send(confirming)}>{$m.camera_kind_confirm_btn}</button
				>
			</div>
		</div>
	</div>
{/if}

{#if canChoose}
	<PowerControl bind:this={power} onError={(message) => (powerError = message)} />
{/if}
