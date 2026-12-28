// English message catalogue, part `capture`: first-time setup, the welcome,
// camera controls, the live view, the alignment card and "Which camera is
// this?". en.ts assembles the parts in order; this part is typed against
// `es/capture.ts`, so a key missing from it or extra in it is a type error in
// `npm run check`.
//
// Version: 0.5.0

import type { capture as captureEs } from '../es/capture';
import type { PageEdge } from '../../focal-length';
import { formatDecimal } from '../../format-number';
import { edgesInSentenceEn } from '../page-edges';

export const capture: typeof captureEs = {
	// ── First-time setup ─────────────────────────────────────────────────────
	setup_title: 'First-time set-up',
	setup_subtitle: 'Create the administrator account.',
	setup_ph_username: 'e.g. admin',
	setup_ph_email: 'admin@example.com',
	setup_ph_password: 'At least 8 characters',
	setup_ph_confirm: 'Repeat the password',
	setup_submit: 'Create administrator account',
	setup_submit_loading: 'CREATING ACCOUNT',
	setup_creating: 'Creating account',
	setup_step: (n: number, total: number) => `Step ${n} of ${total}`,
	setup_change_language: 'Change the language',
	setup_not_local:
		"Set-up is meant to be done at the unit's own screen. From another device, the bootstrap token is needed.",
	setup_err_signin: 'The account was created, but signing in failed. Sign in on the sign-in page.',
	setup_no_answer:
		'Captua did not get an answer from the unit, so the account may or may not have been created.',
	setup_check_account: 'Check whether the account was created',
	setup_check_failed: 'Captua could not check. Try again.',
	setup_other_account:
		'This unit already has an account, but it is not the one you entered. Ask the person who created it to add you as a user.',
	setup_go_to_login: 'Go to the sign-in page',
	setup_network_title: 'Connect to a network',
	setup_network_desc: 'Connect the unit to a network now, or later in Settings › Network.',
	setup_network_continue: 'Continue',
	setup_network_later: 'Set up later',
	setup_tz_title: "Choose the unit's time zone",
	setup_tz_desc: 'Choose it now, or later in Settings › This unit.',
	setup_tz_continue: 'Continue',
	setup_tz_later: 'Set up later',
	setup_err_exists: 'That username or email already exists',
	setup_err_create: 'Could not create the account. Check the server connection.',
	setup_token_label: 'Bootstrap token',
	setup_ph_token: "Paste the unit's bootstrap token",
	setup_token_hint: 'Required on a provisioned unit; leave blank in development.',
	setup_err_token: 'Invalid or missing bootstrap token. Check the token on the unit.',
	setup_err_unavailable: 'Set-up is unavailable: this unit has no bootstrap token configured.',
	setup_val_username_required: 'Username is required',
	setup_val_username_short: 'Username must be at least 3 characters',
	setup_val_email_format: 'Invalid email format',
	setup_val_password_required: 'Password is required',
	setup_val_password_mismatch: 'Passwords do not match',

	// ── Welcome ──────────────────────────────────────────────────────────────

	// ── Camera controls ──────────────────────────────────────────────────────
	cam_panel_title: 'Camera Controls',
	cam_panel_expand_aria: 'Camera controls',
	cam_panel_collapse: 'Collapse panel',
	cam_mode_single: 'Single Camera',
	cam_mode_double: 'Double Camera',
	cam_calibrated: 'Calibrated',
	cam_none_detected: 'No cameras detected',
	cam_connected: 'Connected',
	cam_fallback_name: 'Camera',
	cam_reconnect: 'Reconnect cameras',
	cam_reconnect_error: 'Could not reconnect',
	cam_section_basic: 'Basic',
	cam_section_basic_info:
		'How the page is oriented, how much light comes in, and the format it is saved in.',
	cam_section_focus: 'Focus',
	cam_section_focus_info: 'Adjust so the image comes out sharp.',
	cam_section_settings: 'Color and exposure',
	cam_section_settings_info: 'Adjust so the document looks the color it really is.',
	cam_live_controls_unavailable: 'Appear when a connected camera supports them.',
	cam_capabilities_failed:
		'The capture system is not available, so these controls cannot be shown. Press "Reconnect cameras"; if nothing changes, restart the unit.',
	cam_orientation: 'Orientation',
	cam_rotate_ccw: 'Rotate 90° CCW',
	cam_rotate_cw: 'Rotate 90° CW',
	cam_shutter: 'Shutter Speed',
	cam_aperture: 'Aperture',
	cam_format: 'Format',
	// The line under the format selector. RAW+JPEG differs by camera type.
	cam_format_note_raw_dslr:
		'The camera saves a RAW file (CR2). The JPEG is inside it, and Captua copies it out for viewing.',
	cam_format_note_raw_chdk:
		'The camera sends a RAW file (DNG) and a JPEG of the same picture. Captua keeps both.',
	cam_format_note_jpeg: 'The camera saves a JPEG only.',
	cam_focusing: 'Focusing…',
	cam_autofocus: 'Autofocus',
	// The same button for a camera whose lens Captua sets itself (NEH-500).
	cam_calibrate_focus: 'Calibrate focus',
	cam_manual_focus: 'Manual focus',
	cam_focus_slider_aria: 'Focus position (diopters)',
	cam_focus_infinity: 'Infinity (far)',
	cam_focus_macro: 'Macro (10 cm)',
	cam_zoom_reset_aria: 'Reset zoom to 1×',
	cam_zoom_reset: 'reset',
	cam_zoom_slider_aria: 'Camera zoom (ScalerCrop)',
	cam_dslr_note_p1: 'Set the lens barrel switch to ',
	cam_dslr_note_p2: ' before capturing.',
	cam_dslr_note_p3: 'AF causes ~12 s PTP hangs on Canon DSLRs.',
	cam_dslr_af_warning: (mode: string) =>
		`Lens reports ${mode}. Captures can hang until the lens switch is on MF.`,
	cam_wb: 'White Balance',
	cam_wb_calibrate_aria: 'Calibrate white balance automatically',
	cam_wb_cancel_aria: 'Cancel white balance sampling',
	cam_wb_sample_aria: 'Sample white balance: tap a white area in the preview (experimental)',
	cam_wb_hint: 'Select a white or neutral gray area in the preview.',
	cam_temperature: 'Temperature',
	cam_tint: 'Tint',
	cam_exposure: 'Exposure',
	cam_histogram: 'Histogram',
	cam_histogram_info: 'Check that no detail is lost in the light or the dark areas.',
	cam_histogram_empty: 'Appears when the preview is showing an image.',
	cam_focus_result: (dpt: number) => `Focus: ${formatDecimal(dpt, 'en', 2, 2)} diopters`,
	cam_af_failed: 'Autofocus failed',
	cam_af_error: 'Autofocus error',
	// A focus calibration on a camera whose lens Captua sets through its lens
	// control (NEH-500): the raw position, never diopters, and the failures
	// with a code of their own.
	cam_focus_set_lens_position: (n: number) => `Focus set. Lens position: ${n}.`,
	cam_focus_no_sharp_position:
		'Captua found no lens position that gives a sharper picture. Check that a page is in view and lit, then calibrate the focus again.',
	cam_focus_no_lens_control: 'This camera has no focus that Captua can set.',
	cam_wb_calibrated: (kelvin: number | null) =>
		kelvin ? `WB calibrated (~${formatDecimal(kelvin, 'en', 0)} K)` : 'WB calibrated',
	cam_wb_failed: 'WB calibration failed',
	cam_wb_error: 'WB calibration error',
	cam_wb_invalid_pixel: 'Invalid pixel — pick a lit area',
	cam_wb_sampled: (r: number, b: number) =>
		`WB sampled (R=${formatDecimal(r, 'en', 2, 2)}, B=${formatDecimal(b, 'en', 2, 2)})`,
	cam_wb_save_error: 'Could not save WB',
	cam_wb_apply_error: 'Could not apply WB',

	// ── Live view ────────────────────────────────────────────────────────────
	lv_reconnecting: 'Reconnecting to the camera…',
	lv_camera_left_alt: 'Right camera · even/verso',
	lv_camera_right_alt: 'Left camera · odd/recto',
	lv_wb_click_hint: 'Select a white or neutral gray area in the preview',
	lv_no_signal_left: 'No signal — Right camera',
	lv_no_signal_right: 'No signal — Left camera',
	lv_no_signal: 'No signal',
	lv_check_hw: 'Check the camera connection',
	lv_camera_missing:
		'Camera not detected. Check that the camera is on and connected, then press "Reconnect cameras".',
	lv_camera_no_image:
		'The camera is connected but is not sending an image. Check that the camera is on and its cable is firmly connected, then press "Reconnect cameras".',
	// The same, on a unit with Canon cameras, which have a power switch and a USB cable.
	lv_camera_no_image_usb:
		'The camera is connected but is not sending an image. Turn the camera off and on again. If that does not help, unplug its USB cable and plug it back in.',
	// A camera whose start has not returned (NEH-418), named by
	// lv_camera_in_sentence.
	lv_camera_not_answering: (camera: string): string =>
		`Captua gets no answer from ${camera}. Turn it off and on again. If that does not help, restart the unit.`,
	lv_rotate_ccw: 'Rotate left',
	lv_rotate_cw: 'Rotate right',
	// A camera named inside a sentence: by the page its role gives it (the
	// camera with role left photographs the even/verso page, on the right),
	// by its number, or, with one camera, plainly.
	lv_camera_in_sentence: (
		which: { role: 'left' | 'right' } | { number: number } | { single: true }
	): string =>
		'role' in which
			? `the ${which.role === 'left' ? 'right' : 'left'} camera`
			: 'number' in which
				? `camera ${which.number}`
				: 'the camera',
	lv_orientation_save_failed: (camera: string): string =>
		`Captua could not save the orientation of ${camera}. It uses this orientation for captures while this screen stays open, but if you reload or reopen the screen you will see the previous one. Press "Retry" to save this orientation.`,
	lv_controls_collapse: 'Hide controls',
	lv_controls_expand: 'Show controls',
	lv_grid_settings: 'Grid settings',
	lv_swap_orientation: 'Swap the pages of the two cameras',
	lv_orientation_swapped:
		'Swap the pages of the two cameras (camera 2 now photographs the even/verso page)',
	lv_orientation_normal:
		'Swap the pages of the two cameras (camera 1 now photographs the even/verso page)',
	lv_grid_modal_title: 'Grid and guides',
	lv_grid_modal_subtitle: 'Turn on visual framing aids.',
	lv_grid: 'Grid',
	lv_grid_desc: 'Show a 3×3 grid over the live preview',
	lv_guides: 'Guide lines',
	lv_guides_desc: 'Draggable guides (red)',
	lv_capture_key_current: (chord: string) => `Capture key: ${chord}`,
	lv_capture_key_desc:
		'The key you press to take a capture on the capture screen. You can press it on the keyboard or send it from another device. The unit keeps it for every browser.',
	lv_capture_key_learn: 'Press the key to assign, or use the device that sends it',
	lv_capture_key_learning: 'Press the key now…',
	lv_capture_key_reset: 'Use the default',
	lv_capture_key_note:
		'While this key is assigned to capture, pressing it no longer activates the button selected on the capture screen. If a device other than the keyboard sends this key, set it to send a single key press, not a macro or a repeat.',
	lv_capture_key_modifier_only: (modifier: string) =>
		`That device only sent ${modifier}. Press the key you want to assign, not just a modifier.`,
	lv_capture_key_unbindable: 'That device sent a key this page cannot bind. Try pressing it again.',
	lv_capture_key_space: 'Space',
	lv_capture_error: 'Capture failed',
	lv_capture_not_ready: 'Loading the volume…',
	lv_capture_still_working:
		'The camera is taking longer than usual. Wait for Captua to finish this capture.',
	lv_capture_maybe_saved:
		'The camera did not answer in time. The capture may have been saved: wait while Captua checks.',
	lv_capture_found: 'The capture was saved.',
	lv_capture_not_saved: 'No capture was saved. Check the camera and capture again.',
	lv_capture_unknown: (attempt: 'new' | 'retake' | 'another', single: boolean) =>
		'Captua could not find out whether the capture was saved. ' +
		(attempt === 'new'
			? single
				? 'Check the last image in the volume before you capture again.'
				: 'Check the last opening in the volume before you capture again.'
			: attempt === 'retake'
				? single
					? 'Check this image before you capture it again.'
					: 'Check this opening before you capture it again.'
				: single
					? 'Check the images around this one before you capture again.'
					: 'Check the openings around this one before you capture again.'),
	// A capture refused because the backend could not list the cameras (NEH-427).
	lv_capture_camera_list_unreadable: (single: boolean) =>
		single
			? 'Captua could not read the list of cameras, so it captured nothing. Check that the camera is on and that its USB cable is connected. Then capture again.'
			: 'Captua could not read the list of cameras, so it captured nothing. Check that both cameras are on and that the USB cables are connected. Then capture again.',
	lv_records_unread: "Captua could not load this volume's records, so capture is not possible yet.",
	lv_needs_stem: 'This volume needs a stem before you can capture into it.',
	lv_needs_stem_link: 'Assign the stem',
	lv_err_no_volume: 'Choose a volume before capturing',
	lv_err_volume_not_found: 'This volume is no longer in the catalog',
	lv_err_record_not_found: 'This record is no longer in the catalog',
	lv_err_retake_volume: 'A record can be retaken only in its own volume',
	lv_err_retake_mode: (mode: 'single' | 'dual') =>
		mode === 'dual'
			? 'This record was captured with two cameras; to retake it, choose "Double Camera"'
			: 'This record was captured with one camera; to retake it, choose "Single Camera"',
	lv_err_camera_not_connected: (n: number) => `Camera ${n} is not connected`,
	// Captua could not set a camera's lens before a capture or a focus
	// calibration (NEH-500), named by lv_camera_in_sentence.
	lv_err_focus_lens_not_set: (camera: string): string =>
		`Captua could not set the focus of ${camera}. Restart the unit. If that does not help, check the camera's cable.`,
	// Captua could not set a camera to the capture format stored for it
	// (NEH-475): the camera refused it, or its identity is ambiguous so the
	// format could not be read. Named by lv_camera_in_sentence. A colour
	// card shot uses the same lines.
	lv_err_format_not_set: (camera: string): string =>
		`Captua did not capture: it could not set ${camera} to the capture format chosen for it. Turn the camera off and on again, check that its mode dial is on a mode in which that format is available, then capture again.`,
	lv_err_format_body_unknown: (camera: string): string =>
		`Captua did not capture: it could not identify ${camera}, so it does not know which capture format to set. Turn the camera off and on again, then capture again. If that does not help, restart the unit.`,
	lv_err_numbers_taken:
		"Captua captured nothing: files on disk already carry this volume's next capture numbers; an administrator has to check them",
	lv_err_retake_status: 'Only a captured or rejected record can be retaken',
	lv_err_resolution_in_name: "Captua cannot put the resolution in a capture's file name",
	lv_err_name_too_long:
		"Captua captured nothing: this capture's file name would be longer than 36 characters",
	lv_err_capture_limit:
		'Captua captured nothing: this volume has reached the limit of 9,999 captures; a new volume is needed',
	// NEH-380: the 507 `storage_reserve`, for whoever can free space and for everyone else.
	lv_err_storage_reserve_free:
		'Captua captured nothing: the storage is nearly full and Captua needs what is left to keep working; free space in Settings › Storage',
	lv_err_storage_reserve:
		'Captua captured nothing: the storage is nearly full and Captua needs what is left to keep working; ask an administrator or an operator to free space',
	cc_recover: 'Skipped · Take photos',
	cc_recover_hint:
		'The color card photos were skipped. The ones you take now will be recorded after the pages already captured.',
	cc_skip_again:
		'Captua discards the photos from this attempt. The color card photos stay on record as skipped.',
	lv_guide: 'Help',
	lv_start_hint: 'Frame the pages and press the white button.',
	lv_review_hint: 'Check that the pages are legible. When you finish, press "Review".',
	// Follows the count of captures, in lower case.
	lv_film: (n: number) => (n === 1 ? 'capture' : 'captures'),
	lv_screen_zoom: 'Screen zoom',
	lv_test_focal: 'From the last test capture',
	lv_optical: 'Lens zoom',
	lv_capture_btn: 'Capture',
	lv_zoom_in: 'Zoom in',
	lv_zoom_out: 'Zoom out',
	// NEH-334: units without a continuous preview show the last capture and
	// fetch a live frame only on request.
	lv_refresh_preview: 'Refresh preview',
	lv_last_capture: 'Last capture',
	lv_preview_unsaved: 'Preview (not saved)',
	lv_preview_failed: 'Could not get a preview. Press "Refresh preview" to try again.',
	lv_thumb_empty: 'No captures yet — use the capture button',
	lv_thumb_hint: (single: boolean) =>
		single
			? 'Press a thumbnail to see the image or retake it.'
			: 'Press a thumbnail to see the opening or retake it.',
	lv_thumb_name: (title: string, single: boolean) =>
		single ? `${title}: see the image or retake it` : `${title}: see the opening or retake it`,
	lv_retake_last: (single: boolean) =>
		single ? 'Retake the last image' : 'Retake the last opening',
	lv_retake_last_changed: (single: boolean) =>
		single
			? 'That image was changed on another screen. Nothing was captured.'
			: 'That opening was changed on another screen. Nothing was captured.',
	lv_setup_no_volume: 'To capture images, choose a volume first.',
	lv_upside_down:
		"An upside-down image usually means the two cameras' pages are swapped. Check which page each camera photographs.",
	// NEH-335: a capture refused while a lens reads AF. `side` is the page a
	// camera takes ('left' is the right camera, as lv_camera_in_sentence).
	lv_af_title: (both: boolean) => (both ? 'Both lenses are on AF' : 'A lens is on AF'),
	lv_af_body: (side: 'left' | 'right' | 'both' | 'single') =>
		side === 'both'
			? 'Both cameras read AF. With the lenses on AF, the cameras can focus on something other than the page.'
			: `${side === 'left' ? 'The right camera' : side === 'right' ? 'The left camera' : 'The camera'} reads AF. With the lens on AF, the camera can focus on something other than the page.`,
	lv_af_fix: (both: boolean) =>
		both
			? 'Set both lenses to MF, or press "Refocus" to set the focus again.'
			: 'Set the lens to MF, or press "Refocus" to set the focus again.',
	lv_af_capture_anyway: 'Capture anyway',
	lv_err_lens_af: (side: 'left' | 'right' | 'both' | 'single') =>
		`Captua did not capture: ${side === 'left' ? 'the right camera reads' : side === 'right' ? 'the left camera reads' : side === 'both' ? 'both cameras read' : 'the camera reads'} AF`,
	// NEH-462: a capture refused while a camera's recorded alignment needs
	// adjusting. `side` is the page a camera takes, as in lv_af_body.
	lv_align_title: (both: boolean) =>
		both ? 'Both cameras need adjusting' : 'A camera needs adjusting',
	lv_align_body: (side: 'left' | 'right' | 'both' | 'single') =>
		side === 'both'
			? 'The alignment of both cameras, recorded with the alignment card, is outside the limits.'
			: `The alignment of ${side === 'left' ? 'the right camera' : side === 'right' ? 'the left camera' : 'the camera'}, recorded with the alignment card, is outside the limits.`,
	lv_align_fix: (both: boolean) =>
		both
			? 'Adjust both cameras and photograph the alignment card again with each.'
			: 'Adjust the camera, then photograph the alignment card with it again.',
	lv_align_admin: 'As an administrator, you can capture anyway.',
	lv_align_ask_admin: 'Until then, only an administrator can capture.',
	lv_err_alignment: (side: 'left' | 'right' | 'both' | 'single') =>
		`Captua did not capture: ${side === 'left' ? 'the right camera needs' : side === 'right' ? 'the left camera needs' : side === 'both' ? 'both cameras need' : 'the camera needs'} adjusting`,
	lv_err_alignment_admin_only:
		"Captua did not capture: only an administrator can capture while a camera's alignment needs adjusting.",
	// NEH-302: a camera's focal length changed during the volume. `camera`
	// names a camera ('left' and 'right' are cameras here, not pages), and
	// the values are millimetres as the EXIF gave them.
	fl_title: 'Check the zoom',
	fl_pair: (leftCamera: number, rightCamera: number) =>
		`The two cameras photographed the last pair of pages at different focal lengths: the left camera at ${formatDecimal(leftCamera, 'en', 2)} mm, the right camera at ${formatDecimal(rightCamera, 'en', 2)} mm.`,
	fl_volume: (camera: 'left' | 'right' | 'single', start: number, now: number) =>
		`${camera === 'left' ? 'The left camera' : camera === 'right' ? 'The right camera' : 'The camera'} is at ${formatDecimal(now, 'en', 2)} mm. At the start of the volume it was at ${formatDecimal(start, 'en', 2)} mm.`,
	fl_fix: (camera: 'left' | 'right' | 'single' | 'both') =>
		`${camera === 'both' ? 'Check the zoom ring on the lens of each camera' : `Check the zoom ring on the lens of ${camera === 'left' ? 'the left camera' : camera === 'right' ? 'the right camera' : 'the camera'}`}. If you changed the zoom on purpose, you can continue.`,
	fl_continue: 'Continue anyway',
	fl_dismiss_failed: 'Captua could not record that you saw this notice. Try again.',
	fl_needed: 'Before capturing, read the notice about the cameras and close it.',
	// NEH-302: a picture markedly less sharp than the earlier pictures of the
	// same camera in the volume. `camera` names a camera, as in fl_volume.
	fl_sharp_title: 'Check the focus',
	fl_sharp: (camera: 'left' | 'right' | 'single') =>
		`The last picture from ${camera === 'left' ? 'the left camera' : camera === 'right' ? 'the right camera' : 'the camera'} is less sharp than its earlier pictures in this volume. Check the focus ring on its lens and that nothing has been moved. Then capture again.`,
	// NEH-520: a page that reaches the edge of its photo. `camera` names a
	// camera, as in fl_volume; `edges` are the photo's.
	fl_edge_title: 'Check the framing',
	fl_edge: (camera: 'left' | 'right' | 'single', edges: PageEdge[]) =>
		`In the last picture from ${camera === 'left' ? 'the left camera' : camera === 'right' ? 'the right camera' : 'the camera'}, the page reaches ${edgesInSentenceEn(edges)} of the photo, so part of it may be cut off. Move the volume or adjust the camera until the background shows past the page. Then capture again.`,
	// NEH-339: the focus check of a DSLR unit.
	focus_refocus: 'Refocus',
	focus_title: 'Check focus',
	focus_step: (n: number, total: number) => `Step ${n} of ${total}`,
	focus_af_title: 'Set the lenses to AF',
	focus_camera_left: 'Right camera · even/verso',
	focus_camera_right: 'Left camera · odd/recto',
	focus_mode_auto: 'AF',
	focus_mode_manual: 'MF',
	focus_mode_unknown: 'No reading',
	focus_test_title: 'Test captures',
	focus_take: 'Take test captures',
	focus_take_again: 'Take again',
	focus_taking: (s: number) => `Taking the test captures… ${s} s`,
	focus_test_failed: (detail?: string) =>
		detail ? `Could not take the test capture: ${detail}` : 'Could not take the test capture',
	focus_test_empty: 'No test capture yet',
	focus_mf_title: 'Set the lenses to MF',
	focus_mf_warning: (side: 'left' | 'right' | 'both') =>
		side === 'both'
			? 'Both cameras still read AF. Set both lenses to MF before you continue.'
			: `The ${side === 'left' ? 'right' : 'left'} camera still reads AF. Set its lens to MF before you continue.`,
	focus_mf_required: 'Both cameras must read MF before you can continue.',
	focus_next: 'Next',
	focus_back: 'Back',
	focus_skip: 'Skip',
	focus_continue: 'Continue',
	focus_af_step_light:
		'Open the book where both pages have text, put it under the cameras and make sure there is enough light on the pages. Do not use a blank page: the camera could not focus on it.',
	focus_af_step_switch:
		'On each lens, find the switch marked AF / MF on the side of the barrel and slide it to AF.',
	focus_af_step_tick: 'A tick appears here for each camera when Captua reads AF from it.',
	focus_test_step_hold: 'Hold the page flat and still under the cameras, as you do to capture.',
	focus_test_step_take:
		'Press the capture key or "Take test captures". Each camera focuses and then captures; this can take up to 20 seconds.',
	focus_test_step_zoom: 'Zoom in on both captures: the text on the page must be sharp.',
	focus_test_step_again: 'If it is not, take the captures again.',
	focus_test_not_saved: 'These captures are not saved.',
	// A camera on AF that found no focus (HTTP 504): a lead, four checks and a closing line.
	focus_no_focus_lead: 'The camera could not focus and did not capture. Check that:',
	focus_no_focus_cap: 'the lens cap is off',
	focus_no_focus_light: 'there is enough light on the page',
	focus_no_focus_glass: 'the page is held flat and still',
	focus_no_focus_page: 'there is a page with text under the camera',
	focus_no_focus_again: 'Then take the captures again.',
	focus_focal: (mm: number) => `${formatDecimal(mm, 'en', 2)} mm`,
	focus_focal_mismatch: (left: number, right: number) =>
		`The two cameras are at different zoom settings (left ${formatDecimal(right, 'en', 2)} mm, right ${formatDecimal(left, 'en', 2)} mm). Turn the zoom ring on one lens until they match, then take the captures again.`,
	focus_steps_show: 'Show steps',
	focus_steps_hide: 'Hide steps',
	focus_mf_step_switch: 'Slide the switch on each lens back to MF.',
	focus_mf_step_ring: 'Do not touch the focus ring: turning it loses the focus you just set.',
	focus_mf_step_tick: 'A tick appears for each camera when Captua reads MF.',
	focus_continue_anyway: 'Continue anyway',
	// NEH-339: the camera check, opened from the capture screen with
	// "Check cameras". Side is the page a camera takes.
	camcheck_open: 'Check cameras',
	camcheck_title: 'Camera check',
	camcheck_back: 'Back to capturing',
	camcheck_left_page: 'Right camera · even/verso',
	camcheck_right_page: 'Left camera · odd/recto',
	camcheck_chip_aria: (side: 'left' | 'right') =>
		`${side === 'left' ? 'Right camera · even/verso' : 'Left camera · odd/recto'}: show details`,
	camcheck_not_reachable: 'not reachable',
	camcheck_not_answering: 'not answering',
	camcheck_no_capture: 'No test capture yet',
	camcheck_taking: 'Taking the test capture…',
	// The detail is dash_camera_capture_not_connected or _timeout, in lowercase.
	camcheck_test_failed: (detail?: string) =>
		detail
			? `Captua could not take the test capture: ${detail}`
			: 'Captua could not take the test capture',
	camcheck_frame_unreachable: 'Captua could not reach this camera.',
	camcheck_unreachable_title: (side: 'left' | 'right') =>
		`Captua could not reach the ${side === 'left' ? 'right' : 'left'} camera.`,
	camcheck_unreachable_body:
		'Check that the camera is switched on and that its USB cable is plugged in. Then take test captures again.',
	camcheck_devices_failed: 'Captua could not read the list of cameras.',
	camcheck_idle: 'Take test captures to check the zoom and the focus.',
	camcheck_zoom: 'Zoom',
	camcheck_zoom_both: 'Zoom · both cameras',
	camcheck_zoom_each: 'Zoom · each camera',
	camcheck_zoom_in: (who: 'both' | 'left' | 'right') =>
		who === 'both' ? 'Zoom in' : `Zoom in, ${who === 'left' ? 'right' : 'left'} camera`,
	camcheck_zoom_out: (who: 'both' | 'left' | 'right') =>
		who === 'both' ? 'Zoom out' : `Zoom out, ${who === 'left' ? 'right' : 'left'} camera`,
	// After the step shown: the last step, from the cameras' zoom_steps.
	camcheck_zoom_of: (last: number) => `of ${last}`,
	camcheck_adjust_separately: 'Adjust separately',
	camcheck_adjust_together: 'Adjust together',
	camcheck_match: 'Match',
	camcheck_zoom_first:
		'Take test captures first: Captua can set the zoom once both cameras have taken one.',
	// The detail is the backend's, in English.
	camcheck_zoom_failed: (side: 'left' | 'right', detail?: string) =>
		detail
			? `Captua could not set the zoom of the ${side === 'left' ? 'right' : 'left'} camera: ${detail}`
			: `Captua could not set the zoom of the ${side === 'left' ? 'right' : 'left'} camera.`,
	camcheck_stale: 'The zoom was changed after these captures. Take test captures again.',
	camcheck_focal_hint:
		"Captua reads each camera's focal length from the test captures. To change it, turn the zoom ring on the lens.",
	camcheck_focal_read: 'Read from the test captures.',
	camcheck_focal_value: (mm: number) => formatDecimal(mm, 'en', 2),
	camcheck_mm: 'mm',
	camcheck_focal_differ_title: 'The two cameras are at different focal lengths.',
	camcheck_focal_differ_body:
		'Turn one zoom ring until the two numbers match. Then take test captures again.',
	camcheck_focus: 'Focus',
	camcheck_focus_hint: 'Press 1:1 on a capture to see it at full size. The text must be sharp.',
	camcheck_full_size_aria: (side: 'left' | 'right') =>
		`${side === 'left' ? 'Right camera · even/verso' : 'Left camera · odd/recto'}: actual size (1:1)`,
	camcheck_discarded: 'Captua does not save test captures to the volume.',
	camcheck_right_page_hint:
		'The image labeled odd/recto must show the page on the right of the open volume.',
	camcheck_take: 'Take test captures',
	camcheck_viewer_title: 'Test captures at full size',
	camcheck_viewer_hint: 'Drag a capture to move both. Check that the text is sharp on both pages.',
	camcheck_details_title: 'Cameras',
	camcheck_details_camera: (side: 'left' | 'right'): string =>
		side === 'left' ? 'Right camera · even/verso' : 'Left camera · odd/recto',
	camcheck_connection: 'Connection',
	camcheck_connected: 'Connected',
	camcheck_cannot_reach: 'Captua cannot reach it',
	camcheck_model: 'Model',
	// The camera details' exposure rows (NEH-346): a value that is not the
	// unit's choice, or that Captua could not set, is marked.
	camcheck_exposure_differs: "not the unit's choice",
	camcheck_exposure_unconfirmed: 'could not be set',
	camcheck_exposure_not_set: 'Captua cannot set the exposure on this kind of camera yet.',
	camcheck_turn_aria: (side: 'left' | 'right') =>
		`Turn the capture of the ${side === 'left' ? 'even/verso' : 'odd/recto'} page 90° clockwise`,
	camcheck_turn_title: 'Turn 90° clockwise',
	// ── The alignment card (NEH-462) ──────────────────────────────────────────
	// "Check alignment with the card" in the camera check (no record), and the
	// camera set-up's alignment step (an administrator's, recorded).
	align_check_open: 'Check alignment with the card',
	align_step_open: "Record the cameras' alignment",
	align_intro:
		"Lay each camera's card flat on the page that camera photographs, with the gutter side against the gutter and the front end against the wall at the front end of the glass. Then photograph each card with its camera.",
	align_check_note:
		'Captua does not record the result of this check, so what is recorded for the cameras is not changed.',
	align_step_note:
		"Captua records each camera's reading. While a camera needs adjusting, only an administrator can capture.",
	align_print: 'Print the card',
	align_print_left: 'Card for the left camera',
	align_print_right: 'Card for the right camera',
	align_print_letter: 'Letter',
	align_print_a4: 'A4',
	align_print_hint:
		'Print it at 100% scale, then check with a ruler that the 200 mm line measures 200 mm.',
	align_take: 'Photograph the card',
	align_taking: 'Captua is photographing the card and reading it…',
	align_band: (band: 'good' | 'acceptable' | 'adjust') =>
		band === 'good' ? 'Good' : band === 'acceptable' ? 'Acceptable' : 'Adjust',
	align_not_read: (why: string) =>
		why === 'one_marker'
			? 'Captua read only one of the squares on the card, and it needs at least two. Check the card for glare or shadow.'
			: why === 'wrong_card'
				? "This is the card for the other camera. Replace it with this camera's card."
				: why === 'unreadable'
					? 'Captua could not read the picture. Photograph the card again.'
					: why === 'inconsistent'
						? 'Captua could not make sense of the card in the picture. Check that the card lies flat and that nothing covers its squares, then photograph it again.'
						: 'Captua did not find the card in the picture. Check that the card is in the picture, in focus and evenly lit, with no glare on it.',
	align_too_small:
		'The card is too small in the picture for a reliable reading. Move the camera closer to the page, or zoom in.',
	align_marker_unread:
		'Some of the squares on the card are in the picture, but Captua could not read them. Check them for glare, a shadow or something covering them.',
	align_focal_assumed:
		"The picture's data does not include the focal length, so Captua assumed one: the figures it calculated may be off by 20% or more.",
	align_details: 'Details',
	align_d_aim: 'Where the camera points (positive: toward the back)',
	align_d_yaw: 'Turn on its screw',
	align_d_position: 'Position along the gutter',
	align_d_mm: (mm: number) =>
		`${formatDecimal(mm, 'en', 1, 1)} mm (${formatDecimal(mm / 25.4, 'en', 2, 2)} in)`,
	align_d_rotation: 'Rotation',
	align_d_tilt_gutter: 'Tilt about the gutter side',
	align_d_degrees: (deg: number) => `${formatDecimal(deg, 'en', 2, 2)}°`,
	align_d_gutter: 'Gutter side (positive: inside the picture)',
	align_d_gutter_value: (middle: number, front: number, back: number) =>
		`${formatDecimal(middle, 'en', 1, 1)} mm (${formatDecimal(middle / 25.4, 'en', 2, 2)} in); front end ${formatDecimal(front, 'en', 1, 1)} mm (${formatDecimal(front / 25.4, 'en', 2, 2)} in), back end ${formatDecimal(back, 'en', 1, 1)} mm (${formatDecimal(back / 25.4, 'en', 2, 2)} in)`,
	align_d_dpi: 'Resolution on the card',
	align_d_dpi_value: (along: number, across: number) =>
		`${formatDecimal(along, 'en', 0)} DPI along the gutter, ${formatDecimal(across, 'en', 0)} DPI across it`,
	align_d_fill: 'Share of the picture the card fills',
	align_d_percent: (pct: number) => `${formatDecimal(pct, 'en', 0)}%`,
	align_d_markers: 'Squares read',
	align_d_markers_value: (n: number, of: number) => `${n} of ${of}`,
	align_recorded: (date: string, by: string) => `Recorded on ${date} by ${by}.`,
	align_not_recorded: 'Not recorded yet.',
	align_stale: 'Recorded for another pair of cameras. Photograph the card again.',
	align_stale_card:
		'Recorded with an earlier version of the card. Print the current cards and photograph the card again.',
	align_failed:
		'Captua could not photograph the card. Check that the camera is on and connected, then try again.',
	align_unavailable:
		'On this unit, Captua cannot read the alignment card because part of the software is missing. Tell whoever installed Captua on this unit.',
	align_role_unknown:
		'Captua does not know which page this camera photographs. Set the page of each camera, then try again.',
	align_done: 'Done',
	align_overlay_alt: (camera: string) =>
		`The picture taken by ${camera}, with the card's outline in green, the gutter side in red and the front end in blue`,
	// The live alignment view: one camera at a time, read from its preview
	// while the person turns and slides it; a photograph confirms. The aim is
	// where the camera points along the gutter. A camera in align_live_next is
	// the camera itself, not its role.
	align_live_title: 'Align the cameras',
	align_live_unchecked: 'Not checked',
	align_live_badge: 'Live',
	align_live_photo_badge: 'Photograph',
	align_live_aim_title: 'Where the camera points',
	align_aim_ok: 'The camera points at the middle of the page',
	align_aim_figure: (mm: number) =>
		Math.abs(mm) < 0.05
			? '0 mm'
			: `${formatDecimal(Math.abs(mm), 'en', 1)} mm ${mm > 0 ? 'farther away from you' : 'toward you'}`,
	// The figure and the advice are worded from the front of the scanner,
	// where the person stands: toward the front is toward you, toward the
	// back away from you. The drawing and the meter keep front and back.
	align_aim: (mm: number, direction: 'toward_front' | 'toward_back') =>
		`Point the camera ${formatDecimal(mm, 'en', 1)} mm (${formatDecimal(mm / 25.4, 'en', 2)} in) ${direction === 'toward_front' ? 'toward you' : 'away from you'}: slide it, or turn it on its screw.`,
	align_live_turn: (direction: 'toward_front' | 'toward_back') =>
		`Turn the camera on its screw so that it points ${direction === 'toward_front' ? 'more toward you' : 'farther away from you'}.`,
	align_live_front: 'front',
	align_live_back: 'back',
	align_live_centered: 'centered',
	align_live_gutter_title: 'Gutter',
	align_live_gutter_inside: (mm: number) =>
		`${formatDecimal(mm, 'en', 1, 1)} mm (${formatDecimal(mm / 25.4, 'en', 2, 2)} in) of the facing page in the picture`,
	align_live_gutter_outside: (mm: number) =>
		`${formatDecimal(mm, 'en', 1, 1)} mm (${formatDecimal(mm / 25.4, 'en', 2, 2)} in) of this page outside the picture`,
	align_live_fixed_title: 'Set by the scanner',
	align_live_fixed: (tilt: number, rotation: number) =>
		`Tilt ${formatDecimal(tilt, 'en', 1, 1)}° · rotation ${formatDecimal(rotation, 'en', 1, 1)}°`,
	align_live_status: 'Live. Captua reads the card as you move the camera.',
	align_live_status_good: 'Tighten the screw without moving the camera, then photograph the card.',
	align_live_uncalibrated:
		'Photograph the card once. Until then, the live figures are approximate.',
	align_live_starting: 'Captua is starting the live reading…',
	align_live_paused: 'The live reading is paused.',
	align_live_resume: 'Resume',
	align_live_photo_done: (recorded: boolean) =>
		recorded ? 'Photographed and recorded.' : 'Photographed.',
	align_live_back_to_live: 'Back to the live reading',
	align_live_next: (camera: 'left' | 'right') => `Next: the ${camera} camera`,
	align_live_print_open: 'Print the cards',
	align_live_close: 'Close',
	// ── "Which camera is this?" (NEH-343) ─────────────────────────────────────
	camwhich_open: 'Change the page of each camera',
	camwhich_ask_title: 'Which image is the odd/recto page?',
	camwhich_identity_title: 'Captua cannot identify one of the cameras',
	camwhich_identity_body:
		'Tell an administrator: this camera has to be set up so that Captua can identify it. Until then, no one can capture on this unit.',
	// NEH-363: giving a CHDK camera its ID from "Which camera is this?"; how a gphoto2 camera is identified.
	camwhich_identity_body_admin:
		'Captua tells the cameras apart by an ID it writes on each camera\'s memory card, and one of them has none. Press "Assign an ID to the camera" so that Captua writes it. Captua will then ask which page each camera photographs.',
	camwhich_identity_assign: 'Assign an ID to the camera',
	camwhich_identity_assigning: "Captua is writing the ID on the camera's card…",
	camwhich_identity_err_failed:
		"Captua could not write the ID on the camera's card. Check that the camera is on and connected, then try again.",
	camwhich_identity_body_admin_none:
		'Captua cannot assign an ID to the camera from this screen. Captua may already read its serial number, each page may already have a camera assigned, or the camera may not be in the list. Check that only this unit\'s two cameras are connected, then press "Reconnect cameras". Until then, no one can capture on this unit.',
	camwhich_identity_err_conflict:
		'Captua could not write the ID because another camera already has that ID or is already assigned to the same page. Press "Reconnect cameras" and try again.',
	camwhich_identity_body_serial:
		'Captua identifies these cameras by their serial number and could not read one camera\'s serial. Turn that camera off and on again, check that its USB cable is connected, then press "Reconnect cameras". Until then, no one can capture on this unit.',
	camwhich_one_title: 'Captua needs both cameras connected',
	camwhich_one_body:
		'Check that both cameras are on and that the USB cables are connected. Then press "Reconnect cameras".',
	camwhich_check_again: 'Reconnect cameras',
	camwhich_rescanning: 'Captua is reconnecting the cameras…',
	camwhich_rescan_failed: 'Captua could not reconnect the cameras.',
	camwhich_leave: 'Leave the capture screen',
	camwhich_loading: 'Captua is reading the list of cameras…',
	camwhich_lead_unconfirmed: 'Captua does not know which page each camera photographs.',
	camwhich_lead_conflict: 'Captua has both cameras on record for the same page.',
	camwhich_lead_pair_changed:
		'These cameras are not the pair that was last confirmed on this unit.',
	camwhich_lead_port:
		'A camera is plugged into a different USB socket than the one it used when its page was confirmed. Check that each image is of the page named on it.',
	camwhich_how:
		'Press the image of the odd/recto page. Turn an image that is sideways or upside down.',
	camwhich_needed: 'Captua needs this answer before you can capture.',
	camwhich_camera: (n: number) => `Camera ${n}`,
	camwhich_pick_aria: (n: number) => `Camera ${n} photographs the odd/recto page`,
	camwhich_turn_aria: (n: number) => `Turn camera ${n}'s image 90° clockwise`,
	camwhich_guess: (side: 'left' | 'right') =>
		`Captua's guess: ${side === 'left' ? 'even/verso' : 'odd/recto'} page`,
	camwhich_frame_busy: 'Asking the camera for an image…',
	camwhich_frame_failed: 'Captua could not get an image from this camera.',
	camwhich_refresh: 'Refresh',
	camwhich_confirm: 'Confirm',
	camwhich_err_not_connected:
		'Captua could not save the answer because a camera was no longer connected. Check that both cameras are connected and press the image of the odd/recto page again.',
	camwhich_err_identity:
		'Captua could not save the answer because it cannot identify one of the cameras. An administrator has to set up that camera so that Captua can identify it.',
	camwhich_err_unavailable:
		'Captua could not save which page each camera photographs. Try again in a moment.',
	camwhich_err_failed: 'Captua could not save which page each camera photographs.',
	tb_go_to_review: 'Review',
	tb_go_to_review_title: 'Back to reviewing this volume',
	tb_breadcrumb_nav: 'Current project and volume',
	tb_back: 'Back',
	tb_current_user: 'Current user',
	lvm_retake: 'Retake',
	lvm_retake_confirm: 'Retake this record? Captua keeps the current images as earlier versions.',
	lvm_retaking: 'Capturing replacement image…',
	lvm_full_size: 'View full size',
	lvm_thumbnails: 'View thumbnails',
	lvm_retake_error: (message: string) =>
		`Retake failed. ${message.endsWith('.') ? message : `${message}.`} The original images were kept.`,
	// A retake from the window refused because the record was retaken on another screen (NEH-406).
	lvm_retake_changed: (single: boolean): string =>
		single
			? 'Nothing was captured: this image was changed on another screen. It is shown here as it is now.'
			: 'Nothing was captured: this pair of pages was changed on another screen. It is shown here as it is now.',
	// The format of the file saved for each image, and its name (NEH-74).
	lvm_saved_format: (ext: string, raw: boolean): string => (raw ? `RAW · ${ext}` : ext),
	lvm_saved_file: (filename: string): string => `Saved as ${filename}`
};
