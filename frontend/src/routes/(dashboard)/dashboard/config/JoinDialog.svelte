<script lang="ts">
	// Joining a Wi-Fi network (NEH-253), in the NEH-248 dialog's look
	// (src/styles .offsite-dialog-*). Three forms by the network's kind: open (no
	// field), password (the password), institutional (username, password,
	// sign-in server name, and under "More options" the outer identity and
	// the method, PEAP with MSCHAPv2 unless another is chosen). Under each
	// password field a note says the password is saved on the unit and anyone
	// with administrator access to it can read it.
	//
	// The obvious refusals are found before sending (joinFormProblems); every
	// refusal code of the 409 is shown beside its field or in the dialog, in
	// this interface's words. POST /network/wifi/join answers 202 and the join
	// runs on the unit; GET /network/wifi/join is then polled about once a
	// second until it is no longer `joining`. The request may have come over
	// the very link the join changes, so failed polls are tolerated for up to
	// 240 s (GIVE_UP_MS), after which the dialog says the unit cannot be
	// reached and may now be on another network, and keeps polling quietly for
	// up to 120 s more. A poll that gets an answer then means the unit is
	// reachable again, and what it reports replaces "cannot reach" as it would
	// have while joining: an outcome for this join, "cannot tell" for another
	// join, "did not receive the request" for the join from before the POST.
	// Each poll gives up after 5 s.
	//
	// onJoining is told, before onChanged, when the dialog starts sending a
	// join and when it stops waiting for one ("Joined", a failure, "cannot
	// tell", "cannot reach", "did not receive", or the form again), so that
	// Settings > Network does not show a Wi-Fi list read meanwhile.
	//
	// The POST gives up after 10 s. A POST that gets no HTTP answer (a network
	// error or that timeout) may still have reached the unit before the link
	// changed, so the dialog polls as if it had been accepted and decides from
	// what the unit reports. A POST answered with an error status is a real
	// answer: a 409 shows its refusals, a 501 and a 503 their own messages, and
	// anything else says the unit did not accept the request.
	//
	// Whose join a poll reports is decided without the browser's clock, since
	// a unit without internet often has a wrong one. Just before the POST the
	// dialog reads the last join once (3 s at most) and keeps its `startedAt`
	// (null when idle). With a 202, that answer's `startedAt` is this join and
	// later answers must carry it; anything else ends in "cannot tell how the
	// join ended", with the network state read again. With no HTTP answer, an
	// answer for this SSID whose `startedAt` differs from the one read before
	// the POST is this join (or, if that read failed, the first answer for
	// this SSID). Idle, another SSID or the join from before the POST mean the
	// request may not have arrived: polling goes on for 15 s for a newer join,
	// and then the dialog says the unit did not receive the request.
	//
	// After 240 s of `joining` answers (JOINING_LIMIT_MS) the dialog says it
	// cannot tell how the join ended, reads the network state again, and keeps
	// polling quietly for up to 120 s more; an outcome for this join that
	// arrives then replaces "cannot tell". The 205 s bound on a join (see
	// GIVE_UP_MS) holds for a join that fails: 30 s before the activation and
	// 175 s after it. A join that succeeds can stay `joining` longer, because
	// the backend removes duplicate saved profiles before it reports the
	// outcome, and that step has no fixed bound: it grows with the number of
	// saved Wi-Fi profiles. In that case the dialog shows "cannot tell" at the
	// limit, and the real outcome replaces it if it arrives during the quiet
	// polling.
	//
	// The password, username and outer identity live only in this component's
	// state: they are sent in the POST body and nowhere else, never logged,
	// and cleared when the dialog closes (and the password once joined).
	//
	// Version: 0.5.0

	import { onDestroy } from 'svelte';
	import { m } from '$lib/i18n';
	import {
		networkApi,
		type WifiJoinProblem,
		type WifiJoinRequest,
		type WifiNetwork
	} from '$lib/api';
	import { networkState, refreshNetworkStatus } from '$lib/stores/network';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import {
		joinFailureText,
		joinFormProblems,
		refusalCodes,
		refusalField,
		refusalText,
		type JoinField
	} from './network-text';

	const POLL_MS = 1000;
	// The backend's bounds for a failed join (app/core/network.py). A command
	// that outlives its limit is stopped, which takes up to _HALT_GRACE (5 s)
	// more. Before the activation, with the old link still up: the read of the
	// active connection (_READ_TIMEOUT, 15 s) and the profile add
	// (_WRITE_TIMEOUT, 15 s), 30 s for a join that goes on. From the
	// activation, which takes the old connection down: the activation,
	// _UP_TIMEOUT (60 s), checked only between ticks, and a tick's journal
	// read can take _JOURNAL_TIMEOUT plus the grace (10 s), then the grace to
	// stop it (5 s): 75 s; the final journal read, 10 s; the profile delete,
	// _WRITE_TIMEOUT plus the grace, 20 s; the read of the active connection,
	// 20 s: 125 s; then `connection up` of the old connection,
	// _RESTORE_TIMEOUT (45 s) plus the grace, 50 s: 175 s. When NetworkManager
	// is already bringing the old connection back, the read answers within
	// 15 s and its activation and DHCP (NetworkManager's default DHCP
	// timeout, 45 s) follow: 165 s. So the backend's own sequence takes the
	// unit off its old link for at most 175 s, and a join that fails ends
	// within 205 s. A join that succeeds can take longer: the backend removes
	// duplicate saved profiles before it reports the outcome, and that step
	// has no fixed bound.
	//
	// The old link can come up later than 175 s. When `nmcli --wait` gives up
	// at 30 s, NetworkManager goes on trying for DHCP (45 s by default), about
	// 200 s in all.
	//
	// Failed polls are counted from the first one, which comes after the old
	// link went down: 240 s leaves about 40 s after those 200 s for the
	// browser's own machine to rejoin that network. A "cannot reach" shown too
	// early is replaced when the unit answers.
	const GIVE_UP_MS = 240_000;
	const REQUEST_TIMEOUT_MS = 5000;
	const POST_TIMEOUT_MS = 10_000;
	const PRIOR_TIMEOUT_MS = 3000;
	// Counted from when polling begins, after the POST has been answered or
	// given up, so after the join began. A join that fails ends within 205 s,
	// which leaves 35 s of margin; a join that succeeds can stay `joining`
	// longer (see the header comment), and the real outcome replaces "cannot
	// tell" if it arrives during the quiet polling.
	const JOINING_LIMIT_MS = 240_000;
	// Both "cannot tell" and "cannot reach" come after the join has ended;
	// the quiet polling is for the unit to be reachable again.
	const QUIET_MS = 120_000;
	const NEWER_WAIT_MS = 15_000;

	let {
		network,
		onClose,
		onChanged,
		onJoining
	}: {
		network: Pick<WifiNetwork, 'ssid' | 'security'>;
		onClose: () => void;
		onChanged?: () => void;
		/** Called with true when a join starts and with false when it is no longer running. */
		onJoining?: (running: boolean) => void;
	} = $props();

	const uid = $props.id();

	type Phase =
		| 'form'
		| 'sending'
		| 'joining'
		| 'joined'
		| 'failed'
		| 'lost'
		| 'unknown'
		| 'not_received';
	type Method = 'peap' | 'ttls-pap' | 'ttls-mschapv2';

	let phase = $state<Phase>('form');
	// 'sending' and 'joining': the unit may be changing network.
	const running = (p: Phase) => p === 'sending' || p === 'joining';

	/** Sets the phase, and tells onJoining at once when a join starts or ends running. */
	function setPhase(next: Phase) {
		const was = running(phase);
		phase = next;
		if (was !== running(next)) onJoining?.(running(next));
	}
	let password = $state('');
	let identity = $state('');
	let serverName = $state('');
	let anonymousIdentity = $state('');
	let method = $state<Method>('peap');
	let moreOpen = $state(false);
	let showPassword = $state(false);

	let fieldErrors = $state<Partial<Record<JoinField, string>>>({});
	let dialogError = $state<string | null>(null);

	let problem = $state<WifiJoinProblem | null>(null);
	let restored = $state<boolean | null>(null);
	let noAnswer = $state(false);

	let timer: ReturnType<typeof setTimeout> | null = null;
	let failingSince: number | null = null;
	let alive = true;
	// This join: when polling began, the unit's `startedAt` for it once known,
	// whether the POST got an HTTP answer, the last join read before the POST
	// (`undefined` when that read failed), and since when only older joins
	// have been reported.
	let joiningSince = 0;
	let anchor: string | null = null;
	let answered = false;
	let prior: string | null | undefined = undefined;
	let olderSince: number | null = null;
	// Polling on quietly after "cannot tell" or "cannot reach", until this time.
	let quietUntil = 0;

	onDestroy(() => {
		alive = false;
		if (timer !== null) clearTimeout(timer);
		if (running(phase)) onJoining?.(false);
	});

	let enterprise = $derived(network.security === 'enterprise');
	let needsPassword = $derived(network.security !== 'open');
	let closable = $derived(phase !== 'sending' && phase !== 'joining');

	// The unit's address on the network it joined, once the status says so.
	let joinedAddress = $derived.by(() => {
		const iface = $networkState.status?.interfaces.find(
			(i) => i.type === 'wifi' && i.state === 'connected' && i.ssid === network.ssid
		);
		return iface?.ipv4[0]?.split('/')[0] ?? null;
	});

	let serverNames = $derived(
		problem?.server?.names?.filter((n) => typeof n === 'string' && n) ?? []
	);

	function fieldsOfForm(): JoinField[] {
		if (network.security === 'password') return ['password'];
		if (network.security === 'enterprise')
			return ['password', 'identity', 'anonymousIdentity', 'method', 'serverName'];
		return [];
	}

	function showRefusal(codes: string[]) {
		const fields = fieldsOfForm();
		const errors: Partial<Record<JoinField, string>> = {};
		let inDialog: string | null = null;
		for (const code of codes) {
			const field = refusalField(code);
			if (field !== 'dialog' && fields.includes(field)) {
				errors[field] ??= refusalText(code, $m);
				if (field === 'anonymousIdentity' || field === 'method') moreOpen = true;
			} else {
				inDialog ??= refusalText(code, $m);
			}
		}
		fieldErrors = errors;
		dialogError = inDialog;
	}

	function requestBody(): WifiJoinRequest {
		const ssid = network.ssid;
		if (network.security === 'open') return { ssid, security: 'open' };
		if (network.security === 'password') return { ssid, security: 'password', password };
		return {
			ssid,
			security: 'enterprise',
			identity,
			password,
			serverName: serverName.trim(),
			method: method === 'peap' ? 'peap' : 'ttls',
			innerMethod: method === 'ttls-pap' ? 'pap' : 'mschapv2',
			...(anonymousIdentity ? { anonymousIdentity } : {})
		};
	}

	async function submit(event?: SubmitEvent) {
		event?.preventDefault();
		if (phase !== 'form') return;
		fieldErrors = {};
		dialogError = null;
		const codes = joinFormProblems({
			ssid: network.ssid,
			security: network.security,
			password,
			identity,
			serverName: serverName.trim(),
			anonymousIdentity
		});
		if (codes.length > 0) {
			showRefusal(codes);
			return;
		}
		setPhase('sending');
		anchor = null;
		answered = false;
		olderSince = null;
		quietUntil = 0;
		prior = await readPrior();
		if (!alive) return;
		if (!(await sendJoin())) return;
		if (!alive) return;
		setPhase('joining');
		noAnswer = false;
		failingSince = null;
		joiningSince = Date.now();
		schedule();
	}

	/**
	 * POST /network/wifi/join. False when the dialog has gone or the unit
	 * answered with an error status (the form comes back with the refusal);
	 * true when the join was accepted, or got no HTTP answer, so that the
	 * unit may have started it anyway: either way it is polled.
	 */
	async function sendJoin(): Promise<boolean> {
		const controller = new AbortController();
		const abort = setTimeout(() => controller.abort(), POST_TIMEOUT_MS);
		try {
			const accepted = await networkApi.join(requestBody(), controller.signal);
			answered = true;
			if (accepted?.ssid === network.ssid && typeof accepted.startedAt === 'string')
				anchor = accepted.startedAt;
		} catch (err) {
			if (!alive) return false;
			const status = (err as { status?: unknown } | null)?.status;
			if (typeof status === 'number') {
				setPhase('form');
				showJoinRefusal(err, status);
				return false;
			}
			// No HTTP answer: the unit may have started the join anyway.
		} finally {
			clearTimeout(abort);
		}
		return true;
	}

	/** An error status from the POST: its refusal codes, each in its place, or what the status means. */
	function showJoinRefusal(err: unknown, status: number) {
		const refused = refusalCodes(err);
		if (refused && refused.some((c) => c)) showRefusal(refused);
		else if (status === 501) dialogError = $m.network_not_available;
		else if (status === 503) dialogError = $m.network_service_unavailable;
		else dialogError = $m.network_refusal_other;
	}

	/** The `startedAt` of the last join before this one: null when idle, undefined when it cannot be read. */
	async function readPrior(): Promise<string | null | undefined> {
		const controller = new AbortController();
		const abort = setTimeout(() => controller.abort(), PRIOR_TIMEOUT_MS);
		try {
			const last = await networkApi.joinState(controller.signal);
			if (!last || last.state === 'idle') return null;
			return typeof last.startedAt === 'string' ? last.startedAt : null;
		} catch {
			return undefined;
		} finally {
			clearTimeout(abort);
		}
	}

	/**
	 * Whether a poll's answer is this dialog's join: 'this', 'other' (another
	 * join, once this one is known or the POST was answered), or 'older' (no
	 * HTTP answer, and nothing newer than before the POST yet).
	 */
	function whoseJoin(answer: {
		state: string;
		ssid: string | null;
		startedAt: string | null;
	}): 'this' | 'other' | 'older' {
		const ours =
			answer.state !== 'idle' &&
			answer.ssid === network.ssid &&
			typeof answer.startedAt === 'string';
		if (anchor !== null) return ours && answer.startedAt === anchor ? 'this' : 'other';
		return whoseBeforeStart(answer.startedAt, ours);
	}

	/**
	 * whoseJoin while this join's start time is not known: the first answer
	 * for this SSID after a 202, or one newer than the join before the POST
	 * (or any, when that could not be read), is this join and fixes its start.
	 */
	function whoseBeforeStart(startedAt: string | null, ours: boolean): 'this' | 'other' | 'older' {
		if (answered) {
			// A 202 without a start time: the first answer for this SSID is it.
			if (!ours) return 'other';
			anchor = startedAt;
			return 'this';
		}
		if (ours && (prior === undefined || startedAt !== prior)) {
			anchor = startedAt;
			return 'this';
		}
		return 'older';
	}

	// The outcome cannot be told: say so and read the network state again.
	function cannotTell() {
		setPhase('unknown');
		password = '';
		void refreshNetworkStatus();
		onChanged?.();
	}

	function schedule() {
		timer = setTimeout(poll, POLL_MS);
	}

	type JoinState = Awaited<ReturnType<typeof networkApi.joinState>>;

	async function poll() {
		timer = null;
		const answer = await readJoinState();
		const quiet = pollingQuietly();
		if (!alive || (phase !== 'joining' && !quiet)) return;
		const reached = answer !== null && typeof answer.state === 'string';
		// After "cannot reach", an answer means the unit is reachable again.
		const backFromLost = phase === 'lost' && reached;
		if (quiet && !backFromLost) {
			pollQuietly(answer, reached);
			return;
		}
		if (backFromLost) {
			setPhase('joining');
			quietUntil = 0;
		}
		if (!reached) {
			unanswered();
			return;
		}
		failingSince = null;
		noAnswer = false;
		followJoin(answer, backFromLost);
	}

	// Polling on after "cannot tell" or "cannot reach", until quietUntil.
	function pollingQuietly(): boolean {
		return (phase === 'unknown' || phase === 'lost') && quietUntil > 0;
	}

	/** One read of the join's state; null when it failed or timed out. */
	async function readJoinState(): Promise<JoinState | null> {
		const controller = new AbortController();
		const abort = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
		try {
			return await networkApi.joinState(controller.signal);
		} catch {
			return null;
		} finally {
			clearTimeout(abort);
		}
	}

	// After "cannot tell", or "cannot reach" with no answer: only an outcome for this join is shown.
	function pollQuietly(answer: JoinState | null, reached: boolean) {
		if (answer && reached && answer.state !== 'joining' && whoseJoin(answer) === 'this') {
			settle(answer);
		} else if (Date.now() < quietUntil) {
			schedule();
		}
	}

	// No answer from the unit, which may be changing network: polled on, until GIVE_UP_MS says "cannot reach".
	function unanswered() {
		const now = Date.now();
		failingSince ??= now;
		if (now - failingSince >= GIVE_UP_MS) {
			setPhase('lost');
			quietUntil = now + QUIET_MS;
			schedule();
			return;
		}
		noAnswer = true;
		schedule();
	}

	/** An answer while joining: another join, only older ones, this one still running, or its outcome. */
	function followJoin(answer: JoinState, backFromLost: boolean) {
		const whose = whoseJoin(answer);
		if (whose === 'other') {
			cannotTell();
		} else if (whose === 'older') {
			const now = Date.now();
			olderSince ??= now;
			// After "cannot reach" a join that had arrived would be reported by now.
			if (backFromLost || now - olderSince >= NEWER_WAIT_MS) setPhase('not_received');
			else schedule();
		} else if (answer.state === 'joining') {
			if (Date.now() - joiningSince >= JOINING_LIMIT_MS) {
				cannotTell();
				quietUntil = Date.now() + QUIET_MS;
			}
			schedule();
		} else {
			settle(answer);
		}
	}

	function settle(answer: JoinState) {
		quietUntil = 0;
		if (answer.state === 'joined') {
			setPhase('joined');
			password = '';
		} else {
			setPhase('failed');
			problem = answer.problem;
			restored = answer.restored;
		}
		onChanged?.();
	}

	function tryAgain() {
		setPhase('form');
		problem = null;
		restored = null;
		fieldErrors = {};
		dialogError = null;
	}

	function close() {
		if (!closable) return;
		if (timer !== null) clearTimeout(timer);
		timer = null;
		quietUntil = 0;
		password = '';
		identity = '';
		serverName = '';
		anonymousIdentity = '';
		onClose();
	}
</script>

{#snippet fieldError(field: JoinField)}
	{#if fieldErrors[field]}
		<p
			class="uf-error s-routes-dashboard-config-join-dialog"
			id="{uid}-{field}-error"
			data-field-error={field}
		>
			{fieldErrors[field]}
		</p>
	{/if}
{/snippet}

{#snippet passwordField(placeholder: string)}
	<div class="uf-field s-routes-dashboard-config-join-dialog">
		<label class="uf-label s-routes-dashboard-config-join-dialog" for="{uid}-password"
			>{$m.common_password_label}</label
		>
		<div class="password-wrapper s-routes-dashboard-config-join-dialog">
			<input
				id="{uid}-password"
				name="wifi-passphrase"
				class="uf-input s-routes-dashboard-config-join-dialog"
				type={showPassword ? 'text' : 'password'}
				autocomplete="new-password"
				autocapitalize="none"
				spellcheck="false"
				{placeholder}
				bind:value={password}
				aria-invalid={fieldErrors.password ? 'true' : undefined}
				aria-describedby="{uid}-password-note{fieldErrors.password ? ` ${uid}-password-error` : ''}"
			/>
			<button
				type="button"
				class="eye-btn s-routes-dashboard-config-join-dialog"
				aria-label={showPassword ? $m.common_hide_password : $m.common_show_password}
				onclick={() => (showPassword = !showPassword)}
			>
				<svg
					class="s-routes-dashboard-config-join-dialog"
					viewBox="0 0 24 24"
					width="18"
					height="18"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					aria-hidden="true"
				>
					<path
						class="s-routes-dashboard-config-join-dialog"
						d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"
					/>
					<circle class="s-routes-dashboard-config-join-dialog" cx="12" cy="12" r="3" />
				</svg>
			</button>
		</div>
		{@render fieldError('password')}
		<p class="uf-hint is-secret s-routes-dashboard-config-join-dialog" id="{uid}-password-note">
			<svg
				class="s-routes-dashboard-config-join-dialog"
				width="13"
				height="13"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
				aria-hidden="true"
			>
				<circle class="s-routes-dashboard-config-join-dialog" cx="12" cy="12" r="10" />
				<line class="s-routes-dashboard-config-join-dialog" x1="12" y1="8" x2="12" y2="12" />
				<line class="s-routes-dashboard-config-join-dialog" x1="12" y1="16" x2="12.01" y2="16" />
			</svg>
			<span class="s-routes-dashboard-config-join-dialog">{$m.network_password_note}</span>
		</p>
	</div>
{/snippet}

{#snippet wifiIcon()}
	<svg
		class="s-routes-dashboard-config-join-dialog"
		width="22"
		height="22"
		viewBox="0 0 24 24"
		fill="none"
		stroke="currentColor"
		stroke-width="2"
		aria-hidden="true"
	>
		<path class="s-routes-dashboard-config-join-dialog" d="M5 12.55a11 11 0 0 1 14.08 0" />
		<path class="s-routes-dashboard-config-join-dialog" d="M1.42 9a16 16 0 0 1 21.16 0" />
		<path class="s-routes-dashboard-config-join-dialog" d="M8.53 16.11a6 6 0 0 1 6.95 0" />
		<line class="s-routes-dashboard-config-join-dialog" x1="12" y1="20" x2="12.01" y2="20" />
	</svg>
{/snippet}

<div
	class="offsite-dialog-backdrop s-routes-dashboard-config-join-dialog"
	use:toBody
	use:dismissible={{ onDismiss: close, escape: closable, backdrop: false }}
>
	<div
		class="offsite-dialog-card dialog-fit s-routes-dashboard-config-join-dialog"
		role="dialog"
		aria-modal="true"
		aria-labelledby="{uid}-title"
		tabindex="-1"
		use:trapFocus
	>
		{#if phase === 'form' || phase === 'sending'}
			<h2 class="offsite-dialog-title s-routes-dashboard-config-join-dialog" id="{uid}-title">
				{@render wifiIcon()}
				{$m.network_join_title(network.ssid)}
			</h2>
			<form class="join-form s-routes-dashboard-config-join-dialog" onsubmit={submit} novalidate>
				<p
					class="offsite-dialog-body offsite-dialog-muted join-lead s-routes-dashboard-config-join-dialog"
				>
					{network.security === 'open'
						? $m.network_join_open_body
						: network.security === 'password'
							? $m.network_join_password_body
							: $m.network_join_enterprise_body}
				</p>

				{#if enterprise}
					<div class="uf-field s-routes-dashboard-config-join-dialog">
						<label class="uf-label s-routes-dashboard-config-join-dialog" for="{uid}-identity"
							>{$m.common_username_label}</label
						>
						<input
							id="{uid}-identity"
							name="wifi-identity"
							class="uf-input s-routes-dashboard-config-join-dialog"
							autocomplete="off"
							autocapitalize="none"
							spellcheck="false"
							placeholder="name@example.edu"
							bind:value={identity}
							aria-invalid={fieldErrors.identity ? 'true' : undefined}
							aria-describedby={fieldErrors.identity
								? `${uid}-identity-error`
								: `${uid}-identity-hint`}
						/>
						{@render fieldError('identity')}
						<p class="uf-hint s-routes-dashboard-config-join-dialog" id="{uid}-identity-hint">
							{$m.network_username_hint}
						</p>
					</div>
				{/if}

				{#if needsPassword}
					{@render passwordField(
						enterprise
							? $m.network_enterprise_password_placeholder
							: $m.network_password_placeholder
					)}
				{/if}

				{#if enterprise}
					<div class="uf-field s-routes-dashboard-config-join-dialog">
						<label class="uf-label s-routes-dashboard-config-join-dialog" for="{uid}-server"
							>{$m.network_server_label}</label
						>
						<input
							id="{uid}-server"
							name="wifi-server"
							class="uf-input s-routes-dashboard-config-join-dialog"
							autocomplete="off"
							autocapitalize="none"
							spellcheck="false"
							placeholder="radius.example.edu"
							bind:value={serverName}
							aria-invalid={fieldErrors.serverName ? 'true' : undefined}
							aria-describedby={fieldErrors.serverName
								? `${uid}-serverName-error`
								: `${uid}-server-hint`}
						/>
						{@render fieldError('serverName')}
						<p class="uf-hint s-routes-dashboard-config-join-dialog" id="{uid}-server-hint">
							{$m.network_server_hint}
						</p>
					</div>

					<div class="accordion-item join-more s-routes-dashboard-config-join-dialog">
						<button
							type="button"
							class="accordion-trigger s-routes-dashboard-config-join-dialog"
							aria-expanded={moreOpen}
							aria-controls="{uid}-more"
							onclick={() => (moreOpen = !moreOpen)}
						>
							{$m.network_more_options}
							<svg
								class="s-routes-dashboard-config-join-dialog"
								width="16"
								height="16"
								viewBox="0 0 24 24"
								fill="none"
								stroke="currentColor"
								stroke-width="2"
								aria-hidden="true"
								style="transform: rotate({moreOpen ? 180 : 0}deg); transition: transform 0.2s ease"
							>
								<polyline class="s-routes-dashboard-config-join-dialog" points="6 9 12 15 18 9" />
							</svg>
						</button>
						{#if moreOpen}
							<div
								class="accordion-content join-more-content s-routes-dashboard-config-join-dialog"
								id="{uid}-more"
							>
								<div class="uf-field s-routes-dashboard-config-join-dialog">
									<label class="uf-label s-routes-dashboard-config-join-dialog" for="{uid}-outer"
										>{$m.network_outer_identity}</label
									>
									<input
										id="{uid}-outer"
										name="wifi-outer-identity"
										class="uf-input s-routes-dashboard-config-join-dialog"
										autocomplete="off"
										autocapitalize="none"
										spellcheck="false"
										placeholder="anonymous@example.edu"
										bind:value={anonymousIdentity}
										aria-invalid={fieldErrors.anonymousIdentity ? 'true' : undefined}
									/>
									{@render fieldError('anonymousIdentity')}
									<p class="uf-hint s-routes-dashboard-config-join-dialog">
										{$m.network_outer_identity_hint}
									</p>
								</div>
								<div class="uf-field s-routes-dashboard-config-join-dialog">
									<label class="uf-label s-routes-dashboard-config-join-dialog" for="{uid}-method"
										>{$m.network_method}</label
									>
									<select
										id="{uid}-method"
										class="uf-input s-routes-dashboard-config-join-dialog"
										bind:value={method}
										aria-invalid={fieldErrors.method ? 'true' : undefined}
									>
										<option class="s-routes-dashboard-config-join-dialog" value="peap"
											>{$m.network_method_peap}</option
										>
										<option class="s-routes-dashboard-config-join-dialog" value="ttls-pap"
											>{$m.network_method_ttls_pap}</option
										>
										<option class="s-routes-dashboard-config-join-dialog" value="ttls-mschapv2"
											>{$m.network_method_ttls_mschapv2}</option
										>
									</select>
									{@render fieldError('method')}
								</div>
							</div>
						{/if}
					</div>
				{/if}

				{#if dialogError}
					<p
						class="join-error s-routes-dashboard-config-join-dialog"
						role="alert"
						data-dialog-error
					>
						{dialogError}
					</p>
				{/if}

				<div class="offsite-dialog-actions s-routes-dashboard-config-join-dialog">
					<button
						type="button"
						class="unit-btn-ghost s-routes-dashboard-config-join-dialog"
						onclick={close}
						disabled={phase === 'sending'}>{$m.common_cancel}</button
					>
					<button
						type="submit"
						class="unit-btn-save s-routes-dashboard-config-join-dialog"
						disabled={phase === 'sending'}
					>
						{phase === 'sending' ? $m.config_sending : $m.network_join}
					</button>
				</div>
			</form>
		{:else if phase === 'joining'}
			<h2 class="offsite-dialog-title s-routes-dashboard-config-join-dialog" id="{uid}-title">
				{@render wifiIcon()}
				{$m.network_joining_title(network.ssid)}
			</h2>
			<div class="offsite-dialog-wait s-routes-dashboard-config-join-dialog" role="status">
				<div class="join-spinner s-routes-dashboard-config-join-dialog" aria-hidden="true"></div>
				<p class="offsite-dialog-body s-routes-dashboard-config-join-dialog">
					{$m.network_joining_body}
				</p>
			</div>
			{#if noAnswer}
				<p
					class="offsite-dialog-body offsite-dialog-muted join-small s-routes-dashboard-config-join-dialog"
				>
					{$m.network_joining_no_answer}
				</p>
			{/if}
		{:else if phase === 'joined'}
			<h2
				class="offsite-dialog-title success s-routes-dashboard-config-join-dialog"
				id="{uid}-title"
			>
				<svg
					class="s-routes-dashboard-config-join-dialog"
					width="24"
					height="24"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					aria-hidden="true"
				>
					<path
						class="s-routes-dashboard-config-join-dialog"
						d="M22 11.08V12a10 10 0 1 1-5.93-9.14"
					/>
					<polyline class="s-routes-dashboard-config-join-dialog" points="22 4 12 14.01 9 11.01" />
				</svg>
				{$m.network_joined_title(network.ssid)}
			</h2>
			<p class="offsite-dialog-body s-routes-dashboard-config-join-dialog">
				{joinedAddress ? $m.network_joined_address(joinedAddress) : $m.network_joined_body}
			</p>
			<p
				class="offsite-dialog-body offsite-dialog-muted join-small s-routes-dashboard-config-join-dialog"
			>
				{$m.network_joined_saved}
			</p>
			<div class="offsite-dialog-actions s-routes-dashboard-config-join-dialog">
				<button
					type="button"
					class="unit-btn-save s-routes-dashboard-config-join-dialog"
					onclick={close}>{$m.common_close}</button
				>
			</div>
		{:else if phase === 'failed'}
			<h2 class="offsite-dialog-title error s-routes-dashboard-config-join-dialog" id="{uid}-title">
				<svg
					class="s-routes-dashboard-config-join-dialog"
					width="24"
					height="24"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					aria-hidden="true"
				>
					<circle class="s-routes-dashboard-config-join-dialog" cx="12" cy="12" r="10" />
					<line
						class="s-routes-dashboard-config-join-dialog"
						x1="4.93"
						y1="4.93"
						x2="19.07"
						y2="19.07"
					/>
				</svg>
				{$m.network_failed_title(network.ssid)}
			</h2>
			<p class="offsite-dialog-body s-routes-dashboard-config-join-dialog">
				{joinFailureText(problem?.code, $m)}
			</p>
			{#if (problem?.code === 'server_name_mismatch' || problem?.code === 'server_not_trusted') && serverNames.length > 0}
				<p class="offsite-dialog-body join-small s-routes-dashboard-config-join-dialog">
					{$m.network_fail_server_names(serverNames.join(', '))}
				</p>
			{/if}
			{#if restored === true}
				<p
					class="offsite-dialog-body offsite-dialog-muted join-small s-routes-dashboard-config-join-dialog"
				>
					{$m.network_restored_true}
				</p>
			{:else if restored === false}
				<p
					class="offsite-dialog-body offsite-dialog-muted join-small s-routes-dashboard-config-join-dialog"
				>
					{$m.network_restored_false}
				</p>
			{/if}
			<div class="offsite-dialog-actions s-routes-dashboard-config-join-dialog">
				<button
					type="button"
					class="unit-btn-ghost s-routes-dashboard-config-join-dialog"
					onclick={close}>{$m.common_close}</button
				>
				<button
					type="button"
					class="unit-btn-save s-routes-dashboard-config-join-dialog"
					onclick={tryAgain}>{$m.common_retry}</button
				>
			</div>
		{:else if phase === 'not_received'}
			<h2 class="offsite-dialog-title s-routes-dashboard-config-join-dialog" id="{uid}-title">
				{@render wifiIcon()}
				{$m.network_not_received_title}
			</h2>
			<p class="offsite-dialog-body s-routes-dashboard-config-join-dialog">
				{$m.network_not_received_body}
			</p>
			<div class="offsite-dialog-actions s-routes-dashboard-config-join-dialog">
				<button
					type="button"
					class="unit-btn-ghost s-routes-dashboard-config-join-dialog"
					onclick={close}>{$m.common_close}</button
				>
				<button
					type="button"
					class="unit-btn-save s-routes-dashboard-config-join-dialog"
					onclick={tryAgain}>{$m.common_retry}</button
				>
			</div>
		{:else if phase === 'unknown'}
			<h2 class="offsite-dialog-title s-routes-dashboard-config-join-dialog" id="{uid}-title">
				{@render wifiIcon()}
				{$m.network_unknown_title}
			</h2>
			<p class="offsite-dialog-body s-routes-dashboard-config-join-dialog">
				{$m.network_unknown_body}
			</p>
			<div class="offsite-dialog-actions s-routes-dashboard-config-join-dialog">
				<button
					type="button"
					class="unit-btn-save s-routes-dashboard-config-join-dialog"
					onclick={close}>{$m.common_close}</button
				>
			</div>
		{:else}
			<h2 class="offsite-dialog-title error s-routes-dashboard-config-join-dialog" id="{uid}-title">
				<svg
					class="s-routes-dashboard-config-join-dialog"
					width="24"
					height="24"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					aria-hidden="true"
				>
					<circle class="s-routes-dashboard-config-join-dialog" cx="12" cy="12" r="10" />
					<line
						class="s-routes-dashboard-config-join-dialog"
						x1="4.93"
						y1="4.93"
						x2="19.07"
						y2="19.07"
					/>
				</svg>
				{$m.network_lost_title}
			</h2>
			<p class="offsite-dialog-body s-routes-dashboard-config-join-dialog">
				{$m.network_lost_body}
			</p>
			<div class="offsite-dialog-actions s-routes-dashboard-config-join-dialog">
				<button
					type="button"
					class="unit-btn-save s-routes-dashboard-config-join-dialog"
					onclick={close}>{$m.common_close}</button
				>
			</div>
		{/if}
	</div>
</div>
