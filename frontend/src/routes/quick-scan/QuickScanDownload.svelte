<script lang="ts">
	// The collection of quick-scan pictures by download (NEH-354): the link to
	// the ZIP, and, once the backend has recorded a complete download, the
	// question whether the ZIP opened with every picture. "Yes, remove them
	// from the unit" confirms it (POST .../collected, through `onConfirm`);
	// "Download again" is the same link. The backend cannot know that the
	// browser saved the file, so the pictures are removed only on that
	// confirmation. The screen reads the session again after a click on the
	// link (`onDownload`) until the download is recorded.
	// While `busy` (a removal or a capture of this page is pending) the
	// download, Download again and the confirmation are disabled buttons, so
	// no removal is asked for while a picture is being taken.
	// Without `offerDownload` (the unit's own screen, where a download would be
	// saved on the unit) no link is shown: only the confirmation of a download
	// made on another device, without Download again.
	//
	// Version: 0.5.0

	import { quickScanApi, type QuickScanSession } from '$lib/api';
	import { m } from '$lib/i18n';
	import type { CollectStep } from '$lib/quick-scan';

	let {
		session,
		step,
		busy,
		offerDownload = true,
		onDownload,
		onConfirm
	}: {
		session: QuickScanSession;
		step: CollectStep;
		busy: boolean;
		offerDownload?: boolean;
		onDownload: () => void;
		onConfirm: () => void;
	} = $props();

	let href = $derived(quickScanApi.downloadUrl(session.id));
</script>

<div class="qs-collect">
	{#if step === 'confirm'}
		<p class="qs-collect-question" role="status">{$m.qs_confirm_question(session.count)}</p>
		<div class="qs-collect-actions">
			<button class="btn btn-primary" onclick={onConfirm} disabled={busy}>
				{$m.qs_confirm_yes(session.count)}
			</button>
			{#if !offerDownload}
				<!-- No download on the unit's own screen. -->
			{:else if busy}
				<button class="btn btn-ghost" disabled>{$m.qs_download_again}</button>
			{:else}
				<a class="btn btn-ghost" {href} download onclick={onDownload}>{$m.qs_download_again}</a>
			{/if}
		</div>
	{:else if !offerDownload}
		<!-- No download on the unit's own screen. -->
	{:else if busy}
		<button class="btn btn-primary" disabled>{$m.qs_download}</button>
	{:else}
		<a class="btn btn-primary" {href} download onclick={onDownload}>{$m.qs_download}</a>
	{/if}
</div>
