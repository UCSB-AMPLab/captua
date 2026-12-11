// The API client for the Captua backend: authentication, users, projects,
// volumes, records, documents, cameras, quick scan, the system and network
// settings, and colour card shots. The code lives in modules under
// src/lib/api/, one per resource, over the shared request layer in
// api/client.ts. This module re-exports every name they offer to the rest
// of the interface, and application code imports from '$lib/api' only, so
// that a test's vi.mock('$lib/api', ...) replaces what the application sees.
// The request helpers that client.ts exports for the other modules
// (apiRequest, apiRequestBlob and the sign-out bookkeeping) are not
// re-exported.
//
// Version: 0.5.0

export {
	getApiBase,
	LOGOUT_TIMEOUT_MS,
	CSRF_HEADER,
	sessionRequestInit,
	backendFetch,
	AuthError,
	ApiError,
	REQUEST_TIMEOUT_MS,
	SLOW_REQUEST_TIMEOUT_MS,
	CAMERA_REQUEST_TIMEOUT_MS,
	HEALTH_REQUEST_TIMEOUT_MS,
	SESSION_REFRESH_TIMEOUT_MS,
	OFFSITE_SAVE_TIMEOUT_MS,
	POWER_REQUEST_TIMEOUT_MS,
	type ApiRequestOptions,
	withTimeLimit,
	endRejectedSession,
	endDeadSession
} from './api/client';
export * from './api/auth';
export * from './api/users';
export * from './api/quick-scan';
export * from './api/projects';
export * from './api/volumes';
export * from './api/usb-copy';
export * from './api/records';
export * from './api/documents';
export * from './api/cameras';
export * from './api/activity';
export * from './api/digitisation-lists';
export * from './api/health';
export * from './api/camera-kind';
export * from './api/system';
export * from './api/project-members';
export * from './api/network';
export * from './api/colour-card-shots';
