<script lang="ts">
	// Under the pictures of the quick scan screen, the earliest date Captua
	// can remove the quick-scan pictures nobody collects (NEH-354), worded as
	// "keeps them at least until": the backend counts the time it has kept
	// them, not dates of the unit's clock, so a unit switched off for a while
	// keeps them longer. Before a download: 7 days of kept time after the last
	// picture, with a line saying that a download leaves 24 hours to confirm.
	// After a download that was not confirmed: 24 hours after it. The backend gives the date (`expires_at`, UTC), which of the
	// two applies (`expires_after`) and the unit's time zone (`time_zone`);
	// the date is shown in that zone with no zone name (unitDate), so it reads
	// as the time on the unit's clock whatever the person's device is set to.
	//
	// Version: 0.5.0

	import type { QuickScanSession } from '$lib/api';
	import { m, locale } from '$lib/i18n';
	import { unitDate } from '$lib/quick-scan';

	let { session }: { session: QuickScanSession } = $props();

	let date = $derived(unitDate(session.expires_at, session.time_zone, $locale));
</script>

<div class="qs-expiry" data-qs-expiry>
	{#if session.expires_after === 'download'}
		<p>{$m.qs_expires_download(date)}</p>
	{:else}
		<p>{$m.qs_expires(date)}</p>
		<p class="qs-expiry-note">{$m.qs_expires_note}</p>
	{/if}
</div>
