// The volume layout's load: the names for the breadcrumb, a testing volume's
// removal date, the colour card summary and the fields of the move of
// captures, from GET /projects/{id} and GET /volumes/{id}; '—' and empty
// fields when a request fails; no request for a role that may not open the
// page.
//
// Version: 0.5.0
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({ project: vi.fn(), volume: vi.fn() }));
const gate = vi.hoisted(() => ({ opens: vi.fn(), user: vi.fn() }));
vi.mock('$lib/api', () => ({
	projectsApi: { get: api.project },
	volumesApi: { get: api.volume }
}));
vi.mock('$lib/stores/auth', () => ({ authStore: { getUser: gate.user } }));
vi.mock('$lib/unit-mode', () => ({ opensPage: gate.opens }));

import { load } from './+layout';

const run = () =>
	load({
		params: { projectId: '4', volumeId: '12' },
		url: new URL('http://unit.local/dashboard/projects/4/volumes/12')
	} as never) as Promise<Record<string, unknown>>;

const VOLUME = {
	name: 'Legajo 3',
	testing: true,
	testing_expires_at: '2026-12-20T00:00:00',
	colour_card: { status: 'done' },
	external_id: 'fq-77',
	captures_adopted_at: '2026-12-01T10:00:00',
	captures_adopted_into: 15,
	adoption_unfinished: true
};

beforeEach(() => {
	api.project.mockReset();
	api.volume.mockReset();
	gate.opens.mockReset().mockReturnValue(true);
	gate.user.mockReset().mockReturnValue({ role: 'operator' });
});

describe('the volume layout load', () => {
	it('gives every field of the project and the volume, in order', async () => {
		api.project.mockResolvedValue({ name: 'Notaría Primera' });
		api.volume.mockResolvedValue(VOLUME);
		const data = await run();
		expect(api.project).toHaveBeenCalledWith(4);
		expect(api.volume).toHaveBeenCalledWith(12);
		expect(gate.opens).toHaveBeenCalledWith('operator', '/dashboard/projects/4/volumes/12');
		expect(Object.keys(data)).toEqual([
			'projectId',
			'volumeId',
			'projectName',
			'volumeName',
			'volumeTestingExpiresAt',
			'volumeTesting',
			'volumeColourCard',
			'volumeAdoption'
		]);
		expect(data).toEqual({
			projectId: 4,
			volumeId: 12,
			projectName: 'Notaría Primera',
			volumeName: 'Legajo 3',
			volumeTestingExpiresAt: '2026-12-20T00:00:00',
			volumeTesting: true,
			volumeColourCard: { status: 'done' },
			volumeAdoption: {
				external_id: 'fq-77',
				captures_adopted_at: '2026-12-01T10:00:00',
				captures_adopted_into: 15,
				adoption_unfinished: true,
				testing: true
			}
		});
	});

	it('gives the dash and empty fields when both requests fail', async () => {
		api.project.mockRejectedValue(new Error('down'));
		api.volume.mockRejectedValue(new Error('down'));
		expect(await run()).toEqual({
			projectId: 4,
			volumeId: 12,
			projectName: '—',
			volumeName: '—',
			volumeTestingExpiresAt: null,
			volumeTesting: false,
			volumeColourCard: null,
			volumeAdoption: {
				external_id: null,
				captures_adopted_at: null,
				captures_adopted_into: null,
				adoption_unfinished: false,
				testing: false
			}
		});
	});

	it('reads missing and non-true volume fields as empty and false', async () => {
		api.project.mockResolvedValue({ name: 'P' });
		api.volume.mockResolvedValue({ name: 'V', testing: 'yes', adoption_unfinished: 1 });
		const data = await run();
		expect(data.volumeTesting).toBe(false);
		expect(data.volumeTestingExpiresAt).toBeNull();
		expect(data.volumeColourCard).toBeNull();
		expect(data.volumeAdoption).toEqual({
			external_id: null,
			captures_adopted_at: null,
			captures_adopted_into: null,
			adoption_unfinished: false,
			testing: false
		});
	});

	it('sends no request for a role that may not open the page, nor with no user', async () => {
		gate.opens.mockReturnValue(false);
		gate.user.mockReturnValue(null);
		const data = await run();
		expect(gate.opens).toHaveBeenCalledWith(undefined, '/dashboard/projects/4/volumes/12');
		expect(api.project).not.toHaveBeenCalled();
		expect(api.volume).not.toHaveBeenCalled();
		expect(data.projectName).toBe('—');
		expect(data.volumeName).toBe('—');
	});
});
