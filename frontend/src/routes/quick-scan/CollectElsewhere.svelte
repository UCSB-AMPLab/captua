<script lang="ts">
	// Collecting quick-scan pictures on another device (NEH-354), offered on
	// the unit's own screen in place of a download there: the steps, and the
	// addresses at which a phone or a computer on the unit's network opens
	// Captua. The addresses come from GET /network/status (the unit's name,
	// as `<name>.local`, and the IPv4 addresses of its connected interfaces;
	// a quick-scan-only account receives only those fields). When the status
	// cannot be read the panel says so, and the steps stay.
	//
	// Version: 0.5.0

	import { onMount } from 'svelte';
	import { networkApi } from '$lib/api';
	import { m } from '$lib/i18n';
	import { dismissible, trapFocus } from '$lib/dialog';
	import { collectAddresses } from '$lib/quick-scan';

	let { onClose, returnTo }: { onClose: () => void; returnTo?: () => HTMLElement | null } =
		$props();

	let loading = $state(true);
	let addresses = $state<string[]>([]);

	onMount(async () => {
		try {
			addresses = collectAddresses(await networkApi.status());
		} catch (e) {
			console.error('[QuickScan] Error reading the network status:', e);
			addresses = [];
		} finally {
			loading = false;
		}
	});
</script>

<div class="qs-backdrop" use:dismissible={{ onDismiss: onClose, escape: true }}>
	<div
		class="qs-dialog qs-elsewhere dialog-fit"
		role="dialog"
		aria-modal="true"
		aria-labelledby="qs-elsewhere-title"
		tabindex="-1"
		use:trapFocus={{ returnTo }}
	>
		<h2 class="qs-dialog-text" id="qs-elsewhere-title">{$m.qs_collect_elsewhere}</h2>
		<ol class="qs-elsewhere-steps">
			<li>{$m.qs_elsewhere_step_network}</li>
			<li>
				{$m.qs_elsewhere_step_open}
				{#if loading}
					<p class="qs-notice" role="status">{$m.qs_elsewhere_loading}</p>
				{:else if addresses.length === 0}
					<p class="qs-message" role="alert">{$m.qs_elsewhere_unavailable}</p>
				{:else}
					<ul class="qs-elsewhere-addresses">
						{#each addresses as address (address)}
							<li class="qs-elsewhere-address">{address}</li>
						{/each}
					</ul>
				{/if}
			</li>
			<li>{$m.qs_elsewhere_step_sign_in}</li>
			<li>{$m.qs_elsewhere_step_download}</li>
		</ol>
		<div class="qs-dialog-actions">
			<button class="btn btn-ghost" onclick={onClose}>{$m.common_close}</button>
		</div>
	</div>
</div>
