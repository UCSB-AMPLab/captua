// English message catalogue, part `adoptionOffsite`: moving a hand-made
// volume's captures into a volume from Fisqua, the offsite settings, and the
// API client's messages. en.ts assembles the parts in order; this part is
// typed against `es/adoption-offsite.ts`, so a key missing from it or extra in
// it is a type error in `npm run check`.
//
// Version: 0.5.0

import type { adoptionOffsite as adoptionOffsiteEs } from '../es/adoption-offsite';
import { formatCount } from '../../format-count';

// Counts of the adoption messages (NEH-419), singular and plural.
const adoptRecordsEn = (n: number) => (n === 1 ? '1 record' : `${formatCount(n, 'en')} records`);
const adoptImagesEn = (n: number) => (n === 1 ? '1 image' : `${formatCount(n, 'en')} images`);
const adoptGroupsEn = (n: number) => (n === 1 ? '1 group' : `${formatCount(n, 'en')} groups`);

export const adoptionOffsite: typeof adoptionOffsiteEs = {
	// ── Moving a hand-made volume's captures into a volume from Fisqua (NEH-419),
	// and a move the unit could not settle (NEH-420) ─────────────────────────
	adopt_action: 'Move the captures into a volume from Fisqua',
	adopt_action_desc:
		'Use this when the captures were taken in this volume, made by hand, and Fisqua later assigned the volume they belong to. Captua moves the captures into that volume and gives them its file names.',
	adopt_target_heading: 'Choose the volume from Fisqua',
	adopt_target_desc:
		'Captua lists the volumes that Fisqua assigned, that are empty, and that Captua does not keep only on this unit.',
	adopt_target_empty: 'There is no empty volume from Fisqua to move these captures into.',
	adopt_plan_heading: 'What Captua will do',
	adopt_plan_summary: (
		records: number,
		images: number,
		sets: number,
		source: string,
		target: string
	): string =>
		`Captua will move ${adoptRecordsEn(records)}, with ${adoptImagesEn(images)} and ${adoptGroupsEn(sets)} of color card shots, from ${source} to ${target}.`,
	adopt_plan_summary_no_sets: (
		records: number,
		images: number,
		source: string,
		target: string
	): string =>
		`Captua will move ${adoptRecordsEn(records)}, with ${adoptImagesEn(images)}, from ${source} to ${target}.`,
	adopt_plan_new_names: 'New file names',
	adopt_plan_next:
		'Captua will rename the files on this unit and upload them to the offsite copy again under the new names.',
	adopt_plan_old_copies:
		'The files already stored offsite under the old names will stay there until someone deletes them by hand.',
	adopt_plan_confirm: 'Move the captures',
	adopt_refused_title: 'Captua cannot move these captures',
	adopt_refused_unchanged: 'Captua changed nothing.',
	adopt_err_unfinished:
		'Some captures on this unit were left half moved: Captua stopped before it finished and could not put them back where they were. Until that is repaired, Captua moves no other captures.',
	adopt_err_unfinished_do: 'The Overview shows what to do.',
	adopt_err_volume_gone: (name: string): string => `${name} is no longer on this unit.`,
	adopt_err_same_volume: 'The volume you chose is this same volume.',
	adopt_err_same_volume_do: 'Choose another volume.',
	adopt_err_testing: (name: string): string =>
		`${name} is a testing volume, and Captua moves no captures between testing volumes and real ones.`,
	adopt_err_source_no_stem: (source: string): string => `${source} has no file name stem.`,
	adopt_err_target_no_stem: (target: string): string =>
		`${target} has no file name stem, so Captua cannot give the captures their new names.`,
	adopt_err_target_no_stem_do: 'Give it its stem: its Fisqua reference code.',
	adopt_err_target_not_assigned: (target: string): string =>
		`${target} has no Fisqua reference code, so Fisqua did not assign it.`,
	adopt_err_target_not_assigned_do: "Choose a volume from Fisqua's queue.",
	adopt_err_target_withdrawn: (target: string): string =>
		`Fisqua withdrew ${target} from its queue.`,
	adopt_err_sent: (name: string): string =>
		`Captua has already sent ${name} to Fisqua, or has it waiting to be sent.`,
	adopt_err_kept: (name: string): string =>
		`Captua keeps ${name} only on this unit, so it never copies its files offsite.`,
	adopt_err_kept_do: 'Include it in the current mode first.',
	adopt_err_sub_volumes: (source: string): string => `${source} contains other volumes.`,
	adopt_err_no_images: (source: string): string => `${source} has no images to move.`,
	adopt_err_open_set: (source: string): string =>
		`A group of color card shots in ${source} is not finished.`,
	adopt_err_open_set_do: (source: string): string =>
		`Take or skip the color card shots of ${source} first.`,
	adopt_err_target_not_empty: (target: string): string =>
		`${target} is not empty: it has records, images or groups of color card shots, taken or skipped, or captures were taken in it before.`,
	adopt_err_target_not_empty_do: 'Choose an empty volume.',
	adopt_err_target_names_held: (target: string): string =>
		`The offsite copy already holds files under ${target}'s file names, so Captua cannot upload the captures under those names.`,
	adopt_err_offsite_config:
		'The offsite copy of the image files is not configured correctly on this unit.',
	adopt_err_offsite_config_do: 'Ask whoever installed the unit.',
	adopt_err_storage:
		'Captua cannot write to the storage where it keeps the images, so it cannot rename the files.',
	adopt_err_outside_storage: (name: string): string =>
		`Some files of ${name} have a path outside the unit's storage, so Captua cannot move them.`,
	adopt_err_handed_over: (source: string): string =>
		`Some records of ${source} are no longer in Captured: they were sent for review, or have been reviewed.`,
	adopt_err_handed_over_do:
		'If they are in review, first withdraw the volume with "Withdraw from review".',
	adopt_err_freed: (source: string): string =>
		`Some files of ${source} are stored offsite and are not on the SD card.`,
	adopt_err_freed_do: 'Restore the volume first from "Space on the SD card".',
	adopt_err_outside_own_folder: (source: string): string =>
		`Some files of ${source} are not in the volume's own folder.`,
	adopt_err_file_missing: (source: string): string =>
		`Some files of the images or color card shots of ${source} are not on this unit.`,
	adopt_err_not_verified: (source: string): string =>
		`Not every file of ${source} is verified in the offsite copy yet.`,
	adopt_err_not_verified_do: 'Wait for Captua to finish copying them, then try again.',
	adopt_err_capture_list: (source: string, target: string): string =>
		`Captua's list of the captures of ${source} does not match the volume's files, so Captua cannot carry it over to ${target}.`,
	adopt_err_names: (source: string): string =>
		`Some files of ${source} have names that do not follow the volume's file names, so Captua cannot give them new names.`,
	adopt_err_thumbnail_shared: (source: string): string =>
		`Two images of ${source} share one thumbnail, so Captua cannot move it for both.`,
	adopt_err_unowned_files: (source: string): string =>
		`The folders of ${source} hold files that belong to none of its images or color card shots.`,
	adopt_err_name_taken:
		'Some of the new file names are already taken, on this unit or in the offsite copy.',
	adopt_err_volume_held:
		'Captua is exporting one of these volumes, copying it to a USB drive, or preparing its files for the offsite copy.',
	adopt_err_volume_held_do: 'Wait until it finishes, then try again.',
	adopt_done_heading: 'Captua moved the captures',
	adopt_done_summary: (
		records: number,
		images: number,
		sets: number,
		source: string,
		target: string
	): string =>
		`Captua moved ${adoptRecordsEn(records)}, with ${adoptImagesEn(images)} and ${adoptGroupsEn(sets)} of color card shots, from ${source} to ${target}.`,
	adopt_done_summary_no_sets: (
		records: number,
		images: number,
		source: string,
		target: string
	): string =>
		`Captua moved ${adoptRecordsEn(records)}, with ${adoptImagesEn(images)}, from ${source} to ${target}.`,
	adopt_done_uploading:
		'Captua is uploading the files to the offsite copy again, under their new names.',
	adopt_done_delete: (source: string): string => `Delete ${source}`,
	adopt_done_delete_desc: (source: string, target: string): string =>
		`${source} is now empty. If you delete it, nothing is lost: the captures are in ${target}.`,
	adopt_closed_line: (target: string): string =>
		`Captua moved this volume's captures into ${target}. No new captures can be taken in it, and it can be deleted.`,
	adopt_closed_refusal:
		"Captua moved this volume's captures into another volume, so nothing more can be captured in it.",
	// The closed volume's line and refusal once the target has been deleted, and the refusal naming the target (NEH-424).
	adopt_closed_line_deleted:
		"Captua moved this volume's captures into another volume, which has since been deleted. No new captures can be taken in it, and it can be deleted.",
	adopt_closed_refusal_into: (target: string): string =>
		`Captua moved this volume's captures into ${target}, so nothing more can be captured in it.`,
	adopt_closed_refusal_deleted:
		"Captua moved this volume's captures into another volume, which has since been deleted, so nothing more can be captured in it.",
	unsettled_heading: 'Captua did not finish moving some captures',
	unsettled_what: (source: string, target: string): string =>
		`Captua stopped while it was moving the captures from ${source} to ${target}, and it could not finish moving them or put them back in ${source}.`,
	unsettled_missing: (name: string): string => `This file is missing on the unit: ${name}`,
	unsettled_blocked: (source: string, target: string): string =>
		`Until this is repaired, no one can capture or make changes in ${source} or ${target}. Other volumes are not affected.`,
	unsettled_repair: 'Repair',
	unsettled_repair_desc:
		'Captua brings the file back from the offsite copy, checks it, and then finishes moving the captures or puts them back where they were.',
	unsettled_repairing: 'Captua is repairing the captures that were left half moved…',
	unsettled_done_finished: (target: string): string =>
		`Captua repaired the problem and finished moving the captures: they are in ${target}.`,
	unsettled_done_undone: (source: string): string =>
		`Captua repaired the problem and put the captures back in ${source}.`,
	unsettled_err_mismatch: (name: string): string =>
		`Captua could not repair the problem: the file ${name} in the offsite copy does not match its checksum.`,
	unsettled_err_absent: (name: string): string =>
		`Captua could not repair the problem: ${name} is not in the offsite copy.`,
	unsettled_err_never_copied: (name: string): string =>
		`Captua could not repair the problem: it never uploaded ${name} to the offsite copy.`,
	unsettled_no_repair:
		'Captua cannot repair the problem from here. Ask whoever installed the unit.',
	unsettled_operator:
		'No one can work in this volume for now. Captua has told the administrators what to do.',
	adopt_err_in_progress: 'Captua is already moving the captures of another volume on this unit.',
	adopt_err_in_progress_do: 'Wait until it finishes, then try again.',
	adopt_err_listing:
		'Captua could not check the offsite copy, so it cannot tell whether the new file names are already in use there.',
	adopt_err_listing_do: "Check the unit's internet connection and try again.",
	adopt_err_records_changed: (source: string): string =>
		`Records were added to ${source} while Captua was preparing to move its captures.`,
	adopt_err_records_changed_do: (source: string): string =>
		`Try again when no one is capturing in ${source}.`,
	adopt_failed_restored: 'Captua could not move the captures and left everything as it was.',
	adopt_failed_restored_do: 'Try again. If it happens again, ask whoever installed the unit.',
	adopt_failed_pending:
		'Captua stopped while it was moving the captures, and they were left half moved. When the unit starts again, Captua will finish moving them or put them back where they were.',
	adopt_failed_pending_do: 'Restart the unit.',
	adopt_done_pending:
		'Captua moved the captures. One last step is left, and Captua will do it when the unit starts again.',
	adopt_plan_project: (source: string, target: string): string =>
		`${source} and ${target} are in different projects. The records will move to the project of ${target}.`,
	adopt_err_ask_installer: 'Ask whoever installed the unit.',

	// ── Offsite settings (Settings → Offsite copy, NEH-341) ──────────────────
	offsite_set_title: 'Offsite settings',
	offsite_set_desc:
		'The bucket and the keys this unit uses for its offsite copy. Bring them on a USB stick, or type them here.',
	offsite_set_none: 'No offsite settings are saved on this unit.',
	offsite_set_bucket: 'Bucket',
	offsite_set_tenant: 'Tenant',
	offsite_set_key_id: 'Key ID',
	offsite_set_app_key: 'Application key',
	offsite_set_public_key: 'Catalog public key',
	offsite_set_key_note:
		'The keys are saved on this unit. Anyone with administrator access to the unit can read them.',
	offsite_set_import: 'Import from a USB stick',
	offsite_set_import_desc:
		'Fill in the template on your computer, save it as captua-offsite.txt at the top level of a USB stick, plug the stick into the unit and mount it under Storage. Then choose it here.',
	offsite_set_choose_drive: 'USB stick',
	offsite_set_no_drive: 'No drive is mounted. Mount the stick under Storage first.',
	offsite_set_enter: 'Enter by hand',
	offsite_set_template: 'Download the template',
	offsite_set_save: 'Check and save',
	offsite_set_saving: 'Checking the bucket…',
	offsite_set_replace: 'Replace the stored key',
	offsite_set_replace_desc: 'This unit already has a different key. Saving replaces it.',
	offsite_set_saved_restarting:
		'Saved. A restart of Captua is in progress; it takes about a minute. After the restart, Captua will use the new settings.',
	offsite_set_saved_restart_needed: 'Saved. Restart the unit to use the new settings.',
	offsite_set_unchanged: "These are already the unit's settings. Nothing was changed.",
	offsite_set_stick_deleted: 'Captua deleted the file from the stick.',
	offsite_set_stick_not_deleted:
		'Captua could not delete the file from the stick. Delete it yourself before the stick leaves the unit.',
	offsite_set_stick_kept: 'The file is still on the stick.',
	offsite_set_switch_mode: 'Choose "Offsite copy only" in Settings › This unit',
	offsite_err_busy: 'Captua is capturing or sending right now. Try again in a few minutes.',
	offsite_err_pairing: 'Captua is linking this unit to Fisqua. Try again when that ends.',
	offsite_err_restart_first:
		'The unit must restart before its offsite settings can change. Restart it under Power, then try again.',
	offsite_err_unverified:
		'Captua may have saved the settings but could not check them. Restart the unit, then check the settings here.',
	offsite_err_overridden:
		'The settings were saved, but other settings on the unit take their place. Ask whoever installed the unit.',
	offsite_err_fisqua: 'This unit is linked to Fisqua, which gives it its offsite settings.',
	offsite_err_unit_not_ready:
		'This unit cannot save offsite settings until it is updated. Ask whoever installed the unit.',
	offsite_err_held:
		'The offsite copy is on hold on this unit. The settings can be saved once the hold is lifted.',
	offsite_err_other_tenant:
		'This unit already writes under another tenant, which cannot be changed here. Ask whoever installed the unit.',
	offsite_err_replace:
		'This unit already has a different key. Check "Replace the stored key" to save the new one.',
	offsite_set_err_listing:
		'Captua could not open the bucket with these settings. Check the bucket, the key ID, the application key and the tenant, and that the unit is online.',
	offsite_err_saved_key_unusable:
		'The settings were saved, but the key the unit keeps cannot open the bucket. If this key ID has a new application key, check "Replace the stored key" and save again.',
	offsite_err_not_saved: 'The settings were not saved. Nothing on the unit changed.',
	offsite_err_not_a_drive: 'Choose a USB stick mounted under Storage.',
	offsite_err_file_missing: 'There is no captua-offsite.txt at the top level of the stick.',
	offsite_err_file_not_settings:
		'captua-offsite.txt on the stick is not a settings file made from the template.',
	offsite_err_file_unreadable: 'Captua cannot read captua-offsite.txt on the stick.',
	offsite_err_file_not_deletable:
		'Captua could not delete captua-offsite.txt from the stick afterwards, so it did not import it. Use a stick formatted as FAT32 or exFAT.',
	offsite_err_bad_line: (line: number): string =>
		`Line ${line} of captua-offsite.txt is neither a comment nor a setting.`,
	offsite_err_unknown_key: (line: number): string =>
		`Line ${line} of captua-offsite.txt has a setting the template does not have.`,
	offsite_err_duplicate: (field: string): string => `${field} appears more than once.`,
	offsite_err_missing: (field: string): string => `${field} is missing.`,
	offsite_err_empty: (field: string): string => `${field} has no value.`,
	offsite_err_bad_value: (field: string): string => `${field} is not valid.`,
	offsite_err_other: 'Captua could not save the offsite settings.',

	// ── API client messages ──────────────────────────────────────────────────
	api_power_ack: 'Command received. The unit will run it in a few seconds.',
	api_request_failed: 'Request failed'
};
