<script lang="ts">
	// Configuración → Conectar con Fisqua (NEH-345), admin only as the page
	// is. An administrator links the unit to a Fisqua workspace by a code: the
	// admin types the unit's name and presses Obtener un código; the card shows
	// the code (ABC-DEF) and the unit's device id; an administrator of the
	// workspace approves the code in Fisqua; the unit collects its link and
	// restarts its backend. The backend does all the talking to Fisqua and holds
	// every secret; this card reads only the unit's own API, through
	// readPairingStatus, which keeps only the fields of the contract.
	//
	// GET /system/pairing is read every 2 s while the card is mounted (it is
	// also the backend's heartbeat), and stops once the page has been hidden
	// for long (pollPairing). From `applying` on, the backend may restart and GET
	// fails for a while: the card keeps polling and shows "restarting" until
	// GET answers again, then the link. A refusal is shown from its code,
	// never from the backend's English; a state or code this version does not
	// know gets the generic line. POST, renew and DELETE answer with the same
	// body as GET, which the card shows at once. While Captua waits to ask
	// Fisqua again (`trouble`), the card says why. After `lapsed`, `lost_answer`
	// or `unknown`, Obtener un código nuevo renews, which starts a new session
	// with the same name.
	//
	// While `applying`, `reason` says whether Captua is still waiting for an
	// upload in progress (`finishing_uploads`) or writing the link. `apply_failed`
	// with `uploads_still_running` leaves uploads paused until the unit restarts.
	//
	// `restartRequired` (a provisioning run may have changed the settings this
	// process read; it survives a reload, since GET reports it) puts the
	// restart first, names the last outcome and disables Obtener un código.
	//
	// `restart_needed` and `uploads_still_running` offer the existing restart of
	// the unit (PowerControl);
	// a linked unit outside Fisqua mode is pointed to the unit-mode section,
	// whose switch does the rest.
	//
	// Version: 0.5.2

	import { onMount } from 'svelte';
	import { m } from '$lib/i18n';
	import { systemApi } from '$lib/api';
	import PowerControl from '$lib/components/PowerControl.svelte';
	import { reloadUnit, unitState } from '$lib/unit-mode';
	import {
		PAIRING_POLL_MS,
		groupCode,
		pairingErrorCode,
		pairingFinalText,
		pairingPanel,
		pairingRefusalText,
		pairingOutcomeText,
		pairingRetryText,
		pollPairing,
		type PairingStatus
	} from '$lib/fisqua-pairing';

	let { pollMs = PAIRING_POLL_MS }: { pollMs?: number } = $props();

	const NAME_MAX = 64;

	let status = $state<PairingStatus | null>(null);
	// The last GET failed outside a restart.
	let readFailed = $state(false);
	// From `applying` until GET answers with a state past the restart.
	let inRestart = $state(false);
	// GET is failing during the restart.
	let gap = $state(false);
	// The first answers after the restart: `idle` with the link configured reads as linked.
	let afterRestart = $state(false);
	let name = $state('');
	let nameTouched = false;
	let acting = $state(false);
	// The last refused action and its code ('generic' when it had none),
	// shown beside that action's button only.
	type Action = 'start' | 'renew' | 'cancel';
	let refusal = $state<{ action: Action; code: string } | null>(null);
	// Every answer, GET or action, carries the generation it was sent under;
	// an action raises it when it starts and again when it answers, so an
	// answer sent before or during an action never overwrites the action's.
	let generation = 0;
	let power = $state<ReturnType<typeof PowerControl> | undefined>(undefined);
	let powerError = $state<string | null>(null);

	function accept(next: PairingStatus, sentUnder: number) {
		if (sentUnder < generation) return;
		readFailed = false;
		gap = false;
		const p = pairingPanel(next.state);
		if (p === 'applying' || p === 'restarting') {
			inRestart = true;
			afterRestart = false;
		} else if (inRestart) {
			inRestart = false;
			afterRestart = true;
		}
		status = next;
		if (!nameTouched && !name && next.unitName) name = next.unitName;
	}

	onMount(() => {
		let alive = true;
		// Read afresh: another admin may have switched the mode since sign-in.
		reloadUnit();
		const stop = pollPairing({
			intervalMs: pollMs,
			read: async (signal) => {
				const sentUnder = generation;
				try {
					const next = await systemApi.getPairing(signal);
					if (alive) accept(next, sentUnder);
				} catch {
					if (!alive || sentUnder < generation) return;
					if (inRestart) gap = true;
					else readFailed = true;
				}
			}
		});
		return () => {
			alive = false;
			stop();
		};
	});

	let panel = $derived.by(() => {
		if (!status) return null;
		if (gap) return 'restarting';
		const p = pairingPanel(status.state);
		if (p === 'form' && afterRestart && status.linked.configured) return 'linked';
		return p;
	});

	let showForm = $derived(panel === 'form' || panel === 'linked' || panel === 'final');
	let canCancel = $derived(panel === 'requesting' || panel === 'code');
	let linkedTenant = $derived(
		status ? (status.linked.tenant ?? status.result?.tenant ?? status.currentTenant) : null
	);
	// Only staging is named (as Fisqua's test service); the raw environment name is never shown.
	let linkedEnv = $derived(
		status ? (status.linked.environment ?? status.result?.environment ?? status.environment) : null
	);
	// The line naming the current workspace, where no other line names it.
	let currentLine = $derived(
		!!status &&
			status.linked.configured &&
			!!linkedTenant &&
			(panel === 'form' || (panel === 'final' && status.state !== 'other_workspace'))
	);
	let ineligible = $derived(!!status && !status.eligible.ok);
	let retryLine = $derived(status ? pairingRetryText(status, $m) : null);
	// A provisioning run may have changed the settings this process read: the
	// unit is restarted before anything else. Not while the link is being
	// applied or the backend is restarting, which set the same latch.
	let mustRestart = $derived(
		!!status && status.restartRequired && !gap && panel !== 'applying' && panel !== 'restarting'
	);
	let outcomeLine = $derived(status ? pairingOutcomeText(status, $m) : null);
	// A linked unit outside Fisqua mode makes no call to Fisqua. The card says so
	// wherever it shows the form, on a later visit too, not only after the restart.
	let modeHint = $derived(
		!!status && status.linked.configured && !!$unitState && $unitState.mode !== 'fisqua'
	);

	function onName(e: Event) {
		nameTouched = true;
		name = (e.currentTarget as HTMLInputElement).value;
		if (refusal?.code === 'unit_name') refusal = null;
	}

	async function act(action: Action, call: () => Promise<PairingStatus | null>) {
		const sentUnder = ++generation;
		acting = true;
		refusal = null;
		afterRestart = false;
		try {
			const next = await call();
			if (sentUnder === generation) {
				generation += 1;
				if (next) accept(next, generation);
			}
		} catch (err) {
			console.error('[FisquaLink] Request refused:', err);
			if (sentUnder === generation) refusal = { action, code: pairingErrorCode(err) ?? 'generic' };
		} finally {
			acting = false;
		}
	}

	function start(unitName = name) {
		const trimmed = unitName.trim();
		if (trimmed.length < 1 || trimmed.length > NAME_MAX) {
			refusal = { action: 'start', code: 'unit_name' };
			return;
		}
		act('start', () => systemApi.startPairing(trimmed));
	}

	// After `lapsed`, `lost_answer` or `unknown`: a new session with the same name.
	function newCode() {
		act('renew', () => systemApi.renewPairing());
	}

	// A refused Cancel with a code this version knows shows that code's line;
	// otherwise it says that the code could not be cancelled.
	function cancelRefusalText(code: string): string {
		const text = pairingRefusalText(code, $m);
		return text === $m.fisqua_link_generic ? $m.fisqua_link_cancel_failed : text;
	}

	function cancel() {
		act('cancel', () => systemApi.cancelPairing());
	}
</script>

<p class="link-desc s-routes-dashboard-config-fisqua-link-card">{$m.fisqua_link_desc}</p>

<div class="link-card s-routes-dashboard-config-fisqua-link-card">
	{#if !status}
		{#if readFailed}
			<p class="link-error s-routes-dashboard-config-fisqua-link-card" role="alert">
				{$m.fisqua_link_err_read}
			</p>
		{:else}
			<p class="link-muted s-routes-dashboard-config-fisqua-link-card">
				{$m.common_loading_ellipsis}
			</p>
		{/if}
	{:else}
		{#if readFailed}
			<p class="link-error s-routes-dashboard-config-fisqua-link-card">{$m.fisqua_link_err_read}</p>
		{/if}

		{#if panel === 'requesting'}
			<p class="link-line s-routes-dashboard-config-fisqua-link-card">
				{retryLine ?? $m.fisqua_link_requesting}
			</p>
		{:else if panel === 'code'}
			{#if status.code}
				<div class="link-code-row s-routes-dashboard-config-fisqua-link-card">
					<div class="link-fact s-routes-dashboard-config-fisqua-link-card">
						<span class="link-label s-routes-dashboard-config-fisqua-link-card"
							>{$m.fisqua_link_code_label}</span
						>
						<span class="link-code s-routes-dashboard-config-fisqua-link-card" data-pairing-code
							>{groupCode(status.code)}</span
						>
						{#if status.expiresInSeconds !== null}
							<span class="link-muted s-routes-dashboard-config-fisqua-link-card"
								>{$m.fisqua_link_expires(status.expiresInSeconds)}</span
							>
						{/if}
					</div>
					{#if status.deviceId}
						<div class="link-fact s-routes-dashboard-config-fisqua-link-card">
							<span class="link-label s-routes-dashboard-config-fisqua-link-card"
								>{$m.fisqua_link_device_label}</span
							>
							<span class="link-device s-routes-dashboard-config-fisqua-link-card"
								>{status.deviceId}</span
							>
						</div>
					{/if}
				</div>
			{/if}
			<p class="link-line s-routes-dashboard-config-fisqua-link-card">
				{retryLine ?? $m.fisqua_link_waiting}
			</p>
		{:else if panel === 'applying'}
			<p class="link-line s-routes-dashboard-config-fisqua-link-card">
				{status.reason === 'finishing_uploads'
					? $m.fisqua_link_finishing_uploads
					: status.reason === 'finishing_offsite_jobs'
						? $m.fisqua_link_finishing_offsite_jobs
						: $m.fisqua_link_applying}
			</p>
		{:else if panel === 'restarting'}
			<p class="link-line s-routes-dashboard-config-fisqua-link-card">
				{$m.fisqua_link_restarting}
			</p>
		{:else if panel === 'restart_needed'}
			<p class="link-line s-routes-dashboard-config-fisqua-link-card">
				{$m.fisqua_link_restart_manual}
			</p>
		{:else if panel === 'renew'}
			<p class="link-line s-routes-dashboard-config-fisqua-link-card">
				{pairingFinalText(status, $m)}
			</p>
		{:else if panel === 'linked'}
			<p class="link-line link-ok s-routes-dashboard-config-fisqua-link-card">
				{$m.fisqua_link_linked(linkedTenant ?? '—', linkedEnv === 'staging')}
			</p>
		{:else if panel === 'final'}
			<div class="link-notice s-routes-dashboard-config-fisqua-link-card">
				{pairingFinalText(status, $m)}
			</div>
		{/if}

		{#if mustRestart}
			<div class="link-notice s-routes-dashboard-config-fisqua-link-card" role="status">
				<p class="link-notice-line s-routes-dashboard-config-fisqua-link-card">
					{$m.fisqua_link_restart_required}
				</p>
				{#if outcomeLine}
					<p class="link-notice-line s-routes-dashboard-config-fisqua-link-card">{outcomeLine}</p>
				{/if}
			</div>
		{/if}

		{#if mustRestart || panel === 'restart_needed' || (panel === 'final' && (status.state === 'apply_unverified' || (status.state === 'apply_failed' && status.reason === 'uploads_still_running')))}
			<div class="link-actions s-routes-dashboard-config-fisqua-link-card">
				<button
					type="button"
					class="link-btn-save s-routes-dashboard-config-fisqua-link-card"
					onclick={() => power?.ask('reboot')}>{$m.fisqua_link_restart_btn}</button
				>
			</div>
			{#if powerError}
				<p class="link-error s-routes-dashboard-config-fisqua-link-card">{powerError}</p>
			{/if}
		{/if}

		{#if panel === 'renew'}
			{#if refusal?.action === 'renew'}
				<p class="link-error s-routes-dashboard-config-fisqua-link-card" role="alert">
					{pairingRefusalText(refusal.code, $m)}
				</p>
			{/if}
			<div class="link-actions s-routes-dashboard-config-fisqua-link-card">
				<button
					type="button"
					class="link-btn-save s-routes-dashboard-config-fisqua-link-card"
					onclick={newCode}
					disabled={acting || mustRestart}>{$m.fisqua_link_new_code}</button
				>
			</div>
		{/if}

		{#if canCancel}
			{#if refusal?.action === 'cancel'}
				<p class="link-error s-routes-dashboard-config-fisqua-link-card" role="alert">
					{cancelRefusalText(refusal.code)}
				</p>
			{/if}
			<div class="link-actions s-routes-dashboard-config-fisqua-link-card">
				<button
					type="button"
					class="link-btn-ghost s-routes-dashboard-config-fisqua-link-card"
					onclick={cancel}
					disabled={acting}>{$m.common_cancel}</button
				>
			</div>
		{/if}

		{#if showForm}
			{#if currentLine}
				<p class="link-line s-routes-dashboard-config-fisqua-link-card">
					{$m.fisqua_link_current(linkedTenant ?? '')}
				</p>
			{/if}
			{#if modeHint}
				<p class="link-muted s-routes-dashboard-config-fisqua-link-card">
					{$m.fisqua_link_mode_hint}
				</p>
				<div class="link-actions s-routes-dashboard-config-fisqua-link-card">
					<a
						class="link-btn-ghost s-routes-dashboard-config-fisqua-link-card"
						href="?section=unit-mode">{$m.fisqua_link_switch_mode}</a
					>
				</div>
			{/if}
			<p class="link-muted s-routes-dashboard-config-fisqua-link-card">
				{$m.fisqua_link_restart_warning}
			</p>
			<div class="link-field s-routes-dashboard-config-fisqua-link-card">
				<label class="link-label s-routes-dashboard-config-fisqua-link-card" for="fisqua-link-name"
					>{$m.fisqua_link_name_label}</label
				>
				<input
					id="fisqua-link-name"
					class="link-input s-routes-dashboard-config-fisqua-link-card"
					type="text"
					maxlength={NAME_MAX}
					value={name}
					oninput={onName}
					disabled={acting}
					aria-describedby="fisqua-link-name-hint"
				/>
				<span
					class="link-muted s-routes-dashboard-config-fisqua-link-card"
					id="fisqua-link-name-hint">{$m.fisqua_link_name_hint}</span
				>
			</div>
			{#if status.deviceIdError}
				<p class="link-error s-routes-dashboard-config-fisqua-link-card">
					{$m.fisqua_link_device_id_invalid}
				</p>
			{/if}
			{#if ineligible}
				<p class="link-error s-routes-dashboard-config-fisqua-link-card">
					{pairingRefusalText(status.eligible.reason, $m)}
				</p>
			{/if}
			{#if refusal?.action === 'start'}
				<p class="link-error s-routes-dashboard-config-fisqua-link-card" role="alert">
					{pairingRefusalText(refusal.code, $m)}
				</p>
			{/if}
			<div class="link-actions s-routes-dashboard-config-fisqua-link-card">
				<button
					type="button"
					class="link-btn-save s-routes-dashboard-config-fisqua-link-card"
					onclick={() => start()}
					disabled={acting || ineligible || mustRestart || !!status.deviceIdError}
				>
					{$m.fisqua_link_start}
				</button>
			</div>
		{/if}
	{/if}
</div>

<PowerControl bind:this={power} onError={(message) => (powerError = message)} />
