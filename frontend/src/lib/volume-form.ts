// What the volume form (VolumeFormModal.svelte) sends when it saves: the body
// of POST /collections/ for a new volume and of PATCH /collections/{id} for
// one being edited, from what was typed.
//
// The title, description, creator and reference code are trimmed; a blank
// description is left out, as are blank dates, a blank creator and a blank
// reference code, and the archival metadata with all four blank. The
// reference code and the stem are sent only by a role that sets volume codes
// (`withCodes`). An edit sends the stem only when it changed to a non-empty
// value and is not locked, and never sends null. The keys keep the order the
// form has always sent them in.
//
// Version: 0.5.0

import type { CreateCollectionData, UpdateCollectionData } from './api';

/** The form's fields as typed. */
export interface VolumeFormValues {
	name: string;
	description: string;
	dateStart: string;
	dateEnd: string;
	creator: string;
	signatura: string;
	stem: string;
}

/** The archival metadata the form sends, or undefined when every field is blank. */
export function archivalMetadataOf(
	v: VolumeFormValues,
	withCodes: boolean
): { [key: string]: string } | undefined {
	const meta: { [key: string]: string } = {};
	if (v.dateStart) meta.date_start = v.dateStart;
	if (v.dateEnd) meta.date_end = v.dateEnd;
	if (v.creator.trim()) meta.creator = v.creator.trim();
	if (withCodes && v.signatura.trim()) meta.signatura = v.signatura.trim();
	return Object.keys(meta).length > 0 ? meta : undefined;
}

/** The PATCH body for a volume being edited, whose saved stem is `savedStem`. */
export function volumeUpdateBody(
	v: VolumeFormValues,
	opts: { withCodes: boolean; stemLocked: boolean; savedStem: string | null | undefined }
): UpdateCollectionData {
	const stem = v.stem.trim();
	const stemChanged =
		opts.withCodes && !opts.stemLocked && stem !== '' && stem !== (opts.savedStem ?? '');
	return {
		name: v.name.trim(),
		description: v.description.trim() || undefined,
		archival_metadata: archivalMetadataOf(v, opts.withCodes),
		...(stemChanged ? { filename_stem: stem } : {})
	};
}

/** The POST body for a new volume; `keptOnUnit` asks for it to be kept on the unit. */
export function volumeCreateBody(
	v: VolumeFormValues,
	opts: {
		withCodes: boolean;
		projectId: number | undefined;
		createdBy: string | undefined;
		keptOnUnit: boolean;
	}
): CreateCollectionData {
	return {
		name: v.name.trim(),
		description: v.description.trim() || undefined,
		...(opts.projectId !== undefined ? { project_id: opts.projectId } : {}),
		created_by: opts.createdBy,
		archival_metadata: archivalMetadataOf(v, opts.withCodes),
		...(opts.withCodes ? { filename_stem: v.stem.trim() } : {}),
		...(opts.keptOnUnit ? { kept_on_unit: true } : {})
	};
}
