// English message catalogue, part `settings`: the Settings screens. en.ts
// assembles the parts in order; this part is typed against `es/settings.ts`,
// so a key missing from it or extra in it is a type error in `npm run check`.
//
// Version: 0.5.0

import type { settings as settingsEs } from '../es/settings';
import { formatCount } from '../../format-count';
import { formatBytes } from '../../format-bytes';

export const settings: typeof settingsEs = {
	// ── Settings ─────────────────────────────────────────────────────────────
	config_subtitle: 'Digitization system settings',
	config_section_language: 'Language',
	config_section_capture_key: 'Capture key',
	config_capture_key_error: 'Could not save the capture key. Try again.',
	config_language_mine_label: 'Your language',
	config_language_mine_desc:
		'The language Captua uses for you, on any device you sign in from. Captua reloads the page to apply it; your session stays open.',
	config_language_unit_label: "The unit's language",
	config_language_unit_desc:
		'The language of the sign-in page. Each person chooses their own the first time they sign in.',
	config_language_error: 'Could not save the language. Try again.',
	config_section_storage: 'Storage',
	config_storage_alert_pre: 'Storage is at ',
	config_storage_alert_post: '. Consider freeing up space or expanding capacity.',
	config_storage_used: 'Storage used',
	config_storage_primary: 'Primary storage',
	config_storage_primary_desc: 'Where images are saved',
	config_badge_external: 'external',
	config_badge_experimental: 'experimental',
	config_badge_active: 'active',
	config_storage_device: 'Storage drive',
	config_storage_device_desc: 'Connect a USB drive or SD card to save images on it',
	config_external_active_pre: 'Using external storage. New images are saved to ',
	config_storage_override_invalid:
		'The external storage setting was invalid and could not be read; using internal storage.',
	config_restore_progress: 'Restoring…',
	config_restore_default: 'Restore default',
	config_experimental_lead: 'Experimental feature.',
	config_experimental_body:
		'Compatibility depends on the drive’s format (exFAT, ext4). Drives formatted for Windows (NTFS) or macOS (APFS) may not work correctly. Do not use it as your only backup.',
	config_new_projects_note:
		'While an external drive is active, Captua saves every new image to it, including new images for volumes you started on internal storage. Activate a drive or restore internal storage only between volumes; if you switch while a volume is in progress, its images are split across two disks.',
	config_detecting_devices: 'Detecting drives…',
	config_no_partitions: 'No available partitions detected.',
	config_not_mounted: 'not mounted',
	config_activating: 'Activating…',
	config_activate: 'Activate',
	config_in_use: '✓ In use',
	config_unmount_tooltip: 'Unmount safely before unplugging',
	config_unmounting: 'Unmounting…',
	config_unmount: 'Unmount',
	config_mounting: 'Mounting…',
	config_mount: 'Mount',
	config_refresh_list: 'Refresh list',
	config_err_read_devices: 'Could not read storage devices.',
	config_mounted_at: (mountpoint: string) => `Mounted at ${mountpoint}.`,
	config_unknown_location: 'unknown location',
	config_err_mount: 'Could not mount the device.',
	config_storage_active: (path: string) => `Active storage: ${path}`,
	// NEH-380: the storage reserve (CAPTUA_STORAGE_RESERVE_GB) and the list of
	// volumes that can be freed, in Settings > Storage.
	config_storage_reserve: (gb: string) =>
		`Captua always keeps ${gb} GB free so it can keep working.`,
	// NEH-353: freed images downloaded again at full size, kept for 24 hours.
	config_storage_temporary_full_size: (files: string, size: string) =>
		`Images downloaded again at full size for 24 hours: ${files} (${size}).`,
	// NEH-359: the offsite copy of the image files in Settings > Storage, and
	// a run of it started at once (POST /system/offsite/upload-run).
	config_upload_now_title: 'Offsite copy of the image files',
	config_upload_now_desc:
		'Captua copies the image files to the offsite copy on a schedule. To copy the files that are waiting now, press "Copy now".',
	config_upload_now_button: 'Copy now',
	config_upload_now_started: 'Captua has started copying the files that are waiting.',
	config_upload_now_running: 'Captua is copying the image files to the offsite copy now.',
	config_upload_now_held:
		'The offsite copy is on hold on this unit, so Captua copies nothing until the hold is lifted.',
	config_upload_now_not_scheduled:
		'The offsite copy of the image files is configured, but Captua has not started it on this unit yet. Let whoever administers it know.',
	config_upload_now_error: 'Captua could not start the copy. Try again in a moment.',
	config_freeable_title: 'Volumes with space to free',
	config_freeable_intro:
		'Every file of these volumes is already verified in the offsite copy, so you can remove them from the card without losing them. The list goes from the most space to free to the least.',
	config_freeable_space: (bytes: number): string => `${formatBytes(bytes, 'en')} to free`,
	config_freeable_total: (volumes: number, bytes: number): string =>
		volumes === 1
			? `1 volume, ${formatBytes(bytes, 'en')} to free in all`
			: `${formatCount(volumes, 'en')} volumes, ${formatBytes(bytes, 'en')} to free in all`,
	config_freeable_free: 'Free space',
	config_freeable_free_aria: (name: string) => `Free space: ${name}`,
	config_freeable_empty:
		"No volume has space to free for now. A volume's space can be freed once every one of its files is verified in the offsite copy.",
	config_freeable_error:
		'Captua could not check which volumes have space to free. Try again in a moment.',
	config_freeable_mode_off:
		"In the current mode, Captua keeps the image files only on this unit, so no volume's space can be freed.",
	config_freeable_unsent: (n: number): string =>
		n === 1
			? 'Captua leaves 1 volume out of the list because it holds records that have not been sent to review. You can free its space after sending them.'
			: `Captua leaves ${formatCount(n, 'en')} volumes out of the list because they hold records that have not been sent to review. You can free their space after sending them.`,
	config_err_activate: 'Could not activate storage.',
	config_err_unmount: 'Could not unmount the device.',
	config_restored_default: 'Restored default storage.',
	config_err_restore: 'Could not restore default storage.',
	config_camera_backend: 'Capture system',
	config_camera_backend_desc:
		'The camera driver Captua is using on this unit. An administrator chooses the kind of camera in Settings › Cameras.',
	config_camera_backend_unknown: 'Unavailable',
	// NEH-186: the banner while the unit is not answering (UnitNotAnswering).
	unit_not_answering: 'This unit is not answering. What is on screen may be out of date.',
	unit_not_answering_reload: 'Reload',
	// The notice over every page once an answer of another release of Captua
	// has been refused (BackendChangedNotice); its button is
	// unit_not_answering_reload.
	backend_changed_title: 'This unit now runs another version of Captua',
	backend_changed_body:
		'After you opened this page, another version of Captua was installed on this unit. Reload the page to continue. Until you reload it, Captua sends the unit nothing of what you do on this page.',
	// NEH-252/348: the kind of camera the unit drives (Settings > Cameras,
	// Diagnostics, the capture screen's camera panel). Driver names
	// (picamera2, gphoto2, chdk) appear only in Diagnostics, beside these.
	config_section_cameras: 'Cameras',
	camera_kind_picamera2: 'Pi cameras',
	camera_kind_gphoto2: 'Canon DSLR cameras',
	camera_kind_chdk: 'Canon A2500 cameras (CHDK)',
	camera_kind_count_picamera2: (n: number) => (n === 1 ? '1 Pi camera' : `${n} Pi cameras`),
	camera_kind_count_gphoto2: (n: number) =>
		n === 1 ? '1 Canon DSLR camera' : `${n} Canon DSLR cameras`,
	camera_kind_count_chdk: (n: number) =>
		n === 1 ? '1 Canon A2500 camera (CHDK)' : `${n} Canon A2500 cameras (CHDK)`,
	camera_kind_mismatch: (set: string, connected: string, n: number) =>
		`This unit is set for ${set}, and ${connected} ${n === 1 ? 'is' : 'are'} connected.`,
	camera_kind_no_driver: (connected: string, n: number) =>
		`${connected} ${n === 1 ? 'is' : 'are'} connected, and this unit lacks the driver for ${n === 1 ? 'it' : 'them'}.`,
	camera_kind_mixed: (parts: string[]) =>
		`Cameras of ${parts.length === 2 ? 'two' : 'three'} kinds are connected: ${
			parts.length === 2
				? `${parts[0]} and ${parts[1]}`
				: `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`
		}. Captua uses one kind at a time.`,
	camera_kind_ignored_environment: (value: string) =>
		`The unit's installation settings name a kind of camera Captua does not recognize ("${value}"). Captua did not use that value and chose the kind of camera the same way as when none is set.`,
	camera_kind_notice_link: 'Choose the kind of camera in Settings',
	camera_kind_notice_tell_admin: 'Tell an administrator.',
	camera_kind_desc:
		'Which kind of camera Captua uses on this unit, and which cameras are connected now.',
	camera_kind_in_use: 'In use',
	camera_kind_source_stored: 'An administrator chose this kind.',
	camera_kind_source_environment: "The unit's installation settings name this kind.",
	camera_kind_source_detected:
		'Captua chose this kind from the cameras that were connected at the last start.',
	camera_kind_source_last_used:
		'At the last start, Captua could not tell from the connected cameras which kind to use, so it kept the kind it used before.',
	camera_kind_source_default:
		'At the last start, Captua could not tell from the connected cameras which kind to use, and had used none before, so it uses Pi cameras.',
	camera_kind_connected: 'Connected now',
	camera_kind_count_unknown: 'not known',
	camera_kind_err_load:
		'Captua could not read which kind of camera this unit uses. Try again in a moment.',
	camera_kind_choose_legend: 'Kind of camera',
	camera_kind_follow: 'By the cameras that are connected',
	camera_kind_follow_desc: 'At each start, Captua uses the kind of the cameras connected then.',
	camera_kind_lacks_driver: 'This unit lacks the driver for these cameras.',
	camera_kind_confirm_title: 'Restart Captua?',
	camera_kind_confirm_body:
		'Captua has to be restarted to apply the change. No one can capture for about a minute.',
	camera_kind_confirm_btn: 'Restart Captua',
	camera_kind_pending: (name: string) => `A restart is pending. After it, Captua will use ${name}.`,
	camera_kind_pending_follow:
		'A restart is pending. After it, Captua will use the kind of the cameras that are connected.',
	camera_kind_restart_now: 'Restart now',
	camera_kind_restart_needed:
		'The change is saved, but Captua could not be restarted. Restart the unit to apply it.',
	camera_kind_refused_busy_capturing: 'A capture is in progress. Try again when it ends.',
	camera_kind_refused_offsite_job_running:
		'A volume is being freed or restored. Try again when that ends.',
	camera_kind_refused_usb_copy_running:
		'Captua is copying pictures to a USB drive. Try again when it finishes.',
	camera_kind_refused_backend_restarting:
		'A restart of Captua is in progress. Try again in a minute.',
	camera_kind_refused_driver_unavailable: 'This unit lacks the driver for these cameras.',
	camera_kind_refused_other: 'Captua could not save the change. Try again in a moment.',
	diag_camera_kind: 'Camera kind in effect',
	diag_camera_kind_source: 'Why',
	diag_camera_kind_stored: 'Stored choice',
	diag_camera_kind_stored_none: 'None: Captua uses the kind of the cameras that are connected',
	diag_camera_kind_connected: 'Connected cameras',
	diag_camera_kind_available: 'Camera drivers installed on this unit',
	diag_camera_kind_available_none: 'None',
	config_section_diagnostics: 'Diagnostics',
	config_system_logs: 'System activity',
	config_system_logs_desc: (n: number) => `The ${n} most recent events, newest first.`,
	config_logs_loading: 'Loading recent activity…',
	config_logs_empty: 'No activity recorded yet.',
	config_err_logs: 'Could not load the system activity.',
	// The wording of each event in System activity (NEH-452), by its action.
	log_event_login_success: (a: string) => `${a} signed in.`,
	log_event_login_failed: (a: string) => `Failed sign-in as ${a}.`,
	log_event_login_throttled: (a: string) =>
		`Captua refused a sign-in as ${a} after too many failed attempts.`,
	log_event_user_created: (a: string, s: string) => `${a} created the account ${s}.`,
	log_event_user_deleted: (a: string, s: string) => `${a} deleted the account ${s}.`,
	log_event_user_activated: (a: string, s: string) => `${a} activated the account ${s}.`,
	log_event_user_deactivated: (a: string, s: string) => `${a} deactivated the account ${s}.`,
	log_event_user_password_set: (a: string, s: string) => `${a} set a new password for ${s}.`,
	log_event_user_password_changed: (a: string) => `${a} changed their own password.`,
	log_event_testing_account_created: (a: string, s: string) =>
		`${a} created the testing account ${s}.`,
	log_event_testing_account_changed: (a: string, s: string) =>
		`${a} changed the testing account ${s}.`,
	log_event_project_created: (a: string, s: string) => `${a} created the project ${s}.`,
	log_event_project_deleted: (a: string, s: string) => `${a} deleted the project ${s}.`,
	log_event_project_rename_not_completed: 'Captua could not finish renaming a project.',
	log_event_default_project_set: (a: string, s: string) => `${a} set the default project to ${s}.`,
	log_event_collection_created: (a: string, s: string) => `${a} created the volume ${s}.`,
	log_event_volume_created_override: (a: string, s: string) =>
		`${a} created the volume ${s} on the unit, although the unit takes its volumes from Fisqua.`,
	log_event_collection_renamed: (a: string, s: string) => `${a} renamed the volume ${s}.`,
	log_event_volume_code_override: (a: string, s: string) =>
		`${a} changed the code of the volume ${s}, although the unit takes its volumes from Fisqua.`,
	log_event_collection_moved: (a: string, s: string) => `${a} moved the volume ${s}.`,
	log_event_collections_moved: (a: string, s: string) =>
		`${a} moved volumes from one project to another: ${s}.`,
	log_event_collection_deleted: (a: string, s: string) => `${a} deleted the volume ${s}.`,
	log_event_collection_promoted: (a: string, s: string) => `${a} sent the volume ${s} for review.`,
	log_event_collection_taken_back: (a: string, s: string) =>
		`${a} withdrew the volume ${s} from review.`,
	log_event_images_renumbered: (a: string, s: string) =>
		`${a} renumbered the images of the volume ${s}.`,
	log_event_export_started: (a: string, s: string) => `${a} started an export of the volume ${s}.`,
	log_event_capture_manifest_exported: (a: string, s: string) =>
		`${a} exported the capture manifest of ${s}.`,
	log_event_annotation_deleted: (a: string, s: string) => `${a} deleted an annotation (${s}).`,
	log_event_missing_page_marked: (a: string, s: string) =>
		`${a} marked a missing page in the record ${s}.`,
	log_event_missing_record_closed: (a: string, s: string) =>
		`${a} closed the missing page of the record ${s}.`,
	log_event_missing_record_reopened: (a: string, s: string) =>
		`${a} reopened the missing page of the record ${s}.`,
	log_event_missing_openings_marked: (a: string, s: string) =>
		`${a} marked missing openings in ${s}.`,
	log_event_digitisation_list_imported: (a: string, s: string) =>
		`${a} imported the digitization list ${s}.`,
	log_event_list_import_override: (a: string, s: string) =>
		`${a} imported the digitization list ${s}, although the unit takes its volumes from Fisqua.`,
	log_event_digitisation_list_item_marked_done: (a: string, s: string) =>
		`${a} marked an item of the list ${s} as done.`,
	log_event_digitisation_list_item_unmarked: (a: string, s: string) =>
		`${a} marked an item of the list ${s} as not done.`,
	log_event_fisqua_queue_applied: (a: string, s: string) =>
		`Captua applied the queue from Fisqua: ${s}.`,
	log_event_fisqua_decisions_applied: (a: string, s: string) =>
		`Captua applied the review decisions from Fisqua to ${s}.`,
	log_event_fisqua_decisions_stale: (a: string, s: string) =>
		`Captua set aside review decisions from Fisqua for ${s}, made on another version of the volume.`,
	log_event_fisqua_object_missing: (a: string, s: string) =>
		`Fisqua did not find in the offsite copy some files of ${s} that Captua had verified there.`,
	log_event_new_volume_started: (a: string, s: string) => `${a} started capturing the volume ${s}.`,
	log_event_recapture_volume_completed: (a: string, s: string) =>
		`${a} finished the recaptures of the volume ${s}.`,
	log_event_rescan_volume_completed: (a: string, s: string) =>
		`${a} finished rescanning the volume ${s}.`,
	log_event_capture_counter_raised: (a: string, s: string) =>
		`Captua raised the capture counter of ${s}.`,
	log_event_capture_format_mismatch: (a: string, s: string) =>
		`A camera captured in a format other than the one set (${s}).`,
	log_event_capture_format_restore_failed: (a: string, s: string) =>
		`Captua could not set a camera back to its format after a quick scan picture (${s}).`,
	log_event_capture_exposure_set_back: (a: string, s: string) =>
		`Captua set ${s} back to the unit's exposure: it had been changed on the camera.`,
	log_event_capture_exposure_not_set_back: (a: string, s: string) =>
		`Captua could not set ${s} back to the unit's exposure after it was changed on the camera.`,
	log_event_volume_rebuilt: (a: string, s: string) =>
		`Captua rebuilt the records of ${s} from its files.`,
	log_event_preview_digests_backfilled: (a: string, s: string) =>
		`Captua recorded the missing checksums of the previews of ${s}.`,
	log_event_volume_captures_adopted: (a: string, s: string) =>
		`${a} moved the captures into the volume ${s}.`,
	log_event_volume_captures_adoption_reverted: (a: string, s: string) =>
		`Captua stopped moving the captures into ${s} and put them back.`,
	log_event_volume_captures_adoption_finish_pending: (a: string, s: string) =>
		`Captua moved the captures into ${s} and finishes the move at the next start.`,
	log_event_volume_captures_adoption_not_restored: (a: string, s: string) =>
		`Captua could not put back some captures it was moving into ${s}.`,
	log_event_volume_captures_adoption_outcome_unknown: (a: string, s: string) =>
		`Captua does not know whether it finished moving the captures into ${s}.`,
	log_event_volume_captures_adoption_completed_at_startup: (a: string, s: string) =>
		`At start-up, Captua finished moving the captures into ${s}.`,
	log_event_volume_captures_adoption_reverted_at_startup: (a: string, s: string) =>
		`At start-up, Captua put back the captures it was moving into ${s}.`,
	log_event_volume_captures_adoption_unfinished: (a: string, s: string) =>
		`Captua could neither finish nor undo moving the captures into ${s}.`,
	log_event_volume_captures_adoption_repaired: (a: string, s: string) =>
		`${a} repaired the captures left half moved into ${s}.`,
	log_event_volume_freed: (a: string, s: string) =>
		`Space on the card was freed for the volume ${s}.`,
	log_event_volume_restored: (a: string, s: string) =>
		`Files of the volume ${s} were restored to the card from the offsite copy.`,
	log_event_volume_kept_on_unit: (a: string, s: string) =>
		`${a} kept the images of the volume ${s} only on the unit.`,
	log_event_volume_released_from_unit: (a: string, s: string) =>
		`${a} stopped keeping the images of the volume ${s} only on the unit.`,
	log_event_pages_exchanged: (a: string, s: string) =>
		`${a} exchanged the odd and even pages of the volume ${s}.`,
	log_event_kept_volumes_kept: (a: string) =>
		`On leaving "Scanner only", ${a} kept the images of some volumes only on the unit.`,
	log_event_kept_volumes_released: (a: string) =>
		`${a} stopped keeping the images of some volumes only on the unit.`,
	log_event_image_upload_run: (a: string, s: string) =>
		`Captua ran an upload to the offsite copy (${s}).`,
	log_event_image_upload_refused: (a: string, s: string) =>
		`Captua could not upload a file to the offsite copy: ${s}.`,
	log_event_image_upload_adopted: (a: string, s: string) =>
		`Captua matched files already in the offsite copy to ${s}.`,
	log_event_catalogue_backup_verified: (a: string, s: string) =>
		`Captua verified the offsite copy of the catalog ${s}.`,
	log_event_catalogue_backup_failed: 'Captua could not make the offsite copy of the catalog.',
	log_event_integrity_check: (a: string) => `${a} ran an integrity check.`,
	log_event_storage_mount: (a: string, s: string) => `${a} mounted the drive ${s}.`,
	log_event_storage_unmount: (a: string, s: string) => `${a} unmounted ${s}.`,
	log_event_storage_activated: (a: string, s: string) => `${a} chose ${s} to store the captures.`,
	log_event_storage_reset: (a: string) =>
		`${a} went back to the internal storage for the captures.`,
	log_event_network_join: (a: string, s: string) => `${a} connected the unit to the network ${s}.`,
	log_event_network_forget: (a: string, s: string) =>
		`${a} removed the network ${s} from the unit.`,
	log_event_power_poweroff: (a: string) => `${a} shut down the unit.`,
	log_event_power_reboot: (a: string) => `${a} restarted the unit.`,
	log_event_camera_kind_changed: (a: string, s: string) => `${a} set the kind of camera to ${s}.`,
	log_event_camera_kind_cleared: (a: string) =>
		`${a} set the kind of camera to "By the cameras that are connected", so Captua detects it at each start.`,
	log_event_unit_mode_initialised: "Captua set the unit's first mode.",
	log_event_unit_mode_changed: (a: string) => `${a} changed the unit's mode.`,
	log_event_unit_mode_resent: (a: string) => `${a} sent the unit's mode to Fisqua again.`,
	log_event_unit_projects_changed: (a: string) => `${a} changed the option "Use projects".`,
	log_event_unit_timezone_changed: (a: string) => `${a} changed the unit's time zone.`,
	log_event_unit_default_language_changed: (a: string) => `${a} changed the unit's language.`,
	log_event_unit_capture_key_changed: (a: string) => `${a} changed the capture key.`,
	log_event_unit_colour_card_shots_changed: (a: string) =>
		`${a} changed the option "Ask for color card shots".`,
	log_event_offsite_settings_saved: (a: string) => `${a} saved the offsite settings.`,
	log_event_offsite_settings_refused: 'Captua did not save the offsite settings.',
	log_event_testing_space_changed: (a: string) => `${a} changed the testing settings.`,
	log_event_testing_space_cleared: (a: string) => `${a} emptied the testing space.`,
	log_event_testing_expired_purged: 'Captua removed the testing material whose term had ended.',
	log_event_testing_purge_failed: 'Captua could not remove the testing material.',
	log_event_testing_purge_file_left: 'Captua could not remove a testing file.',
	log_event_testing_purge_item_failed: 'Captua could not remove part of the testing material.',
	log_event_testing_purge_root_unreadable:
		'Captua could not read a storage location of testing material and left it for later.',
	log_event_testing_usb_copy_started: (a: string, s: string) =>
		`${a} started copying ${s} to a USB drive.`,
	log_event_testing_usb_copy_ended: (a: string, s: string) =>
		`Captua finished copying ${s} to a USB drive.`,
	log_event_login_failed_inactive: (a: string) =>
		`Failed sign-in as ${a}: the account is deactivated.`,
	log_event_user_role_changed: (a: string, s: string, from?: string, to?: string) =>
		from && to
			? `${a} changed the role of ${s} from ${from} to ${to}.`
			: `${a} changed the role of ${s}.`,
	log_event_user_quick_scan_changed: (a: string, s: string) =>
		`${a} changed ${s}'s access to quick scan.`,
	log_event_quick_scan_collected: (a: string, s: string) =>
		`${a} confirmed the download of the quick-scan pictures of ${s}, and Captua removed them from the unit.`,
	log_event_quick_scan_discarded: (a: string, s: string) =>
		`${a} removed the quick-scan pictures of ${s} without collecting them.`,
	log_event_quick_scan_collected_usb: (a: string, s: string) =>
		`${a} copied the quick-scan pictures of ${s} to a USB drive, and Captua removed them from the unit.`,
	log_event_quick_scan_usb_copy_started: (a: string, s: string) =>
		`${a} started copying the quick-scan pictures of ${s} to a USB drive.`,
	log_event_quick_scan_usb_copy_ended: (a: string, s: string) =>
		`Captua finished copying the quick-scan pictures of ${s} to a USB drive.`,
	log_event_quick_scan_hold_released: (a: string, s: string) =>
		`${a} released the cameras ${s} was using for a quick scan.`,
	log_event_quick_scan_expired: (_a: string, s: string) =>
		`Captua removed the quick-scan pictures of ${s}: nobody collected them in time.`,
	log_event_quick_scan_opened_by_admin: (a: string, s: string) =>
		`${a} opened the quick-scan pictures of ${s}.`,
	log_event_quick_scan_deleted_by_admin: (a: string, s: string) =>
		`${a} deleted the quick-scan pictures of ${s}.`,
	log_event_quick_scan_picture_opened_by_admin: (a: string, s: string) =>
		`${a} opened a quick-scan picture of ${s}.`,
	log_event_quick_scan_downloaded_by_admin: (a: string, s: string) =>
		`${a} downloaded the quick-scan pictures of ${s}.`,
	log_event_quick_scan_expiry_root_unavailable: (_a: string, s: string) =>
		`Captua did not remove the quick-scan pictures of ${s} on the planned date: they are on a drive other than the one Captua now uses for captures.`,
	log_event_quick_scan_unnamed_removed:
		'Captua removed some old quick-scan pictures kept in a folder that belongs to no quick scan on the unit.',
	log_event_quick_scan_remove_refused: (_a: string, s: string) =>
		`Captua did not remove ${s}'s quick scan pictures: the folder where they should be is not the one Captua expects to find.`,
	log_event_quick_scan_expiry_failed:
		'Captua could not remove the quick-scan pictures nobody collected in time.',
	log_detail_suffix: (detail: string) => ` — ${detail}`,
	log_actor_system: 'system',
	config_section_maintenance: 'Maintenance',
	config_tmp_files: 'Temporary preview files',
	config_tmp_files_desc_p1: 'Deletes ',
	config_tmp_files_desc_p2: ' files from ',
	config_tmp_files_desc_p3: ' that can be left behind if the server restarts unexpectedly',
	config_cleaning: 'Cleaning…',
	config_clean_tmp: 'Clean /tmp',
	config_tmp_none: 'There were no leftover temporary files.',
	config_tmp_deleted: (n: number) =>
		n === 1 ? '1 file deleted.' : `${formatCount(n, 'en')} files deleted.`,
	config_err_clean: 'Could not delete the files.',
	config_section_power: 'Power',
	config_shutdown_label: 'Shut down the unit',
	config_shutdown_desc:
		'Shuts the unit down safely. Always use this before unplugging the power, to avoid damaging the SD card.',
	config_shutdown_btn: 'Shut down',
	config_reboot_label: 'Restart the unit',
	config_reboot_desc: 'Restarts the unit. The app will reload automatically once it is back.',
	config_reboot_btn: 'Restart',
	config_offline_note:
		'Capturing and reviewing need no internet connection. The external copy and sending to Fisqua do.',
	config_confirm_reboot_title: 'Restart the unit?',
	config_confirm_shutdown_title: 'Shut down the unit?',
	config_confirm_reboot_desc:
		'The unit will restart and the app will be back in a moment. Do not unplug the power during the restart.',
	config_confirm_shutdown_desc:
		'Wait for the screen to go dark before unplugging the power. Any capture in progress must finish first.',
	config_sending: 'Sending…',
	config_confirm_reboot_btn: 'Yes, restart',
	config_confirm_shutdown_btn: 'Yes, shut down',
	config_shutting_down: 'Shutting down the unit…',
	config_shutdown_overlay_desc: 'You can unplug the power once the screen goes dark.',
	config_rebooting: 'Restarting the unit…',
	config_reboot_overlay_desc: 'The app will be back in a moment. Do not unplug the power.',
	config_err_power_unavailable: 'Power control is not available on this unit.',
	config_err_session_expired: 'Your session expired. Log in again to shut down or restart.',
	config_err_operation: 'The operation could not be completed.'
};
