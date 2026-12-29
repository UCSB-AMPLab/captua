// English message catalogue, part `cola`: the Cola screen, with the
// digitisation lists, the Fisqua queue, records waiting for a retake, openings
// never captured, the capture instruction band and the recapture turn. en.ts
// assembles the parts in order; this part is typed against `es/cola.ts`, so a
// key missing from it or extra in it is a type error in `npm run check`.
//
// Version: 0.5.2

import type { cola as colaEs } from '../es/cola';
import { formatCount } from '../../format-count';
import type { PageEdge } from '../../focal-length';
import { formatDecimal } from '../../format-number';
import { edgesInSentenceEn } from '../page-edges';

// The ordinal of Cola's sections (0.3.1): 1 to 3.
const ORDINALS_EN = ['First', 'Second', 'Third'];
const ordinalEn = (n: number) => ORDINALS_EN[n - 1] ?? String(n);

export const cola: typeof colaEs = {
	// ── Cola: imported digitisation lists (0.2.0) ────────────────────────────
	queue_title: 'Digitization queue',
	queue_subtitle: "The items of the imported digitization lists, in the list's order.",
	queue_import: 'Import list',
	queue_importing: 'Importing…',
	queue_import_file_label: 'Digitization list file',
	queue_list_label: 'List',
	queue_list_option: (name: string, date: string) => `${name}, imported ${date}`,
	queue_imported_at: (date: string) => `Imported ${date}`,
	queue_empty:
		'No lists have been imported yet. Import a digitization list to see its items here in order.',
	queue_list_file_missing:
		"Captua has no copy of this list's file, so it cannot show the list's items. Import the file again to see them.",
	queue_load_error: 'The queue could not be loaded.',
	queue_filter_label: 'Action',
	queue_filter_all: 'All',
	queue_action_spot_recapture: 'Spot recapture',
	queue_action_full_rescan: 'Full rescan',
	queue_action_full_digitisation: 'Full digitization',
	queue_action_complete: 'Completion',
	queue_next: 'Next',
	queue_done: 'Finished',
	queue_no_volume: 'No volume on this unit',
	queue_mark_done: 'Mark as finished',
	queue_unmark_done: 'Unmark',
	queue_done_by: (who: string, date: string) => `Marked finished by ${who} on ${date}`,
	queue_done_by_who: (who: string) => `Marked finished by ${who}`,
	queue_done_on: (date: string) => `Marked finished on ${date}`,
	queue_done_marked: 'Marked finished',
	queue_done_approved: 'Every record is approved.',
	queue_mark_error: "Captua could not change this item's mark.",
	queue_mark_error_busy: 'Captua could not save the change just now. Try again.',
	queue_refresh_error: 'The queue could not be refreshed; what you see may be out of date.',
	queue_next_hidden: 'The next item is hidden by the filter.',
	queue_order_label: (n: number) => `Order ${formatCount(n, 'en')}`,
	// Import report
	queue_report_title: (name: string) => `List imported: ${name}`,
	queue_report_created: (n: number) =>
		n === 1 ? 'Captua created 1 volume.' : `Captua created ${formatCount(n, 'en')} volumes.`,
	queue_report_skipped: (n: number) =>
		n === 1 ? 'Captua skipped 1 item.' : `Captua skipped ${formatCount(n, 'en')} items.`,
	queue_report_project_created: (name: string) => `Captua created the project ${name}.`,
	queue_report_list_not_stored:
		'Captua imported the list but could not keep a copy of the file, so the queue cannot show it.',
	queue_report_item: (position: number, code: string | null) =>
		code ? `Item ${formatCount(position, 'en')} (${code})` : `Item ${formatCount(position, 'en')}`,
	// Why an item was skipped, one per reason code in app/core/list_import.py.
	queue_reason_item_not_an_object: 'The item is not a JSON object.',
	queue_reason_missing_reference_code: 'The item has no reference code.',
	queue_reason_invalid_reference_code: 'The reference code is not text, or is too long.',
	queue_reason_reference_code_padded: 'The reference code begins or ends with spaces.',
	queue_reason_reference_code_duplicated_in_list:
		'An earlier item in this list has the same reference code.',
	queue_reason_missing_filename_stem: 'The item has no file name stem.',
	queue_reason_filename_stem_not_a_slug:
		'The file name stem may hold only lowercase letters a to z and digits, separated by single hyphens.',
	queue_reason_filename_stem_too_long: 'The file name stem is too long.',
	queue_reason_filename_stem_differs_from_reference_code:
		'The file name stem is not the same as the reference code.',
	queue_reason_filename_stem_duplicated_in_list:
		'An earlier item in this list has the same file name stem.',
	queue_reason_missing_title: 'The item has no title.',
	queue_reason_invalid_title: 'The title is not text, or is too long.',
	queue_reason_invalid_dates: 'The dates are not in the form YYYY-MM-DD.',
	queue_reason_end_date_before_start: 'The end date is before the start date.',
	queue_reason_invalid_sequence: 'The sequence is not a valid whole number.',
	queue_reason_reference_code_on_unit: 'A volume with this reference code is already on this unit.',
	queue_reason_filename_stem_on_unit: 'A volume with this file name stem is already on this unit.',
	queue_reason_refused_by_database: 'The database refused the volume.',
	queue_reason_filename_stem_is_project_directory:
		"The file name stem is the name of a project's folder on this unit.",
	queue_reason_filename_stem_directory_occupied:
		"A folder named as this file name stem already holds files on this unit, and Captua never merges two volumes' files.",
	queue_reason_filename_stem_held_offsite:
		'The offsite copy holds images under this file name stem, so Captua cannot give it to a new volume.',
	queue_reason_mode_changed:
		"Someone changed the unit's mode during the import, so Captua did not create this volume.",
	queue_reason_unknown: (code: string) => `Captua did not create this volume (${code}).`,
	// Why the whole file was refused, by the response's HTTP status.
	queue_import_err_unreadable: 'Captua could not read the file.',
	queue_import_err_needs_admin:
		"No project has this list's name. If Captua imported the list, it would create one, and only an admin can do that.",
	queue_import_err_list_reused:
		'A list with this id was already imported from a different file, or Captua could not check the earlier import, so Captua did not import this one.',
	queue_import_err_too_large: 'The file is larger than 10 MB.',
	queue_import_err_refused: 'The file is not a digitization list Captua can import.',
	queue_import_err_busy: 'Captua could not import the list just now. Try again.',
	queue_import_err_other: 'Captua could not import the list.',
	// ── The Fisqua queue in Cola (contract 1.7) ──────────────────────────────
	queue_fisqua_name: (name: string) => `Fisqua queue: ${name}`,
	queue_fisqua_option: (name: string, date: string) => `Fisqua queue: ${name}, updated ${date}`,
	queue_updated_at: (date: string) => `Updated ${date}`,
	queue_assignee: (who: string) => `Assigned to ${who}`,
	queue_unassigned: 'Unassigned',
	queue_assignee_filter_label: 'Assigned to',
	queue_assignee_mine: 'Mine',
	queue_assignee_everyone: 'Everyone',
	queue_assignee_empty: 'No item in the queue matches this filter.',
	queue_operator_empty: 'No item in the queue is assigned to you or unassigned.',
	queue_items_empty: 'The queue has no items to show.',
	queue_retake_record: (id: number) => `Record #${id}`,
	queue_mark_conflict:
		"This item has changed in Fisqua's queue. Captua has reloaded the queue: check the item and try again.",
	q_to_retake: (n: number) =>
		n === 1 ? '1 record to retake' : `${formatCount(n, 'en')} records to retake`,

	// ── Por recapturar: rejected records waiting for a retake (0.2.0) ──────────
	retakes_title: 'To retake',
	retakes_subtitle: "Openings to capture again, or for the first time, in each volume's order.",
	retakes_empty: 'Nothing is waiting to be retaken.',
	retakes_load_error: 'The records to retake could not be loaded.',
	retakes_retake: 'Retake',
	retakes_sequence: (n: number) => `Sequence ${formatCount(n, 'en')}`,
	retakes_rejected_by: (who: string, date: string) => `Rejected by ${who} on ${date}`,
	retakes_rejected_on: (date: string) => `Rejected on ${date}`,
	retakes_no_reason: 'No reason was recorded for this rejection.',
	// The image of a pair Fisqua rejected (contract 1.3 `side`, the image's
	// role): role `left` is the even/verso page, `right` the odd/recto page.
	// The whole pair is still retaken; this says what to fix.
	retakes_rejected_side: (side: 'left' | 'right' | 'both') =>
		side === 'both'
			? 'Pages to fix: both'
			: `Page to fix: ${side === 'left' ? 'even/verso' : 'odd/recto'}`,
	retakes_comment_label: 'Note',
	retakes_no_volume: 'This record is in no volume.',
	retakes_filter_volume_label: 'Volume',
	retakes_filter_all_volumes: 'All volumes',
	retakes_filter_empty: 'This volume has no records to retake.',
	// ── An opening with a page never photographed (0.3.2) ───────────────────
	missing_page: 'This page was not captured',
	missing_page_reason: 'A page is missing: recapture the whole opening',
	// ── Openings and pages never captured: placeholders (NEH-317) ───────────
	pill_opening_missing: 'Opening not captured',
	pill_page_missing: 'Page not captured',
	pill_closed: 'Closed',
	// NEH-302: the flag of a record whose capture was at a changed focal
	// length, and its title, one line per warning; cameras as in fl_*.
	pill_focal_length: 'Focal lengths differ',
	pill_focal_pair: (leftCamera: number, rightCamera: number) =>
		`Left camera at ${formatDecimal(leftCamera, 'en', 2)} mm, right camera at ${formatDecimal(rightCamera, 'en', 2)} mm.`,
	pill_focal_volume: (camera: 'left' | 'right' | 'single', start: number, now: number) =>
		`${camera === 'left' ? 'Left camera' : camera === 'right' ? 'Right camera' : 'Camera'} at ${formatDecimal(now, 'en', 2)} mm; ${formatDecimal(start, 'en', 2)} mm at the start of the volume.`,
	// NEH-302: the flag of a record whose picture is markedly less sharp than
	// the earlier pictures of its camera in the volume; cameras as in fl_*.
	pill_sharpness: 'Less sharp',
	pill_sharpness_tip: (camera: 'left' | 'right' | 'single') =>
		`${camera === 'left' ? "The left camera's picture" : camera === 'right' ? "The right camera's picture" : "The camera's picture"} is less sharp than that camera's earlier pictures in this volume.`,
	// NEH-520: the flag of a record whose page reaches the edge of its photo.
	pill_edge: 'Check framing',
	pill_edge_tip: (camera: 'left' | 'right' | 'single', edges: PageEdge[]) =>
		`In ${camera === 'left' ? "the left camera's picture" : camera === 'right' ? "the right camera's picture" : "the camera's picture"}, the page reaches ${edgesInSentenceEn(edges)} of the photo.`,
	legend_title: 'Legend',
	legend_rejected: 'Rejected in review: has images, needs a new capture',
	legend_never: 'Never captured: a page or a whole opening',
	legend_closed: 'Closed with a reason: no longer to retake',
	toolbar_mark_missing: 'Mark an opening missing',
	hover_missing_here: 'An opening is missing here',
	mark_pick_hint: 'Choose the record the missing opening goes after.',
	mark_title: 'Mark an opening missing',
	mark_body: (n: number) =>
		`After record ${formatCount(n, 'en')}. Captua puts an empty opening in its place, and it is listed with the retakes.`,
	mark_count_legend: 'How many openings are missing?',
	mark_count_unknown: 'Not known: the operator will see when the volume is open',
	mark_count_one: 'One',
	mark_count_more: 'More than one',
	mark_count_number_aria: 'Number of openings',
	mark_expected: 'What should be there (optional)',
	mark_note: 'Note for the operator',
	mark_cancel: 'Cancel',
	mark_submit: 'Mark missing',
	mark_error: 'The opening could not be marked missing. Try again.',
	cap_title: (n: number) => `Missing opening after record ${formatCount(n, 'en')}`,
	cap_where: 'Where it goes',
	cap_from_review: 'From Fisqua review',
	cap_after: 'After a capture',
	cap_another_q: 'Captured. Is another opening missing here?',
	cap_another: 'Capture another here',
	cap_last: 'That was the last one',
	cap_order_note: (n: number, img: string | null) =>
		img
			? `Order and file names are separate. This opening's place is after record ${formatCount(n, 'en')}. Its files take the volume's next capture number, ${img}.`
			: `Order and file names are separate. This opening's place is after record ${formatCount(n, 'en')}. Its files take the volume's next capture number.`,
	cap_refresh_error:
		"The opening was captured, but the volume's records could not be read again. Retry to see where the next one goes.",
	cap_nothing_link: 'There is no opening to capture here',
	close_title: 'No opening to capture here',
	close_body:
		'The empty opening is closed and stays in the volume with your reason, so reviewers can see what was checked.',
	close_legend: 'What did you find?',
	close_reason_skip: 'The foliation skips a number; no leaf is missing',
	close_reason_leaf_missing: 'The leaf is missing from the volume',
	close_reason_elsewhere: 'The pages are already captured elsewhere in the volume',
	close_reason_other: 'Something else',
	close_details: 'Details',
	close_back: 'Back to capture',
	close_submit: 'Close the opening',
	close_after_note:
		"A closed opening no longer counts as a retake, so it doesn't hold the volume back. It goes to Fisqua with the volume, carrying its reason.",
	close_note_required: 'For "Something else", write the details.',
	close_err_not_missing: 'This record is not missing anything, so there is nothing to close.',
	close_err_already_closed: 'This opening was already closed.',
	close_err_failed: 'The opening could not be closed. Try again.',
	close_page_title: 'No page to capture here',
	close_page_body:
		'The missing page is closed and stays in the volume with your reason, so reviewers can see what was checked.',
	close_page_reason_elsewhere: 'The page is already captured elsewhere in the volume',
	close_page_submit: 'Close the page',
	close_page_after_note:
		"A closed page no longer counts as a retake, so it doesn't hold the volume back. It goes to Fisqua with the volume, carrying its reason.",
	close_page_err_already_closed: 'This page was already closed.',
	close_page_err_failed: 'The page could not be closed. Try again.',
	retakes_no_opening: 'No opening here',
	retakes_no_page: 'No page here',
	retakes_capture: 'Capture',
	retakes_page_missing_row: (side: 'left' | 'right') =>
		`The ${side === 'left' ? 'even/verso' : 'odd/recto'} page was never photographed. A capture with both cameras replaces the opening.`,
	retakes_volume_pending: (n: number) => `${formatCount(n, 'en')} pending`,
	// ── Capture instruction band on the capture screen (0.2.0) ──────────────
	lv_instruction_label: 'From the list',
	lv_instruction_show_all: 'Show all',
	lv_instruction_show_less: 'Show less',

	// ── The recapture turn (0.2.0) ──────────────────────────────────────────
	// Resumen band and "Volumes with retakes".
	retake_band_title: (n: number, v: number) =>
		`${n === 1 ? '1 page pair' : `${formatCount(n, 'en')} page pairs`} to retake in ${v === 1 ? '1 volume' : `${formatCount(v, 'en')} volumes`}`,
	retake_band_body:
		"They were rejected in review or not captured in full. Finish one volume's retakes before starting a new one.",
	retake_band_most: (name: string, n: number) => `Most pending: ${name} (${formatCount(n, 'en')}).`,
	retake_band_cta: 'Start retakes',
	retake_vols_title: 'Volumes with retakes',
	retake_pending_of: (p: number, t: number) =>
		`${formatCount(p, 'en')} of ${formatCount(t, 'en')} pending`,
	retake_cta: 'Retake',
	// Cola.
	// Cola's sections (0.3.1), numbered by the sections shown.
	section_progress_title: (n: number) => `${ordinalEn(n)}: finish what's in progress`,
	section_progress_sub: 'Volumes whose capture has already started on this unit.',
	section_rework_title: (n: number) => `${ordinalEn(n)}: recaptures and rescans`,
	section_rework_sub:
		'Volumes with page pairs to recapture, then the ones to digitize again in full.',
	section_new_title: (n: number) => `${ordinalEn(n)}: new material`,
	section_new_sub: 'Volumes never digitized before.',
	q_new_locked: 'To start a new volume, first finish the retakes of one volume.',
	turn_recap_title: 'Retake turn',
	turn_recap_body: 'Finish the retakes of one volume and you can start a new one.',
	turn_new_title: 'New volume turn',
	turn_new_body: (name: string) =>
		`The retakes of volume ${name} are finished. You can start a new volume.`,
	// The volume page.
	vol_band_title: (n: number) =>
		n === 1 ? '1 page pair to retake' : `${formatCount(n, 'en')} page pairs to retake`,
	vol_band_cta: 'Retake now',
	vol_handover_disabled: (n: number) =>
		n === 1 ? '1 retake left' : `${formatCount(n, 'en')} retakes left`,
	vol_handover_hint: 'You can send the volume to review once the retakes are finished.',
	// The capture screen: the block, the unlock band and the guided retake.
	block_title: 'First, finish the retakes of one volume',
	block_body:
		'While this unit has retakes pending, a new volume can be started only after the retakes of one volume are finished. It is the retake turn now.',
	block_next: (name: string, n: number) =>
		`Next in the queue: ${name}, with ${n === 1 ? '1 page pair' : `${formatCount(n, 'en')} page pairs`} to retake.`,
	block_cta: (name: string) => `Retake ${name}`,
	block_back: 'Back to the queue',
	block_admin: 'Capture anyway (admin)',
	unlock_title: 'You can start this volume',
	unlock_body: (name: string) =>
		`The retakes of volume ${name} are finished. Once you start this volume you can capture it without limit; the next turn will be for retakes.`,
	unlock_cta: 'Start capturing',
	guide_header: (k: number, n: number, name: string) =>
		`Retake ${formatCount(k, 'en')} of ${formatCount(n, 'en')} · ${name}`,
	guide_skip: 'Skip for now',
	guide_next: (f: string) => `Next: folios ${f}`,
	guide_done: (turnNew: boolean) =>
		turnNew
			? 'You finished the retakes of this volume. You can now start a new volume.'
			: 'You finished the retakes of this volume.',
	guide_done_queue: 'Go to the queue',
	guide_done_more: 'Retake another volume',
	err_recapture_turn:
		'The volume could not be started: it is the retake turn. Finish the retakes of one volume and try again.',
	err_recaptures_pending: (n: number) =>
		`The volume could not be sent to review: ${n === 1 ? '1 retake left' : `${formatCount(n, 'en')} retakes left`}.`,
	vol_excluded_count: (n: number) => `${formatCount(n, 'en')} excluded`,
	err_upload_excluded: "Fisqua excluded this record, so images can't be added to it.",
	err_delete_excluded: 'Fisqua excluded this record, so only an administrator can delete it.'
};
