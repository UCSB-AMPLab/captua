<script lang="ts">
	// Settings > Network (NEH-253), for every role. Connections: one card per
	// interface of GET /network/status, with the warning of each problem the
	// status reports for it (no_connection above the cards). Wi-Fi: the
	// networks in range (GET /network/wifi; "Refresh list" asks for a fresh
	// scan with rescan=true), the connected one first, each with its kind and
	// a saved mark and, for those who may change the network, Join; then the
	// saved networks with Forget. Forgetting the network the unit is on (409
	// connection_active) asks first and then sends force=true.
	//
	// Every request is bounded (NETWORK_LIMITS_MS in $lib/api). A list request
	// with no answer ends as a failed one: "Loading…" gives way to the error,
	// "Refreshing…" ends and the list shown stays. A forget with no HTTP answer
	// is not a failure, since its 204 is often lost with the link when the
	// network in use is forgotten: the confirmation closes and the status and
	// the lists are read again. Only an HTTP error answer says it failed.
	//
	// Join and Forget are offered to administrators and operators on a unit
	// whose system lets Captua change the network (`permissions.control` and
	// `.modify` of the status); otherwise one notice says why they are not.
	// Reviewers see everything, with one line on who can make changes.
	//
	// A 501 from any network route means a machine without NetworkManager: the
	// section says network settings are not available on this device. A 503
	// (network_manager_unavailable) is a plain error with a retry.
	//
	// The status comes from the shared store, so the sidebar indicator and this
	// section poll once between them. When the latest read failed and an older
	// status is shown, one notice above the cards says so, with the time of the
	// last good read and a retry.
	//
	// Each Wi-Fi list request takes the next number. Only the newest may set
	// the list, with one exception: the result of a rescan the person asked
	// for replaces the list when it arrives, even after a newer cached list,
	// unless a newer rescan has been started since. Only the newest rescan
	// ends "Refreshing…".
	//
	// While a join runs (from the moment the dialog sends it until it stops
	// waiting for it) the unit may be changing network, and a list read then
	// can mix the old state and the new. No list is read meanwhile, and an
	// answer to a read made before the join or during it is not shown; once
	// the join has ended, a list that was not read or not shown is read
	// again.
	//
	// A list read or rescan that fails after a list has been shown leaves that
	// list in place, with the same error and Retry as a first read that fails,
	// on the card of the networks in range and on the saved networks, so that
	// neither card shows an old list ("Connected now" included) as current.
	// Join and Forget stay offered, since the unit may still be reachable. When
	// the status store reads the status again after failed reads, a list whose
	// last read failed is read again, once.
	//
	// The list follows the Wi-Fi adapter the status names (`wifiDevice`), so
	// an adapter attached or taken out while the section is open is picked up
	// on the status poll: the list is read again once for each change of that
	// adapter, and once when the list said there was no adapter and the
	// status now names one.
	//
	// Which network is connected comes from the status, never from the cached
	// list (see connected-network.ts for the rule and what it covers). When the
	// status shows a connected network that the list does not contain, the list
	// is read again once for that network.
	//
	// The "Remote access" card, after the interface cards, reads
	// GET /network/tailscale through stores/remote-access on the schedule of
	// the status; remoteAccessView there decides its badge, its line, its
	// facts (name and addresses, when connected) and the count of problems.
	// The card depends only on its own answer: a unit without NetworkManager
	// (501) still shows it, under the notice that network settings are not
	// available.
	//
	// Version: 0.5.0

	import { onMount, untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { m, locale } from '$lib/i18n';
	import {
		networkApi,
		type NetworkInterface,
		type SavedWifiNetwork,
		type WifiNetwork,
		type WifiScan
	} from '$lib/api';
	import {
		networkErrorKind,
		networkState,
		refreshNetworkStatus,
		watchNetworkStatus,
		type NetworkReadError
	} from '$lib/stores/network';
	import {
		remoteAccess,
		remoteAccessView,
		watchRemoteAccess,
		type RemoteAccessBadge,
		type RemoteAccessLine
	} from '$lib/stores/remote-access';
	import { dismissible, toBody, trapFocus } from '$lib/dialog';
	import JoinDialog from './JoinDialog.svelte';
	import SignalBars from './SignalBars.svelte';
	import {
		formatReadTime,
		orderNetworks,
		refusalCodes,
		forgetOutcome,
		type ForgetOutcome,
		securityLabel,
		signalWord,
		statusWarning
	} from './network-text';
	import { connectedKey, listLacksConnected, markConnected } from './connected-network';

	let { role }: { role: string | null } = $props();

	let scan = $state<WifiScan | null>(null);
	let wifiError = $state<NetworkReadError | 'no_wifi_device' | null>(null);
	let wifiLoading = $state(true);
	let refreshing = $state(false);
	// Whether the last list was asked for with rescan=true.
	let askedRescan = $state(false);

	let joinTarget = $state<Pick<WifiNetwork, 'ssid' | 'security'> | null>(null);

	let forgetting = $state<string | null>(null);
	let forgetConfirm = $state<SavedWifiNetwork | null>(null);
	// The Forget button that asked for the confirmation (forget).
	let forgetAsker: HTMLElement | null = null;
	let forgetMessage = $state<string | null>(null);

	onMount(() => {
		const release = watchNetworkStatus();
		const releaseRemote = watchRemoteAccess();
		void loadWifi(false);
		return () => {
			release();
			releaseRemote();
		};
	});

	let wifiSeq = 0;
	let rescanSeq = 0;
	// Whether a join runs; joinEpoch changes when one starts and when it ends.
	let joinRunning = false;
	let joinEpoch = 0;
	// A list read was skipped or not shown because of a join.
	let missedForJoin = false;

	function joining(running: boolean) {
		joinRunning = running;
		joinEpoch += 1;
		if (running || !missedForJoin) return;
		missedForJoin = false;
		// After onChanged, which reads the list itself when the join settled.
		const seq = wifiSeq;
		queueMicrotask(() => {
			if (seq === wifiSeq && !joinRunning) void loadWifi(false);
		});
	}

	async function loadWifi(rescan: boolean) {
		if (joinRunning) {
			missedForJoin = true;
			return;
		}
		const epoch = joinEpoch;
		const seq = ++wifiSeq;
		// The connection this request is made under; the answer counts as read for that one only.
		const asked = get(networkState);
		const askedFor = connectedKey(asked.status, asked.error !== null);
		if (rescan) {
			rescanSeq = seq;
			refreshing = true;
		}
		// Whether this answer may still change what is shown.
		const current = () => seq === wifiSeq || (rescan && seq === rescanSeq);
		// A join started (and perhaps ended) since this read was sent.
		const overtaken = () => {
			if (epoch === joinEpoch) return false;
			if (joinRunning) missedForJoin = true;
			else if (seq === wifiSeq) void loadWifi(false);
			return true;
		};
		try {
			const answer = await networkApi.wifi(rescan);
			if (!current() || overtaken()) return;
			scan = answer;
			rereadFor = askedFor;
			wifiError = null;
			askedRescan = rescan;
			wifiLoading = false;
		} catch (err) {
			if (!current() || overtaken()) return;
			wifiError = wifiErrorOf(err);
			wifiLoading = false;
		} finally {
			if (rescan && seq === rescanSeq) refreshing = false;
		}
	}

	// Why the list of networks could not be read: no Wi-Fi device, or as networkErrorKind says.
	function wifiErrorOf(err: unknown): NetworkReadError | 'no_wifi_device' {
		return refusalCodes(err)?.includes('no_wifi_device') ? 'no_wifi_device' : networkErrorKind(err);
	}

	function retry() {
		void refreshNetworkStatus();
		if (wifiError && wifiError !== 'no_wifi_device') void loadWifi(false);
	}

	// After a join or a forget: the status and the lists change.
	function afterChange() {
		void refreshNetworkStatus();
		void loadWifi(false);
	}

	let status = $derived($networkState.status);
	let statusError = $derived($networkState.error);

	// The status read again after failed reads: the unit answers again.
	let statusFailedBefore = false;
	$effect(() => {
		const failed = statusError !== null;
		const answered = !failed && status !== null;
		untrack(() => {
			if (statusFailedBefore && answered && wifiError && wifiError !== 'no_wifi_device')
				void loadWifi(false);
		});
		statusFailedBefore = failed;
	});
	// The list has no network that the status shows connected: read it again
	// once for each change of the connected network, whatever the answer.
	let rereadFor: string | null = null;
	$effect(() => {
		const key = connectedKey(status, statusError !== null);
		const lacks = !!scan && !!status && listLacksConnected(scan, status, statusError !== null);
		untrack(() => {
			if (key === null) {
				rereadFor = null;
			} else if (lacks && key !== rereadFor && !wifiLoading) {
				rereadFor = key;
				void loadWifi(false);
			}
		});
	});
	// The adapter Captua controls, as the last good status read named it
	// (undefined before the first), and the adapter the list was last read
	// again for because the list said there was none.
	let adapterSeen: string | null | undefined = undefined;
	let rereadForAdapter: string | null = null;
	$effect(() => {
		const adapter = status && statusError === null ? status.wifiDevice : undefined;
		const noAdapter = wifiError === 'no_wifi_device';
		untrack(() => {
			if (adapter === undefined) return;
			const changed = adapterSeen !== undefined && adapter !== adapterSeen;
			adapterSeen = adapter;
			if (changed) {
				rereadForAdapter = adapter;
				void loadWifi(false);
			} else if (noAdapter && adapter !== null && adapter !== rereadForAdapter && !wifiLoading) {
				rereadForAdapter = adapter;
				void loadWifi(false);
			}
		});
	});
	// A list is shown although its last read failed.
	let wifiOld = $derived(!!scan && !!wifiError && wifiError !== 'no_wifi_device');
	let notAvailable = $derived(statusError === 'not_available' || wifiError === 'not_available');
	// The cards show an older status than the latest read could give.
	let staleSince = $derived(status && statusError ? $networkState.lastReadAt : null);

	let mayChange = $derived(role === 'admin' || role === 'operator');
	let permitted = $derived(!!status && status.permissions.control && status.permissions.modify);
	let canChange = $derived(mayChange && permitted);

	let generalProblems = $derived(status ? status.problems.filter((p) => p.device === null) : []);

	// The list with its connected marks taken from the status.
	let marked = $derived(scan ? markConnected(scan, status, statusError !== null) : null);
	let networks = $derived(marked ? orderNetworks(marked.networks) : []);
	let savedNetworks = $derived(marked?.saved ?? []);
	let inRange = $derived(new Set(scan?.networks.map((n) => n.ssid) ?? []));

	function cardTitle(i: NetworkInterface): string {
		const kind = i.type === 'wifi' ? $m.network_card_wifi : $m.network_card_ethernet;
		const same = status?.interfaces.filter((x) => x.type === i.type).length ?? 0;
		return same > 1 ? $m.network_card_named(kind, i.device) : kind;
	}

	function problemsOf(i: NetworkInterface) {
		return status?.problems.filter((p) => p.device === i.device) ?? [];
	}

	function badge(i: NetworkInterface): { tone: 'ok' | 'warn' | 'off'; text: string } {
		if (i.state === 'connected') {
			return problemsOf(i).length > 0
				? { tone: 'warn', text: $m.network_badge_attention }
				: { tone: 'ok', text: $m.network_badge_connected };
		}
		if (i.state === 'connecting') return { tone: 'warn', text: $m.network_badge_connecting };
		if (i.state === 'disconnected') return { tone: 'off', text: $m.network_badge_not_connected };
		if (i.type === 'ethernet' && i.state === 'unavailable')
			return { tone: 'off', text: $m.network_badge_no_cable };
		return { tone: 'off', text: $m.network_badge_not_available };
	}

	let remote = $derived($remoteAccess.status);
	let remoteView = $derived(remoteAccessView($remoteAccess));

	function remoteBadgeText(b: RemoteAccessBadge): string {
		if (b === 'connected') return $m.network_badge_connected;
		if (b === 'not_connected') return $m.network_badge_not_connected;
		if (b === 'connecting') return $m.network_badge_connecting;
		if (b === 'off') return $m.network_badge_off;
		if (b === 'sign_in') return $m.network_badge_sign_in;
		if (b === 'not_installed') return $m.network_badge_not_installed;
		return $m.network_badge_not_available;
	}

	function remoteLineText(l: RemoteAccessLine): string {
		if (l === 'not_connected') return $m.network_remote_not_connected;
		if (l === 'off') return $m.network_remote_off;
		if (l === 'needs_login') return $m.network_remote_needs_login;
		if (l === 'not_installed') return $m.network_remote_not_installed;
		return $m.network_remote_unavailable;
	}

	function errorText(kind: NetworkReadError | 'no_wifi_device', fallback: string): string {
		if (kind === 'service_unavailable') return $m.network_service_unavailable;
		if (kind === 'no_wifi_device') return $m.network_no_wifi_device;
		return fallback;
	}

	function savedWhere(s: SavedWifiNetwork): string {
		if (s.active) return $m.network_saved_active;
		return inRange.has(s.ssid) ? $m.network_saved_in_range : $m.network_saved_out_of_range;
	}

	async function forget(s: SavedWifiNetwork, force = false) {
		// The row's Forget: disabled during the request, which takes the focus
		// from it, so the confirmation gives the focus back to it.
		if (!force)
			forgetAsker = document.activeElement instanceof HTMLElement ? document.activeElement : null;
		forgetting = s.uuid;
		forgetMessage = null;
		try {
			await networkApi.forget(s.uuid, force);
			forgetConfirm = null;
			afterChange();
		} catch (err) {
			const outcome = forgetOutcome(err, force);
			if (outcome === 'confirm') forgetConfirm = s;
			else {
				forgetConfirm = null;
				afterForgetRefused(outcome);
			}
		} finally {
			forgetting = null;
		}
	}

	// A forget that did not go through. With no HTTP answer (aborted at its
	// limit, or the link went) the unit may have forgotten the network, so
	// the outcome is read, not assumed.
	function afterForgetRefused(outcome: Exclude<ForgetOutcome, 'confirm'>) {
		if (outcome === 'reread') afterChange();
		else if (outcome === 'not_permitted') forgetMessage = $m.network_forget_not_permitted;
		else if (outcome === 'gone') {
			forgetMessage = $m.network_forget_gone;
			void loadWifi(false);
		} else if (outcome === 'not_available') wifiError = 'not_available';
		else if (outcome === 'service_unavailable') forgetMessage = $m.network_service_unavailable;
		else forgetMessage = $m.network_forget_failed;
	}
</script>

{#snippet warning(code: string, wifi: boolean)}
	{@const w = statusWarning(code, wifi, $m)}
	<div
		class="action-notice s-routes-dashboard-config-network-section"
		role="status"
		data-network-warning={code}
	>
		<svg
			class="s-routes-dashboard-config-network-section"
			width="16"
			height="16"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
			aria-hidden="true"
		>
			<path
				class="s-routes-dashboard-config-network-section"
				d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
			/>
			<line class="s-routes-dashboard-config-network-section" x1="12" y1="9" x2="12" y2="13" />
			<line class="s-routes-dashboard-config-network-section" x1="12" y1="17" x2="12.01" y2="17" />
		</svg>
		<div class="action-notice-text s-routes-dashboard-config-network-section">
			<strong class="s-routes-dashboard-config-network-section">{w.title}</strong>{#if w.body}
				{w.body}{/if}
			{#if w.tryText}<div class="notice-try s-routes-dashboard-config-network-section">
					{$m.network_warn_try(w.tryText)}
				</div>{/if}
		</div>
	</div>
{/snippet}

{#snippet info(text: string, attr: string | undefined = undefined)}
	<p class="info-line s-routes-dashboard-config-network-section" data-network-notice={attr}>
		<svg
			class="s-routes-dashboard-config-network-section"
			width="13"
			height="13"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
			aria-hidden="true"
		>
			<circle class="s-routes-dashboard-config-network-section" cx="12" cy="12" r="10" />
			<line class="s-routes-dashboard-config-network-section" x1="12" y1="8" x2="12" y2="12" />
			<line class="s-routes-dashboard-config-network-section" x1="12" y1="16" x2="12.01" y2="16" />
		</svg>
		<span class="s-routes-dashboard-config-network-section">{text}</span>
	</p>
{/snippet}

{#snippet failure(text: string, alert: boolean = true)}
	<div
		class="net-error s-routes-dashboard-config-network-section"
		role={alert ? 'alert' : undefined}
	>
		<span class="s-routes-dashboard-config-network-section">{text}</span>
		<button
			type="button"
			class="btn-device btn-mount s-routes-dashboard-config-network-section"
			onclick={retry}>{$m.common_retry}</button
		>
	</div>
{/snippet}

{#snippet remoteCard()}
	<div class="net-remote s-routes-dashboard-config-network-section">
		<div class="net-card s-routes-dashboard-config-network-section" data-network-remote>
			<div class="net-card-head s-routes-dashboard-config-network-section">
				<span class="icon s-routes-dashboard-config-network-section" aria-hidden="true">
					<svg
						class="s-routes-dashboard-config-network-section"
						width="20"
						height="20"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<circle class="s-routes-dashboard-config-network-section" cx="12" cy="12" r="10" />
						<line
							class="s-routes-dashboard-config-network-section"
							x1="2"
							y1="12"
							x2="22"
							y2="12"
						/>
						<path
							class="s-routes-dashboard-config-network-section"
							d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"
						/>
					</svg>
				</span>
				<span class="net-card-title s-routes-dashboard-config-network-section"
					>{$m.network_remote_title}</span
				>
				{#if remoteView}
					<span
						class="status-badge tone-{remoteView.tone} s-routes-dashboard-config-network-section"
						><span
							class="status-dot dot-{remoteView.tone} s-routes-dashboard-config-network-section"
						></span>{remoteBadgeText(remoteView.badge)}</span
					>
				{/if}
			</div>
			<p class="net-desc s-routes-dashboard-config-network-section">{$m.network_remote_desc}</p>

			{#if !remoteView}
				<p class="net-loading s-routes-dashboard-config-network-section">
					{$m.common_loading_ellipsis}
				</p>
			{:else}
				{#if remoteView.warnings > 0}
					<div
						class="action-notice s-routes-dashboard-config-network-section"
						role="status"
						data-remote-warnings
					>
						<svg
							class="s-routes-dashboard-config-network-section"
							width="16"
							height="16"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
							aria-hidden="true"
						>
							<path
								class="s-routes-dashboard-config-network-section"
								d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
							/>
							<line
								class="s-routes-dashboard-config-network-section"
								x1="12"
								y1="9"
								x2="12"
								y2="13"
							/>
							<line
								class="s-routes-dashboard-config-network-section"
								x1="12"
								y1="17"
								x2="12.01"
								y2="17"
							/>
						</svg>
						<div class="action-notice-text s-routes-dashboard-config-network-section">
							{$m.network_remote_warnings(remoteView.warnings)}
						</div>
					</div>
				{/if}
				{#if remoteView.line}
					<p class="net-empty s-routes-dashboard-config-network-section" data-remote-body>
						{remoteLineText(remoteView.line)}
					</p>
				{/if}
				{#if remoteView.facts && remote}
					<dl class="net-facts s-routes-dashboard-config-network-section">
						<dt class="s-routes-dashboard-config-network-section">{$m.network_fact_name}</dt>
						{#if remote.name}<dd class="mono s-routes-dashboard-config-network-section">
								{remote.name}
							</dd>{:else}<dd class="missing s-routes-dashboard-config-network-section">
								{$m.network_fact_none}
							</dd>{/if}
						<dt class="s-routes-dashboard-config-network-section">{$m.network_fact_addresses}</dt>
						{#if remote.addresses.length > 0}<dd
								class="mono s-routes-dashboard-config-network-section"
							>
								{remote.addresses.join(', ')}
							</dd>{:else}<dd class="missing s-routes-dashboard-config-network-section">
								{$m.network_fact_none}
							</dd>{/if}
					</dl>
				{/if}
			{/if}
		</div>
	</div>
{/snippet}

<div class="config-section s-routes-dashboard-config-network-section">
	<h2 class="section-title s-routes-dashboard-config-network-section">
		{$m.config_section_network}
	</h2>

	{#if notAvailable}
		{@render info($m.network_not_available, 'not_available')}
		{@render remoteCard()}
	{:else}
		{#if !mayChange}
			{@render info($m.network_readonly, 'readonly')}
		{:else if status && !permitted}
			{@render info($m.network_not_permitted_notice, 'not_permitted')}
		{/if}

		{#each generalProblems as p (p.code)}
			<div class="net-general s-routes-dashboard-config-network-section">
				{@render warning(p.code, false)}
			</div>
		{/each}

		<h3 class="sub-title s-routes-dashboard-config-network-section">
			{$m.network_connections_title}
		</h3>
		{#if staleSince !== null}
			<div
				class="action-notice net-stale s-routes-dashboard-config-network-section"
				role="status"
				data-network-notice="stale"
			>
				<div class="action-notice-text s-routes-dashboard-config-network-section">
					{$m.network_stale(formatReadTime(staleSince, $locale))}
				</div>
				<button
					type="button"
					class="btn-device btn-mount s-routes-dashboard-config-network-section"
					onclick={retry}>{$m.common_retry}</button
				>
			</div>
		{/if}
		{#if status}
			<div class="net-grid s-routes-dashboard-config-network-section">
				{#each status.interfaces as i (i.device)}
					{@const b = badge(i)}
					{@const live = i.state === 'connected' || i.state === 'connecting'}
					<div class="net-card s-routes-dashboard-config-network-section">
						<div class="net-card-head s-routes-dashboard-config-network-section">
							<span class="icon s-routes-dashboard-config-network-section" aria-hidden="true">
								{#if i.type === 'wifi'}
									<svg
										class="s-routes-dashboard-config-network-section"
										width="20"
										height="20"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<path
											class="s-routes-dashboard-config-network-section"
											d="M5 12.55a11 11 0 0 1 14.08 0"
										/>
										<path
											class="s-routes-dashboard-config-network-section"
											d="M1.42 9a16 16 0 0 1 21.16 0"
										/>
										<path
											class="s-routes-dashboard-config-network-section"
											d="M8.53 16.11a6 6 0 0 1 6.95 0"
										/>
										<line
											class="s-routes-dashboard-config-network-section"
											x1="12"
											y1="20"
											x2="12.01"
											y2="20"
										/>
									</svg>
								{:else}
									<svg
										class="s-routes-dashboard-config-network-section"
										width="20"
										height="20"
										viewBox="0 0 24 24"
										fill="none"
										stroke="currentColor"
										stroke-width="2"
									>
										<rect
											class="s-routes-dashboard-config-network-section"
											x="5"
											y="3"
											width="14"
											height="10"
											rx="1"
										/>
										<path class="s-routes-dashboard-config-network-section" d="M8 13v3h8v-3" />
										<line
											class="s-routes-dashboard-config-network-section"
											x1="12"
											y1="16"
											x2="12"
											y2="21"
										/>
										<line
											class="s-routes-dashboard-config-network-section"
											x1="9"
											y1="7"
											x2="9"
											y2="9"
										/>
										<line
											class="s-routes-dashboard-config-network-section"
											x1="12"
											y1="7"
											x2="12"
											y2="9"
										/>
										<line
											class="s-routes-dashboard-config-network-section"
											x1="15"
											y1="7"
											x2="15"
											y2="9"
										/>
									</svg>
								{/if}
							</span>
							<span class="net-card-title s-routes-dashboard-config-network-section"
								>{cardTitle(i)}</span
							>
							<span class="status-badge tone-{b.tone} s-routes-dashboard-config-network-section"
								><span class="status-dot dot-{b.tone} s-routes-dashboard-config-network-section"
								></span>{b.text}</span
							>
						</div>

						{#each problemsOf(i) as p (p.code)}
							{@render warning(p.code, i.type === 'wifi')}
						{/each}

						{#if live}
							<dl class="net-facts s-routes-dashboard-config-network-section">
								<dt class="s-routes-dashboard-config-network-section">{$m.network_fact_network}</dt>
								<dd class="s-routes-dashboard-config-network-section">
									{i.type === 'wifi' ? (i.ssid ?? i.connection ?? '—') : $m.network_fact_wired}
								</dd>
								{#if i.type === 'wifi' && i.signal !== null}
									<dt class="s-routes-dashboard-config-network-section">
										{$m.network_fact_signal}
									</dt>
									<dd class="s-routes-dashboard-config-network-section">
										{$m.network_signal_value(i.signal, signalWord(i.signal, $m))}
									</dd>
								{/if}
								<dt class="s-routes-dashboard-config-network-section">{$m.network_fact_ip}</dt>
								{#if i.ipv4.length > 0}<dd class="mono s-routes-dashboard-config-network-section">
										{i.ipv4.join(', ')}
									</dd>{:else}<dd class="missing s-routes-dashboard-config-network-section">
										{$m.network_fact_none}
									</dd>{/if}
								<dt class="s-routes-dashboard-config-network-section">{$m.network_fact_gateway}</dt>
								{#if i.gateway}<dd class="mono s-routes-dashboard-config-network-section">
										{i.gateway}
									</dd>{:else}<dd class="missing s-routes-dashboard-config-network-section">
										{$m.network_fact_none}
									</dd>{/if}
								<dt class="s-routes-dashboard-config-network-section">{$m.network_fact_dns}</dt>
								{#if i.dns.length > 0}<dd class="mono s-routes-dashboard-config-network-section">
										{i.dns.join(', ')}
									</dd>{:else}<dd class="missing s-routes-dashboard-config-network-section">
										{$m.network_fact_none}
									</dd>{/if}
								{#if i.mac}
									<dt class="s-routes-dashboard-config-network-section">{$m.network_fact_mac}</dt>
									<dd class="mono s-routes-dashboard-config-network-section">{i.mac}</dd>
								{/if}
							</dl>
						{:else}
							{#if i.type === 'ethernet' && i.state === 'unavailable'}
								<p class="net-empty s-routes-dashboard-config-network-section">
									{$m.network_eth_empty}
								</p>
							{:else if i.type === 'wifi'}
								<p class="net-empty s-routes-dashboard-config-network-section">
									{canChange ? $m.network_wifi_empty_can : $m.network_wifi_empty_ro}
								</p>
							{/if}
							{#if i.mac}
								<dl class="net-facts s-routes-dashboard-config-network-section">
									<dt class="s-routes-dashboard-config-network-section">{$m.network_fact_mac}</dt>
									<dd class="mono s-routes-dashboard-config-network-section">{i.mac}</dd>
								</dl>
							{/if}
						{/if}
					</div>
				{/each}
			</div>
		{:else if statusError}
			{@render failure(errorText(statusError, $m.network_err_read))}
		{:else}
			<p class="net-loading s-routes-dashboard-config-network-section">
				{$m.common_loading_ellipsis}
			</p>
		{/if}

		<!-- The Internet card (reachability, the sign-in page of a captive
         portal) attaches here once the backend reports it. -->
		{@render remoteCard()}

		<h3 class="sub-title s-routes-dashboard-config-network-section">{$m.network_wifi_title}</h3>
		<div class="config-card s-routes-dashboard-config-network-section">
			<div class="card-head-row s-routes-dashboard-config-network-section">
				<div class="row-info s-routes-dashboard-config-network-section">
					<span class="row-label s-routes-dashboard-config-network-section"
						>{$m.network_wifi_list_title}</span
					>
					<span class="row-desc s-routes-dashboard-config-network-section"
						>{canChange ? $m.network_wifi_list_desc : $m.network_wifi_list_desc_ro}</span
					>
				</div>
				{#if wifiError !== 'no_wifi_device'}
					<button
						type="button"
						class="btn-refresh-devices s-routes-dashboard-config-network-section"
						onclick={() => loadWifi(true)}
						disabled={refreshing}
					>
						<svg
							class="s-routes-dashboard-config-network-section"
							width="12"
							height="12"
							viewBox="0 0 24 24"
							fill="none"
							stroke="currentColor"
							stroke-width="2"
							aria-hidden="true"
						>
							<polyline
								class="s-routes-dashboard-config-network-section"
								points="23 4 23 10 17 10"
							/>
							<path
								class="s-routes-dashboard-config-network-section"
								d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"
							/>
						</svg>
						{refreshing ? $m.network_refreshing : $m.config_refresh_list}
					</button>
				{/if}
			</div>
			<div class="wifi-list s-routes-dashboard-config-network-section">
				{#if wifiOld && wifiError}
					{@render failure(errorText(wifiError, $m.network_err_wifi))}
				{/if}
				{#if wifiError === 'no_wifi_device'}
					<p class="net-empty s-routes-dashboard-config-network-section">
						{$m.network_no_wifi_device}
					</p>
				{:else if wifiError && !scan}
					{@render failure(errorText(wifiError, $m.network_err_wifi))}
				{:else if wifiLoading}
					<p class="net-loading s-routes-dashboard-config-network-section">
						{$m.common_loading_ellipsis}
					</p>
				{:else if networks.length === 0}
					<p class="net-empty s-routes-dashboard-config-network-section">{$m.network_wifi_none}</p>
				{:else}
					{#each networks as n (n.ssid)}
						<div
							class="device-row wifi-row s-routes-dashboard-config-network-section"
							class:device-row-active={n.inUse}
							data-wifi-row
						>
							<div class="wifi-main s-routes-dashboard-config-network-section">
								<SignalBars signal={n.signal} label={$m.network_signal_label(n.signal)} />
								<div class="device-info s-routes-dashboard-config-network-section">
									<span class="device-name s-routes-dashboard-config-network-section">{n.ssid}</span
									>
									<span class="device-meta s-routes-dashboard-config-network-section">
										<span class="wifi-kind s-routes-dashboard-config-network-section">
											{#if n.security === 'password'}
												<svg
													class="s-routes-dashboard-config-network-section"
													width="12"
													height="12"
													viewBox="0 0 24 24"
													fill="none"
													stroke="currentColor"
													stroke-width="2"
													aria-hidden="true"
													><rect
														class="s-routes-dashboard-config-network-section"
														x="3"
														y="11"
														width="18"
														height="11"
														rx="2"
														ry="2"
													/><path
														class="s-routes-dashboard-config-network-section"
														d="M7 11V7a5 5 0 0 1 10 0v4"
													/></svg
												>
											{:else if n.security === 'enterprise'}
												<svg
													class="s-routes-dashboard-config-network-section"
													width="12"
													height="12"
													viewBox="0 0 24 24"
													fill="none"
													stroke="currentColor"
													stroke-width="2"
													aria-hidden="true"
													><rect
														class="s-routes-dashboard-config-network-section"
														x="2"
														y="5"
														width="20"
														height="14"
														rx="2"
													/><circle
														class="s-routes-dashboard-config-network-section"
														cx="8"
														cy="12"
														r="2"
													/><line
														class="s-routes-dashboard-config-network-section"
														x1="13"
														y1="10"
														x2="18"
														y2="10"
													/><line
														class="s-routes-dashboard-config-network-section"
														x1="13"
														y1="14"
														x2="18"
														y2="14"
													/></svg
												>
											{/if}
											{securityLabel(n.security, $m)}
										</span>
										{#if n.saved}<span class="saved-mark s-routes-dashboard-config-network-section"
												>{$m.network_saved_mark}</span
											>{/if}
									</span>
								</div>
							</div>
							<div class="device-actions s-routes-dashboard-config-network-section">
								{#if n.inUse}
									<span class="device-active-label s-routes-dashboard-config-network-section"
										>{$m.network_connected_mark}</span
									>
								{:else if canChange}
									<button
										type="button"
										class="btn-device btn-mount s-routes-dashboard-config-network-section"
										aria-label={$m.network_join_aria(n.ssid)}
										onclick={() => (joinTarget = { ssid: n.ssid, security: n.security })}
										>{$m.network_join}</button
									>
								{/if}
							</div>
						</div>
					{/each}
					{#if askedRescan && scan && !scan.rescanned}
						{@render info($m.network_not_rescanned)}
					{/if}
				{/if}
			</div>
		</div>

		{#if scan && wifiError !== 'no_wifi_device'}
			<div class="config-card saved-card s-routes-dashboard-config-network-section">
				<div class="card-head-row s-routes-dashboard-config-network-section">
					<div class="row-info s-routes-dashboard-config-network-section">
						<span class="row-label s-routes-dashboard-config-network-section"
							>{$m.network_saved_title}</span
						>
						<span class="row-desc s-routes-dashboard-config-network-section"
							>{canChange ? $m.network_saved_desc_forget : $m.network_saved_desc}</span
						>
					</div>
				</div>
				<div class="wifi-list s-routes-dashboard-config-network-section">
					{#if wifiOld && wifiError}
						{@render failure(errorText(wifiError, $m.network_err_wifi), false)}
					{/if}
					{#if forgetMessage}
						<div class="action-notice s-routes-dashboard-config-network-section" role="alert">
							<div class="action-notice-text s-routes-dashboard-config-network-section">
								{forgetMessage}
							</div>
						</div>
					{/if}
					{#if savedNetworks.length === 0}
						<p class="net-empty s-routes-dashboard-config-network-section">
							{$m.network_saved_none}
						</p>
					{/if}
					{#each savedNetworks as s (s.uuid)}
						<div class="device-row s-routes-dashboard-config-network-section" data-saved-row>
							<div class="device-info s-routes-dashboard-config-network-section">
								<span class="device-name s-routes-dashboard-config-network-section">{s.ssid}</span>
								<span class="device-meta saved-meta s-routes-dashboard-config-network-section"
									>{$m.network_saved_meta(securityLabel(s.security, $m), savedWhere(s))}</span
								>
							</div>
							<div class="device-actions s-routes-dashboard-config-network-section">
								{#if canChange}
									<button
										type="button"
										class="btn-device btn-unmount s-routes-dashboard-config-network-section"
										aria-label={$m.network_forget_aria(s.ssid)}
										disabled={forgetting !== null}
										onclick={() => forget(s)}
										>{forgetting === s.uuid ? $m.network_forgetting : $m.network_forget}</button
									>
								{/if}
							</div>
						</div>
					{/each}
				</div>
			</div>
		{/if}

		<p class="info-note s-routes-dashboard-config-network-section">
			<svg
				class="s-routes-dashboard-config-network-section"
				width="13"
				height="13"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
				aria-hidden="true"
			>
				<circle class="s-routes-dashboard-config-network-section" cx="12" cy="12" r="10" />
				<line class="s-routes-dashboard-config-network-section" x1="12" y1="8" x2="12" y2="12" />
				<line
					class="s-routes-dashboard-config-network-section"
					x1="12"
					y1="16"
					x2="12.01"
					y2="16"
				/>
			</svg>
			{$m.config_offline_note}
		</p>
	{/if}
</div>

{#if joinTarget}
	<JoinDialog
		network={joinTarget}
		onClose={() => (joinTarget = null)}
		onChanged={afterChange}
		onJoining={joining}
	/>
{/if}

{#if forgetConfirm}
	{@const target = forgetConfirm}
	<div
		class="modal-backdrop s-routes-dashboard-config-network-section"
		use:toBody
		use:dismissible={{ onDismiss: () => (forgetConfirm = null), escape: forgetting === null }}
	>
		<div
			class="modal-card dialog-fit s-routes-dashboard-config-network-section"
			role="dialog"
			aria-modal="true"
			aria-labelledby="forget-active-title"
			aria-describedby="forget-active-desc"
			tabindex="-1"
			use:trapFocus={{ returnTo: () => forgetAsker }}
		>
			<h2 class="confirm-title s-routes-dashboard-config-network-section" id="forget-active-title">
				{$m.network_forget_active_title(target.ssid)}
			</h2>
			<p class="confirm-desc s-routes-dashboard-config-network-section" id="forget-active-desc">
				{$m.network_forget_active_body}
			</p>
			<div class="modal-actions s-routes-dashboard-config-network-section">
				<button
					type="button"
					class="unit-btn-ghost s-routes-dashboard-config-network-section"
					onclick={() => (forgetConfirm = null)}
					disabled={forgetting !== null}>{$m.common_cancel}</button
				>
				<button
					type="button"
					class="unit-btn-save s-routes-dashboard-config-network-section"
					onclick={() => forget(target, true)}
					disabled={forgetting !== null}>{$m.network_forget_active_confirm}</button
				>
			</div>
		</div>
	</div>
{/if}
