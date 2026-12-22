// English message catalogue, part `offsiteDelivery`: the offsite copies of the
// catalogue and the images, exchanging odd and even pages, delivery to Fisqua,
// and freeing space on the card. en.ts assembles the parts in order; this part
// is typed against `es/offsite-delivery.ts`, so a key missing from it or extra
// in it is a type error in `npm run check`.
//
// Version: 0.5.0

import type { offsiteDelivery as offsiteDeliveryEs } from '../es/offsite-delivery';
import { formatCount } from '../../format-count';
import { formatBytes } from '../../format-bytes';

export const offsiteDelivery: typeof offsiteDeliveryEs = {
	// ── Offsite catalogue copy (NEH-266) ─────────────────────────────────────
	backup_ind_current: (day: 'today' | 'yesterday' | 'earlier', date: string) =>
		day === 'today'
			? 'Catalog copied today'
			: day === 'yesterday'
				? 'Catalog copied yesterday'
				: `Catalog copied on ${date}`,
	backup_ind_stale: (day: 'today' | 'yesterday' | 'earlier', date: string) =>
		day === 'yesterday' ? 'No catalog copy since yesterday' : `No catalog copy since ${date}`,
	backup_ind_never: 'No verified catalog copy',
	backup_ind_off: 'Offsite copy not configured',
	backup_ind_local: 'Catalog on the scanner only',
	backup_ind_unknown: 'Could not check the state of the offsite copy',
	backup_section_title: 'Offsite copy',
	backup_section_desc:
		'Once a day, Captua copies the catalog to the destination configured when the unit was installed, and verifies that the copy is complete.',
	backup_section_catalogue:
		'The catalog is the database that links each image to its project, its volume and its place in that volume.',
	backup_section_scope: 'This copy does not include the image files.',
	backup_cfg_current: (day: 'today' | 'yesterday' | 'earlier', date: string, time: string) => {
		if (day === 'today') return `Copy verified today at ${time}.`;
		if (day === 'yesterday') return `Copy verified yesterday at ${time}.`;
		return `Copy verified on ${date} at ${time}.`;
	},
	backup_cfg_stale: (day: 'today' | 'yesterday' | 'earlier', date: string) =>
		day === 'yesterday'
			? 'The last verified copy is from yesterday.'
			: `The last verified copy is from ${date}.`,
	backup_cfg_never: 'No copy has been verified yet.',
	backup_cfg_retry: 'While the unit is on, Captua retries the copy from time to time.',
	backup_cfg_off: 'The offsite copy is not configured on this unit.',
	backup_cfg_local: 'In the current mode, Captua keeps the catalog only on this unit.',
	backup_cfg_unknown: 'Could not check the state of the offsite copy.',
	backup_cfg_last_file: 'File of the last copy',
	backup_cfg_locked: 'This is set up when the unit is installed and cannot be changed here.',

	// ── Offsite copy of the images (NEH-248, offsite-state.ts) ─────────────
	offsite_vol_label: 'Offsite copy of this volume',
	offsite_vol_received: (verified: number, total: number) =>
		`Stored offsite: ${formatCount(verified, 'en')} of ${formatCount(total, 'en')} files verified`,
	offsite_vol_uploading: (verified: number, total: number, pending: number) =>
		`Uploading: ${formatCount(verified, 'en')} of ${formatCount(total, 'en')} files verified, ${formatCount(pending, 'en')} pending`,
	offsite_vol_attention: (refused: number, verified: number, total: number, pending: number) =>
		`${refused === 1 ? '1 file needs' : `${formatCount(refused, 'en')} files need`} attention · ${formatCount(verified, 'en')} of ${formatCount(total, 'en')} verified, ${formatCount(pending, 'en')} pending`,
	offsite_attention_help:
		'The offsite copy already holds a different file with the same name. An administrator has to resolve this.',
	offsite_vol_empty: 'Offsite copy: no files to copy yet',
	offsite_vol_no_stem: 'Not stored offsite: this volume has no stem',
	offsite_vol_off: 'Offsite copy of images not configured',
	offsite_vol_misconfigured: 'Offsite copy of images configured incorrectly',
	offsite_vol_mode_off: "Scanner only: Captua keeps this volume's images on the unit",
	// A volume Captua keeps on the unit (NEH-320).
	offsite_vol_kept: "Captua keeps this volume's images only on the unit",
	kept_release_action: 'Include in the current mode',
	kept_release_title: 'Include this volume in the current mode?',
	kept_release_body:
		"Captua will copy this volume's images offsite, like any other volume's. In Fisqua mode it will also check the volume's reference code with Fisqua and then send it to Fisqua.",
	kept_release_inside:
		'If this volume holds other volumes that Captua keeps on this unit, Captua will include them in the current mode too.',
	kept_keep_action: 'Keep on this unit',
	kept_keep_title: 'Keep this volume on this unit?',
	kept_keep_body:
		"Captua keeps this volume's images on this unit, and sends it to Fisqua only once an administrator includes it.",
	kept_keep_inside: 'If this volume holds other volumes, Captua keeps them on this unit too.',
	kept_err_already_left:
		'Captua has already copied files of this volume, or of a volume inside it, offsite, or sent one of these volumes to Fisqua. So it can no longer keep this volume on this unit alone.',
	kept_err_already_kept: 'Captua already keeps this volume on this unit.',
	kept_err_not_kept: 'Captua already includes this volume in the current mode.',
	kept_err_kept_parent:
		'Captua keeps the volume that holds this one on this unit. Include that volume in the current mode first, and Captua will include this one with it.',
	kept_err_other: "Captua couldn't make the change. Try again.",
	// ── Exchanging the odd and even pages of a volume (NEH-408) ──────────────
	pgx_action: 'Exchange odd and even pages',
	pgx_title: 'Exchange the odd and even pages of this volume',
	pgx_when:
		'Use this option if the volume was captured with the cameras assigned to the wrong pages, so that in every pair of pages the odd and even pages are exchanged.',
	pgx_what:
		'Captua exchanges the odd/recto and even/verso pages of every record of the volume: both pages of each pair, pairs with one page, the earlier versions kept after a retake, the missing pages and the color card shots. No file is renamed.',
	pgx_continue: 'Continue',
	pgx_reading: 'Captua is counting the pages of the volume…',
	pgx_question: 'Exchange the pages of this volume?',
	pgx_records: (n: number) => (n === 1 ? 'one record' : `${formatCount(n, 'en')} records`),
	pgx_images: (n: number) => (n === 1 ? 'one image' : `${formatCount(n, 'en')} images`),
	pgx_shots: (n: number) =>
		n === 1 ? 'one color card shot' : `${formatCount(n, 'en')} color card shots`,
	pgx_confirm_body: (records: string, images: string, shots: string | null) =>
		`Captua will exchange the pages of ${records}: ${images}${shots ? ` and ${shots}` : ''}.`,
	pgx_nothing: 'This volume has no pages to exchange.',
	pgx_confirm: 'Exchange the pages',
	pgx_working: 'Captua is exchanging the pages…',
	pgx_done_title: 'Pages exchanged',
	pgx_done_body: (records: string, images: string, shots: string | null) =>
		`Captua exchanged the pages of ${records}: ${images}${shots ? ` and ${shots}` : ''}.`,
	pgx_cameras_note:
		'The cameras may still be assigned to the wrong pages. Check which page each camera photographs before the next capture.',
	pgx_manifest_failed: (reason: string) =>
		`Captua could not add a note of the exchange to the volume's capture manifest (${reason}). The pages were exchanged, and the problem was recorded in System activity.`,
	pgx_manifest_none:
		'This volume has no capture manifest of its own, so Captua added no note of the exchange to it.',
	pgx_err_title: 'Captua cannot exchange the pages',
	pgx_err_published:
		"Fisqua has published this volume, so Captua cannot exchange the volume's pages. To change a record's pages, capture that record again.",
	pgx_err_in_review:
		'This volume is in review. First withdraw it with "Withdraw from review", then exchange its pages and send it for review again.',
	pgx_err_capture_running: 'The cameras are in use. Try again after the capture.',
	pgx_err_offsite:
		'Captua is freeing space on this volume or restoring its files. Try again when that is done.',
	pgx_err_adoption:
		'Captua is moving captures between volumes, or did not finish an earlier move. Try again once the move is done.',
	pgx_err_held:
		'Captua is exporting this volume, copying it, or copying its files to the offsite copy. Try again when that is done.',
	pgx_err_changed:
		'Records were added to the volume while the exchange was being prepared. Try again.',
	pgx_err_other: 'Captua could not exchange the pages. Try again.',
	pd_kept_on_unit: 'Keep on this unit',
	pd_kept_on_unit_offline: 'In "Scanner only" mode, Captua keeps every new volume on this unit.',
	pd_kept_on_unit_help:
		'For test volumes: Captua keeps its images only on this unit and does not check its reference code with Fisqua until an administrator includes it.',
	offsite_vol_unknown: 'Could not check the offsite copy of this volume',
	offsite_last_verified: (
		day: 'today' | 'yesterday' | 'earlier',
		date: string,
		time: string
	): string => {
		if (day === 'today') return `last verified today at ${time}`;
		if (day === 'yesterday') return `last verified yesterday at ${time}`;
		return `last verified on ${date} at ${time}`;
	},
	offsite_unit_title: 'Image files',
	offsite_unit_off: 'The offsite copy of the image files is not configured on this unit.',
	offsite_unit_mode_off: 'In the current mode, Captua keeps the image files only on this unit.',
	offsite_unit_misconfigured:
		'The offsite copy of the image files is not configured correctly on this unit. An administrator has to correct the configuration.',
	offsite_unit_empty: 'There are no image files to copy yet.',
	offsite_unit_volumes: (received: number, volumes: number) =>
		`${formatCount(received, 'en')} of ${formatCount(volumes, 'en')} ${volumes === 1 ? 'volume' : 'volumes'} stored offsite in full.`,
	offsite_unit_files: (verified: number, total: number, pending: number) =>
		`${formatCount(verified, 'en')} of ${formatCount(total, 'en')} files verified, ${formatCount(pending, 'en')} pending.`,
	offsite_unit_refused: (refused: number): string =>
		refused === 1
			? '1 file needs attention.'
			: `${formatCount(refused, 'en')} files need attention.`,
	offsite_cfg_last_verified: (
		day: 'today' | 'yesterday' | 'earlier',
		date: string,
		time: string
	): string => {
		if (day === 'today') return `Last file verified today at ${time}.`;
		if (day === 'yesterday') return `Last file verified yesterday at ${time}.`;
		return `Last file verified on ${date} at ${time}.`;
	},
	offsite_cfg_never: 'No file has been verified yet.',

	// ── Delivery to Fisqua (fisqua-state.ts) ──────────────────────────────
	// `day`, `date` and `time` as in offsite_last_verified.
	fisqua_vol_label: 'Delivery of this volume to Fisqua',
	fisqua_when: (day: 'today' | 'yesterday' | 'earlier', date: string, time: string): string => {
		if (day === 'today') return `today at ${time}`;
		if (day === 'yesterday') return `yesterday at ${time}`;
		return `on ${date} at ${time}`;
	},
	fisqua_out_none: 'Not sent to Fisqua yet',
	fisqua_out_waiting: 'Waiting for the complete offsite copy before sending to Fisqua',
	fisqua_out_sending: 'Captua is sending the capture manifest to Fisqua',
	fisqua_out_failed: (
		day: 'today' | 'yesterday' | 'earlier',
		date: string,
		time: string
	): string => {
		const when =
			day === 'today'
				? `today at ${time}`
				: day === 'yesterday'
					? `yesterday at ${time}`
					: `on ${date} at ${time}`;
		return `Captua could not send the capture manifest to Fisqua; it will try again ${when}`;
	},
	fisqua_out_failed_no_time:
		'Captua could not send the capture manifest to Fisqua; it will try again',
	fisqua_out_not_exportable: 'Not sent to Fisqua: Captua cannot build the capture manifest',
	fisqua_out_refused_by_fisqua: 'Fisqua refused the capture manifest',
	fisqua_out_delivered: 'Sent to Fisqua; waiting for its status',
	fisqua_out_superseded: 'Not sent: a later send for review replaced it',
	fisqua_out_withdrawn: 'Not sent: the volume was withdrawn from review',
	fisqua_st_received: 'Fisqua received the volume',
	fisqua_st_registered: 'Fisqua registered the volume',
	fisqua_st_preparing_review: 'Fisqua is preparing the volume for capture QC',
	fisqua_st_in_capture_qc: "Fisqua is reviewing the volume's capture",
	fisqua_st_retakes_requested: 'Fisqua asks for some records to be captured again',
	fisqua_st_approved: 'Fisqua approved the capture of every record',
	fisqua_st_queued: 'Queued in Fisqua',
	fisqua_st_running: 'Fisqua is processing the volume',
	fisqua_st_review_pending: 'The processed images are waiting for review in Fisqua',
	fisqua_st_published: 'Published in Fisqua',
	fisqua_st_refused: 'Fisqua refused the volume',
	fisqua_st_superseded: 'Fisqua replaced this manifest with a later one',
	fisqua_st_failed: 'Fisqua could not process the volume',
	fisqua_st_unknown: 'Fisqua does not know this volume yet',
	fisqua_st_other: 'Fisqua reports a status this version of Captua does not know',
	fisqua_checked: (day: 'today' | 'yesterday' | 'earlier', date: string, time: string): string => {
		if (day === 'today') return `checked today at ${time}`;
		if (day === 'yesterday') return `checked yesterday at ${time}`;
		return `checked on ${date} at ${time}`;
	},
	fisqua_problems: (n: number): string =>
		n === 1 ? '1 problem' : `${formatCount(n, 'en')} problems`,
	// Fisqua's own text, as it sent it.
	fisqua_notes: (n: number): string => (n === 1 ? '1 note' : `${formatCount(n, 'en')} notes`),
	fisqua_more: (n: number): string => `and ${formatCount(n, 'en')} more`,
	fisqua_note_unlisted_object: (key: string): string =>
		`The offsite copy holds a file the capture manifest does not name: ${key}`,
	fisqua_note_missing_object: (key: string): string =>
		`The capture manifest names a file the offsite copy does not hold; Fisqua does not read it to process the volume: ${key}`,
	fisqua_rule_bad_request:
		'Fisqua refused the capture manifest as malformed, without naming a problem.',
	fisqua_rule_payload_too_large:
		'Fisqua refused the capture manifest as too large, without naming a problem.',
	fisqua_problem_from_fisqua: (message: string): string => `From Fisqua: ${message}`,
	fisqua_incident_object_missing:
		'Fisqua could not find some files in the offsite copy that Captua had already verified there. An administrator has to check the offsite copy and find out what happened to them. The missing files are listed below.',
	fisqua_role_single: 'Single image',
	fisqua_kind_capture: 'Master file',
	fisqua_kind_preview: 'Preview',
	fisqua_history: (n: number): string => `Earlier sends (${formatCount(n, 'en')})`,
	fisqua_cfg_token:
		'Fisqua does not accept the token configured on this unit, so Captua has stopped sending volumes to Fisqua and checking their status. An administrator has to correct CAPTUA_FISQUA_TOKEN and restart Captua.',
	fisqua_cfg_not_found:
		'Fisqua does not recognize the address configured on this unit, so Captua has stopped sending volumes to Fisqua and checking their status. An administrator has to correct CAPTUA_FISQUA_ENV, CAPTUA_FISQUA_BASE_URL or CAPTUA_OFFSITE_TENANT and restart Captua.',
	fisqua_cfg_redirect:
		'Requests to the Fisqua address configured on this unit are redirected to another address. Captua does not follow it, so as not to send the token to another site, and has stopped sending volumes to Fisqua and checking their status. An administrator has to correct CAPTUA_FISQUA_ENV or CAPTUA_FISQUA_BASE_URL and restart Captua.',
	fisqua_cfg_version:
		'Fisqua does not read the capture manifests this version of Captua writes, so Captua has stopped sending volumes to Fisqua and checking their status. An administrator has to update Captua, or ask for Fisqua to be updated.',
	fisqua_cfg_other:
		"Fisqua does not accept this unit's configuration, so Captua has stopped sending volumes to Fisqua and checking their status. An administrator has to check the unit's Fisqua settings and restart Captua.",
	fisqua_unit_title: 'Fisqua',
	fisqua_unit_off: 'Sending to Fisqua is not configured on this unit.',
	fisqua_unit_env_production:
		"Captua sends each volume's capture manifest to Fisqua once the volume is in review and its offsite copy is complete.",
	fisqua_unit_env_staging:
		"Captua sends each volume's capture manifest to Fisqua's test service (staging) once the volume is in review and its offsite copy is complete.",
	fisqua_unit_send_none: 'Captua has not sent anything to Fisqua since the last restart.',
	fisqua_unit_send_done: (
		delivered: number,
		refused: number,
		failed: number,
		waiting: number
	): string =>
		`Last send: ${formatCount(delivered, 'en')} delivered, ${formatCount(refused, 'en')} refused, ${formatCount(failed, 'en')} to try again, ${formatCount(waiting, 'en')} waiting for the offsite copy.`,
	fisqua_unit_send_config_error: 'Last send: stopped by the configuration error below.',
	fisqua_unit_send_error:
		'Captua could not finish the last send. It tries again after the next image upload to the offsite copy.',
	fisqua_unit_send_stopped:
		'Captua stopped the last send before it finished, and continues after the next image upload to the offsite copy.',
	fisqua_unit_send_other: 'Captua sent nothing to Fisqua on its last run.',
	fisqua_unit_poll_none: 'Captua has not asked Fisqua for a status since the last restart.',
	fisqua_unit_poll_done: (asked: number, answered: number): string =>
		`Last status check: Captua asked about ${asked === 1 ? '1 volume' : `${formatCount(asked, 'en')} volumes`}, and Fisqua answered for ${formatCount(answered, 'en')}.`,
	fisqua_unit_poll_config_error: 'Last status check: stopped by the configuration error below.',
	fisqua_unit_poll_error: 'Captua could not finish the last status check. It asks again later.',
	fisqua_unit_poll_cooling:
		'Last status check: Fisqua asked Captua to wait. Captua asks again later.',
	fisqua_unit_poll_other: 'On its last check, Captua asked Fisqua about no volumes.',

	// ── Freeing space on the card and restoring (NEH-248, offsite-free.ts) ──
	offsite_vol_stored: 'Stored offsite',
	offsite_vol_freed: (files: number, bytes: number): string =>
		`${files === 1 ? '1 file' : `${formatCount(files, 'en')} files`} freed from the SD card (${formatBytes(bytes, 'en')})`,
	offsite_manage_open: 'Space on the SD card',
	offsite_manage_intro:
		"When you free space, Captua removes from the SD card this volume's images and previews that are already verified in the offsite copy. It keeps the thumbnails, so the volume can still be browsed.",
	offsite_free_action: 'Free space on the SD card',
	offsite_restore_action: 'Restore to the SD card',
	offsite_planning: 'Captua is checking what it can free…',
	offsite_free_confirm_title: 'Free space on the SD card?',
	offsite_plan_will_free: (files: number, bytes: number): string =>
		files === 1
			? `Captua will remove 1 file (${formatBytes(bytes, 'en')}) from the SD card. It will still be stored in the offsite copy.`
			: `Captua will remove ${formatCount(files, 'en')} files (${formatBytes(bytes, 'en')}) from the SD card. They will still be stored in the offsite copy.`,
	// NEH-380: whether freed files can be brought back to this unit (`restorable`).
	offsite_free_restorable: 'An administrator can restore these files to the card later.',
	offsite_free_not_restorable:
		'The files will stay stored in the offsite copy, but this unit cannot read it: from here it will not be possible to restore them to the card or to export the volume.',
	offsite_free_check_note:
		"Before it removes each file, Captua compares its checksum with the offsite copy's again. This can take several minutes.",
	offsite_plan_nothing: 'Captua found no files it can free on this volume.',
	offsite_plan_left: (n: number): string =>
		n === 1
			? 'Captua will leave 1 file on the SD card:'
			: `Captua will leave ${formatCount(n, 'en')} files on the SD card:`,
	offsite_free_confirm: 'Free space',
	offsite_running_free: 'Captua is freeing space on the SD card…',
	offsite_running_close_note:
		"You can close this window: Captua will keep working, and you will see the result in the volume's offsite copy line.",
	offsite_free_done_title: 'Captua finished freeing space',
	offsite_free_done: (files: number, bytes: number): string =>
		files === 0
			? 'Captua removed no file from the SD card.'
			: files === 1
				? `Captua removed 1 file (${formatBytes(bytes, 'en')}) from the SD card.`
				: `Captua removed ${formatCount(files, 'en')} files (${formatBytes(bytes, 'en')}) from the SD card.`,
	offsite_done_left: (n: number): string =>
		n === 1
			? 'Captua left 1 file on the SD card:'
			: `Captua left ${formatCount(n, 'en')} files on the SD card:`,
	offsite_restore_confirm_title: 'Restore the volume to the SD card?',
	offsite_restore_confirm_body: (files: number, bytes: number): string =>
		files === 1
			? `Captua will copy the freed file (${formatBytes(bytes, 'en')}) back to the SD card from the offsite copy, and check its checksum before it puts the file in place.`
			: `Captua will copy the ${formatCount(files, 'en')} freed files (${formatBytes(bytes, 'en')}) back to the SD card from the offsite copy, and check each one's checksum before it puts the file in place.`,
	offsite_restore_space_note:
		'Make sure the SD card has that much free space. This can take a long time, depending on the connection.',
	offsite_restore_confirm: 'Restore',
	offsite_running_restore: 'Captua is restoring the files to the SD card…',
	offsite_restore_done_title: 'Captua finished restoring the volume',
	offsite_restore_done: (files: number, bytes: number): string =>
		files === 0
			? 'Captua restored no file.'
			: files === 1
				? `Captua restored 1 file (${formatBytes(bytes, 'en')}) to the SD card.`
				: `Captua restored ${formatCount(files, 'en')} files (${formatBytes(bytes, 'en')}) to the SD card.`,
	offsite_restore_left: (n: number): string =>
		n === 1
			? 'Captua could not restore 1 file:'
			: `Captua could not restore ${formatCount(n, 'en')} files:`,
	offsite_err_no_stem:
		'This volume has no stem, so none of its files are stored offsite, and there is nothing to free or restore.',
	offsite_err_not_received:
		'Not every file of this volume is verified in the offsite copy yet. Wait for Captua to finish copying them.',
	offsite_err_listing:
		'Captua could not reach the offsite copy, so it checked and removed nothing. Try again later.',
	offsite_err_no_read_remote:
		'This unit is not set up to restore: it needs read access to the offsite copy. Ask whoever installed the unit to set it up.',
	offsite_err_not_in_own_folder:
		"Some of this volume's files are not yet in the volume's own folder, so Captua cannot free or restore them. Captua moves them there at startup: restart the unit and try again. If Captua still cannot free or restore them after the restart, an administrator has to check those files.",
	offsite_err_job_running:
		'Captua is already freeing or restoring files of this volume. Wait for it to finish.',
	offsite_err_records_not_sent:
		'This volume has records that have not been sent to review. Send them to review first, then free space.',
	offsite_err_drive_unavailable:
		'The storage drive set for projects is not available. Connect and activate it, or go back to internal storage, then try again.',
	offsite_err_drive_not_directory:
		'The storage path set for projects is not a folder. Activate the drive again, or go back to internal storage, then try again.',
	offsite_err_drive_not_mounted:
		'The storage path set for projects is not on a connected drive. Connect and activate the drive, or go back to internal storage, then try again.',
	offsite_err_plan: 'Captua could not check what it can free. Try again in a moment.',
	offsite_err_free: 'Captua could not start freeing space. Try again in a moment.',
	offsite_err_restore: 'Captua could not start restoring the volume. Try again in a moment.',
	offsite_err_job_free:
		"Captua stopped before it finished freeing space. Check the volume's offsite copy line and try again.",
	offsite_err_job_restore:
		"Captua stopped before it finished restoring the volume. Check the volume's offsite copy line and try again.",
	offsite_err_job_lost:
		"Captua lost track of this task, perhaps after a restart. Check the volume's offsite copy line before you try again.",
	offsite_err_poll:
		"Captua could not be reached while it worked. It may still be working: check the volume's offsite copy line in a few minutes.",
	offsite_reason_no_preview_digest: (n: number): string =>
		n === 1
			? '1 preview has no SHA-256 checksum recorded yet. Captua keeps it on the SD card, because that checksum can only be computed from the file on the unit.'
			: `${formatCount(n, 'en')} previews have no SHA-256 checksum recorded yet. Captua keeps them on the SD card, because that checksum can only be computed from the file on the unit.`,
	offsite_reason_not_in_bucket: (n: number): string =>
		n === 1
			? '1 file is not in the offsite copy.'
			: `${formatCount(n, 'en')} files are not in the offsite copy.`,
	offsite_reason_listed_without_sha1: (n: number): string =>
		n === 1
			? '1 file is listed in the offsite copy without a checksum to compare.'
			: `${formatCount(n, 'en')} files are listed in the offsite copy without a checksum to compare.`,
	offsite_reason_bucket_sha1_differs: (n: number): string =>
		n === 1
			? 'For 1 file, the offsite copy does not match the file on the SD card.'
			: `For ${formatCount(n, 'en')} files, the offsite copy does not match the file on the SD card.`,
	offsite_reason_local_file_missing: (n: number): string =>
		n === 1
			? '1 file is not on the SD card.'
			: `${formatCount(n, 'en')} files are not on the SD card.`,
	offsite_reason_local_file_unreadable: (n: number): string =>
		n === 1
			? 'Captua could not read 1 file on the SD card.'
			: `Captua could not read ${formatCount(n, 'en')} files on the SD card.`,
	offsite_reason_local_sha1_differs: (n: number): string =>
		n === 1
			? '1 file on the SD card does not match its offsite copy.'
			: `${formatCount(n, 'en')} files on the SD card do not match their offsite copy.`,
	offsite_reason_changed: (n: number): string =>
		n === 1
			? '1 file was changed or deleted while Captua was working.'
			: `${formatCount(n, 'en')} files were changed or deleted while Captua was working.`,
	offsite_reason_records_not_sent: (n: number): string =>
		n === 1
			? '1 file belongs to a record that was not sent to review when Captua reached it. Send the records to review, then free space again.'
			: `${formatCount(n, 'en')} files belong to records that were not sent to review when Captua reached them. Send the records to review, then free space again.`,
	offsite_reason_could_not_remove: (n: number): string =>
		n === 1
			? 'Captua could not remove 1 file from the SD card.'
			: `Captua could not remove ${formatCount(n, 'en')} files from the SD card.`,
	offsite_reason_outside_storage: (n: number): string =>
		n === 1
			? "1 file has a path outside the unit's storage."
			: `${formatCount(n, 'en')} files have a path outside the unit's storage.`,
	offsite_reason_local_file_differs: (n: number): string =>
		n === 1
			? 'For 1 file, the SD card already holds a different file with the same name; Captua left it as it was.'
			: `For ${formatCount(n, 'en')} files, the SD card already holds different files with the same names; Captua left them as they were.`,
	offsite_reason_copy_failed: (n: number): string =>
		n === 1
			? 'Captua could not copy 1 file from the offsite copy.'
			: `Captua could not copy ${formatCount(n, 'en')} files from the offsite copy.`,
	offsite_reason_sha1_differs: (n: number): string =>
		n === 1
			? '1 file copied from the offsite copy did not match its checksum; Captua discarded it.'
			: `${formatCount(n, 'en')} files copied from the offsite copy did not match their checksums; Captua discarded them.`,
	offsite_reason_could_not_write: (n: number): string =>
		n === 1
			? 'Captua could not write 1 file to the SD card.'
			: `Captua could not write ${formatCount(n, 'en')} files to the SD card.`,
	offsite_reason_other: (n: number): string =>
		n === 1 ? '1 file, for another reason.' : `${formatCount(n, 'en')} files, for other reasons.`
};
