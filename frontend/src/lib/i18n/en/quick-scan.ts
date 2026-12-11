// English message catalogue, part `quickScan`: quick scan (NEH-354). en.ts
// assembles the parts in order; this part is typed against `es/quick-scan.ts`,
// so a key missing from it or extra in it is a type error in `npm run check`.
//
// Version: 0.5.0

import type { quickScan as quickScanEs } from '../es/quick-scan';
import { formatCount } from '../../format-count';
import { formatBytes } from '../../format-bytes';

export const quickScan: typeof quickScanEs = {
	// ── Quick scan (NEH-354) ─────────────────────────────────────────────────
	// The cameras are named as cameras: the left camera photographs the
	// odd/recto page, the right camera the even/verso page.
	qs_cameras_legend: 'Cameras',
	qs_both_cameras: 'Both cameras',
	qs_left_camera: 'Left camera',
	qs_right_camera: 'Right camera',
	qs_capture: 'Take picture',
	qs_capturing: 'Taking the picture…',
	qs_count: (n: number) => (n === 1 ? '1 picture' : `${formatCount(n, 'en')} pictures`),
	qs_size: (bytes: number) => formatBytes(bytes, 'en'),
	qs_empty: 'No pictures yet.',
	// NEH-491: quick scan switched off for a person who still has pictures on the unit.
	qs_switched_off:
		'An administrator turned off quick scan for your account: you can collect the pictures you already took, but you cannot take new ones.',
	qs_picture_alt: (n: number) => `Picture ${formatCount(n, 'en')}`,
	qs_enlarge: (n: number) => `Enlarge picture ${formatCount(n, 'en')}`,
	qs_delete_picture: (n: number) => `Delete picture ${formatCount(n, 'en')}`,
	qs_back: 'Back to the overview',
	qs_language: 'Language',
	qs_account: 'Your account',
	qs_download: 'Download (ZIP)',
	qs_confirm_question: (n: number) =>
		n === 1
			? 'Can you open the ZIP file and see the picture?'
			: `Can you open the ZIP file and see all ${formatCount(n, 'en')} pictures?`,
	qs_confirm_yes: (n: number) =>
		n === 1 ? 'Yes, remove it from the unit' : 'Yes, remove them from the unit',
	qs_download_again: 'Download again',
	qs_discard: 'Remove without collecting',
	qs_discard_question: (n: number) =>
		n === 1
			? 'Remove this picture from the unit without collecting it? This cannot be undone.'
			: `Remove these ${formatCount(n, 'en')} pictures from the unit without collecting them? This cannot be undone.`,
	qs_discard_yes: 'Remove',
	qs_removed: (n: number) =>
		n === 1
			? 'Captua removed the picture from the unit.'
			: 'Captua removed the pictures from the unit.',
	qs_err_setup_needed:
		'The cameras are not set up. Only an operator or an administrator can set them up.',
	qs_err_camera_missing: 'Captua cannot find this camera. Check that it is connected and on.',
	qs_err_not_jpeg:
		'The picture the camera took is not a JPEG, so Captua removed it. Set the camera to JPEG and take the picture again.',
	qs_err_full: `This quick scan holds ${formatCount(9999, 'en')} pictures, the most it can. Collect them, then take more.`,
	qs_err_reserve:
		'Captua took no picture: the storage is nearly full and Captua needs what is left to keep working. Collect or remove pictures. If that is not enough, an operator or an administrator has to free space.',
	qs_err_root_changed:
		'Captua now stores captures on another drive. Collect these pictures, then take new ones.',
	qs_err_capture_failed: 'Captua could not take the picture. Check the cameras, then try again.',
	// One camera failed (NEH-484), named by lv_camera_in_sentence.
	qs_err_camera_failed: (camera: string) =>
		`Captua could not take the picture with ${camera}. Check it, then try again.`,
	qs_err_format_unavailable:
		'Captua could not set a camera to JPEG, so it took no picture. Check the cameras, then try again.',
	qs_err_format_not_chosen:
		'No capture format has been chosen for this camera yet, so Captua cannot use it for a quick scan. Only an operator or an administrator can choose it, on the capture screen: Camera Controls › Format.',
	qs_err_other: 'Something went wrong. Try again.',
	qs_err_capture_running: 'Captua is still taking a picture. Wait for it, then try again.',
	// The camera hold: one person at a time uses the cameras while someone quick scans.
	qs_err_holds_cameras: (name: string) =>
		`${name} is using the cameras for a quick scan. You can capture when they finish, or once they have gone 10 minutes without taking a picture.`,
	qs_err_cameras_in_use: (name: string) =>
		`${name} is using the cameras. Try again in a few minutes.`,
	qs_finish: 'Finish',
	qs_finished:
		'You finished. Other people can use the cameras now. Captua keeps your pictures on the unit until you collect them.',
	qs_release_cameras: 'Release the cameras',
	// Collecting on the unit: a copy to a USB drive, or the steps to collect on another device.
	qs_copy_usb: 'Copy to USB drive',
	qs_collect_elsewhere: 'Collect on another device',
	qs_usb_done: (n: number, folder: string) =>
		n === 1
			? `Captua copied the picture to the folder ${folder} on the USB drive and checked that it matches the one on the unit.`
			: `Captua copied the ${formatCount(n, 'en')} pictures to the folder ${folder} on the USB drive and checked that each one matches the one on the unit.`,
	qs_usb_removed: (n: number) =>
		n === 1 ? 'Captua removed it from the unit.' : 'Captua removed them from the unit.',
	qs_usb_kept_changed:
		'Pictures were taken or deleted during the copy, so Captua removed nothing from the unit. Copy them again to collect them all.',
	qs_usb_kept_other:
		'Captua could not remove the pictures from the unit, so they are still there. Copy them again, or remove them with "Remove without collecting".',
	qs_usb_err_read:
		'Captua could not read one of the pictures on the unit, so it removed nothing. Try again.',
	qs_usb_err_verify:
		'One of the pictures copied to the USB drive does not match the one on the unit, so Captua removed nothing. Try again, or use another drive.',
	qs_usb_err_unmount:
		'Captua copied the pictures but could not unmount the USB drive, so it removed nothing from the unit. Do not pull the drive out until an administrator unmounts it in Settings › Storage.',
	qs_usb_err_empty: 'There are no pictures to copy.',
	qs_usb_err_restarting: 'A restart of Captua is under way. Try again in a minute.',
	qs_usb_err_removing: 'These pictures were already removed from the unit.',
	qs_usb_err_being_removed: 'Captua is removing these pictures from the unit.',
	qs_usb_err_exists:
		'This USB drive already holds 20 copies of these pictures, the most it can hold. Use another drive, or remove the older copies from this one.',
	qs_usb_err_full:
		'The USB drive does not have room for these pictures. Free space on it or use another drive.',
	qs_usb_err_unverifiable:
		'On this unit, Captua cannot check a copy on a drive in this format, so it copied nothing. Use a USB drive formatted as FAT32.',
	qs_usb_err_unit_only:
		"You can copy pictures to a USB drive only at the unit's own screen, with the drive plugged into the unit.",
	qs_elsewhere_loading: "Reading the unit's address…",
	qs_elsewhere_unavailable:
		"Captua could not find the unit's address. Close this window and press Collect on another device again.",
	qs_elsewhere_step_network: 'Connect your phone or computer to the same network as this unit.',
	qs_elsewhere_step_open: 'In its web browser, open one of these addresses:',
	qs_elsewhere_step_sign_in: 'Sign in with the account you use on this unit.',
	qs_elsewhere_step_download: 'Open Quick scan and press Download (ZIP).',
	// How long Captua keeps the pictures nobody collects; {date} is in the unit's time zone.
	qs_expires: (date: string) =>
		`If you do not collect them, Captua keeps them at least until ${date}, then removes them from the unit.`,
	qs_expires_note:
		'When you download them, Captua keeps them for at least 24 hours so you can confirm that you have them. Hours while the unit is off do not count.',
	qs_expires_download: (date: string) =>
		`If you do not confirm that you have them, Captua keeps them at least until ${date}, then removes them from the unit.`,
	// Settings › Storage: every person's uncollected quick-scan pictures, for the administrator.
	qs_admin_title: 'Quick scans on this unit',
	qs_admin_intro:
		'Quick-scan pictures that nobody has collected yet. Captua removes them once the unit has been on for 7 days since the last picture, or for 24 hours since a download that was not confirmed. A person whose account is deactivated, or whose role is now Reviewer, cannot reach their pictures: you can open them here and download them, or delete them. Each time you open or download someone’s pictures, Captua records it in System activity.',
	qs_admin_empty: 'No quick-scan pictures are waiting on this unit.',
	qs_admin_error: 'Captua could not read the list of quick scans. Try again.',
	qs_admin_owner_deleted: (name: string) => `${name} (account deleted)`,
	qs_admin_kept_until: (date: string) => `Captua keeps them at least until ${date}`,
	qs_admin_downloaded: 'Downloaded, not confirmed',
	qs_admin_removing: 'Removing…',
	qs_admin_open: 'Open',
	qs_admin_pictures_of: (name: string) => `Quick-scan pictures of ${name}`,
	qs_admin_open_picture: (n: number) => `Open picture ${formatCount(n, 'en')} in a new tab`,
	qs_admin_log_failed:
		'Captua could not record in System activity that you asked to open these pictures, so it did not show them. Try again.',
	qs_admin_open_error: 'Captua could not open these pictures. Try again.',
	qs_admin_delete_question: (name: string, n: number) =>
		n === 1
			? `Delete the quick-scan picture of ${name} from the unit? This cannot be undone.`
			: `Delete the ${formatCount(n, 'en')} quick-scan pictures of ${name} from the unit? This cannot be undone.`,
	qs_release_failed: 'Captua could not release the cameras. Try again.'
};
