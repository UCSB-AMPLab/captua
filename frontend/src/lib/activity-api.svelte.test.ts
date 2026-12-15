// activityApi.volumes(): the request it sends for GET /activity/volumes
// and what it returns or throws.
//
// Version: 0.3.0
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$env/dynamic/public', () => ({ env: {} }));

import { activityApi, ApiError, type VolumeActivity } from './api';

const body: VolumeActivity[] = [
	{
		volume_id: 12,
		status_counts: { captured: 3, in_review: 10, rejected: 1, approved: 20, excluded: 0 },
		record_count: 34,
		last_status_change_at: '2026-10-22T17:03:11'
	},
	{
		volume_id: 13,
		status_counts: { captured: 0, in_review: 0, rejected: 0, approved: 0, excluded: 0 },
		record_count: 0,
		last_status_change_at: null
	}
];

function respond(status: number, json: unknown) {
	return vi.spyOn(globalThis, 'fetch').mockResolvedValue(
		new Response(JSON.stringify(json), {
			status,
			headers: { 'Content-Type': 'application/json' }
		})
	);
}

afterEach(() => {
	vi.restoreAllMocks();
});

describe('activityApi.volumes', () => {
	it('GETs /activity/volumes with no query and returns the rows as sent', async () => {
		const fetchSpy = respond(200, body);
		await expect(activityApi.volumes()).resolves.toEqual(body);
		expect(String(fetchSpy.mock.calls[0][0])).toMatch(/\/activity\/volumes$/);
	});

	it('passes project_id as a query parameter', async () => {
		const fetchSpy = respond(200, []);
		await activityApi.volumes({ project_id: 4 });
		expect(String(fetchSpy.mock.calls[0][0])).toMatch(/\/activity\/volumes\?project_id=4$/);
	});

	it('throws ApiError with the backend detail on a failure', async () => {
		respond(500, { detail: 'boom' });
		const err = await activityApi.volumes().catch((e) => e);
		expect(err).toBeInstanceOf(ApiError);
		expect(err.message).toBe('boom');
	});
});
