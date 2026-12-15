<script lang="ts">
	// Settings > Network's "Remote access" card: GET /network/tailscale as
	// stores/remote-access holds it (NetworkSection starts and stops its
	// polling); remoteAccessView there decides the badge, the line, the facts
	// (name and addresses, when connected) and the count of problems. Until
	// the first answer the card says it is loading. It keeps the Network
	// section's classes.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import {
		remoteAccess,
		remoteAccessView,
		type RemoteAccessBadge,
		type RemoteAccessLine
	} from '$lib/stores/remote-access';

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
</script>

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
					<line class="s-routes-dashboard-config-network-section" x1="2" y1="12" x2="22" y2="12" />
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
				<span class="status-badge tone-{remoteView.tone} s-routes-dashboard-config-network-section"
					><span class="status-dot dot-{remoteView.tone} s-routes-dashboard-config-network-section"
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
