<script lang="ts">
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import BugReportPanel from './BugReportPanel.svelte';

	let { expanded = false }: { expanded?: boolean } = $props();
	let open = $state(false);
</script>

<button
	class="bug-btn s-lib-bug-report-bug-report-button"
	onclick={() => (open = true)}
	title={$m.bug_report_button}
	aria-label={$m.bug_report_button}
>
	<span class="material-symbols-outlined icon-sm s-lib-bug-report-bug-report-button"
		>bug_report</span
	>
	{#if expanded}<span class="bug-btn-label s-lib-bug-report-bug-report-button"
			>{$m.bug_report_button}</span
		>{/if}
</button>

{#if open}
	<BugReportPanel onClose={() => (open = false)} />
{/if}
