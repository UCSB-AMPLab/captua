// The external drive controls of Settings > Storage, the administrator's
// only: the list of the unit's partitions (read when the panel is first
// opened and on "Refresh list"), and mounting, unmounting and activating a
// drive, and going back to internal storage. UnitSections creates one
// instance and keeps it while the component is mounted, so the panel stays
// open, and its list and last message stay, when the person opens another
// section and comes back; StorageDriveControls.svelte shows it.
//
// Activating, unmounting and going back read the storage figures again
// through `reloadStorage`. Only the latest list request's answer is kept.
// A success message clears itself after a few seconds; an error stays until
// the next operation.
//
// Version: 0.5.0

import { get } from 'svelte/store';
import { m } from '$lib/i18n';
import { systemApi, type StorageDevice } from '$lib/api';

export class StorageDrives {
	devicesExpanded = $state(false);
	devices = $state<StorageDevice[]>([]);
	devicesLoading = $state(false);
	devicesError = $state<string | null>(null);
	mountingDevice = $state<string | null>(null); // device path being mounted
	unmountingDevice = $state<string | null>(null); // mountpoint being unmounted
	activatingPath = $state<string | null>(null); // mountpoint being activated
	storageOpError = $state<string | null>(null);
	storageOpSuccess = $state<string | null>(null);
	resettingStorage = $state(false);

	// The same guard as the figures': only the latest request's answer is kept.
	#devicesLatest = 0;
	#reloadStorage: () => Promise<void>;

	constructor(reloadStorage: () => Promise<void>) {
		this.#reloadStorage = reloadStorage;
	}

	toggleDevices = async () => {
		this.devicesExpanded = !this.devicesExpanded;
		if (this.devicesExpanded && this.devices.length === 0 && !this.devicesLoading) {
			await this.refreshDevices();
		}
	};

	refreshDevices = async () => {
		const seq = ++this.#devicesLatest;
		this.devicesLoading = true;
		this.devicesError = null;
		try {
			const next = await systemApi.getStorageDevices();
			if (seq === this.#devicesLatest) this.devices = next;
		} catch {
			if (seq === this.#devicesLatest) this.devicesError = get(m).config_err_read_devices;
		} finally {
			if (seq === this.#devicesLatest) this.devicesLoading = false;
		}
	};

	mountDevice = async (devicePath: string) => {
		this.mountingDevice = devicePath;
		this.storageOpError = null;
		this.storageOpSuccess = null;
		try {
			const result = await systemApi.mountDevice(devicePath);
			this.storageOpSuccess = get(m).config_mounted_at(
				result.mountpoint ?? get(m).config_unknown_location
			);
			await this.refreshDevices();
		} catch (e: unknown) {
			this.storageOpError = (e instanceof Error ? e.message : null) || get(m).config_err_mount;
		} finally {
			this.mountingDevice = null;
		}
	};

	activateStorage = async (mountpoint: string) => {
		this.activatingPath = mountpoint;
		this.storageOpError = null;
		this.storageOpSuccess = null;
		try {
			const result = await systemApi.activateStorage(mountpoint);
			this.storageOpSuccess = get(m).config_storage_active(result.projects_path);
			await this.#reloadStorage();
			setTimeout(() => {
				this.storageOpSuccess = null;
			}, 6000);
		} catch (e: unknown) {
			this.storageOpError = (e instanceof Error ? e.message : null) || get(m).config_err_activate;
		} finally {
			this.activatingPath = null;
		}
	};

	unmountDevice = async (mountpoint: string) => {
		this.unmountingDevice = mountpoint;
		this.storageOpError = null;
		this.storageOpSuccess = null;
		try {
			const result = await systemApi.unmountDevice(mountpoint);
			this.storageOpSuccess = result.message;
			await this.#reloadStorage();
			await this.refreshDevices();
			setTimeout(() => {
				this.storageOpSuccess = null;
			}, 6000);
		} catch (e: unknown) {
			this.storageOpError = (e instanceof Error ? e.message : null) || get(m).config_err_unmount;
		} finally {
			this.unmountingDevice = null;
		}
	};

	resetStorage = async () => {
		this.resettingStorage = true;
		this.storageOpError = null;
		this.storageOpSuccess = null;
		try {
			await systemApi.resetStorage();
			await this.#reloadStorage();
			this.storageOpSuccess = get(m).config_restored_default;
			setTimeout(() => {
				this.storageOpSuccess = null;
			}, 5000);
		} catch (e: unknown) {
			this.storageOpError = (e instanceof Error ? e.message : null) || get(m).config_err_restore;
		} finally {
			this.resettingStorage = false;
		}
	};
}
