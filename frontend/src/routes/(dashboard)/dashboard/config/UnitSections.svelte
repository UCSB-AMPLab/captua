<script lang="ts">
	// The administrator's sections of Settings (/dashboard/config), under the
	// Unit group: This unit, with the unit's mode and projects setting
	// (NEH-311, NEH-313, UnitModeCard) and its version, time zone and kind of
	// camera (NEH-347, ThisUnitCard), the link to a Fisqua workspace (NEH-345,
	// FisquaLinkCard), the testing space (NEH-391, TestingSpaceCard), storage
	// (usage, primary path, external drive), the catalogue's off-site copy and its
	// settings (NEH-341, OffsiteSettingsCard), diagnostics, maintenance, and power. They act
	// on the appliance through the backend. The page renders this component
	// for administrators, for the testing role, which opens Power only, and
	// for the operator, which opens Storage (NEH-380) and Cameras, and for the
	// reviewer, which opens Cameras (NEH-252: the kind of camera, its controls
	// the administrator's only, CameraKindCard; the unit's exposure, NEH-346,
	// ExposureSetting, the administrator's only), with the section
	// to show; the content of each section is as it was when they all shared
	// one page. In Storage, everyone who opens it sees the usage figure, the
	// space Captua keeps for its own work, the offsite copy of the image files
	// with "Copy now" (NEH-359, OffsiteUploadNow) and the list of volumes that
	// can be freed (FreeableVolumes); the primary path and the drive controls (mount,
	// activate, revert to internal storage) only with `canManageDrives`, the
	// administrator, who also sees every person's uncollected quick-scan
	// pictures (NEH-354, QuickScanSessionsCard).
	//
	// This file holds the sections, the storage figures, diagnostics,
	// maintenance and power. The primary path and the external drive panel
	// are StorageDriveControls.svelte, with their state and requests in
	// storage-drives.svelte.ts, created here so that they outlast a change of
	// section.
	//
	// Version: 0.5.0

	import { untrack } from 'svelte';
	import { m, locale } from '$lib/i18n';
	import CatalogueBackupCard from './CatalogueBackupCard.svelte';
	import OffsiteSettingsCard from './OffsiteSettingsCard.svelte';
	import UnitModeCard from './UnitModeCard.svelte';
	import ThisUnitCard from './ThisUnitCard.svelte';
	import FisquaLinkCard from './FisquaLinkCard.svelte';
	import TestingSpaceCard from './TestingSpaceCard.svelte';
	import FreeableVolumes from './FreeableVolumes.svelte';
	import QuickScanSessionsCard from './QuickScanSessionsCard.svelte';
	import OffsiteUploadNow from './OffsiteUploadNow.svelte';
	import CameraKindCard from './CameraKindCard.svelte';
	import ColourCardSetting from './ColourCardSetting.svelte';
	import ExposureSetting from './ExposureSetting.svelte';
	import CameraKindDiagnostics from './CameraKindDiagnostics.svelte';
	import StorageDriveControls from './StorageDriveControls.svelte';
	import { StorageDrives } from './storage-drives.svelte';

	let {
		section,
		canManageDrives
	}: {
		/** The section to show: one of the ids under the Unit group (settings-sections.ts). */
		section: string;
		/** The storage path and the drive controls: the administrator only. */
		canManageDrives: boolean;
	} = $props();

	import { systemApi, camerasApi, type SystemLogEntry, type StorageInfo } from '$lib/api';
	// The overview's banner reads the figures the same way and uses the same threshold.
	import {
		reserveGB,
		storageSize,
		storageUsage,
		temporaryFullSize,
		STORAGE_ALERT_THRESHOLD
	} from '$lib/storage-usage';
	import { formatBytes } from '$lib/format-bytes';
	import { formatCount } from '$lib/format-count';
	import PowerControl from '$lib/components/PowerControl.svelte';
	import { describeLogEntry, formatLogTime, SYSTEM_LOG_LIMIT } from '$lib/system-log';

	let storageInfo = $state<StorageInfo | null>(null);
	let storageLoading = $state(true);

	// Null when the request failed or the backend reported no usable figures
	// (`available: false` comes with zeros): the row then shows a dash and the
	// bar is hidden, rather than a percentage the unit never reported.
	let usage = $derived(storageUsage(storageInfo));
	let fullSizeFiles = $derived(temporaryFullSize(storageInfo));
	let storagePrimaryPath = $derived(storageInfo?.projects_path ?? '…');

	let storageAlert = $derived(usage?.alert ?? false);

	// Green below 70%, warning from 70%, error from the alert threshold.
	let storageBarColor = $derived(
		(usage?.percent ?? 0) >= STORAGE_ALERT_THRESHOLD
			? 'var(--color-error)'
			: (usage?.percent ?? 0) >= 70
				? 'var(--color-warning)'
				: 'var(--color-primary)'
	);

	let flushingPreview = $state(false);
	let flushPreviewResult = $state<string | null>(null);
	let flushPreviewError = $state<string | null>(null);

	async function flushPreviewTmp() {
		flushingPreview = true;
		flushPreviewResult = null;
		flushPreviewError = null;
		try {
			const result = await camerasApi.flushPreviewTmp();
			const n = result.deleted;
			flushPreviewResult = n === 0 ? $m.config_tmp_none : $m.config_tmp_deleted(n);
			setTimeout(() => {
				flushPreviewResult = null;
			}, 5000);
		} catch (e: unknown) {
			flushPreviewError = (e instanceof Error ? e.message : null) || $m.config_err_clean;
		} finally {
			flushingPreview = false;
		}
	}

	// Power: the shutdown and reboot buttons below. The confirmation, the
	// request and the blocking state live in PowerControl, which the avatar
	// menu uses too; failures are shown inside the Power card.
	let power = $state<ReturnType<typeof PowerControl> | undefined>(undefined);
	let powerError = $state<string | null>(null);

	// Active camera backend (NEH-188), shown exactly as the backend reports it
	// ('picamera2', 'gphoto2', 'chdk'…): that identifier is what supporting a
	// unit in the field needs. It is neither translated nor given a trade name.
	let cameraBackend = $state<string | null>(null);

	// Each request is sent by the section that shows its result: storage by
	// Storage, the capture system by Diagnostics. The page keeps this component
	// mounted when the section changes. The storage figures are read each time
	// Storage is shown, so it shows what the unit holds now (NEH-380); the
	// capture system is read the first time Diagnostics is shown, and not again.
	let cameraRequested = false;

	// Each read of the figures takes the next number; an answer that is not the
	// latest request's is dropped, so an older answer that comes in last cannot
	// replace the figures read after a free or a change of drive.
	let storageLatest = 0;

	async function loadStorage() {
		const seq = ++storageLatest;
		try {
			const next = await systemApi.getStorage();
			if (seq === storageLatest) storageInfo = next;
		} catch {
			// No figures: the row shows a dash and the bar is hidden.
		} finally {
			if (seq === storageLatest) storageLoading = false;
		}
	}

	async function loadCameraBackend() {
		try {
			cameraBackend = (await camerasApi.getCapabilities()).backend;
		} catch {
			// With no capture backend available the row shows "not available".
		}
	}

	$effect(() => {
		if (section === 'storage') untrack(() => loadStorage());
		if (section === 'diagnostics' && !cameraRequested) {
			cameraRequested = true;
			loadCameraBackend();
		}
	});

	// The external drive panel's state and requests, kept while this component
	// is mounted (storage-drives.svelte.ts).
	const drives = new StorageDrives(loadStorage);

	let logsExpanded = $state(false);
	let logs = $state<SystemLogEntry[]>([]);
	let logsLoading = $state(false);
	let logsError = $state<string | null>(null);

	async function loadLogs() {
		logsLoading = true;
		logsError = null;
		try {
			logs = await systemApi.getLogs({ limit: SYSTEM_LOG_LIMIT });
		} catch {
			logsError = $m.config_err_logs;
		} finally {
			logsLoading = false;
		}
	}

	function toggleLogs() {
		logsExpanded = !logsExpanded;
		// Lazy-load on first open
		if (logsExpanded && logs.length === 0 && !logsLoading) loadLogs();
	}

	function levelColor(level: string): string {
		if (level === 'WARN') return 'var(--color-warning)';
		if (level === 'ERR') return 'var(--color-error)';
		return 'var(--color-success)';
	}
</script>

{#if section === 'unit-mode'}
	<!-- This unit comes first. The mode decides what leaves the unit and where
       its volumes come from (NEH-311); below it, the version, the time zone
       and the kind of camera (NEH-347). -->
	<div class="config-section s-routes-dashboard-config-unit-sections" id="unit-mode">
		<h2 class="section-title s-routes-dashboard-config-unit-sections">{$m.unit_section_title}</h2>
		<p class="section-desc s-routes-dashboard-config-unit-sections">{$m.unit_section_desc}</p>
		<UnitModeCard />
		<ThisUnitCard />
	</div>
{/if}

{#if section === 'fisqua-link'}
	<!-- Linking the unit to a Fisqua workspace by a code (NEH-345); after the
       mode, whose switch to Fisqua mode needs the link. -->
	<div class="config-section s-routes-dashboard-config-unit-sections" id="fisqua-link">
		<h2 class="section-title s-routes-dashboard-config-unit-sections">{$m.fisqua_link_title}</h2>
		<FisquaLinkCard />
	</div>
{/if}

{#if section === 'testing'}
	<!-- The testing space (NEH-391): the shared testing account and the term of
       its volumes; after the Fisqua link, before storage. -->
	<div class="config-section s-routes-dashboard-config-unit-sections" id="testing">
		<h2 class="section-title s-routes-dashboard-config-unit-sections">
			{$m.config_section_testing}
		</h2>
		<TestingSpaceCard />
	</div>
{/if}

{#if section === 'storage'}
	<div class="config-section s-routes-dashboard-config-unit-sections">
		<h2 class="section-title s-routes-dashboard-config-unit-sections">
			{$m.config_section_storage}
		</h2>
		<div class="config-card s-routes-dashboard-config-unit-sections">
			{#if storageAlert}
				<div class="storage-alert s-routes-dashboard-config-unit-sections">
					<svg
						class="s-routes-dashboard-config-unit-sections"
						width="16"
						height="16"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
						style="flex-shrink:0"
					>
						<path
							class="s-routes-dashboard-config-unit-sections"
							d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
						/>
						<line class="s-routes-dashboard-config-unit-sections" x1="12" y1="9" x2="12" y2="13" />
						<line
							class="s-routes-dashboard-config-unit-sections"
							x1="12"
							y1="17"
							x2="12.01"
							y2="17"
						/>
					</svg>
					<span class="s-routes-dashboard-config-unit-sections">
						{$m.config_storage_alert_pre}<strong class="s-routes-dashboard-config-unit-sections"
							>{usage?.percent}%</strong
						>{$m.config_storage_alert_post}
					</span>
				</div>
			{/if}

			<div class="config-row s-routes-dashboard-config-unit-sections">
				<div class="row-info s-routes-dashboard-config-unit-sections">
					<span class="row-label s-routes-dashboard-config-unit-sections"
						>{$m.config_storage_used}</span
					>
				</div>
				{#if storageLoading}
					<span class="row-value muted s-routes-dashboard-config-unit-sections"
						>{$m.common_loading_ellipsis}</span
					>
				{:else if usage}
					<span
						class="row-value s-routes-dashboard-config-unit-sections"
						class:alert-text={storageAlert}
						data-storage-used
					>
						{storageSize(usage.usedGB, $locale)} / {storageSize(usage.totalGB, $locale)}
					</span>
				{:else}
					<span class="row-value muted s-routes-dashboard-config-unit-sections" data-storage-used
						>—</span
					>
				{/if}
			</div>

			{#if usage}
				<div class="storage-bar-bg s-routes-dashboard-config-unit-sections">
					<div
						class="storage-bar-fill s-routes-dashboard-config-unit-sections"
						style="width: {usage.percent}%; background-color: {storageBarColor}"
					></div>
				</div>
				{#if usage.reserveBytes > 0}
					<p class="storage-reserve s-routes-dashboard-config-unit-sections">
						{$m.config_storage_reserve(reserveGB(usage.reserveBytes))}
					</p>
				{/if}
				{#if fullSizeFiles}
					<p class="storage-reserve s-routes-dashboard-config-unit-sections" data-storage-full-size>
						{$m.config_storage_temporary_full_size(
							formatCount(fullSizeFiles.files, $locale),
							formatBytes(fullSizeFiles.bytes, $locale)
						)}
					</p>
				{/if}
			{/if}

			<div class="section-divider s-routes-dashboard-config-unit-sections"></div>

			<!-- The offsite copy of the image files and "Copy now" (NEH-359). -->
			<OffsiteUploadNow />

			<div class="section-divider s-routes-dashboard-config-unit-sections"></div>

			<!-- The volumes that can be freed (NEH-380); after a free, the usage figure is read again. -->
			<FreeableVolumes onFreed={loadStorage} />

			{#if canManageDrives}
				<div class="section-divider s-routes-dashboard-config-unit-sections"></div>
				<!-- Every person's uncollected quick-scan pictures (NEH-354), the administrator's only;
				     after a deletion, the usage figure is read again. -->
				<QuickScanSessionsCard onRemoved={loadStorage} />
			{/if}

			{#if canManageDrives}
				<StorageDriveControls {drives} {storageInfo} {storagePrimaryPath} />
			{/if}
		</div>
	</div>
{/if}

{#if section === 'offsite-copy'}
	<!-- The catalogue's off-site copy: its settings, which an administrator
       brings from a USB stick or types (NEH-341), above the read-only status
       (NEH-266). The sidebar indicator links to #offsite-copy. -->
	<div class="config-section s-routes-dashboard-config-unit-sections" id="offsite-copy">
		<h2 class="section-title s-routes-dashboard-config-unit-sections">{$m.backup_section_title}</h2>
		<OffsiteSettingsCard />
		<CatalogueBackupCard />
	</div>
{/if}

{#if section === 'cameras'}
	<!-- The kind of camera the unit drives (NEH-252, NEH-348): every role but
       the testing account opens it; only the administrator gets the
       controls (CameraKindCard). -->
	<div class="config-section s-routes-dashboard-config-unit-sections" id="cameras">
		<h2 class="section-title s-routes-dashboard-config-unit-sections">
			{$m.config_section_cameras}
		</h2>
		<CameraKindCard />
		<!-- Whether operators are asked for colour card shots (NEH-340): the administrator's. -->
		<ColourCardSetting />
		<!-- The unit's exposure (NEH-346): the administrator's. -->
		<ExposureSetting />
	</div>
{/if}

{#if section === 'diagnostics'}
	<div class="config-section s-routes-dashboard-config-unit-sections">
		<h2 class="section-title s-routes-dashboard-config-unit-sections">
			{$m.config_section_diagnostics}
		</h2>
		<div class="config-card s-routes-dashboard-config-unit-sections">
			<div class="config-row s-routes-dashboard-config-unit-sections">
				<div class="row-info s-routes-dashboard-config-unit-sections">
					<span class="row-label s-routes-dashboard-config-unit-sections"
						>{$m.config_camera_backend}</span
					>
					<span class="row-desc s-routes-dashboard-config-unit-sections"
						>{$m.config_camera_backend_desc}</span
					>
				</div>
				<code class="inline-code s-routes-dashboard-config-unit-sections"
					>{cameraBackend ?? $m.config_camera_backend_unknown}</code
				>
			</div>

			<CameraKindDiagnostics />

			<div class="section-divider s-routes-dashboard-config-unit-sections"></div>

			<button
				class="config-row logs-expand-row s-routes-dashboard-config-unit-sections"
				onclick={toggleLogs}
			>
				<div class="row-info s-routes-dashboard-config-unit-sections">
					<span class="row-label s-routes-dashboard-config-unit-sections"
						>{$m.config_system_logs}</span
					>
					<span class="row-desc s-routes-dashboard-config-unit-sections"
						>{$m.config_system_logs_desc(SYSTEM_LOG_LIMIT)}</span
					>
				</div>
				<svg
					class="s-routes-dashboard-config-unit-sections"
					width="14"
					height="14"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					style="transform: rotate({logsExpanded
						? 180
						: 0}deg); transition: transform 0.3s ease; flex-shrink:0; color: var(--color-light-grey)"
				>
					<polyline class="s-routes-dashboard-config-unit-sections" points="6 9 12 15 18 9" />
				</svg>
			</button>

			{#if logsExpanded}
				<div class="section-divider s-routes-dashboard-config-unit-sections"></div>
				<div class="logs-panel-body s-routes-dashboard-config-unit-sections">
					{#if logsLoading}
						<p class="logs-status s-routes-dashboard-config-unit-sections">
							{$m.config_logs_loading}
						</p>
					{:else if logsError}
						<p class="logs-status logs-status-error s-routes-dashboard-config-unit-sections">
							{logsError}
						</p>
					{:else if logs.length === 0}
						<p class="logs-status s-routes-dashboard-config-unit-sections">
							{$m.config_logs_empty}
						</p>
					{:else}
						{#each logs as log (log.id)}
							{@const line = describeLogEntry(log, $m)}
							<div class="log-row s-routes-dashboard-config-unit-sections">
								<span class="log-time s-routes-dashboard-config-unit-sections"
									>{formatLogTime(log.created_at, $locale)}</span
								>
								<span
									class="log-level s-routes-dashboard-config-unit-sections"
									style="color:{levelColor(log.level)}">[{log.level}]</span
								>
								<span class="log-msg s-routes-dashboard-config-unit-sections">
									{line.text}{#if line.detail}{$m.log_detail_suffix(line.detail)}{/if}
								</span>
							</div>
						{/each}
					{/if}
				</div>
			{/if}
		</div>
	</div>
{/if}

{#if section === 'maintenance'}
	<div class="config-section s-routes-dashboard-config-unit-sections">
		<h2 class="section-title s-routes-dashboard-config-unit-sections">
			{$m.config_section_maintenance}
		</h2>
		<div class="config-card s-routes-dashboard-config-unit-sections">
			<div class="config-row s-routes-dashboard-config-unit-sections">
				<div class="row-info s-routes-dashboard-config-unit-sections">
					<span class="row-label s-routes-dashboard-config-unit-sections"
						>{$m.config_tmp_files}</span
					>
					<span class="row-desc s-routes-dashboard-config-unit-sections">
						{$m.config_tmp_files_desc_p1}<code
							class="inline-code s-routes-dashboard-config-unit-sections"
							>captua_preview_c*.jpg</code
						>{$m.config_tmp_files_desc_p2}<code
							class="inline-code s-routes-dashboard-config-unit-sections">/tmp</code
						>{$m.config_tmp_files_desc_p3}
					</span>
				</div>
				<button
					class="btn-flush s-routes-dashboard-config-unit-sections"
					onclick={flushPreviewTmp}
					disabled={flushingPreview}
				>
					{flushingPreview ? $m.config_cleaning : $m.config_clean_tmp}
				</button>
			</div>

			{#if flushPreviewResult || flushPreviewError}
				<div class="section-divider s-routes-dashboard-config-unit-sections"></div>
				<div class="flush-result-row s-routes-dashboard-config-unit-sections">
					{#if flushPreviewResult}
						<span class="flush-msg flush-msg-ok s-routes-dashboard-config-unit-sections"
							>{flushPreviewResult}</span
						>
					{:else if flushPreviewError}
						<span class="flush-msg flush-msg-err s-routes-dashboard-config-unit-sections"
							>{flushPreviewError}</span
						>
					{/if}
				</div>
			{/if}
		</div>
	</div>
{/if}

{#if section === 'power'}
	<div class="config-section s-routes-dashboard-config-unit-sections">
		<h2 class="section-title s-routes-dashboard-config-unit-sections">{$m.config_section_power}</h2>
		<div class="config-card s-routes-dashboard-config-unit-sections">
			<div class="config-row s-routes-dashboard-config-unit-sections">
				<div class="row-info s-routes-dashboard-config-unit-sections">
					<span class="row-label s-routes-dashboard-config-unit-sections"
						>{$m.config_shutdown_label}</span
					>
					<span class="row-desc s-routes-dashboard-config-unit-sections">
						{$m.config_shutdown_desc}
					</span>
				</div>
				<button
					class="btn-power btn-power-off s-routes-dashboard-config-unit-sections"
					onclick={() => power?.ask('poweroff')}
				>
					<svg
						class="s-routes-dashboard-config-unit-sections"
						width="15"
						height="15"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<path
							class="s-routes-dashboard-config-unit-sections"
							d="M18.36 6.64a9 9 0 1 1-12.73 0"
						/>
						<line class="s-routes-dashboard-config-unit-sections" x1="12" y1="2" x2="12" y2="12" />
					</svg>
					{$m.config_shutdown_btn}
				</button>
			</div>

			<div class="config-row s-routes-dashboard-config-unit-sections">
				<div class="row-info s-routes-dashboard-config-unit-sections">
					<span class="row-label s-routes-dashboard-config-unit-sections"
						>{$m.config_reboot_label}</span
					>
					<span class="row-desc s-routes-dashboard-config-unit-sections">
						{$m.config_reboot_desc}
					</span>
				</div>
				<button
					class="btn-power btn-power-reboot s-routes-dashboard-config-unit-sections"
					onclick={() => power?.ask('reboot')}
				>
					<svg
						class="s-routes-dashboard-config-unit-sections"
						width="15"
						height="15"
						viewBox="0 0 24 24"
						fill="none"
						stroke="currentColor"
						stroke-width="2"
					>
						<polyline class="s-routes-dashboard-config-unit-sections" points="23 4 23 10 17 10" />
						<path
							class="s-routes-dashboard-config-unit-sections"
							d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"
						/>
					</svg>
					{$m.config_reboot_btn}
				</button>
			</div>

			{#if powerError}
				<div class="section-divider s-routes-dashboard-config-unit-sections"></div>
				<div class="power-error-row s-routes-dashboard-config-unit-sections">
					<span class="flush-msg flush-msg-err s-routes-dashboard-config-unit-sections"
						>{powerError}</span
					>
				</div>
			{/if}
		</div>
	</div>
{/if}

<PowerControl bind:this={power} onError={(message) => (powerError = message)} />
