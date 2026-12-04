<script lang="ts">
	// Settings > Storage (NEH-359): the offsite copy of the image files, with
	// its status and "Copy now". Captua copies the image files on a schedule
	// (CAPTUA_OFFSITE_BACKUP_INTERVAL, 30 minutes by default); "Copy now" asks
	// the backend to run that schedule's next pass at once
	// (POST /system/offsite/upload-run). The section is open to the
	// administrator and the operator, and so is the route.
	//
	// The status is `images` of GET /system/catalogue-backup, the shared poll
	// (catalogueBackupNow), shown as the Offsite copy section shows it
	// (unitOffsiteView). The button is off while that answer says a pass is
	// running (`running`), while the hold is in place, and when the unit's
	// mode or its configuration copies nothing offsite; a line says why. A
	// refusal from the backend (409, with a code) is shown in place of the
	// result, in the interface language.
	//
	// Version: 0.4.1
	import { m, locale } from '$lib/i18n';
	import { ApiError, systemApi } from '$lib/api';
	import { catalogueBackupNow } from '$lib/stores/catalogueBackup';
	import { MAX_ANSWER_AGE_MS } from '$lib/catalogue-backup';
	import { unitOffsiteView, unitUploadState } from '$lib/offsite-state';

	let images = $derived.by(() => {
		const { snapshot, now } = $catalogueBackupNow;
		if (snapshot.kind !== 'loaded' || now - snapshot.receivedAt > MAX_ANSWER_AGE_MS) return null;
		return snapshot.status.images ?? null;
	});
	let view = $derived(
		images ? unitOffsiteView(images, new Date($catalogueBackupNow.now), $locale, $m) : null
	);
	let uploadState = $derived(unitUploadState(images));
	let running = $derived(images?.running === true);
	let held = $derived(images?.held === true);

	let requesting = $state(false);
	let outcome = $state<{ kind: 'started' | 'refused'; text: string } | null>(null);

	let canStart = $derived(uploadState === 'on' && !running && !held && !requesting);

	const REFUSALS: Record<string, () => string> = {
		upload_running: () => $m.config_upload_now_running,
		off_in_this_mode: () => $m.offsite_unit_mode_off,
		offsite_held: () => $m.config_upload_now_held,
		offsite_not_configured: () => $m.offsite_unit_off,
		upload_not_scheduled: () => $m.config_upload_now_not_scheduled
	};

	function refusalText(e: unknown): string {
		if (e instanceof ApiError && e.status === 409) {
			const detail = e.detail;
			const code =
				typeof detail === 'object' && detail !== null ? (detail as { code?: unknown }).code : null;
			if (typeof code === 'string' && REFUSALS[code]) return REFUSALS[code]();
		}
		return $m.config_upload_now_error;
	}

	async function start() {
		requesting = true;
		outcome = null;
		try {
			await systemApi.startOffsiteUpload();
			outcome = { kind: 'started', text: $m.config_upload_now_started };
		} catch (e) {
			outcome = { kind: 'refused', text: refusalText(e) };
		} finally {
			requesting = false;
		}
	}
</script>

<div class="upload-now" data-offsite-upload-now>
	<div class="row">
		<div class="row-info">
			<span class="row-label">{$m.config_upload_now_title}</span>
			<span class="row-desc">{$m.config_upload_now_desc}</span>
		</div>
		<button class="btn-upload-now" type="button" onclick={start} disabled={!canStart}>
			{$m.config_upload_now_button}
		</button>
	</div>
	{#if view}
		<div class="status">
			{#each view.lines as line, i (i)}
				<p class="status-line">{line}</p>
			{/each}
			{#if running}
				<p class="status-line status-running">{$m.config_upload_now_running}</p>
			{:else if held}
				<p class="status-line">{$m.config_upload_now_held}</p>
			{/if}
		</div>
	{/if}
	{#if outcome?.kind === 'started' && !running}
		<p class="outcome" role="status">{outcome.text}</p>
	{:else if outcome?.kind === 'refused'}
		<p class="outcome outcome-refused" role="alert">{outcome.text}</p>
	{/if}
</div>

<style>
	.upload-now {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 16px;
	}
	.row-info {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.row-label {
		font-weight: var(--fw-medium);
		color: var(--color-light);
	}
	.row-desc {
		font-size: var(--text-sm);
		line-height: 1.4;
		color: var(--color-light-grey);
		max-width: 68ch;
	}
	.btn-upload-now {
		flex-shrink: 0;
		padding: 6px 14px;
		border-radius: var(--radius-md);
		border: 1px solid var(--border-color);
		background-color: var(--color-surface-alt);
		color: var(--color-light);
		font-size: var(--text-sm);
		cursor: pointer;
	}
	.btn-upload-now:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}
	.status {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	.status-line,
	.outcome {
		margin: 0;
		font-size: var(--text-sm);
		line-height: 1.4;
		color: var(--color-light-grey);
	}
	.status-running {
		color: var(--color-light);
	}
	.outcome-refused {
		color: var(--color-error);
	}
</style>
