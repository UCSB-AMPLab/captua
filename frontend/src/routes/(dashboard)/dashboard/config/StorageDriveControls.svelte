<script lang="ts">
	// Settings > Storage's controls for the administrator (`canManageDrives`):
	// the primary storage path, with a badge when it is on an external drive
	// and a warning when the drive set for it cannot be used, and the
	// experimental external drive panel: the unit's partitions, each to mount,
	// activate or unmount, and the way back to internal storage. The panel's
	// state and requests are a StorageDrives (storage-drives.svelte.ts) that
	// UnitSections owns; this component keeps UnitSections' classes.
	//
	// Version: 0.5.0

	import { m } from '$lib/i18n';
	import type { StorageInfo } from '$lib/api';
	import type { StorageDrives } from './storage-drives.svelte';

	let {
		drives,
		storageInfo,
		storagePrimaryPath
	}: {
		drives: StorageDrives;
		storageInfo: StorageInfo | null;
		storagePrimaryPath: string;
	} = $props();
</script>

<div class="section-divider s-routes-dashboard-config-unit-sections"></div>

<div class="config-row s-routes-dashboard-config-unit-sections">
	<div class="row-info s-routes-dashboard-config-unit-sections">
		<span class="row-label s-routes-dashboard-config-unit-sections"
			>{$m.config_storage_primary}</span
		>
		<span class="row-desc s-routes-dashboard-config-unit-sections">
			{$m.config_storage_primary_desc}
			{#if storageInfo?.is_override}
				<span class="storage-override-badge s-routes-dashboard-config-unit-sections"
					>{$m.config_badge_external}</span
				>
			{/if}
		</span>
	</div>
	<span class="row-value muted s-routes-dashboard-config-unit-sections">{storagePrimaryPath}</span>
</div>

{#if storageInfo?.override_invalid}
	<div
		class="storage-override-banner storage-override-warning s-routes-dashboard-config-unit-sections"
	>
		<svg
			class="s-routes-dashboard-config-unit-sections"
			width="14"
			height="14"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			stroke-width="2"
			style="flex-shrink:0"
		>
			<path
				class="s-routes-dashboard-config-unit-sections"
				d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
			/>
			<line class="s-routes-dashboard-config-unit-sections" x1="12" y1="9" x2="12" y2="13" />
			<line class="s-routes-dashboard-config-unit-sections" x1="12" y1="17" x2="12.01" y2="17" />
		</svg>
		<span class="s-routes-dashboard-config-unit-sections">{$m.config_storage_override_invalid}</span
		>
	</div>
{/if}

<div class="section-divider s-routes-dashboard-config-unit-sections"></div>

<button
	class="config-row logs-expand-row s-routes-dashboard-config-unit-sections"
	onclick={drives.toggleDevices}
>
	<div class="row-info s-routes-dashboard-config-unit-sections">
		<span class="row-label s-routes-dashboard-config-unit-sections"
			>{$m.config_storage_device}
			<span class="badge-experimental s-routes-dashboard-config-unit-sections"
				>{$m.config_badge_experimental}</span
			></span
		>
		<span class="row-desc s-routes-dashboard-config-unit-sections"
			>{$m.config_storage_device_desc}</span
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
		style="transform: rotate({drives.devicesExpanded
			? 180
			: 0}deg); transition: transform 0.3s ease; flex-shrink:0; color: var(--color-light-grey)"
	>
		<polyline class="s-routes-dashboard-config-unit-sections" points="6 9 12 15 18 9" />
	</svg>
</button>

{#if drives.devicesExpanded}
	<div class="section-divider s-routes-dashboard-config-unit-sections"></div>
	<div class="devices-panel s-routes-dashboard-config-unit-sections">
		{#if storageInfo?.is_override}
			<div class="storage-override-banner s-routes-dashboard-config-unit-sections">
				<svg
					class="s-routes-dashboard-config-unit-sections"
					width="14"
					height="14"
					viewBox="0 0 24 24"
					fill="none"
					stroke="currentColor"
					stroke-width="2"
					style="flex-shrink:0"
				>
					<path
						class="s-routes-dashboard-config-unit-sections"
						d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"
					/>
				</svg>
				<span class="s-routes-dashboard-config-unit-sections"
					>{$m.config_external_active_pre}<strong class="s-routes-dashboard-config-unit-sections"
						>{storagePrimaryPath}</strong
					>.</span
				>
				<button
					class="btn-reset-storage s-routes-dashboard-config-unit-sections"
					onclick={drives.resetStorage}
					disabled={drives.resettingStorage}
				>
					{drives.resettingStorage ? $m.config_restore_progress : $m.config_restore_default}
				</button>
			</div>
		{/if}

		<div class="devices-notice devices-notice-warning s-routes-dashboard-config-unit-sections">
			<svg
				class="s-routes-dashboard-config-unit-sections"
				width="13"
				height="13"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
				style="flex-shrink:0; margin-top:1px"
			>
				<path
					class="s-routes-dashboard-config-unit-sections"
					d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"
				/>
				<line class="s-routes-dashboard-config-unit-sections" x1="12" y1="9" x2="12" y2="13" />
				<line class="s-routes-dashboard-config-unit-sections" x1="12" y1="17" x2="12.01" y2="17" />
			</svg>
			<span class="s-routes-dashboard-config-unit-sections"
				><strong class="s-routes-dashboard-config-unit-sections"
					>{$m.config_experimental_lead}</strong
				>
				{$m.config_experimental_body}</span
			>
		</div>

		<div class="devices-notice s-routes-dashboard-config-unit-sections">
			<svg
				class="s-routes-dashboard-config-unit-sections"
				width="13"
				height="13"
				viewBox="0 0 24 24"
				fill="none"
				stroke="currentColor"
				stroke-width="2"
				style="flex-shrink:0; margin-top:1px"
			>
				<circle class="s-routes-dashboard-config-unit-sections" cx="12" cy="12" r="10" />
				<line class="s-routes-dashboard-config-unit-sections" x1="12" y1="8" x2="12" y2="12" />
				<line class="s-routes-dashboard-config-unit-sections" x1="12" y1="16" x2="12.01" y2="16" />
			</svg>
			<span class="s-routes-dashboard-config-unit-sections">{$m.config_new_projects_note}</span>
		</div>

		{#if drives.storageOpError}
			<div class="devices-op-msg devices-op-error s-routes-dashboard-config-unit-sections">
				{drives.storageOpError}
			</div>
		{/if}
		{#if drives.storageOpSuccess}
			<div class="devices-op-msg devices-op-success s-routes-dashboard-config-unit-sections">
				{drives.storageOpSuccess}
			</div>
		{/if}

		{#if drives.devicesLoading}
			<p class="logs-status s-routes-dashboard-config-unit-sections">
				{$m.config_detecting_devices}
			</p>
		{:else if drives.devicesError}
			<p class="logs-status logs-status-error s-routes-dashboard-config-unit-sections">
				{drives.devicesError}
			</p>
		{:else if drives.devices.length === 0}
			<p class="logs-status s-routes-dashboard-config-unit-sections">
				{$m.config_no_partitions}
			</p>
		{:else}
			{#each drives.devices as device (device.path)}
				{@const isActive =
					storageInfo?.is_override &&
					storageInfo.projects_path.startsWith(device.mountpoint ?? '__none__')}
				<div
					class="device-row s-routes-dashboard-config-unit-sections"
					class:device-row-active={isActive}
				>
					<div class="device-info s-routes-dashboard-config-unit-sections">
						<span class="device-name s-routes-dashboard-config-unit-sections">
							{device.label || device.name}
							{#if isActive}<span
									class="storage-override-badge s-routes-dashboard-config-unit-sections"
									>{$m.config_badge_active}</span
								>{/if}
						</span>
						<span class="device-meta s-routes-dashboard-config-unit-sections">
							{device.size}
							{#if device.fstype}
								· {device.fstype}{/if}
							{#if device.mountpoint}
								· <span class="device-mountpoint s-routes-dashboard-config-unit-sections"
									>{device.mountpoint}</span
								>{/if}
							{#if !device.mountpoint}
								· <em class="s-routes-dashboard-config-unit-sections">{$m.config_not_mounted}</em
								>{/if}
						</span>
					</div>
					<div class="device-actions s-routes-dashboard-config-unit-sections">
						{#if device.mountpoint}
							{#if !isActive}
								<button
									class="btn-device btn-activate s-routes-dashboard-config-unit-sections"
									onclick={() => drives.activateStorage(device.mountpoint!)}
									disabled={drives.activatingPath === device.mountpoint ||
										drives.unmountingDevice === device.mountpoint}
								>
									{drives.activatingPath === device.mountpoint
										? $m.config_activating
										: $m.config_activate}
								</button>
							{:else}
								<span class="device-active-label s-routes-dashboard-config-unit-sections"
									>{$m.config_in_use}</span
								>
							{/if}
							<button
								class="btn-device btn-unmount s-routes-dashboard-config-unit-sections"
								onclick={() => drives.unmountDevice(device.mountpoint!)}
								disabled={drives.unmountingDevice === device.mountpoint ||
									drives.activatingPath === device.mountpoint}
								title={$m.config_unmount_tooltip}
							>
								{drives.unmountingDevice === device.mountpoint
									? $m.config_unmounting
									: $m.config_unmount}
							</button>
						{:else}
							<button
								class="btn-device btn-mount s-routes-dashboard-config-unit-sections"
								onclick={() => drives.mountDevice(device.path)}
								disabled={drives.mountingDevice === device.path}
							>
								{drives.mountingDevice === device.path ? $m.config_mounting : $m.config_mount}
							</button>
						{/if}
					</div>
				</div>
			{/each}
		{/if}

		<button
			class="btn-refresh-devices s-routes-dashboard-config-unit-sections"
			onclick={drives.refreshDevices}
			disabled={drives.devicesLoading}
		>
			<svg
				class="s-routes-dashboard-config-unit-sections"
				width="12"
				height="12"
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
			{$m.config_refresh_list}
		</button>
	</div>
{/if}
