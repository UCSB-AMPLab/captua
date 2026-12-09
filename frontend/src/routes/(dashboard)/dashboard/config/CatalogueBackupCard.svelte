<script lang="ts">
	// Settings → Offsite copy (NEH-266). Read-only: the destination is
	// set when the appliance is installed, and nothing here changes it.
	//
	// Shows the one box that matches the state classifySnapshot gives for the
	// latest answer of GET /system/catalogue-backup at the current time, or
	// "could not check" when the request failed, timed out or could not be
	// refreshed, never a guessed state (NEH-138).
	//
	// Version: 0.5.0
	import { m, locale } from '$lib/i18n';
	import { catalogueBackupNow } from '$lib/stores/catalogueBackup';
	import {
		classifySnapshot,
		dayRelation,
		formatBackupDate,
		formatBackupTime,
		type BackupLevel,
		MAX_ANSWER_AGE_MS
	} from '$lib/catalogue-backup';
	import { unitOffsiteView } from '$lib/offsite-state';
	import { unitFisquaView } from '$lib/fisqua-state';

	type View = {
		level: BackupLevel;
		headline: string;
		retry: boolean;
		object: string | null;
	};

	let view = $derived.by((): View | null => {
		const { snapshot, now: nowMs } = $catalogueBackupNow;
		const result = classifySnapshot(snapshot, nowMs);
		if (!result) return null;
		const { level, verifiedAt } = result;
		const none = { retry: false, object: null };
		if (level === 'off') return { level, headline: $m.backup_cfg_off, ...none };
		if (level === 'local') return { level, headline: $m.backup_cfg_local, ...none };
		if (level === 'unknown' || snapshot.kind !== 'loaded')
			return { level: 'unknown', headline: $m.backup_cfg_unknown, ...none };
		if (!verifiedAt) return { level, headline: $m.backup_cfg_never, ...none, retry: true };

		const now = new Date(nowMs);
		const day = dayRelation(verifiedAt, now);
		const date = formatBackupDate(verifiedAt, now, $locale);
		const object = snapshot.status.object;
		if (level === 'current') {
			return {
				level,
				headline: $m.backup_cfg_current(day, date, formatBackupTime(verifiedAt, $locale)),
				retry: false,
				object
			};
		}
		return { level, headline: $m.backup_cfg_stale(day, date), retry: true, object };
	});

	// The image files (NEH-248): the unit's totals, from `images` on the same
	// answer. Shown only while that answer is fresh enough to classify.
	let unitView = $derived.by(() => {
		const { snapshot, now: nowMs } = $catalogueBackupNow;
		if (snapshot.kind !== 'loaded' || nowMs - snapshot.receivedAt > MAX_ANSWER_AGE_MS) return null;
		return unitOffsiteView(snapshot.status.images, new Date(nowMs), $locale, $m);
	});

	// Delivery to Fisqua: `fisqua` on the same answer, under the same freshness rule.
	let fisquaView = $derived.by(() => {
		const { snapshot, now: nowMs } = $catalogueBackupNow;
		if (snapshot.kind !== 'loaded' || nowMs - snapshot.receivedAt > MAX_ANSWER_AGE_MS) return null;
		return unitFisquaView(snapshot.status.fisqua, $m);
	});
</script>

<div class="backup-card s-routes-dashboard-config-catalogue-backup-card">
	{#if view?.level === 'local'}
		<!-- Scanner only mode (NEH-319): no daily copy to describe, only what the catalogue is. -->
		<p class="desc s-routes-dashboard-config-catalogue-backup-card">
			{$m.backup_section_catalogue}
		</p>
	{:else}
		<p class="desc s-routes-dashboard-config-catalogue-backup-card">
			{$m.backup_section_desc}
			{$m.backup_section_catalogue}
			{$m.backup_section_scope}
		</p>
	{/if}

	{#if view === null}
		<p class="muted s-routes-dashboard-config-catalogue-backup-card">
			{$m.common_loading_ellipsis}
		</p>
	{:else}
		<div
			class="state level-{view.level} s-routes-dashboard-config-catalogue-backup-card"
			data-level={view.level}
		>
			<svg
				class="state-icon s-routes-dashboard-config-catalogue-backup-card"
				width="20"
				height="20"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width={view.level === 'current' ? 2.5 : 2.2}
				aria-hidden="true"
			>
				{#if view.level === 'current'}
					<path class="s-routes-dashboard-config-catalogue-backup-card" d="M20 6 9 17l-5-5" />
				{:else if view.level === 'late'}
					<circle
						class="s-routes-dashboard-config-catalogue-backup-card"
						cx="12"
						cy="12"
						r="9"
					/><path class="s-routes-dashboard-config-catalogue-backup-card" d="M12 7v5l3 2" />
				{:else if view.level === 'overdue'}
					<circle
						class="s-routes-dashboard-config-catalogue-backup-card"
						cx="12"
						cy="12"
						r="9"
					/><path class="s-routes-dashboard-config-catalogue-backup-card" d="M12 8v4M12 16h.01" />
				{:else if view.level === 'off'}
					<circle
						class="s-routes-dashboard-config-catalogue-backup-card"
						cx="12"
						cy="12"
						r="9"
					/><path class="s-routes-dashboard-config-catalogue-backup-card" d="M8 12h8" />
				{:else if view.level === 'local'}
					<rect
						class="s-routes-dashboard-config-catalogue-backup-card"
						x="4"
						y="5"
						width="16"
						height="11"
						rx="2"
					/><path class="s-routes-dashboard-config-catalogue-backup-card" d="M9 20h6M12 16v4" />
				{:else}
					<circle
						class="s-routes-dashboard-config-catalogue-backup-card"
						cx="12"
						cy="12"
						r="9"
					/><path
						class="s-routes-dashboard-config-catalogue-backup-card"
						d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6M12 17h.01"
					/>
				{/if}
			</svg>
			<div class="state-body s-routes-dashboard-config-catalogue-backup-card">
				<p class="headline s-routes-dashboard-config-catalogue-backup-card">{view.headline}</p>
				{#if view.retry}
					<p class="retry s-routes-dashboard-config-catalogue-backup-card">{$m.backup_cfg_retry}</p>
				{/if}
				{#if view.object}
					<p class="fact s-routes-dashboard-config-catalogue-backup-card">
						<span class="fact-label s-routes-dashboard-config-catalogue-backup-card"
							>{$m.backup_cfg_last_file}</span
						>
						· {view.object}
					</p>
				{/if}
			</div>
		</div>
	{/if}

	{#if unitView}
		<div
			class="offsite-unit level-{unitView.level} s-routes-dashboard-config-catalogue-backup-card"
			data-level={unitView.level}
		>
			<p class="offsite-unit-title s-routes-dashboard-config-catalogue-backup-card">
				{$m.offsite_unit_title}
			</p>
			{#each unitView.lines as line, i (i)}
				<p class="offsite-unit-line s-routes-dashboard-config-catalogue-backup-card">{line}</p>
			{/each}
		</div>
	{/if}

	{#if fisquaView}
		<div
			class="offsite-unit level-{fisquaView.level} s-routes-dashboard-config-catalogue-backup-card"
			data-level={fisquaView.level}
			data-fisqua-unit
		>
			<p class="offsite-unit-title s-routes-dashboard-config-catalogue-backup-card">
				{$m.fisqua_unit_title}
			</p>
			{#each fisquaView.lines as line, i (i)}
				<p class="offsite-unit-line s-routes-dashboard-config-catalogue-backup-card">{line}</p>
			{/each}
			{#if fisquaView.warning}
				<p class="offsite-unit-warning s-routes-dashboard-config-catalogue-backup-card">
					{fisquaView.warning}
				</p>
			{/if}
		</div>
	{/if}

	<p class="locked s-routes-dashboard-config-catalogue-backup-card">
		<svg
			class="s-routes-dashboard-config-catalogue-backup-card"
			width="16"
			height="16"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
			aria-hidden="true"
		>
			<rect
				class="s-routes-dashboard-config-catalogue-backup-card"
				x="5"
				y="11"
				width="14"
				height="10"
				rx="2"
			/><path class="s-routes-dashboard-config-catalogue-backup-card" d="M8 11V7a4 4 0 0 1 8 0v4" />
		</svg>
		{$m.backup_cfg_locked}
	</p>
</div>
