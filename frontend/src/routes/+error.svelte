<script lang="ts">
	// Version: 0.5.0

	import { page } from '$app/stores';
	import { m } from '$lib/i18n';
	import BugReportPanel from '$lib/bug-report/BugReportPanel.svelte';

	let open = $state(false);
</script>

<div class="crash s-routes-error">
	<span class="material-symbols-outlined crash-icon s-routes-error">error</span>
	<h1 class="crash-title s-routes-error">{$m.bug_crash_title}</h1>
	<p class="crash-status s-routes-error">
		{$page.status}{$page.error?.message ? ` — ${$page.error.message}` : ''}
	</p>
	<p class="crash-desc s-routes-error">{$m.bug_crash_desc}</p>
	<div class="crash-actions s-routes-error">
		<a class="btn-secondary s-routes-error" href="/dashboard">{$m.nav_overview}</a>
		<button class="btn-primary s-routes-error" onclick={() => (open = true)}>
			<span class="material-symbols-outlined icon-sm s-routes-error">bug_report</span>
			{$m.bug_report_this}
		</button>
	</div>
</div>

{#if open}
	<BugReportPanel onClose={() => (open = false)} />
{/if}
