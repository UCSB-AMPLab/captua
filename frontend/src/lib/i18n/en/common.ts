// English message catalogue, part `common`: the common messages, login,
// session, navigation, the guided tour, record and camera statuses, roles, the
// dashboard and the activity calendar. en.ts assembles the parts in order;
// this part is typed against `es/common.ts`, so a key missing from it or extra
// in it is a type error in `npm run check`.
//
// Version: 0.5.0

import type { common as commonEs } from '../es/common';
import { formatCount } from '../../format-count';
import { formatBytes } from '../../format-bytes';

export const common: typeof commonEs = {
	// ── Common (shared across screens) ───────────────────────────────────────
	common_username_label: 'Username',
	common_password_label: 'Password',
	common_show_password: 'Show password',
	common_hide_password: 'Hide password',
	common_close: 'Close',
	common_loading: 'Loading',
	common_loading_ellipsis: 'Loading…',
	common_cancel: 'Cancel',
	common_save_changes: 'Save changes',
	common_edit: 'Edit',
	common_delete: 'Delete',
	common_actions: 'Actions',
	common_status: 'Status',
	common_retry: 'Retry',
	common_user: 'User',
	common_irreversible: 'This action cannot be undone.',
	common_capture: 'Capture',
	common_email: 'Email',
	common_confirm_password: 'Confirm password',
	common_password_too_short: (min: number) => `The password needs at least ${min} characters.`,
	record_fallback_title: (id: number | string) => `Record #${id}`,
	common_filters: 'Filters',
	common_saving: 'Saving…',
	common_deleting: 'Deleting…',
	common_creating: 'Creating…',
	common_confirm: 'Confirm',
	common_save: 'Save',

	// ── Login ────────────────────────────────────────────────────────────────
	login_username_placeholder: 'Enter your username',
	login_password_placeholder: 'Enter your password',
	login_remember_me: 'Remember me',
	login_language_title: 'Choose your language',
	login_language_desc:
		'Captua uses it whenever you sign in, on any device. You can change it in Settings › Language.',
	login_forgot_link: 'Forgot your password?',
	login_forgot_dialog_aria: 'Password recovery',
	login_forgot_title: 'Recover password',
	login_forgot_message: 'To recover your password, contact the project lead.',
	login_submit: 'Log in',
	login_submit_loading: 'LOG IN',
	login_connected: 'Server connected',
	login_offline: 'Server unreachable',
	login_error_fill_all_fields: 'Please fill in all fields',
	login_error_bad_credentials: 'Incorrect username or password',
	login_error_account_inactive: 'This account is deactivated. An administrator can reactivate it.',
	login_error_unknown_role:
		'Your account has a role this app does not recognize. Tell an administrator.',
	login_error_backend_unavailable:
		'Could not reach the server. It may not be ready yet: wait a few seconds and try again.',
	login_error_locked_out: (minutes: number) =>
		minutes === 1
			? 'Too many failed attempts. Wait 1 minute before trying again.'
			: `Too many failed attempts. Wait ${minutes} minutes before trying again.`,
	login_error_locked_out_unknown:
		'Too many failed attempts. Wait a few minutes before trying again.',
	login_error_account_locked: (minutes: number) =>
		minutes === 1
			? 'Too many failed attempts for this account. Wait 1 minute before trying again.'
			: `Too many failed attempts for this account. Wait ${minutes} minutes before trying again.`,
	login_error_account_locked_unknown:
		'Too many failed attempts for this account. Wait a few minutes before trying again.',
	login_error_device_locked: (minutes: number) =>
		minutes === 1
			? 'Too many failed attempts from this device. Wait 1 minute before trying again. Until then, no one can sign in here.'
			: `Too many failed attempts from this device. Wait ${minutes} minutes before trying again. Until then, no one can sign in here.`,
	login_error_device_locked_unknown:
		'Too many failed attempts from this device. Wait a few minutes before trying again. Until then, no one can sign in here.',

	// ── Session ──────────────────────────────────────────────────────────────
	session_validating: 'Verifying session…',
	session_backend_waiting: 'Waiting for the server to respond…',
	session_backend_waiting_detail:
		'If you have just switched the device on, the server can take a few seconds to respond. Captua will keep trying to connect and continue as soon as it can.',

	// ── Navigation (dashboard) ───────────────────────────────────────────────
	nav_section_main: 'MAIN',
	nav_section_system: 'SYSTEM',
	nav_overview: 'Overview',
	nav_projects: 'Projects',
	nav_users: 'Users',
	nav_quick_scan: 'Quick scan',
	nav_settings: 'Settings',
	nav_collapse_sidebar: 'Collapse sidebar',
	nav_expand_sidebar: 'Expand sidebar',
	nav_queue: 'Queue',
	nav_retakes: 'To retake',
	nav_retakes_count: (n: number) =>
		n === 1 ? '1 record to retake' : `${formatCount(n, 'en')} records to retake`,
	// ── First-run guided tour (NEH-95) ────────────────────────────────────────
	nav_help: 'Help',
	tour_aria: 'Guided tour',
	tour_skip: 'Skip the tour',
	tour_next: 'Next',
	tour_prev: 'Back',
	tour_finish: 'Finish',
	tour_invite_title: 'First time using Captua?',
	tour_invite_body:
		'Take a short tour of the main screens. You can also take it later, from Help in your account menu.',
	tour_invite_decline: 'Not now',
	tour_invite_accept: 'Take the tour',
	tour_cameras_title: 'Cameras',
	tour_cameras_body: 'Check here that both cameras are connected before you start.',
	tour_projects_title: 'Projects',
	tour_projects_body: 'A project holds one or more volumes. Open Projects to create or choose one.',
	tour_volumes_title: 'Volumes',
	tour_volumes_body: 'Each book, box or bundle is a volume. Open Volumes to create or choose one.',
	tour_queue_title: 'Queue',
	tour_queue_body: 'The volumes to capture come from Fisqua. Open Queue to choose one.',
	tour_help_title: 'Help',
	tour_help_body:
		'Press your name or initials and choose Help on any screen to see its tour again.',
	tour_pictures_title: 'The two pages',
	tour_pictures_body:
		'Each picture comes from one camera. Check that the whole page is in view and the right way up.',
	tour_check_title: 'Check cameras',
	tour_check_body: 'Take a test pair here to check framing and focus. Do this before each session.',
	tour_shoot_title: 'Capture',
	tour_shoot_body: 'Press this button or the pedal to photograph both pages.',
	tour_pairs_title: 'Captured pairs',
	tour_pairs_body:
		'Each new pair is added here. Open the list and press a pair to look at it closely or retake it.',
	tour_review_title: 'Review',
	tour_review_body: 'When you finish, press Review to go to the volume’s page.',
	tour_pages_title: 'Pages',
	tour_pages_body: 'Look through the pages and check that none is missing or blurred.',
	tour_continue_title: 'Continue capturing',
	tour_continue_body: 'Press Capture to continue where you stopped.',
	tour_send_title: 'Send for review',
	tour_send_body: 'Send the volume when every page has been captured.',
	tour_follow_title: 'Fisqua’s review',
	tour_follow_body: 'Fisqua reviews the volume. Its status is shown here.',
	tour_export_title: 'Export',
	tour_export_body: 'Download the volume here once all its pages are approved.',

	nav_logout: 'Log out',

	// ── Record statuses ──────────────────────────────────────────────────────
	status_captured: 'Captured',
	status_in_review: 'In review',
	status_rejected: 'Rejected',
	status_approved: 'Approved',
	// Fisqua's third QC decision (contract 1.6).
	status_excluded: 'Excluded',
	status_excluded_hint:
		'Fisqua excluded this record: it is not a page of the volume, and no retake is asked for.',
	excluded_note_label: 'Reason:',

	// ── Roles ────────────────────────────────────────────────────────────────
	role_admin: 'Administrator',
	role_operator: 'Operator',
	role_reviewer: 'Reviewer',
	role_testing: 'Testing',
	testing_badge: 'Testing',
	role_admin_desc: 'Full system management',
	role_operator_desc: 'Document digitization',
	role_reviewer_desc: 'Quality control',
	role_quick_scan: 'Quick scan only',
	role_quick_scan_desc: 'Picture taking, no volumes',

	// ── Camera statuses (shared) ─────────────────────────────────────────────
	camera_not_detected: 'Not detected',

	// ── Dashboard (overview) ─────────────────────────────────────────────────
	dash_greeting: (name: string) => `Hello, ${name}!`,
	dash_greeting_fallback: 'there',
	dash_subtitle_cameras: 'The state of the unit, the volumes in progress, and activity.',
	// For a role without the camera block (the reviewer).
	dash_subtitle_no_cameras: 'Volumes in progress and activity.',
	dash_attention_title: 'Needs attention',
	// "Needs attention": the cameras' recorded alignment (NEH-462), administrators only.
	dash_align_title: "Record the cameras' alignment",
	dash_align_missing:
		'Captua has no record of how the cameras are aligned. Photograph the alignment card with each camera.',
	dash_align_stale:
		'The cameras were connected as another pair after their alignment was recorded. Photograph the alignment card with each camera again.',
	dash_align_stale_card:
		"The cameras' alignment was recorded with an earlier version of the alignment card. Print the current cards and photograph each one with its camera.",
	dash_align_adjust_title: 'A camera needs adjusting',
	dash_align_adjust:
		"A camera's recorded alignment is outside the limits. Until an alignment within the limits is recorded, only an administrator can capture. Adjust the camera, then photograph the alignment card with it again.",
	dash_align_go: 'Record the alignment',
	// "Needs attention": volumes sent to review before with new records not
	// sent (NEH-457). The row's button is vol_handover_confirm_submit.
	dash_unsent_title: (n: number) =>
		n === 1
			? '1 volume has records that have not been sent to review'
			: `${formatCount(n, 'en')} volumes have records that have not been sent to review`,
	dash_unsent_body:
		'These records are captured, but nobody can review them until you send them to review.',
	dash_unsent_list_title: 'Volumes with records to send',
	dash_unsent_count: (n: number) =>
		n === 1 ? '1 new record' : `${formatCount(n, 'en')} new records`,
	dash_unsent_send_label: (name: string) => `Send the new records of ${name} to review`,
	dash_unsent_sent: (name: string, n: number) =>
		n === 1
			? `1 record of ${name} was sent to review.`
			: `${formatCount(n, 'en')} records of ${name} were sent to review.`,
	// "Needs attention", administrators only (NEH-346): the unit's exposure
	// is not chosen, a camera did not take a chosen value, or a camera
	// chooses its own white balance or ISO (NEH-513).
	dash_exposure_not_set_title: 'The exposure is not set',
	dash_exposure_not_set_body:
		'Each camera sets its own white balance, ISO and shutter speed, so the two cameras can give different colors. Choose the values in Settings › Cameras.',
	dash_exposure_unconfirmed_title: 'The exposure could not be set',
	dash_exposure_unconfirmed_camera: (camera: string, settings: string) => `${camera}: ${settings}.`,
	dash_exposure_unconfirmed_body: "Until then, captures are made with each camera's own settings.",
	// Once chosen, a camera that chooses its own white balance or ISO for
	// every picture (NEH-513); `n` counts the settings named.
	dash_exposure_automatic_title: 'Some exposure settings are on automatic',
	dash_exposure_automatic_camera: (camera: string, settings: string, n: number) =>
		`${camera}: ${settings} ${n === 1 ? 'is' : 'are'} on automatic.`,
	dash_exposure_automatic_body:
		'With these settings on automatic, the camera chooses its own value for every picture, so the two pages of an opening, or one opening and the next, can differ in brightness and color. Choose the values in Settings › Cameras.',
	dash_exposure_link: 'Open the camera settings',
	dash_storage_alert_p1: 'Storage is at ',
	dash_storage_alert_p2: (used: string, total: string) => ` (${used} / ${total}). See `,
	dash_storage_alert_p3: ' to free up space.',
	dash_storage_alert_ask_admin: (used: string, total: string) =>
		` (${used} / ${total}). Ask an administrator or an operator to free up space.`,
	// After the storage sentence, admin and operator: the total of GET /system/storage/freeable.
	dash_storage_can_free: (bytes: number) => `You can free ${formatBytes(bytes, 'en')}.`,
	dash_kpi_active_projects: 'Active projects',
	dash_kpi_volumes: 'Volumes',
	dash_kpi_total_records: 'Total records',
	dash_kpi_failed: 'Could not load this figure.',
	dash_in_progress: 'Digitizations in progress',
	dash_col_volume: 'Volume',
	dash_col_project: 'Project',
	dash_col_last_activity: 'Last modified',
	dash_col_actions: 'Actions',
	// Board or table view of the "in progress" block
	dash_view_label: 'View',
	dash_view_board: 'Board',
	dash_view_table: 'Table',
	dash_col_progress: 'Progress',
	dash_records_count: (n: number) => (n === 1 ? '1 record' : `${formatCount(n, 'en')} records`),
	dash_stage_capture: 'Capturing',
	dash_stage_capture_desc: 'Volumes with records not yet in review.',
	dash_stage_recapture: 'To recapture',
	dash_stage_recapture_desc: 'Volumes with rejected images that need to be captured again.',
	dash_stage_review: 'In review',
	dash_stage_review_desc: 'Volumes with records awaiting review.',
	dash_stage_approved: 'Approved',
	dash_stage_approved_desc: 'Volumes with every record approved, ready to export.',
	dash_progress_load_error: "Could not load the volumes' progress",
	// The camera by its confirmed role (`left` is the right camera), and by
	// its number when no role is confirmed.
	dash_camera_left: 'Right camera',
	dash_camera_right: 'Left camera',
	dash_camera_n: (n: number) => `Camera ${n}`,
	dash_camera_capture_not_connected: 'the camera is not connected',
	dash_camera_capture_timeout: 'the camera did not deliver the image in time',
	dash_camera_missing_hint: (side: string) =>
		`${side}: not detected. Check that the camera is on and connected, then press "Reconnect cameras".`,
	dash_camera_missing_title: 'Captua cannot detect one of the cameras.',
	dash_cameras_none_title: 'Captua cannot detect either camera.',
	dash_cameras_none_hint:
		'Check that both cameras are switched on and connected, then press "Reconnect cameras".',
	// A listed camera the unit cannot capture with (the device list's `error`).
	dash_camera_unusable_badge: 'Cannot capture',
	dash_camera_unusable_title: 'Captua cannot capture with one of the cameras.',
	dash_camera_unusable_title_both: 'Captua cannot capture with either camera.',
	dash_camera_unusable_body:
		'The camera is connected, but Captua cannot capture with it. To see why, press "Check cameras".',
	dash_camera_unusable_body_both:
		'Both cameras are connected, but Captua cannot capture with them. To see why, press "Check cameras".',
	// A listed camera whose start has not returned (the device list's
	// `not_answering`, NEH-467); the notice's body is lv_camera_not_answering.
	dash_camera_not_answering_badge: 'Not answering',
	dash_camera_not_answering_title: 'Captua gets no answer from one of the cameras.',
	dash_camera_not_answering_title_both: 'Captua gets no answer from either camera.',
	dash_camera_reconnect: 'Reconnect cameras',
	dash_camera_reconnect_error: 'Could not reconnect',

	// ── Activity calendar ────────────────────────────────────────────────────
	dash_cal_title: 'Activity calendar',
	dash_cal_view: 'View',
	dash_cal_view_captures: 'Captures',
	dash_cal_view_reviews: 'Reviews',
	dash_cal_subtitle_captures: 'Images captured per day over the last six months',
	dash_cal_subtitle_reviews: 'Records approved or rejected per day over the last six months',
	dash_cal_map_captures: 'Images captured per day',
	dash_cal_map_reviews: 'Records reviewed per day',
	dash_cal_weekday_mon: 'Mon',
	dash_cal_weekday_wed: 'Wed',
	dash_cal_weekday_fri: 'Fri',
	dash_cal_less: 'Less',
	dash_cal_more: 'More',
	dash_cal_day_captures: (n: number, date: string) =>
		n === 1 ? `1 image captured on ${date}` : `${formatCount(n, 'en')} images captured on ${date}`,
	dash_cal_day_reviews: (n: number, date: string) =>
		n === 1
			? `1 record reviewed on ${date}`
			: `${formatCount(n, 'en')} records reviewed on ${date}`,
	dash_cal_days_captures: 'Days with captures',
	dash_cal_total_captures: 'Images captured',
	dash_cal_days_reviews: 'Days with reviews',
	dash_cal_total_reviews: 'Records reviewed',
	dash_cal_error: 'Could not load the activity calendar.'
};
