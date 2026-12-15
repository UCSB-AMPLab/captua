// Version: 0.5.0

import type { LayoutLoad } from './$types';
import { projectsApi, volumesApi, type Volume } from '$lib/api';
import { authStore } from '$lib/stores/auth';
import { opensPage } from '$lib/unit-mode';

// Loads the project and volume names for the layout breadcrumb, a testing
// volume's removal date (NEH-391), and the fields of the move of captures
// (NEH-419, NEH-420). A failed fetch yields '—' instead of an
// error, so the volume pages render even when a name is unavailable.
// A role that may not open the page (opensPage: a quick-scan-only account,
// NEH-354) sends no request; the root layout sends it away and renders none
// of the page.
export const load: LayoutLoad = async ({ params, url }) => {
	const projectId = Number(params.projectId);
	const volumeId = Number(params.volumeId);

	const refused = !opensPage(authStore.getUser()?.role, url.pathname);
	const [project, volume] = refused
		? [null, null]
		: await Promise.all([
				projectsApi.get(projectId).catch(() => null),
				volumesApi.get(volumeId).catch(() => null)
			]);

	return {
		projectId,
		volumeId,
		projectName: project?.name ?? '—',
		...volumeFields(volume)
	};
};

// The volume's fields for the layout; '—' and empty ones when it could not be read.
function volumeFields(volume: Volume | null) {
	const testing = volume?.testing === true;
	return {
		volumeName: volume?.name ?? '—',
		volumeTestingExpiresAt: volume?.testing_expires_at ?? null,
		volumeTesting: testing,
		// The volume's colour card summary (NEH-340), for its flag in the top bar.
		volumeColourCard: volume?.colour_card ?? null,
		// What decides the move of captures on the page (NEH-419, NEH-420):
		// whether Fisqua assigned the volume, whether a move closed it and into
		// which volume (NEH-424), and whether an unsettled move names it.
		volumeAdoption: volumeAdoption(volume, testing)
	};
}

function volumeAdoption(volume: Volume | null, testing: boolean) {
	return {
		external_id: volume?.external_id ?? null,
		captures_adopted_at: volume?.captures_adopted_at ?? null,
		captures_adopted_into: volume?.captures_adopted_into ?? null,
		adoption_unfinished: volume?.adoption_unfinished === true,
		testing
	};
}
