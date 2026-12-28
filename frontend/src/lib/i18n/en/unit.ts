// English message catalogue, part `unit`: the unit's mode, version, time zone
// and kind of camera, the testing space and account, the USB copy of a testing
// volume, and connecting to Fisqua. en.ts assembles the parts in order; this
// part is typed against `es/unit.ts`, so a key missing from it or extra in it
// is a type error in `npm run check`.
//
// Version: 0.5.0

import type { unit as unitEs } from '../es/unit';
import { formatCount } from '../../format-count';
import { formatDecimal } from '../../format-number';

export const unit: typeof unitEs = {
	// ── The unit's mode and projects setting (NEH-311, NEH-313) ─────────────
	unit_mode_offline: 'Scanner only',
	unit_mode_backup: 'Offsite copy only',
	unit_mode_fisqua: 'Fisqua',
	unit_section_title: 'This unit',
	unit_section_desc: "This unit's mode, Captua version, time zone and kind of camera.",
	unit_mode_card_desc:
		'Decides what leaves this unit and where its volumes come from. Changing it moves no volume or record.',
	// ── This unit: version, time zone, kind of camera (NEH-347) ───────────
	this_unit_version: 'Captua version',
	this_unit_version_unknown: 'Not available',
	this_unit_tz_label: 'Time zone',
	this_unit_tz_desc:
		"Captua uses this time zone for the dates and times on the unit's own screen. Updating Captua keeps it.",
	this_unit_tz_unknown: 'Not available',
	this_unit_tz_save: 'Save time zone',
	this_unit_tz_saved: 'Time zone saved.',
	this_unit_tz_err_unknown: 'Captua does not recognize that time zone. Choose one from the list.',
	this_unit_tz_err_unavailable:
		"This unit's version of Captua cannot change the time zone. Update Captua, then try again.",
	this_unit_tz_err_failed: 'The time zone could not be changed. Try again.',
	this_unit_camera_kind: 'Kind of camera',
	this_unit_camera_kind_unknown: 'Not available',
	this_unit_camera_kind_link: 'Change it in Settings › Cameras',
	unit_mode_legend: 'Mode',
	unit_mode_offline_desc:
		'Captua keeps the images and the catalog only on this unit. Volumes are created here.',
	unit_mode_backup_desc:
		'Images and the catalog are copied to the bucket. Volumes are created here.',
	unit_mode_fisqua_desc:
		"Volumes come from Fisqua's queue. Handovers, status and review decisions go over the link. Operators can't create volumes; an administrator can, and each change is logged.",
	unit_current: 'Current mode',
	unit_mode_set_by: (name: string, date: string) => `Chosen by ${name} on ${date}.`,
	unit_mode_set_by_unit: (date: string) =>
		`Captua chose it when the unit first started, on ${date}.`,
	unit_mode_set_before:
		'Chosen with a version of Captua before 0.4.0, which did not record who chose it or when.',
	unit_projects_title: 'Projects',
	unit_projects_desc: 'Only in "Scanner only" mode. Off: every volume is in one list.',
	unit_projects_toggle: 'Use projects',
	unit_try_again: 'Try again',
	unit_leave_fisqua_title: 'Leaving Fisqua mode',
	unit_leave_fisqua_body:
		'Handovers not yet sent wait on the unit, and go to Fisqua if the unit returns to Fisqua mode. Nothing is deleted.',
	unit_leave_fisqua_confirm: (label: string) => `Switch to "${label}"`,
	unit_refused_title: (target: string, current: string) =>
		`The unit can't switch to ${target === 'Fisqua' ? target : `"${target}"`} mode. It stays in "${current}".`,
	unit_problem_offsite_not_configured:
		'The offsite copy of the images is not configured on this unit. It is set when the unit is provisioned.',
	unit_problem_catalogue_dump_not_configured:
		"The catalog's offsite copy is not configured or has no encryption key. It is set when the unit is provisioned.",
	unit_problem_fisqua_not_configured:
		'The link to Fisqua is not configured on this unit. It is set when the unit is provisioned.',
	unit_problem_fisqua_unreachable:
		"Fisqua could not be reached. Check the unit's connection and try again.",
	unit_problem_offsite_held:
		'The offsite copy is on hold on this unit, so nothing can be sent to Fisqua until the hold is lifted.',
	unit_problem_mode_changed:
		"Someone else changed the unit's settings meanwhile. Captua has read them again: check the mode and try again.",
	unit_problem_other: "Captua couldn't change the mode, for a reason it doesn't recognize.",
	// Leaving "Scanner only" with volumes Captua keeps on the unit (NEH-320).
	unit_problem_kept_volumes_decision:
		'Captua keeps volumes made in "Scanner only" mode on this unit. Choose whether Captua includes them or keeps them here.',
	unit_kept_title: 'Volumes Captua keeps on this unit',
	unit_kept_body: (label: string) =>
		`Captua keeps these volumes, made in "Scanner only" mode, on this unit. Choose whether Captua includes them in "${label}" mode or keeps them here.`,
	unit_kept_catalogue:
		'If you choose to keep them here, Captua copies their records with the catalog and keeps their images only on this unit.',
	unit_kept_files: (n: number) => (n === 1 ? '1 file' : `${formatCount(n, 'en')} files`),
	unit_kept_include: 'Include them',
	unit_kept_keep: 'Keep them here',
	unit_err_save: "Captua couldn't save the unit mode. Try again.",
	unit_err_load: "Captua couldn't read the unit mode.",
	nav_volumes: 'Volumes',
	vols_count: (n: number) => (n === 1 ? '1 volume' : `${formatCount(n, 'en')} volumes`),
	vols_search_label: 'Search',
	vols_search_placeholder: 'Name, stem or reference code',
	vols_stage_label: 'Stage',
	vols_stage_all: 'All stages',
	vols_col_stem: 'Stem',
	vols_empty: 'There are no volumes on this unit.',
	vols_load_error: "Captua couldn't load the volumes.",
	vol_back_to_volumes: 'Back to Volumes',
	pd_field_stem_fisqua: 'FILE NAME STEM (FISQUA REFERENCE CODE)',
	pd_fisqua_admin_note:
		"The unit is in Fisqua mode. Volumes normally come from Fisqua's queue. The stem must be a reference code that exists in Fisqua; it is checked when you save, and the change is recorded in the log.",
	pd_fisqua_codes_readonly:
		'The unit is in Fisqua mode: the stem comes from Fisqua, and only an administrator can change it.',
	pd_err_unknown_reference_code: (code: string) =>
		`Fisqua has no description with the code ${code}. Check the code in Fisqua.`,
	pd_err_stem_required_fisqua:
		"In Fisqua mode a volume's stem is its Fisqua reference code, so it can't be empty.",
	pd_fisqua_unreachable_title: "Fisqua couldn't be reached to check the code",
	pd_fisqua_no_lookup_title: "This Fisqua can't check reference codes",
	pd_fisqua_list_instead:
		"The volume can't be saved now. You can import a list file exported from Fisqua in Cola instead.",
	pd_err_volumes_from_fisqua:
		"In Fisqua mode, volumes come from Fisqua's queue. Only an administrator can create a volume or change its stem or reference code.",
	pd_search_list_label: 'Fisqua descriptions',
	pd_search_searching: 'Captua is searching Fisqua…',
	pd_search_none: 'Fisqua has no description that matches.',
	pd_search_count: (n: number) =>
		n === 1 ? '1 description' : `${formatCount(n, 'en')} descriptions`,
	pd_search_unavailable:
		"Captua can't search Fisqua right now. You can still type the full reference code.",
	pd_stem_search_help:
		'Type at least 3 characters of the reference code or of the title, and choose the Fisqua description that matches.',
	pd_level_fonds: 'Fonds',
	pd_level_subfonds: 'Subfonds',
	pd_level_series: 'Series',
	pd_level_subseries: 'Subseries',
	pd_level_file: 'File',
	pd_level_item: 'Item',
	pd_level_collection: 'Collection',
	pd_level_section: 'Section',
	pd_level_volume: 'Volume',
	queue_unit_mode: (label: string) => `Unit mode: ${label}`,
	queue_fisqua_volumes_line:
		"Volumes come from Fisqua's queue. To add a volume, ask for it to be added to the queue in Fisqua.",
	queue_import_err_volumes_from_fisqua:
		"In Fisqua mode only an administrator can import a list: volumes come from Fisqua's queue.",

	// ── Settings → Testing: the testing space (NEH-391) ──
	config_section_testing: 'Testing',
	testing_desc:
		'The testing space is one shared account for practice and tests. Its projects and volumes stay on this unit and are never sent to Fisqua or copied offsite. Testing volumes are removed after the term set here.',
	testing_state_label: 'Status',
	testing_state_on: 'On',
	testing_state_off: 'Off',
	testing_account_label: 'Testing account',
	testing_account_none: 'No testing account yet',
	testing_counts: (projects: number, volumes: number): string =>
		`${formatCount(projects, 'en')} testing ${projects === 1 ? 'project' : 'projects'} and ${formatCount(volumes, 'en')} testing ${volumes === 1 ? 'volume' : 'volumes'}`,
	testing_username_label: 'Username',
	testing_password_label: 'Password',
	testing_expiry_label: 'Days without a new capture before Captua removes a testing volume',
	testing_expiry_hint: 'A whole number from 1 to 365.',
	testing_switch_on: 'Switch on',
	testing_switch_off: 'Switch off',
	testing_off_confirm_text:
		'The testing account can no longer sign in and is signed out everywhere. Its projects and volumes stay until they expire.',
	testing_off_confirm: 'Switch off the testing space',
	testing_term_save: 'Save term',
	testing_new_username_label: 'New username',
	testing_rename: 'Rename account',
	testing_new_password_label: 'New password',
	testing_password_set: 'Set new password',
	testing_password_signout: 'Changing the password signs out everyone using the testing account.',
	testing_saved: 'Saved.',
	testing_err_username: 'Enter a username of 1 to 150 characters.',
	testing_err_password_empty: 'Enter a password.',
	testing_err_days: 'Enter a whole number of days from 1 to 365.',
	testing_err_account_required: 'Enter a username and a password to create the testing account.',
	testing_err_space_off: 'The testing space is off. Switch it on first.',
	testing_err_username_taken: 'That username is already in use. Choose another.',
	testing_err_account_exists: 'The testing account already exists.',
	testing_err_no_account: 'There is no testing account yet.',
	testing_err_password_invalid:
		'That password has characters that cannot be stored. Choose another.',
	testing_err_generic: 'The change could not be saved. Try again.',
	testing_err_load: 'Captua could not load the testing space. Reload the page to try again.',

	// ── The testing account's own screens (NEH-391) ──
	testing_expires_on: (date: string): string => `Captua will remove this volume on ${date}.`,
	testing_expires_due: 'Captua removes this volume at its next clean-up, within the hour.',
	testing_err_reserve:
		'Not enough free space is left to capture into testing volumes. What is left is kept for real work.',
	testing_err_project_directory_taken:
		'Another project already has a name like this one. Choose a name that differs by more than capital letters, accents or punctuation.',
	testing_err_project_name_invalid:
		'This name cannot be used. Choose a shorter name with at least one letter or digit.',
	testing_err_volume_codes:
		"The testing account does not set a volume's file name stem or reference code.",
	testing_err_not_found:
		'This is not in the testing space or no longer exists. Captua removes testing volumes when their term ends.',
	testing_err_other: 'Captua could not do this. Try again.',
	testing_err_project_not_empty:
		'This project still has volumes. Move or delete them first, then delete the project.',
	testing_err_project_files_held:
		'Captua still keeps files in this project that belong to other records. Tell an administrator, who has to move those records.',
	testing_err_project_storage:
		'Captua cannot read one of the drives that hold testing files right now. Tell an administrator, who has to check the drive.',
	testing_err_volume_busy:
		'Captua could not delete the volume: it is in use, or Captua cannot read its files. Try again later.',
	testing_delete_volume_confirm:
		'This removes the volume with its records and images. It cannot be undone.',
	testing_download_pictures: 'Download pictures',
	testing_cameras_not_set_up:
		'The cameras are not set up, so captures cannot be taken yet. Ask an administrator to set them up.',
	testing_overview_title: 'Testing space',
	testing_overview_body:
		'Practice here: create projects and volumes, capture into them and download the pictures. Everything stays on this unit, and Captua removes each testing volume a set number of days after its last capture.',
	testing_overview_go: 'Go to Projects',
	testing_reserve_label: 'Free space kept for real work, in GB',
	testing_reserve_hint:
		'A whole number from 1 to 10000. When free space falls below it, captures into testing volumes are refused.',
	testing_reserve_free: (gb: number): string => `Free now: ${formatDecimal(gb, 'en', 1)} GB`,
	testing_reserve_free_unknown: 'Captua could not read the free space.',
	testing_reserve_save: 'Save reserve',
	testing_err_reserve_value: 'Enter a whole number of GB from 1 to 10000.',
	testing_clear: 'Clear the testing space',
	testing_clear_confirm_text:
		'Captua will remove every testing project and volume now, with their pictures. The testing account and these settings stay. This cannot be undone.',
	testing_clear_confirm: 'Clear now',
	testing_cleared: (projects: number, volumes: number): string =>
		`Captua removed ${formatCount(projects, 'en')} ${projects === 1 ? 'project' : 'projects'} and ${formatCount(volumes, 'en')} ${volumes === 1 ? 'volume' : 'volumes'}.`,
	testing_cleared_skipped: (n: number): string =>
		n === 1
			? `Captua did not remove ${formatCount(n, 'en')} volume because it was being captured into.`
			: `Captua did not remove ${formatCount(n, 'en')} volumes because they were being captured into.`,
	testing_format_jpeg: 'JPEG only',
	testing_format_raw: 'RAW and JPEG',
	testing_format_note: "RAW files are much larger and fill the unit's space sooner.",
	testing_format_applies: 'A change applies only to the captures made after it.',
	testing_format_current: (format: string): string => `Capture format: ${format}`,
	testing_err_capture_format_unavailable: "The unit's cameras do not offer this format.",
	testing_err_clear: 'Captua could not clear the testing space. Try again.',
	testing_err_purge_running:
		'Old testing work is being removed right now. Try again in a few minutes.',

	// ── Copy a testing volume's pictures to a USB drive (NEH-391) ──
	testing_usb_copy: 'Copy to USB drive',
	testing_usb_start: 'Copy',
	testing_usb_loading: 'Looking for USB drives…',
	testing_usb_refresh: 'Refresh',
	testing_usb_none:
		'No USB drive found. Plug in a USB drive formatted as FAT32 or exFAT and press Refresh.',
	testing_usb_list_label: 'USB drives',
	testing_usb_drive: (name: string, size: string, fileSystem: string): string =>
		`${name}, ${size}, ${fileSystem}`,
	testing_usb_err_list: 'Captua could not read the USB drives. Press Refresh to try again.',
	testing_usb_starting: 'Starting the copy…',
	testing_usb_files: (done: number, total: number): string =>
		`${formatCount(done, 'en')} of ${formatCount(total, 'en')} files copied`,
	testing_usb_bytes: (done: string, total: string): string => `${done} of ${total}`,
	testing_usb_progress_label: 'Copy progress',
	testing_usb_close_note: 'Closing this window does not stop the copy.',
	testing_usb_done: (folder: string): string =>
		`Captua copied the pictures to the folder ${folder} on the USB drive.`,
	testing_usb_safe: 'You can remove the USB drive.',
	testing_usb_err_not_eligible:
		'Captua cannot copy to this drive. It has to be a USB drive formatted as FAT32 or exFAT. Press Refresh and choose again.',
	testing_usb_err_copy_busy:
		'Captua is already copying to a USB drive. Wait for that copy to finish, then try again.',
	testing_usb_err_mount:
		'Captua could not open the USB drive. Pull it out, plug it in again and press Refresh.',
	testing_usb_err_full:
		'The USB drive does not have enough free space for these pictures. Use a drive with more space.',
	testing_usb_err_write: 'Captua could not write to the USB drive. Check the drive and try again.',
	testing_usb_err_name:
		'One of the picture files has a name that cannot be used on this kind of drive. An administrator has to look into it.',
	testing_usb_err_unmount:
		'Captua copied the pictures, but could not release the USB drive. Do not pull it out: an administrator has to release it first.',
	testing_usb_err_volume_empty: 'This volume has no pictures to copy.',
	testing_usb_err_real_volume: 'Only a testing volume can be copied to a USB drive.',
	testing_usb_err_volume_busy:
		'Captua is working on this volume right now. Wait a moment and try again.',
	testing_usb_err_read:
		'Captua could not read one of the pictures on the unit. An administrator has to look into it.',
	testing_usb_err_exists:
		'The USB drive already has a folder with the name Captua needs. Wait a minute and try again.',
	testing_usb_skipped: (n: number): string =>
		`${formatCount(n, 'en')} ${n === 1 ? 'picture' : 'pictures'} could not be copied. An administrator has to find out why.`,
	testing_usb_status_unreachable:
		'Captua cannot read the progress of the copy right now. The copy may still be running. Do not pull the drive out.',
	testing_usb_err_lost:
		'Captua lost track of this copy. Do not pull the drive out: an administrator has to unmount it.',

	// ── Connect to Fisqua: linking the unit to a workspace by a code (NEH-345) ──
	fisqua_link_title: 'Connect to Fisqua',
	fisqua_link_desc:
		"Link this unit to a Fisqua workspace. An administrator of the workspace approves the code on Fisqua's Scanner page.",
	fisqua_link_restart_warning:
		'Linking the unit means restarting Captua, which takes about a minute. Do not link it during a capture.',
	fisqua_link_name_label: 'Unit name',
	fisqua_link_name_hint: 'For example the archive or the room, up to 64 characters.',
	fisqua_link_name_invalid: 'Enter a name of 1 to 64 characters.',
	fisqua_link_start: 'Get a code',
	fisqua_link_requesting: 'Captua is asking Fisqua for a code…',
	fisqua_link_code_label: 'Code',
	fisqua_link_device_label: 'Device id',
	fisqua_link_expires: (s: number) => `Expires in ${s} s`,
	fisqua_link_waiting: 'Waiting for approval in Fisqua…',
	fisqua_link_lapsed: 'The code has lapsed.',
	fisqua_link_new_code: 'Get a new code',
	fisqua_link_applying: 'Code approved. Captua is linking this unit…',
	fisqua_link_restarting:
		'Unit linked. A restart of Captua is in progress; it takes about a minute.',
	fisqua_link_restart_manual: 'Unit linked. Restart the unit to finish.',
	fisqua_link_restart_btn: 'Restart the unit',
	fisqua_link_linked: (tenant: string, staging: boolean) =>
		`Unit linked to ${tenant}${staging ? " (Fisqua's test service)" : ''}.`,
	fisqua_link_current: (tenant: string) => `This unit is linked to ${tenant}.`,
	fisqua_link_mode_hint:
		'The unit is not in Fisqua mode. Until you switch to that mode, Captua does not contact Fisqua: it sends no volumes and receives no review results.',
	fisqua_link_switch_mode: 'Switch to Fisqua mode',
	fisqua_link_busy: (s: number) => `Fisqua is busy. Captua tries again in ${s} s.`,
	fisqua_link_retry: (s: number) => `Captua tries again in ${s} s.`,
	fisqua_link_network: "Captua could not reach Fisqua. Check the unit's connection.",
	fisqua_link_cannot_pair: 'This Fisqua cannot link units by code. Ask whoever installed the unit.',
	fisqua_link_lost:
		'Fisqua issued the link, but it did not reach this unit. Get a new code and approve it again.',
	fisqua_link_unknown: 'Fisqua does not recognize this code. Get a new code.',
	fisqua_link_wrong_env: 'Fisqua answered from a different environment. Captua changed nothing.',
	fisqua_link_other_workspace: (tenant: string | null) =>
		`${tenant ? `This unit is linked to ${tenant}.` : 'This unit is already linked to a workspace.'} A linked unit can only be linked again to the workspace it already has. To move it to another workspace, ask whoever installed the unit.`,
	fisqua_link_bad_payload:
		"Captua could not read Fisqua's answer and changed nothing. Get a new code.",
	fisqua_link_failed: 'Captua could not write the link settings and changed nothing.',
	fisqua_link_unverified:
		'Captua wrote the link settings but could not confirm them. Restart the unit, then check this section again.',
	fisqua_link_overridden:
		"A setting in the unit's .env file overrides the link. Ask whoever installed the unit.",
	fisqua_link_not_eligible:
		'A unit can be linked when it is in "Fisqua" mode, or in "Scanner only" mode with no link yet.',
	fisqua_link_held:
		'The offsite copy is on hold on this unit. Link the unit once the hold is lifted.',
	fisqua_link_rclone_missing:
		'This unit lacks the program that uploads files to the offsite copy, so it cannot be linked by code. Ask whoever installed the unit.',
	fisqua_link_busy_capturing: 'A capture is in progress. Link the unit once it is finished.',
	fisqua_link_device_id_invalid:
		"This unit's device id is not valid. Ask whoever installed the unit.",
	fisqua_link_script_too_old:
		"This unit's installation is too old to link by code. Update Captua, or ask whoever installed the unit.",
	fisqua_link_script_missing:
		'This unit lacks the script that writes the link settings. Update Captua, or ask whoever installed the unit.',
	fisqua_link_finishing_uploads:
		'Code approved. Captua is finishing an upload in progress before it links the unit. This can take a few minutes.',
	fisqua_link_uploads_still_running:
		'The upload in progress did not finish, and Captua changed nothing. Uploads stay paused until you restart the unit. After that, get a new code.',
	fisqua_link_restart_required:
		'Restart the unit before you get a new code. Captua may have written a link, and a link takes effect only after the unit restarts.',
	fisqua_link_last_outcome: (text: string) => `Last attempt: ${text}`,
	fisqua_link_offsite_job_running:
		'Captua is freeing space on the SD card or restoring files to it. Link the unit once that has finished.',
	fisqua_link_offsite_save_running:
		'Captua is saving the offsite settings. Link the unit once that has finished.',
	fisqua_link_finishing_offsite_jobs:
		'Code approved. Before it links the unit, Captua is finishing freeing space on the SD card or restoring files to it. This can take a few minutes.',
	fisqua_link_offsite_jobs_still_running:
		'Captua did not finish freeing space on the SD card or restoring files to it within ten minutes, so it changed nothing. Get a new code once that has finished.',
	fisqua_link_prepare_failed:
		'Captua could not prepare the link settings and changed nothing. Get a new code.',
	fisqua_link_shutting_down:
		'Captua was shutting down and changed nothing. Get a new code once it is running again.',
	fisqua_link_cancel_failed: 'Captua could not cancel the code. Try again.',
	fisqua_link_generic: 'Captua could not link the unit, for a reason it does not recognize.',
	fisqua_link_err_read:
		'Captua could not read the state of the link. It tries again every few seconds.'
};
