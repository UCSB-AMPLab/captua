// The health check (healthApi), which reads GET /health without a session.
//
// Version: 0.5.0

import {
	HEALTH_REQUEST_TIMEOUT_MS,
	apiRequest,
	backendFetch,
	getApiBase,
	sessionRequestInit,
	withTimeLimit
} from './client';

// ============================================================================
// HEALTH CHECK
// ============================================================================

export const healthApi = {
	async check(): Promise<{ status: string }> {
		return apiRequest<{ status: string }>('/health', { timeoutMs: HEALTH_REQUEST_TIMEOUT_MS });
	},

	/**
	 * GET /health for the watcher of the root layout (NEH-186): `ok` for a
	 * healthy answer; `update` for the update page's own answer, a 503 whose
	 * JSON body has `status: "unavailable"` (scripts/update-page/serve.py in
	 * the superproject); `unreachable` for everything else, no answer, a
	 * timeout or an abort included. Never rejects.
	 */
	async probe(signal: AbortSignal): Promise<'ok' | 'update' | 'unreachable'> {
		try {
			return await withTimeLimit({ timeoutMs: HEALTH_REQUEST_TIMEOUT_MS, signal }, async (init) => {
				const response = await backendFetch(`${getApiBase()}/health`, sessionRequestInit(init));
				if (response.ok) return 'ok';
				if (response.status !== 503) return 'unreachable';
				const body: unknown = await response.json().catch(() => null);
				return body &&
					typeof body === 'object' &&
					(body as { status?: unknown }).status === 'unavailable'
					? 'update'
					: 'unreachable';
			});
		} catch {
			return 'unreachable';
		}
	}
};
