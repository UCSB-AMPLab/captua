<script lang="ts">
	// Every person's uncollected quick-scan pictures, in Settings > Storage
	// (NEH-354), for the administrator. GET /quick-scan/sessions answers each
	// session on the unit with its owner's username (kept when the account
	// was deleted, then shown as such), the number of pictures, their size,
	// whether a download is waiting for its confirmation, and the date until
	// which Captua keeps them; the totals are the space quick scans take on
	// the unit. Dates are shown in the unit's time zone (unitDate).
	//
	// Open reads the session (GET .../admin, which the backend writes to the
	// system log, once per opening) and shows its thumbnails; each opens its
	// picture in a new tab (each full picture read is logged too), and
	// Download (ZIP) gives a copy of them all, which changes nothing on the
	// session. Nothing else is offered on another person's pictures: Delete
	// removes the whole session after a confirmation, refused while a capture
	// is in flight. A
	// person whose account is deactivated or whose role is now Reviewer
	// cannot reach their own pictures; the intro says this is where they are
	// recovered or removed. After a deletion the list is read again and
	// `onRemoved` asks the section to read the usage figure again.
	// When the backend refuses Open because it could not write the reading to
	// the system log (500 `quick_scan_log_failed`), the card says so. The ZIP
	// and the full pictures are plain links opened by the browser, so such a
	// refusal shows there as the backend's error body.
	//
	// Version: 0.5.0

	import { onMount } from 'svelte';
	import {
		quickScanAdminApi,
		type QuickScanAdminSession,
		type QuickScanSessionList,
		type QuickScanSessionRow
	} from '$lib/api';
	import { m, locale } from '$lib/i18n';
	import { quickScanErrorText, unitDate } from '$lib/quick-scan';
	import { dismissible, trapFocus } from '$lib/dialog';

	let { onRemoved }: { onRemoved: () => void } = $props();

	let listed = $state<QuickScanSessionList | null>(null);
	let failed = $state(false);
	let loading = $state(true);
	let opened = $state<QuickScanAdminSession | null>(null);
	let openError = $state('');
	let deleting = $state<QuickScanSessionRow | null>(null);
	let deleteError = $state('');
	let busy = $state(false);
	let opener: HTMLElement | null = null;
	let latest = 0;

	async function load() {
		const seq = ++latest;
		try {
			const next = await quickScanAdminApi.list();
			if (seq !== latest) return;
			listed = next;
			failed = false;
		} catch {
			if (seq !== latest) return;
			listed = null;
			failed = true;
		} finally {
			if (seq === latest) loading = false;
		}
	}

	onMount(load);

	function ownerName(row: { owner_id: number | null; owner_username: string }): string {
		return row.owner_id === null
			? $m.qs_admin_owner_deleted(row.owner_username)
			: row.owner_username;
	}

	async function openSession(row: QuickScanSessionRow, event: MouseEvent) {
		opener = event.currentTarget as HTMLElement;
		openError = '';
		busy = true;
		try {
			opened = await quickScanAdminApi.open(row.id);
		} catch (e) {
			console.error('[QuickScanSessions] Error opening a session:', e);
			// A reading whose log line could not be written says so; any other failure, the generic line.
			const text = quickScanErrorText(e, $m);
			openError = text === $m.qs_err_other ? $m.qs_admin_open_error : text;
		} finally {
			busy = false;
		}
	}

	function askDelete(row: QuickScanSessionRow, event: MouseEvent) {
		opener = event.currentTarget as HTMLElement;
		deleteError = '';
		deleting = row;
	}

	async function confirmDelete() {
		if (!deleting) return;
		busy = true;
		deleteError = '';
		try {
			await quickScanAdminApi.remove(deleting.id);
			deleting = null;
			opener = null;
			await load();
			onRemoved();
		} catch (e) {
			console.error('[QuickScanSessions] Error deleting a session:', e);
			deleteError = quickScanErrorText(e, $m);
		} finally {
			busy = false;
		}
	}
</script>

<div class="qs-admin" data-qs-admin>
	<div class="qs-admin-head">
		<span class="qs-admin-title">{$m.qs_admin_title}</span>
		<span class="qs-admin-desc">{$m.qs_admin_intro}</span>
	</div>

	{#if loading}
		<p class="qs-admin-status">{$m.common_loading_ellipsis}</p>
	{:else if failed || !listed}
		<p class="qs-admin-status qs-admin-status-error" role="alert">{$m.qs_admin_error}</p>
	{:else if listed.sessions.length === 0}
		<p class="qs-admin-status">{$m.qs_admin_empty}</p>
	{:else}
		<p class="qs-admin-status" data-qs-admin-total>
			{$m.qs_count(listed.count)} · {$m.qs_size(listed.bytes)}
		</p>
		{#if openError}
			<p class="qs-admin-status qs-admin-status-error" role="alert">{openError}</p>
		{/if}
		<ul class="qs-admin-list">
			{#each listed.sessions as row (row.id)}
				<li class="qs-admin-row" data-qs-admin-row>
					<div class="qs-admin-info">
						<span class="qs-admin-owner">{ownerName(row)}</span>
						<span class="qs-admin-figures">
							{$m.qs_count(row.count)} · {$m.qs_size(row.bytes)}
						</span>
						{#if row.state === 'removing'}
							<span class="qs-admin-figures">{$m.qs_admin_removing}</span>
						{:else}
							<span class="qs-admin-figures" data-qs-admin-kept>
								{$m.qs_admin_kept_until(unitDate(row.expires_at, row.time_zone, $locale))}
								{#if row.expires_after === 'download'}
									· {$m.qs_admin_downloaded}
								{/if}
							</span>
						{/if}
					</div>
					<button
						type="button"
						class="btn btn-ghost"
						disabled={busy || row.state !== 'open'}
						onclick={(e) => openSession(row, e)}>{$m.qs_admin_open}</button
					>
					<button
						type="button"
						class="btn btn-ghost"
						disabled={busy || row.state !== 'open'}
						onclick={(e) => askDelete(row, e)}>{$m.common_delete}</button
					>
				</li>
			{/each}
		</ul>
	{/if}
</div>

{#if opened}
	<div class="qs-backdrop" use:dismissible={{ onDismiss: () => (opened = null), escape: true }}>
		<div
			class="qs-dialog qs-dialog-picture dialog-fit"
			role="dialog"
			aria-modal="true"
			aria-labelledby="qs-admin-pictures-title"
			tabindex="-1"
			use:trapFocus={{ returnTo: () => opener }}
		>
			<p class="qs-dialog-text" id="qs-admin-pictures-title">
				{$m.qs_admin_pictures_of(ownerName(opened))} · {$m.qs_count(opened.count)}
			</p>
			<ol class="qs-strip qs-admin-strip">
				{#each opened.images as image, n (image.seq)}
					<li class="qs-thumb">
						<a
							class="qs-thumb-open"
							href={quickScanAdminApi.fileUrl(opened.id, image.seq)}
							target="_blank"
							rel="noopener"
							aria-label={$m.qs_admin_open_picture(n + 1)}
						>
							{#if image.has_thumbnail}
								<img
									src={quickScanAdminApi.thumbnailUrl(opened.id, image.seq)}
									alt={$m.qs_picture_alt(n + 1)}
								/>
							{:else}
								<span>{$m.qs_picture_alt(n + 1)}</span>
							{/if}
						</a>
					</li>
				{/each}
			</ol>
			<div class="qs-dialog-actions">
				<a
					class="btn btn-primary"
					href={quickScanAdminApi.downloadUrl(opened.id)}
					download
					data-qs-admin-download>{$m.qs_download}</a
				>
				<button class="btn btn-ghost" onclick={() => (opened = null)}>{$m.common_close}</button>
			</div>
		</div>
	</div>
{/if}

{#if deleting}
	<div
		class="qs-backdrop"
		use:dismissible={{ onDismiss: () => (deleting = null), escape: !busy, backdrop: !busy }}
	>
		<div
			class="qs-dialog dialog-fit"
			role="dialog"
			aria-modal="true"
			aria-labelledby="qs-admin-delete-question"
			tabindex="-1"
			use:trapFocus={{ returnTo: () => opener }}
		>
			<p class="qs-dialog-text" id="qs-admin-delete-question">
				{$m.qs_admin_delete_question(ownerName(deleting), deleting.count)}
			</p>
			{#if deleteError}
				<p class="qs-message" role="alert">{deleteError}</p>
			{/if}
			<div class="qs-dialog-actions">
				<button class="btn btn-ghost" onclick={() => (deleting = null)} disabled={busy}>
					{$m.common_cancel}
				</button>
				<button class="btn btn-primary" onclick={confirmDelete} disabled={busy}>
					{$m.common_delete}
				</button>
			</div>
		</div>
	</div>
{/if}
