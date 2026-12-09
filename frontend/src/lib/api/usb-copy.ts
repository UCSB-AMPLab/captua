// The shapes of the USB drives and of the USB copy of a testing volume's
// pictures, used by the volume, quick scan and system requests.
//
// Version: 0.5.0

// ============================================================================
// USB COPY (testing volumes)
// ============================================================================
// The shapes of GET /system/testing/usb and of the copy job's status
// (app/api/system.py, app/api/volumes.py in the backend). A field the
// backend names otherwise changes here only.

/** One drive in the list GET /system/testing/usb gives (only drives that are not mounted). */
export interface UsbDrive {
	// The name the copy is started with (the `device` of the POST body).
	name: string;
	label: string | null;
	// In bytes.
	size: number;
	fstype: 'vfat' | 'exfat';
	free_bytes: number | null;
}

/** The GET /system/testing/usb body. */
export interface UsbDriveList {
	drives: UsbDrive[];
	// The copy that is running, if any, whichever volume it is for; volume_id is null for a quick scan's copy.
	active?: { volume_id: number | null; job_id: string } | null;
}

/** What the shared USB copy dialog reads of any copy's status, a testing volume's or a quick scan's. */
export interface UsbCopyProgress {
	state: 'queued' | 'running' | 'done' | 'failed';
	done: number;
	total: number;
	bytes_done: number;
	bytes_total: number;
	error: string | null;
}

/**
 * A drive list as the shared USB copy dialog reads it: the drives, the job id
 * of the caller's own copy while it runs (the dialog follows it), and whether
 * any copy holds the unit's one slot.
 */
export interface UsbDriveChoice {
	drives: UsbDrive[];
	mine: string | null;
	busy: boolean;
}

/**
 * The status of a copy to a USB drive. `error` is a failure code (usb_full,
 * usb_unmount, ...); `message` is the backend's English text and is never
 * shown. `folder` is the folder the copy wrote on the drive. `unmounted` is
 * true once the unit has released the drive.
 */
export interface UsbCopyStatus {
	job_id: string;
	volume_id: number;
	state: 'queued' | 'running' | 'done' | 'failed';
	done: number;
	total: number;
	bytes_done: number;
	bytes_total: number;
	error: string | null;
	message: string | null;
	folder: string;
	drive: string;
	// Pictures the copy left out.
	skipped: { not_regular: number; outside: number; missing: number };
	unmounted: boolean;
}
