<script lang="ts">
	// One card of Settings > Network's Connections: a network interface of
	// GET /network/status, with its kind, its badge, the warning of each
	// problem the status reports for it, and its facts (network, signal,
	// addresses, gateway, DNS, MAC) while it is connected or connecting; when
	// it is not, a line on why and its MAC. NetworkSection decides the title,
	// the badge and the problems, and lends its warning snippet, so that the
	// warnings above the cards and on them are one markup; this card keeps the
	// Network section's classes.
	//
	// Version: 0.5.0

	import type { Snippet } from 'svelte';
	import { m } from '$lib/i18n';
	import type { NetworkInterface, NetworkStatusProblem } from '$lib/api';
	import { signalWord } from './network-text';

	let {
		iface: i,
		title,
		badge,
		problems,
		canChange,
		warning
	}: {
		iface: NetworkInterface;
		title: string;
		badge: { tone: 'ok' | 'warn' | 'off'; text: string };
		problems: NetworkStatusProblem[];
		canChange: boolean;
		warning: Snippet<[string, boolean]>;
	} = $props();

	let live = $derived(i.state === 'connected' || i.state === 'connecting');
</script>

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
					<path class="s-routes-dashboard-config-network-section" d="M1.42 9a16 16 0 0 1 21.16 0" />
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
					<line class="s-routes-dashboard-config-network-section" x1="12" y1="16" x2="12" y2="21" />
					<line class="s-routes-dashboard-config-network-section" x1="9" y1="7" x2="9" y2="9" />
					<line class="s-routes-dashboard-config-network-section" x1="12" y1="7" x2="12" y2="9" />
					<line class="s-routes-dashboard-config-network-section" x1="15" y1="7" x2="15" y2="9" />
				</svg>
			{/if}
		</span>
		<span class="net-card-title s-routes-dashboard-config-network-section">{title}</span>
		<span class="status-badge tone-{badge.tone} s-routes-dashboard-config-network-section"
			><span class="status-dot dot-{badge.tone} s-routes-dashboard-config-network-section"
			></span>{badge.text}</span
		>
	</div>

	{#each problems as p (p.code)}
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
