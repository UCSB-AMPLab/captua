// English message catalogue, part `projects`: users, the project list, project
// detail with its volumes, the volume workspace, sending for review and the
// capture manifest for Fisqua. en.ts assembles the parts in order; this part
// is typed against `es/projects.ts`, so a key missing from it or extra in it
// is a type error in `npm run check`.
//
// Version: 0.5.0

import type { projects as projectsEs } from '../es/projects';
import { formatCount } from '../../format-count';

export const projects: typeof projectsEs = {
	// ── Users ────────────────────────────────────────────────────────────────
	users_title: 'User Management',
	users_subtitle: 'Access control and staff roles',
	users_new: 'New User',
	users_search_placeholder: 'Search users…',
	users_filter_role: 'Role',
	users_status_active: 'Active',
	users_status_inactive: 'Inactive',
	users_loading: 'Loading users…',
	users_err_load: 'Could not load users',
	users_empty_filtered: 'No results for the current filters',
	users_empty: 'No users yet',
	users_col_registered: 'Registered',
	// The account's last successful sign-in (NEH-226).
	users_col_last_sign_in: 'Last sign-in',
	users_never_signed_in: 'Never',
	// Quick scan, switched on per administrator or operator (NEH-354).
	users_col_quick_scan: 'Quick scan',
	users_quick_scan_only_not_operator: 'This person will no longer be an operator in Fisqua.',
	users_quick_scan_for: (name: string) => `Quick scan for ${name}`,
	users_err_quick_scan: "Captua could not change this user's access to quick scan.",
	users_modal_edit_title: 'Edit user',
	users_modal_create_title: 'Create new user',
	users_modal_edit_subtitle: 'Edit the user’s details',
	users_modal_create_subtitle: 'Add a user to the system',
	users_field_username: 'Username',
	users_ph_username: 'e.g. maria.garcia',
	users_ph_email: 'e.g. maria@archive.org',
	users_ph_password: 'Enter password',
	users_ph_confirm: 'Confirm password',
	users_field_account_status: 'Account status',
	users_field_assign_role: 'Assign role',
	users_create_btn: 'Create user',
	users_err_create: 'Could not create user',
	users_err_save: 'Could not save',
	users_val_username_required: 'Username is required.',
	users_val_password_required: 'Password is required.',
	users_val_password_mismatch: 'Passwords do not match.',
	users_val_email_format: 'Invalid email format',
	users_delete_title: 'Delete user?',
	users_delete_confirm_pre: 'Are you sure you want to delete ',
	users_delete_btn: 'Yes, delete',
	// The person's uncollected quick-scan pictures (NEH-354), counted in the delete dialog.
	users_delete_quick_scan: (pictures: number, sessions: number) =>
		pictures === 1
			? 'This person has 1 uncollected picture on the unit, from 1 quick scan. If you delete the account, Captua does not remove it: it stays on the unit, and you can see it in Settings › Storage until Captua removes it or you delete it.'
			: `This person has ${formatCount(pictures, 'en')} uncollected pictures on the unit, from ${sessions === 1 ? '1 quick scan' : `${formatCount(sessions, 'en')} quick scans`}. If you delete the account, Captua does not remove them: they stay on the unit, and you can see them in Settings › Storage until Captua removes them or you delete them.`,
	// Refusals of the edit, create and delete forms (NEH-451), by the backend's code.
	users_err_delete: 'Captua could not delete the user. Try again.',
	users_err_exists: 'A user with this username or email already exists.',
	users_err_own_role: 'You cannot change your own role. Another administrator can.',
	users_err_own_deactivation: 'You cannot deactivate your own account. Another administrator can.',
	users_err_own_deletion: 'You cannot delete your own account. Another administrator can.',
	users_err_last_admin:
		'This is the last active administrator. Make another user an administrator before you delete this one.',
	users_err_testing_account:
		'This is the testing account. You change it in Settings, under Testing.',
	users_own_account_note:
		'This is your account. Another administrator can change its role and status.',
	users_password_action: 'Set password',
	users_password_title: (name: string) => `New password for ${name}`,
	users_password_new_label: 'New password',
	users_password_repeat_label: 'Confirm new password',
	users_password_signout_note: 'When you save, Captua signs this person out on every screen.',
	users_password_done: (name: string) =>
		`${name} has a new password. Captua signed them out on every screen.`,
	users_password_err_user_not_found: 'This user no longer exists. Reload the list.',
	users_password_err_testing_account:
		'This is the testing account. You set its password in Settings, under Testing.',
	users_password_err_own_account:
		'This is your own account. To change your password, open your account menu and choose Change password. You will need your current password.',
	users_password_err_not_permitted: 'Only an administrator can set another person’s password.',
	users_password_err_invalid: 'Captua did not accept this password. Try another one.',
	users_password_err_generic: 'The password could not be saved. Try again.',
	account_password_action: 'Change password',
	account_password_title: 'Change your password',
	account_password_current_label: 'Current password',
	account_password_new_label: 'New password',
	account_password_repeat_label: 'Confirm new password',
	account_password_signout_note:
		'When you save, Captua signs you out on every screen, this one included.',
	account_password_val_current_required: 'Enter your current password.',
	account_password_done_title: 'You have a new password',
	account_password_done:
		'Captua signed you out on every screen. Log in again with the new password.',
	account_password_err_wrong_current: 'The current password is not correct.',
	account_password_err_testing_account:
		'An administrator sets the testing account’s password, in Settings, under Testing.',
	account_password_err_invalid: 'Captua did not accept this password. Try another one.',
	account_password_err_generic: 'Your password could not be changed. Try again.',

	// ── Projects (list) ──────────────────────────────────────────────────────
	proj_title: 'Project Management',
	proj_subtitle: 'Fonds, series, sections',
	proj_new: 'New project',
	proj_search_placeholder: 'Search by name or code…',
	proj_loading: 'Loading projects…',
	proj_empty_search: 'No results for your search',
	proj_empty: 'No projects yet',
	proj_create_first: 'Create your first project',
	proj_col_project: 'Project',
	proj_col_reference: 'Reference',
	proj_col_start_date: 'Start Date',
	proj_modal_edit_title: 'Edit Project',
	proj_field_name: 'PROJECT NAME',
	proj_ph_name: 'e.g. Colonial Fonds 2024',
	proj_field_description: 'DESCRIPTION',
	proj_ph_description: 'Brief description of the contents',
	proj_field_fonds: 'FONDS',
	proj_ph_fonds: 'e.g. Archivo Anexo: Grupo I',
	proj_field_series: 'SERIES / SECTION',
	proj_ph_series: 'e.g. Customs',
	proj_field_refcode: 'ARCHIVAL REFERENCE CODE',
	proj_ph_refcode: 'e.g. CO.AGN.SAA-I.1.1.1',
	proj_create_btn: 'Create project',
	proj_err_create: (msg: string) => `Could not create the project: ${msg}`,
	proj_err_delete: (msg: string) => `Could not delete the project: ${msg}`,
	// The sentence after proj_err_delete's colon, for each coded refusal of a delete.
	// A part whose count is 0 is left out; the caller never passes 0 for both.
	proj_err_delete_not_empty: (volumes: number, records: number) => {
		const vols = volumes === 1 ? '1 volume' : `${formatCount(volumes, 'en')} volumes`;
		const recs = records === 1 ? '1 record' : `${formatCount(records, 'en')} records`;
		if (volumes > 0 && records > 0)
			return `it still has ${vols} and ${recs}. Move or delete them first.`;
		const count = volumes > 0 ? volumes : records;
		return `it still has ${volumes > 0 ? vols : recs}. ${count === 1 ? 'Move or delete it first.' : 'Move or delete them first.'}`;
	},
	proj_err_delete_files_held:
		'Captua still keeps files in this project that belong to other records. Move those records first.',
	proj_err_delete_manifest_foreign:
		'its directory holds a capture manifest that does not belong to this project. Move it out of that directory first.',
	proj_delete_title: 'Delete project',
	proj_checking_contents: 'Checking contents…',
	proj_not_empty: 'This project is not empty',
	proj_contains_pre: 'It contains ',
	proj_volumes_count: (n: number) => (n === 1 ? '1 volume' : `${formatCount(n, 'en')} volumes`),
	proj_contains_mid: ' with ',
	proj_images_count: (n: number) => (n === 1 ? '1 image' : `${formatCount(n, 'en')} images`),
	proj_delete_warning:
		'If you delete it without moving them, all its contents will be permanently lost.',
	proj_move_label: 'MOVE VOLUMES TO ANOTHER PROJECT (OPTIONAL)',
	proj_move_none: '— Delete without moving —',
	proj_move_hint: (n: number) =>
		n === 1
			? 'The volume will be moved before the project is deleted.'
			: `The ${formatCount(n, 'en')} volumes will be moved before the project is deleted.`,
	proj_delete_confirm_pre: 'Are you sure you want to delete ',
	proj_deleting_moving: 'Moving and deleting…',
	proj_move_and_delete: 'Move and delete',
	proj_delete_without_moving: 'Delete without moving',

	// ── Project detail (volumes) ───────────────────────────────────
	pd_subtitle: 'Manage this project’s volumes',
	pd_new_volume: 'New volume',
	pd_back: 'Back to Projects',
	pd_kpi_total_records: 'Total records',
	pd_members: 'Collaborators',
	pd_loading: 'Loading volumes…',
	pd_empty_search: 'No results',
	pd_empty: 'No volumes yet',
	pd_create_first: 'Create the first volume',
	pd_col_volume: 'Volume',
	pd_col_records: 'No. of Records',
	pd_col_date: 'Date',
	pd_status_active: 'Active',
	pd_status_completed: 'Completed',
	pd_modal_edit_title: 'Edit Volume',
	pd_modal_create_title: 'New Volume',
	pd_modal_project: (name: string) => `Project: ${name}`,
	pd_field_title: 'TITLE',
	pd_ph_title: 'e.g. Religious Missions',
	pd_field_refcode: 'REFERENCE CODE',
	pd_ph_refcode: 'e.g. CO.AGN.SAA-I.1.1.2',
	pd_field_creator: 'CREATOR NAME',
	pd_ph_creator: 'Person or institution that created the documents',
	pd_field_dates: 'CREATION DATES',
	pd_date_from: 'FROM',
	pd_date_to: 'TO (optional)',
	pd_ph_date_from: 'e.g. 1987, 1987-04 or 1987-04-15',
	pd_ph_date_to: 'e.g. 1990, 1990-12 or 1990-12-31',
	pd_field_notes: 'NOTES / DESCRIPTION',
	pd_ph_notes: 'Brief description or remarks…',
	pd_create_btn: 'Create Volume',
	pd_val_start_date:
		'Invalid start date. Use a year (YYYY), year-month (YYYY-MM), or full date (YYYY-MM-DD).',
	pd_val_end_date:
		'Invalid end date. Use a year (YYYY), year-month (YYYY-MM), or full date (YYYY-MM-DD).',
	pd_val_date_range: 'The end date cannot be earlier than the start date.',
	pd_err_create_volume: 'Could not save the volume. Try again.',
	pd_err_delete_volume: 'Could not delete the volume. Try again.',
	pd_err_delete_has_subvolumes:
		'This volume cannot be deleted because it still contains other volumes.',
	pd_err_move_under_review: (n: number) =>
		n === 1
			? 'One record in this volume is under review, so it cannot be moved. First withdraw the volume from review with "Withdraw from review".'
			: `${formatCount(n, 'en')} records in this volume are under review, so they cannot be moved. First withdraw the volume from review with "Withdraw from review".`,
	pd_err_delete_not_empty:
		'This volume still has records. Move them to another volume before deleting it.',
	// A records move between a volume Captua keeps on the unit and one it does not (NEH-320).
	pd_err_move_kept_line:
		'Captua keeps one of these two volumes on this unit and not the other, so it cannot move the records from one to the other. Choose a volume that Captua keeps the same way, or include the kept volume in the current mode first.',
	// Refusals of a file change while another process reads the files
	// (volume-refusals.ts).
	vol_err_volume_busy:
		'Records were being added to or removed from this volume when you asked for the change, so Captua changed nothing. Try again in a moment.',
	vol_err_files_being_read:
		'Captua is preparing a file of this volume for the offsite copy. Try again in a moment.',
	vol_err_files_being_read_project:
		'Captua is preparing a file of a volume in this project for the offsite copy. Try again in a moment.',
	vol_err_export_running:
		'Captua is exporting this volume. Wait until the export is finished, then try again.',
	vol_err_export_in_subtree:
		'Captua is exporting this volume or a volume inside it. Wait until the export is finished, then try again.',
	vol_err_export_in_project:
		'Captua is exporting a volume of this project. Wait until the export is finished, then try again.',
	vol_err_files_changing:
		'Captua is moving, renaming or deleting files of this volume. Try the export again in a moment.',
	vol_err_stored_offsite: (n: number): string =>
		n === 1
			? 'One record has files already stored offsite under this volume, so it cannot be moved to another volume.'
			: `${formatCount(n, 'en')} records have files already stored offsite under this volume, so they cannot be moved to another volume.`,
	vol_err_move_published: (n: number): string =>
		n === 1
			? 'Fisqua has published one record of this volume, so Captua cannot move it to another volume. Captua has to keep including it each time it sends this volume to Fisqua again. Captua did not move any record.'
			: `Fisqua has published ${formatCount(n, 'en')} records of this volume, so Captua cannot move them to another volume. Captua has to keep including them each time it sends this volume to Fisqua again. Captua did not move any record.`,
	pd_member_implicit: 'Implicit access (cannot be removed)',
	pd_member_remove: 'Remove collaborator',
	pd_member_add: 'Add collaborator',
	pd_member_select: '— Select a user —',
	pd_member_adding: 'Adding…',
	pd_member_add_btn: 'Add',
	pd_err_member_add: 'Could not add collaborator',
	pd_err_member_remove: 'Could not remove collaborator',
	pd_delete_volume_title: 'Delete volume',
	pd_delete_loading: 'Loading details…',
	pd_col_not_empty: 'This volume is not empty',
	pd_records_count: (n: number) => (n === 1 ? '1 record' : `${formatCount(n, 'en')} records`),
	pd_delete_warning: 'To delete it, first move its records to another volume.',
	pd_move_label: 'MOVE THE RECORDS TO',
	pd_move_none: '— Choose a volume —',
	pd_move_hint_none: 'Choose a target volume to delete this one.',
	pd_move_hint_selected: 'The records will be moved to the selected volume before deleting.',
	pd_delete_confirm_pre: 'Are you sure you want to delete the volume ',
	pd_field_stem: 'FILE NAME STEM',
	pd_ph_stem: 'e.g. co-ahrb-aht-003',
	pd_stem_help:
		"The start of every file name in this volume, normally the volume's Fisqua reference code. It cannot be changed once images have been captured.",
	pd_stem_locked:
		'Images have been captured into this volume under this stem, so the stem cannot be changed.',
	pd_val_stem_required: 'The stem is required.',
	pd_val_stem_too_long: (max: number) => `The stem can be at most ${max} characters long.`,
	pd_val_stem_pattern:
		'Use only lowercase letters a to z and digits, separated by single hyphens, with no hyphen at the start or end.',
	pd_err_stem_differs_from_reference_code: (externalId: string, stem: string): string =>
		`The stem has to be the volume's Fisqua reference code, "${externalId}"; "${stem}" is different. Use "${externalId}" as the stem.`,
	pd_err_stem_taken: 'Another volume already uses this stem.',
	pd_err_stem_fixed:
		'Images have already been captured into this volume, so its stem cannot be changed.',
	pd_no_stem_badge: 'No stem',
	pd_no_stem_title: 'This volume has no stem. Give it one before capturing.',
	pd_delete_stem_reserved:
		'This volume cannot be deleted: it has a stem and images have been captured into it. Captua keeps it so that the stem is never given to another volume.',

	// ── Volume workspace (review) ──────────────────────────────────
	vol_back_to_project: 'Back to project',
	vol_breadcrumb_nav: 'Navigation',
	vol_open_in_camera: 'Open the capture screen for this volume',
	vol_live_preview: 'Capture',
	vol_current_user: 'Current user',
	vol_loading_images: 'Loading images…',
	status_captured_plural: 'Captured',
	status_rejected_plural: 'Rejected',
	status_approved_plural: 'Approved',
	vol_no_records: 'No records',
	vol_approve: 'Approve',
	vol_reject: 'Reject',
	vol_mark_error_btn: 'Mark error',
	vol_add_note: 'Add note',
	vol_reason_done: 'Done',
	vol_reject_error: 'Could not reject the record. Please try again.',
	vol_reject_needs_reason: 'You must select at least one error.',
	vol_reject_other_needs_note:
		'A rejection for "Other" needs a note. Describe the problem in Add note.',
	vol_reject_comment_too_long: (max: number): string =>
		`Could not reject the record: the note can be at most ${formatCount(max, 'en')} characters long, which is what Fisqua keeps. Shorten it and try again.`,
	vol_annotation_note_count: (n: number, max: number): string =>
		`${formatCount(n, 'en')} of ${formatCount(max, 'en')} characters`,
	vol_reject_other_note_error:
		'Could not reject the record: a rejection for "Other" needs a note that describes the problem.',
	vol_review_approve_error: 'Could not approve the record. Please try again.',
	// ── Send for review (NEH-260) ───────────────────────────────────
	vol_handover_send: 'Send for review',
	vol_handover_send_new: (n: number) =>
		n === 1 ? 'Send 1 new record' : `Send ${formatCount(n, 'en')} new records`,
	vol_handover_take_back: 'Withdraw from review',
	vol_handover_confirm_title: 'Send the volume for review?',
	vol_handover_confirm_body: (n: number) =>
		n === 1
			? 'The captured record will be in review. While it is, you cannot move it to another volume.'
			: `The ${formatCount(n, 'en')} captured records will be in review. While they are, you cannot move them to another volume.`,
	vol_handover_confirm_keep:
		'Keep the volume at hand until it has been reviewed. If an image is rejected in review, you will need the volume to capture it again.',
	vol_handover_confirm_undo: (n: number) =>
		n === 1
			? 'If you make a mistake, you can withdraw it with "Withdraw from review".'
			: 'If you make a mistake, you can withdraw them with "Withdraw from review".',
	vol_handover_confirm_submit: 'Send',
	vol_handover_refused_title: 'Could not send the volume',
	vol_handover_refused_body: (n: number) =>
		n === 1
			? 'One record cannot be sent yet because it has no image or its image was rejected. Capture its image again and send the volume again.'
			: `${formatCount(n, 'en')} records cannot be sent yet because they have no image or their image was rejected. Capture their images again and send the volume again.`,
	vol_handover_refused_unchanged: 'No records were changed.',
	vol_handover_sent: (n: number) =>
		n === 1
			? '1 record was sent for review.'
			: `${formatCount(n, 'en')} records were sent for review.`,
	vol_handover_nothing_to_send: 'There were no captured records to send.',
	// After a send (NEH-463): the captured records with no image and no missing
	// side, which promote leaves captured while it sends the others.
	vol_handover_left_without_image: (n: number) =>
		n === 1
			? 'Captua did not send 1 record because it has no image. Capture what is missing or delete the record.'
			: `Captua did not send ${formatCount(n, 'en')} records because they have no image. Capture what is missing or delete those records.`,
	vol_handover_send_error: 'Could not send the volume for review. Please try again.',
	vol_takeback_confirm_title: 'Withdraw the volume from review?',
	vol_takeback_confirm_body: (n: number) =>
		n === 1
			? 'The record in review will be Captured again, and you can keep working on it.'
			: `The ${formatCount(n, 'en')} records in review will be Captured again, and you can keep working on them.`,
	vol_takeback_confirm_kept: (a: number, r: number) => {
		if (a > 0 && r > 0) {
			const ap = a === 1 ? 'The approved record' : `The ${formatCount(a, 'en')} approved records`;
			const rp = r === 1 ? 'the rejected one' : `the ${formatCount(r, 'en')} rejected ones`;
			return `${ap} and ${rp} stay as they are, because they have already been reviewed.`;
		}
		const n = a > 0 ? a : r;
		const word = a > 0 ? 'approved' : 'rejected';
		return n === 1
			? `The ${word} record stays as it is, because it has already been reviewed.`
			: `The ${formatCount(n, 'en')} ${word} records stay as they are, because they have already been reviewed.`;
	},
	vol_takeback_confirm_submit: 'Withdraw',
	vol_takeback_done: (n: number) =>
		n === 1
			? '1 record was withdrawn from review.'
			: `${formatCount(n, 'en')} records were withdrawn from review.`,
	vol_takeback_nothing: 'There were no records in review to withdraw.',
	vol_takeback_error: 'Could not withdraw the volume from review. Please try again.',
	vol_review_not_sent_hint:
		'This record is not in review. You can approve or reject it once it is sent for review.',
	vol_records_reload_error:
		'The change was saved, but the list of records could not be refreshed. Reload the page to see the records’ current state.',
	vol_recapture_btn: 'Recapture image',
	vol_annotation_comment_placeholder: 'Add a comment (optional)...',
	vol_annotation_note_required_placeholder: 'Describe the problem (required for "Other")...',
	vol_review_confirm_approve: 'Are you sure you want to approve this image?',
	vol_review_confirm_reject: 'Are you sure you want to reject this image?',
	vol_review_confirm_undo_approve: 'Are you sure you want to undo the approval of this image?',
	vol_review_confirm_undo_reject: 'Are you sure you want to undo the rejection of this image?',
	vol_pending_recapture: 'Pending recapture',
	vol_approved_badge: 'Approved',
	vol_renumber: 'Renumber',
	vol_reorder_done: 'Done',
	vol_reorder: 'Reorder',
	vol_thumb_size: 'Thumbnail size',
	vol_columns_aria: 'Number of columns',
	vol_filter_by_status: 'Filter by status:',
	vol_clear_filter: '× Clear',
	vol_filters_disabled_reorder:
		'Filters are disabled while reordering to avoid corrupting the sequence',
	vol_image_n: (i: number) => `Image ${i}`,
	vol_renumber_modal_title: 'Renumber the records?',
	vol_renumber_desc:
		"Captua will number this volume's records from 1, in the order they appear now, without renaming any file.",
	vol_renumbering: 'Renumbering…',
	vol_renumber_error: 'Captua could not renumber the records of this volume. Try again.',
	vol_renumber_done: (n: number) =>
		n === 0
			? 'This volume has no records to renumber.'
			: n === 1
				? '1 record renumbered.'
				: `${formatCount(n, 'en')} records renumbered.`,
	vol_reorder_stale:
		'Records were added to or removed from this volume while you were reordering it, so Captua did not save the new order. Captua has loaded the saved order again.',
	vol_reorder_error:
		'Captua could not save the new order. Captua has loaded the saved order again.',
	vol_reorder_published:
		'Fisqua has published some records of this volume, so Captua cannot change their order relative to each other. New records can go anywhere between them. Captua has loaded the saved order again.',
	vol_delete_record_error_title: 'Could not delete the record',
	vol_delete_record_retry: 'Try again in a moment.',
	vol_delete_published:
		'Fisqua has published this record, so Captua cannot delete it. Captua has to keep including it each time it sends the volume to Fisqua again.',
	vol_delete_image_published:
		"Fisqua has published this record, so Captua cannot delete the record's images. To change an image, capture the record again. The new capture replaces the earlier image.",
	vol_role_published:
		'Fisqua has published this record, so Captua cannot change which page an image belongs to. To make that change, capture the record again.',
	vol_upload_published:
		'Fisqua has published this record, so Captua cannot add images to the record. To add or change an image, capture the record again.',
	vol_missing_page_published:
		"Fisqua has published this record, so Captua cannot mark a page of the record as missing. To change a page's image, capture the record again.",
	vol_prev: 'Previous',
	vol_next: 'Next',
	vol_left_page_short: 'Right camera · even/verso',
	vol_right_page_short: 'Left camera · odd/recto',
	vol_left_page: 'Even/verso page',
	vol_right_page: 'Odd/recto page',
	vol_image_alt: (id: number | string) => `Image ${id}`,
	vol_record_locked: (statusLabel: string) => `Record locked (${statusLabel})`,
	vol_status_in_review_lc: 'in review',
	vol_status_approved_lc: 'approved',
	vol_retake: 'Retake',
	vol_retake_confirm:
		'Retake this record from the capture screen? Captua keeps the current images as earlier versions.',
	vol_delete_record_confirm: 'Permanently delete this record and all its images?',
	// A picture of a page names the camera and the page. Role `right` is the
	// odd/recto page, photographed by the left camera; role `left` is the
	// even/verso page, photographed by the right camera.
	cam_page_odd: 'Left camera · odd/recto',
	cam_page_even: 'Right camera · even/verso',
	page_term_odd: 'odd/recto',
	page_term_even: 'even/verso',
	badge_cam_left: 'L',
	badge_cam_right: 'R',
	vol_err_blurry: 'Motion blur',
	vol_err_glare: 'Glare/reflection',
	vol_err_shadows: 'Shadows',
	vol_err_focus: 'Out of focus',
	vol_err_exposure: 'Exposure',
	vol_err_debris: 'Debris on surface',
	vol_err_framing: 'Framing',
	vol_err_obstruction: 'Obstruction',
	vol_err_other: 'Other',
	// One line beneath each reason in "Mark error", saying what it covers.
	vol_err_blurry_gloss: 'The camera or the page moved during the shot, so the image is smeared.',
	vol_err_glare_gloss: 'Light reflects off the page and hides part of it.',
	vol_err_shadows_gloss: 'A shadow falls across the page and darkens or hides part of it.',
	vol_err_focus_gloss: 'The camera focused in front of or behind the page, so the text is soft.',
	vol_err_exposure_gloss: 'The whole image is too dark or too bright to read.',
	vol_err_debris_gloss:
		'Dust, hair or dirt on the page or in front of the lens shows in the image.',
	vol_err_framing_gloss: 'Part of the page is cut off, or the page sits badly in the frame.',
	vol_err_obstruction_gloss: 'A finger, a weight or another object covers part of the page.',
	vol_err_other_gloss: 'Any other problem. Describe it in the note.',
	vol_tab_info: 'Image info',
	vol_tab_edit: 'Preview controls',
	vol_tab_comments: 'Annotations',
	vol_no_images: 'No images',
	vol_info_format: 'Format',
	vol_info_dimensions: 'Dimensions',
	vol_info_size: 'Size',
	vol_info_sequence: 'Sequence',
	vol_info_file: 'File',
	vol_info_captured: 'Captured',
	vol_select_record: 'Select a record',
	vol_rotate: 'Rotate',
	vol_rotate_left: 'Left',
	vol_rotate_right: 'Right',
	vol_slider_reset: 'Reset to zero',
	vol_brightness: 'Brightness',
	vol_contrast: 'Contrast',
	vol_saturation: 'Saturation',
	vol_no_annotations: 'No annotations — add a note or flag an error',
	vol_delete_annotation: 'Delete annotation',
	vol_annotation_load_error: 'Could not load annotations. Please try again.',
	vol_annotation_save_error: 'Could not save the annotation. Please try again.',
	vol_annotation_delete_error: 'Could not delete the annotation. Please try again.',
	vol_role_left: 'Image of the even/verso page',
	vol_role_right: 'Image of the odd/recto page',
	vol_role_overview: 'Overview',
	vol_empty_volume: 'No images in this volume',
	vol_col_title: 'Title',
	vol_col_images: 'Images',
	vol_col_captures: 'Captures',
	// When and by whom the record's current images were captured (NEH-224).
	vol_col_captured_at: 'Last capture',
	vol_view_list: 'List view',
	vol_view_spread: 'Spread view',
	vol_view_spread_aria: 'Open-book view',
	vol_view_grid: 'Grid view',
	vol_zoom_in: 'Zoom in',
	vol_zoom_out: 'Zoom out',
	vol_fit_screen: 'Fit to screen',
	vol_fit_screen_aria: 'Fit to screen',
	vol_zoom_actual: 'Actual size (1:1)',
	vol_zoom_actual_aria: 'Actual size (1:1)',
	vol_export_available: 'Export BagIt (all approved)',
	vol_export_unavailable: 'Export BagIt (requires all records approved)',
	vol_export: 'Export BagIt',
	vol_err_export: 'Export failed',
	vol_export_generating: 'Generating BagIt…',
	vol_export_copying: 'Copying images and computing checksums',
	vol_export_done: 'Export complete',
	vol_download_zip: 'Download ZIP',
	vol_download_image: 'Download image',
	// NEH-139: RAW images in the inspection viewers
	raw_preview_hint:
		'The browser cannot display RAW files. This is the JPEG preview stored beside the original.',
	raw_thumbnail_hint:
		'The browser cannot display RAW files, and this file has no full-size preview. This is its low-resolution thumbnail.',
	raw_unviewable_title: 'This format cannot be displayed',
	raw_unviewable_body: 'The browser cannot display RAW files, and this file has no preview.',
	image_original_stored: 'The original file is stored on the device.',
	image_file_missing: 'The file for this image was not found.',
	// NEH-139: non-RAW images the browser cannot display (TIFF) or that fail to load
	image_thumbnail_hint_format: (ext: string) =>
		`The browser cannot display ${ext} files. This is the file's low-resolution thumbnail.`,
	image_thumbnail_hint:
		'This file could not be displayed at full size. This is its low-resolution thumbnail.',
	image_unviewable_title: 'This image cannot be displayed',
	image_unviewable_body_format: (ext: string) =>
		`The browser cannot display ${ext} files, and this file's thumbnail could not be displayed either.`,
	image_unviewable_body: 'Neither this file nor its thumbnail could be displayed.',
	// NEH-248: an image freed from the card (RecordImageDisplay.svelte)
	freed_title: 'Image stored offsite',
	freed_where:
		'This file is kept outside the unit, in the offsite copy, to leave room on the SD card.',
	freed_nothing_lost:
		'Nothing is lost: Captua verified the offsite copy before it removed the file from the SD card.',
	freed_restore_hint:
		'To see it at full size, an administrator can restore the volume to the SD card.',
	// NEH-380: instead of freed_restore_hint on a unit that cannot restore (`restorable` false).
	freed_no_restore_hint:
		'This unit cannot read the offsite copy, so the full-size image cannot be seen here.',
	// NEH-380: the export, or the image ZIP, of a volume with freed files on a unit that cannot restore.
	export_freed_no_restore:
		"This volume's images are only in the offsite copy, which this unit cannot read, so the volume cannot be exported here.",
	freed_thumbnail_note: 'What you see is the thumbnail, which Captua keeps on the unit.',
	// NEH-353: the four sizes a viewer can show, named on the image, and the
	// full-size file of a freed image downloaded again for 24 hours.
	image_level_original: 'Original',
	image_level_temporary: 'Temporary full size',
	image_level_reduced: 'Reduced preview (1,600 px)',
	image_level_thumbnail: 'Thumbnail (600 px)',
	image_level_reduced_hint:
		'The full-size file is not on the SD card. This is a copy 1,600 pixels on its longer side, which Captua keeps on the unit.',
	image_level_temporary_hint: (when: string) =>
		`This full-size image was downloaded again from the offsite copy. Captua removes it from the unit on ${when}.`,
	freed_reduced_note: 'What you see is the reduced preview, which Captua keeps on the unit.',
	freed_temporary_note: (when: string) =>
		`What you see is the full-size image, downloaded again from the offsite copy. Captua removes it from the unit on ${when}.`,
	full_size_fetch: 'Download again at full size',
	full_size_fetching: 'Downloading at full size…',
	full_size_failed: 'The image could not be downloaded at full size. Try again later.',
	full_size_busy: 'Other images are being downloaded. Try again in a moment.',
	full_size_no_space:
		'There is not enough free space on the unit to download the image at full size.',
	vol_export_blocked_title: 'Cannot export yet',
	vol_export_blocked_desc:
		'All records must be approved before exporting. The following are not approved yet:',
	vol_download_choose_title: 'Export or download',
	vol_download_choose_desc: 'Choose what to get from this volume',
	vol_bagit_option_title: 'Archive package (BagIt)',
	vol_bagit_option_desc: 'Certified final version: images, checksums, and manifest.',
	vol_bagit_requires_approval: 'Requires all approved',
	vol_images_option_title: 'Images (ZIP)',
	vol_images_option_desc: 'Just the image files, no preservation metadata.',
	vol_images_always: 'Available anytime',
	vol_zip_generating: 'Preparing images ZIP…',
	vol_zip_error: 'Could not generate the ZIP',
	vol_zip_freed:
		'Some images of this volume are stored offsite and are not on the SD card, so they cannot be included in the ZIP. An administrator can restore the volume from "Space on the SD card".',
	vol_export_freed: (n: number): string =>
		`${n === 1 ? 'One file of this volume is stored offsite and is not' : `${formatCount(n, 'en')} files of this volume are stored offsite and are not`} on the SD card, so Captua cannot build the package. To export the volume, an administrator must first restore it from "Space on the SD card", next to the offsite copy line.`,
	// ── Capture manifest for Fisqua ─────────────────────────────────────────
	vol_manifest_option_title: 'Capture manifest (Fisqua)',
	vol_manifest_option_desc:
		'A JSON file that tells Fisqua which pages of this volume are in the offsite copy.',
	vol_manifest_requires: 'Requires sending for review and a complete offsite copy',
	vol_manifest_preparing: 'Preparing the capture manifest…',
	vol_manifest_refused_title: 'The capture manifest cannot be exported yet',
	vol_manifest_refused_body:
		'Fisqua would refuse this file. Resolve the following, then export it again.',
	vol_manifest_records: (ids: number[]): string => {
		const shown = ids.slice(0, 20).join(', ');
		const rest = ids.length - 20;
		return `${ids.length === 1 ? 'Record' : 'Records'} ${shown}${rest > 0 ? ` and ${formatCount(rest, 'en')} more` : ''}`;
	},
	vol_manifest_rule_tenant_missing:
		'No tenant is configured on this unit, so the manifest cannot say where the volume is in the offsite copy. An administrator has to set CAPTUA_OFFSITE_TENANT and restart Captua.',
	vol_manifest_rule_tenant_invalid:
		'The tenant configured on this unit is not valid. An administrator has to correct CAPTUA_OFFSITE_TENANT and restart Captua.',
	vol_manifest_rule_no_stem:
		'The volume has no file name stem, so its images have no names Fisqua can read. Give the volume its stem (its Fisqua reference code).',
	vol_manifest_rule_no_project:
		'The volume is not in a project, and the manifest names its project. Move the volume into a project.',
	vol_manifest_rule_records_captured:
		'Some records are still captured, so the volume has not been sent for review. Send it for review when its capture is finished.',
	vol_manifest_rule_sequence_missing: 'Some records have no sequence number. Renumber the volume.',
	vol_manifest_rule_sequence_repeated: 'Some records share a sequence number. Renumber the volume.',
	vol_manifest_rule_roles_invalid:
		'Some records have neither one single image nor an image of the even/verso page, one of the odd/recto page or both. Retake them so each has one single image or two images: one of the even/verso page and one of the odd/recto page.',
	vol_manifest_rule_capture_id_missing:
		'Some images have no capture id, so the capture manifest holds no checksum for them. Retake those records.',
	vol_manifest_rule_not_uploaded:
		'Some images are not yet verified in the offsite copy. Wait for Captua to finish copying and verifying them, then export again.',
	vol_manifest_rule_preview_not_uploaded:
		'The previews of some RAW images are not yet verified in the offsite copy. Wait for Captua to finish copying and verifying them, then export again.',
	vol_manifest_rule_raw_without_preview:
		'Some RAW images have no preview, in the offsite copy or on the SD card. Fisqua cannot read a RAW file, so those records have to be captured again.',
	vol_manifest_rule_upload_refused:
		'Captua could not upload some files to the offsite copy: they are shown as "need attention" in the volume\'s offsite copy line. Resolve them, then export again.',
	vol_manifest_rule_key_outside:
		"Some files are stored offsite outside this volume's folders. Captua never renames a file in the offsite copy, so those records have to be captured again.",
	vol_manifest_rule_filename_form:
		"Some images are stored offsite under names that do not follow this volume's file names. Captua never renames a file in the offsite copy, so those records have to be captured again.",
	vol_manifest_rule_page_key_repeated:
		'More than one image is stored under the same name, and Fisqua names each page by it. Those records have to be captured again.',
	vol_manifest_rule_sha256_missing:
		'The capture manifest holds no valid SHA-256 checksum for some images. An administrator has to run the integrity check on the volume and resolve what it reports.',
	vol_manifest_rule_preview_sha256_missing:
		'No SHA-256 checksum is recorded for the previews of some RAW images, which were captured before Captua recorded it. An administrator has to run backfill-preview-digests for this volume on the unit. Then export again.',
	vol_manifest_rule_no_pages:
		'No record sent for review or approved has an image, so Fisqua has no page to register. Send records with images for review.',
	vol_manifest_rule_reference_code_differs:
		"The volume's Fisqua reference code differs from its stem, so Captua does not send it to Fisqua. The reference code cannot be changed here. An administrator has to make the reference code and the stem agree. Then withdraw the volume from review and send it for review again.",
	vol_manifest_rule_other: 'Fisqua would refuse the file for another reason.',
	vol_manifest_err_title: 'Could not download the capture manifest',
	vol_manifest_err_not_found:
		'Captua could not find this volume. Go back to the project and open it again.',
	vol_manifest_err: 'Captua could not prepare the capture manifest. Try again.',
	bug_report_button: 'Report a problem',
	bug_report_title: 'Report a problem',
	bug_report_desc: 'Tell us what happened. GitHub will open with a prefilled report.',
	bug_field_what: 'What happened?',
	bug_field_what_ph: 'Describe the problem (at least 10 characters)',
	bug_field_expected: 'What did you expect to happen?',
	bug_field_steps: 'Steps to reproduce',
	bug_field_optional: 'Optional',
	bug_attach_title: 'What we will attach',
	bug_attach_context: 'Environment info (route, build, browser, etc.)',
	bug_attach_errors: 'Recent errors (with sensitive data hidden)',
	bug_min_chars: 'Write at least 10 characters.',
	bug_submit: 'Open report on GitHub',
	bug_crash_title: 'Something went wrong',
	bug_crash_desc: 'You can report this problem so we can look into it.',
	bug_report_this: 'Report this problem'
};
