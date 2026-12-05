// What the projects page sends when its form saves a project, and what it
// says when the save is refused.
//
// The full form (every role but the testing account) sends the name, the
// description and the archival identifiers, trimmed, each left out when
// blank; a new project also says who created it. The testing account's form
// sends the name, and for a new project the capture format when the cameras
// offer a choice. The keys keep the order the page has always sent them in.
//
// A refusal while an export or the offsite upload reads the project's files
// has its own message. Otherwise the testing account sees its own refusal
// texts or its generic line, and every other role the generic line with the
// error's message.
//
// Version: 0.5.0

import type { CaptureFormat, CreateProjectData, UpdateProjectData } from './api';
import type { Messages } from './i18n';
import { testingRefusalText } from './testing-space';
import { fileHoldText } from './volume-refusals';

/** The full form's fields as typed. */
export interface ProjectFormValues {
	name: string;
	description: string;
	fondo: string;
	serie: string;
	signatura: string;
}

/** The full form's fields as sent, for an update; a create adds `created_by`. */
export function projectFields(v: ProjectFormValues): UpdateProjectData & { name: string } {
	return {
		name: v.name.trim(),
		description: v.description.trim() || undefined,
		fondo: v.fondo.trim() || undefined,
		serie: v.serie.trim() || undefined,
		signatura: v.signatura.trim() || undefined
	};
}

/** The full form's POST body. */
export function projectCreateBody(
	v: ProjectFormValues,
	createdBy: string | undefined
): CreateProjectData {
	return { ...projectFields(v), created_by: createdBy };
}

/** The testing account's POST body: the capture format only when the cameras offer a choice. */
export function nameOnlyCreateBody(name: string, format: CaptureFormat | null): CreateProjectData {
	return { name: name.trim(), ...(format ? { capture_format: format } : {}) };
}

/** What the form says of a refused save. */
export function projectSaveErrorText(
	error: unknown,
	msgs: Messages,
	nameOnly: boolean,
	role: string | null | undefined
): string {
	// A rename refused while an export or the offsite upload reads the
	// project's files has its own message.
	const hold = fileHoldText(error, msgs, 'project');
	if (nameOnly) return testingRefusalText(error, msgs, role) ?? hold ?? msgs.testing_err_other;
	const message = error instanceof Error ? error.message : String(error);
	return hold ?? msgs.proj_err_create(message);
}
